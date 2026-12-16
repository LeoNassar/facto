"""Recoverable deletion: original rows, payments, files and numbers stay intact."""
from __future__ import annotations

import hashlib
import json
import uuid
from core import now
from numbering import number_conflict


class Trash:
    def __init__(self, store):
        self.store = store

    def _plan(self, db, kind, entity_id):
        if kind == 'client':
            if db.execute("SELECT 1 FROM trash_items WHERE kind='client' AND entity_id=?", (entity_id,)).fetchone():
                raise ValueError('Ce client est déjà dans la corbeille.')
            row = db.execute('SELECT * FROM clients WHERE id=?', (entity_id,)).fetchone()
            if not row:
                raise ValueError('Ce client n’existe plus.')
            projects = [dict(r) for r in db.execute('SELECT * FROM projects WHERE client_id=? ORDER BY id', (entity_id,))]
            label = json.loads(row['data'])['name']
            fingerprint = [dict(row), projects]
            signature = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
            detail = 'Le client sera retiré du carnet et des choix proposés pour les nouveaux documents.'
            if projects:
                detail += ' Ses chantiers mémorisés seront masqués jusqu’à sa restauration.'
            detail += ' Les factures, devis, fichiers et paiements existants restent conservés.'
            return {'kind':kind, 'id':entity_id, 'label':label, 'count':1,
                    'detail':detail, 'signature':signature}, [('client', dict(row))]
        if kind in {'folder','entry'}:
            return self._location_plan(db,kind,entity_id)
        table = {'document': 'documents', 'history': 'ledger_history', 'archive': 'archive_files'}.get(kind)
        if not table:
            raise ValueError('Type de document inconnu.')
        if db.execute('SELECT 1 FROM trash_items WHERE kind=? AND entity_id=?', (kind, entity_id)).fetchone():
            raise ValueError('Ce document est déjà dans la corbeille.')
        root = db.execute('SELECT * FROM '+table+' WHERE id=?', (entity_id,)).fetchone()
        if not root:
            raise ValueError('Ce document n’existe plus.')
        items = [(kind, dict(root))]
        label = (root['number'] or {'invoice':'Facture', 'quote':'Devis', 'credit':'Avoir'}[root['type']]+' · brouillon') if kind=='document' else root['number'] if kind=='history' else root['name']
        if kind=='archive' and root['ledger_id']:
            history = db.execute("SELECT * FROM ledger_history WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')", (root['ledger_id'],)).fetchone()
            if history:
                items.append(('history', dict(history)))
        history_id = next((row['id'] for k,row in items if k=='history'), '')
        if history_id and db.execute("SELECT 1 FROM sqlite_master WHERE name='archive_files'").fetchone():
            items.extend(('archive', dict(row)) for row in db.execute("SELECT * FROM archive_files WHERE ledger_id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')", (history_id,)))
        if kind=='document' and root['type']=='invoice':
            items.extend(('document', dict(row)) for row in db.execute("SELECT * FROM documents WHERE source_id=? AND type='credit' AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')", (entity_id,)))
        unique = {(k,row['id']):(k,row) for k,row in items}
        fingerprints = [(k,row['id'],row.get('revision'),row.get('updated'),row.get('sha256')) for k,row in unique.values()]
        signature = hashlib.sha256(json.dumps(sorted(fingerprints)).encode()).hexdigest()
        detail = ('La facture et son suivi des paiements seront retirés.' if kind=='document' and root['type']=='invoice' else
                  'Le document sera retiré de Mes documents.' if kind=='document' else
                  'La facture sera retirée du tableau de paiements et ses originaux liés de Mes documents.' if history_id else
                  'Le fichier sera retiré de Mes documents.')
        if kind=='document' and len(unique)>1:
            detail += ' Les avoirs associés seront également placés dans la corbeille.'
        return {'kind':kind, 'id':entity_id, 'label':label, 'count':len(unique), 'detail':detail,
                'signature':signature}, list(unique.values())

    def _location_plan(self,db,kind,entity_id):
        from explorer import Explorer,ROOT_ID
        explorer=object.__new__(Explorer);explorer.store=self.store
        if kind=='folder':
            if entity_id==ROOT_ID:raise ValueError('Le dossier principal ne peut pas être supprimé.')
            root=explorer._folder(db,entity_id)
            folders=[dict(r) for r in db.execute("WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT f.id FROM document_folders f JOIN sub s ON f.parent_id=s.id) SELECT * FROM document_folders WHERE id IN sub AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='folder')",(entity_id,))]
            folder_ids={r['id'] for r in folders}
            locations=[dict(r) for r in db.execute("SELECT * FROM document_entries WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry')") if r['folder_id'] in folder_ids]
            items=[('folder',r) for r in folders]+[('entry',r) for r in locations]
        else:
            root=explorer._entry(db,entity_id);locations=[root];items=[('entry',root)]
        selected={r['id'] for r in locations};archives=[]
        for file_id in {r['file_id'] for r in locations}:
            active={r[0] for r in db.execute("SELECT id FROM document_entries WHERE file_id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry')",(file_id,))}
            if active.issubset(selected):
                row=db.execute("SELECT * FROM archive_files WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')",(file_id,)).fetchone()
                if row:archives.append(dict(row));items.append(('archive',dict(row)))
        file_ids={r['id'] for r in archives}
        for history_id in {r['ledger_id'] for r in archives if r['ledger_id']}:
            remaining={r[0] for r in db.execute("SELECT id FROM archive_files WHERE ledger_id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')",(history_id,))}
            if remaining.issubset(file_ids):
                history=db.execute("SELECT * FROM ledger_history WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')",(history_id,)).fetchone()
                if history:items.append(('history',dict(history)))
        signature=hashlib.sha256(json.dumps(sorted((k,r['id'],r.get('revision'),r.get('updated'),r.get('sha256')) for k,r in items)).encode()).hexdigest()
        detail=((f"Le dossier et ses {len(locations)} fichiers seront placés dans la corbeille." if len(locations)>1 else 'Le dossier et son fichier seront placés dans la corbeille.' if locations else 'Le dossier et ses sous-dossiers seront placés dans la corbeille.') if kind=='folder' else 'Ce fichier sera retiré de ce dossier.')
        histories=sum(k=='history' for k,r in items)
        if histories:detail+=(' La facture sans autre original disponible sera également retirée du suivi.' if histories==1 else f' {histories} factures sans autre original disponible seront également retirées du suivi.')
        return {'kind':kind,'id':entity_id,'label':root['name'],'count':len(items),'detail':detail,'signature':signature},items

    def preview(self, kind, entity_id):
        with self.store.db() as db:
            return self._plan(db, kind, entity_id)[0]

    def delete(self, kind, entity_id, signature, batch_id=None):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            plan, items = self._plan(db, kind, entity_id)
            if signature != plan['signature']:
                raise ValueError('Ce document a changé. Rouvre la suppression pour vérifier les informations.')
            batch, when = batch_id or uuid.uuid4().hex, now()
            for item_kind, row in items:
                db.execute('INSERT INTO trash_items VALUES (?,?,?,?,?)', (item_kind,row['id'],batch,plan['label'],when))
        return {'ok':True, 'batch_id':batch, 'count':len(items)}

    def rows(self):
        with self.store.db() as db:
            return [dict(r) for r in db.execute('SELECT batch_id,label,deleted_at,count(*) count FROM trash_items GROUP BY batch_id,label,deleted_at ORDER BY deleted_at DESC')]

    def restore(self, batch_id):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            entries = db.execute('SELECT * FROM trash_items WHERE batch_id=?', (batch_id,)).fetchall()
            if not entries:
                raise ValueError('Cet élément n’est plus dans la corbeille.')
            excluded = {(entry['kind'], entry['entity_id']) for entry in entries}
            claims = {}
            for entry in entries:
                kind = entry['kind']
                table = {'document':'documents', 'history':'ledger_history', 'archive':'archive_files'}.get(kind)
                if not table:
                    continue
                row = db.execute('SELECT * FROM '+table+' WHERE id=?', (entry['entity_id'],)).fetchone()
                if not row or not row['number'] or (kind == 'archive' and row['category'] != 'invoice'):
                    continue
                number = row['number']
                if kind != 'archive':
                    key = number.lower()
                    if key in claims and claims[key] != (kind, row['id']):
                        raise ValueError(f'Restauration impossible : plusieurs documents de ce groupe portent le numéro {number}.')
                    claims[key] = (kind, row['id'])
                history_id = row['id'] if kind == 'history' else row['ledger_id'] if kind == 'archive' else ''
                if number_conflict(db, number, excluding=excluded, include_archives=kind != 'archive', history_id=history_id):
                    raise ValueError(f'Restauration impossible : le numéro {number} est déjà utilisé par un document actif. Place ce document dans la corbeille avant de réessayer.')
            # A credit draft needs its original invoice to remain available.
            for entry in entries:
                if entry['kind']=='archive' and db.execute("SELECT 1 FROM sqlite_master WHERE name='document_entries'").fetchone():
                    from explorer import Explorer
                    explorer=object.__new__(Explorer);explorer.store=self.store
                    locations=db.execute('SELECT * FROM document_entries WHERE file_id=?',(entry['entity_id'],)).fetchall()
                    available=False
                    for location in locations:
                        blocked=db.execute("SELECT 1 FROM trash_items WHERE ((kind='folder' AND entity_id=?) OR (kind='entry' AND entity_id=?)) AND batch_id!=?",(location['folder_id'],location['id'],batch_id)).fetchone()
                        if not blocked:
                            available=True;explorer._available_name(db,location['folder_id'],location['name'],'entry',location['id'])
                    if locations and not available:raise ValueError('Restaure d’abord le dossier contenant cet original.')
                if entry['kind'] in {'folder','entry'}:
                    from explorer import Explorer
                    explorer=object.__new__(Explorer);explorer.store=self.store
                    table='document_folders' if entry['kind']=='folder' else 'document_entries'
                    row=db.execute('SELECT * FROM '+table+' WHERE id=?',(entry['entity_id'],)).fetchone()
                    parent=row['parent_id'] if entry['kind']=='folder' else row['folder_id']
                    if db.execute("SELECT 1 FROM trash_items WHERE kind='folder' AND entity_id=? AND batch_id!=?",(parent,batch_id)).fetchone():
                        raise ValueError('Restaure d’abord le dossier parent.')
                    explorer._available_name(db,parent,row['name'],entry['kind'],entry['entity_id'])
                if entry['kind']=='document':
                    row = db.execute('SELECT type,source_id FROM documents WHERE id=?', (entry['entity_id'],)).fetchone()
                    if row and row['type']=='credit' and db.execute("SELECT 1 FROM trash_items WHERE kind='document' AND entity_id=? AND batch_id!=?", (row['source_id'],batch_id)).fetchone():
                        raise ValueError('Restaure d’abord la facture d’origine de cet avoir.')
            db.execute('DELETE FROM trash_items WHERE batch_id=?', (batch_id,))
        return {'ok':True}
