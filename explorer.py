"""Virtual document folders: originals remain immutable and portable."""
from __future__ import annotations

import json
import re
import unicodedata
import uuid
from pathlib import PurePosixPath
from core import now, text
from library import Library, search_key

ROOT_ID = 'root'


def natural(value):
    return tuple(int(p) if p.isdigit() else p for p in re.split(r'(\d+)', search_key(value)))


def item_name(value):
    value = unicodedata.normalize('NFC', text(value, 255))
    if not value or value in {'.','..'} or re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or value.endswith(('.', ' ')):
        raise ValueError('Choisis un nom sans caractères réservés à Windows.')
    if re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', value, re.I):
        raise ValueError('Ce nom est réservé à Windows.')
    return value


class Explorer:
    def __init__(self, store):
        self.store = store
        Library(store)
        with store.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS document_folders(
                id TEXT PRIMARY KEY,parent_id TEXT REFERENCES document_folders(id),name TEXT NOT NULL,
                source_path TEXT NOT NULL DEFAULT '',updated TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS folder_parent ON document_folders(parent_id);
                CREATE TABLE IF NOT EXISTS document_entries(
                id TEXT PRIMARY KEY,folder_id TEXT NOT NULL REFERENCES document_folders(id),
                file_id TEXT NOT NULL REFERENCES archive_files(id),name TEXT NOT NULL,
                source_path TEXT NOT NULL DEFAULT '',updated TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS entry_folder ON document_entries(folder_id);
                CREATE INDEX IF NOT EXISTS entry_file ON document_entries(file_id);''')
            db.execute('INSERT OR IGNORE INTO document_folders VALUES (?,?,?,?,?)',(ROOT_ID,None,'Mes documents','',now()))
            # Older backups have originals but no virtual folder tables yet.
            if not db.execute('SELECT 1 FROM document_entries LIMIT 1').fetchone() and not db.execute("SELECT 1 FROM settings WHERE key='document_source'").fetchone():
                parents={'':ROOT_ID}
                for row in db.execute('SELECT id,name,data FROM archive_files').fetchall():
                    for source in json.loads(row['data']).get('sources',[]) or [row['name']]:
                        path=PurePosixPath(source)
                        if path.is_absolute() or '..' in path.parts:continue
                        parent=''
                        for part in path.parts[:-1]:
                            current=(parent+'/' if parent else '')+part
                            if current not in parents:
                                identifier=uuid.uuid5(uuid.NAMESPACE_URL,'facto-legacy-folder:'+current).hex
                                db.execute('INSERT OR IGNORE INTO document_folders VALUES (?,?,?,?,?)',(identifier,parents[parent],part,current,now()))
                                parents[current]=identifier
                            parent=current
                        identifier=uuid.uuid5(uuid.NAMESPACE_URL,'facto-legacy-entry:'+source+row['id']).hex
                        db.execute('INSERT OR IGNORE INTO document_entries VALUES (?,?,?,?,?,?)',(identifier,parents[parent],row['id'],path.name,source,now()))

    def _folder(self, db, folder_id):
        row = db.execute("SELECT * FROM document_folders WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='folder')", (folder_id,)).fetchone()
        if not row:
            raise ValueError('Ce dossier n’est plus disponible.')
        return dict(row)

    def _entry(self, db, entry_id):
        row = db.execute("SELECT * FROM document_entries WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry') AND file_id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')",(entry_id,)).fetchone()
        if not row:
            raise ValueError('Ce fichier n’est plus disponible.')
        self._folder(db,row['folder_id'])
        return dict(row)

    def _available_name(self, db, parent, name, exclude_kind='', exclude_id=''):
        for kind, table, column in [('folder','document_folders','parent_id'),('entry','document_entries','folder_id')]:
            extra=" AND file_id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')" if kind=='entry' else ''
            for row in db.execute('SELECT id,name FROM '+table+' WHERE '+column+'=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind=?)'+extra,(parent,kind)):
                if kind==exclude_kind and row['id']==exclude_id:
                    continue
                if search_key(row['name'])==search_key(name):
                    raise ValueError('Un fichier ou dossier porte déjà ce nom à cet emplacement.')

    def status(self, params):
        folder_id = params.get('folder') or ROOT_ID
        query = search_key(params.get('q','')).strip()
        page = max(1,min(10000,int(params.get('page',1))))
        sort = params.get('sort','name')
        descending = params.get('direction')=='desc'
        with self.store.db() as db:
            current = self._folder(db,folder_id)
            folders = {r['id']:dict(r) for r in db.execute("SELECT * FROM document_folders WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='folder')")}
            def path(identifier):
                result=[];seen=set()
                while identifier and identifier not in seen:
                    seen.add(identifier)
                    row=folders.get(identifier)
                    if not row:raise ValueError('Le dossier parent est dans la corbeille.')
                    result.append({'id':row['id'],'name':row['name']});identifier=row['parent_id']
                return list(reversed(result))
            breadcrumbs=path(folder_id)
            descendants={folder_id}
            for _ in range(len(folders)):
                children={i for i,r in folders.items() if r['parent_id'] in descendants}
                if children.issubset(descendants):break
                descendants.update(children)
            counts={i:0 for i in folders}
            active=list(db.execute("SELECT e.*,a.title,a.category,a.date,a.year,a.number,a.client_name,a.ledger_id,a.data,a.search FROM document_entries e JOIN archive_files a ON a.id=e.file_id WHERE e.id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry') AND a.id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')"))
            for entry in active:
                identifier=entry['folder_id'];seen=set()
                while identifier in folders and identifier not in seen:
                    seen.add(identifier);counts[identifier]+=1;identifier=folders[identifier]['parent_id']
            result=[]
            for identifier,row in folders.items():
                if identifier==ROOT_ID:continue
                eligible=(identifier in descendants and identifier!=folder_id) if query else row['parent_id']==folder_id
                if eligible and (not query or all(w in search_key('/'.join(p['name'] for p in path(identifier))) for w in query.split())):
                    result.append({'kind':'folder','id':identifier,'name':row['name'],'folder_id':row['parent_id'],
                                   'updated':row['updated'],'count':counts[identifier], 'bytes':0,'extension':''})
            paths={i:'/'.join(p['name'] for p in path(i)[1:]) for i in descendants}
            for entry in active:
                if entry['folder_id'] not in (descendants if query else {folder_id}):continue
                haystack=search_key(entry['name']+' '+paths.get(entry['folder_id'],'')+' '+entry['search'])
                if query and not all(word in haystack for word in query.split()[:12]):continue
                data=json.loads(entry['data'])
                result.append({key:entry[key] for key in ('id','file_id','folder_id','name','updated','title','category','date','number','client_name','ledger_id')}|
                              {'kind':'entry','bytes':data['bytes'],'extension':data['extension'],'location':paths.get(entry['folder_id'],''),
                               'needs_review':bool(data.get('needs_review')),'can_reuse':bool(data.get('own',{}).get('description') and 'net_cents' in data.get('own',{}))})
            def sort_key(row):
                if sort=='date':return (row['updated'],natural(row['name']))
                if sort=='size':return (row['bytes'],natural(row['name']))
                if sort=='type':return (row['extension'],natural(row['name']))
                return natural(row['name'])
            result.sort(key=sort_key,reverse=descending)
            result.sort(key=lambda r:r['kind']!='folder')
            total=len(result);pages=max(1,(total+79)//80);page=min(page,pages)
            source=db.execute("SELECT value FROM settings WHERE key='document_source'").fetchone()
            return {'folder':current,'breadcrumbs':breadcrumbs,'items':result[(page-1)*80:page*80],'total':total,'page':page,'pages':pages,
                    'file_count':counts.get(folder_id,0),'all_file_count':len(active),'folder_count':len(folders)-1,'query':params.get('q',''),
                    'tree':[{'id':r['id'],'parent_id':r['parent_id'],'name':r['name'],'count':counts[r['id']]} for r in folders.values()],
                    'source':json.loads(source[0]) if source else {}}

    def create_folder(self, parent, name):
        name=item_name(name)
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE');self._folder(db,parent);self._available_name(db,parent,name)
            identifier=uuid.uuid4().hex
            db.execute('INSERT INTO document_folders VALUES (?,?,?,?,?)',(identifier,parent,name,'',now()))
        return {'id':identifier,'name':name}

    def rename(self, kind, identifier, name):
        name=item_name(name)
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if kind=='folder':
                if identifier==ROOT_ID:raise ValueError('Le dossier principal ne peut pas être renommé.')
                row=self._folder(db,identifier);parent=row['parent_id'];table='document_folders'
            elif kind=='entry':row=self._entry(db,identifier);parent=row['folder_id'];table='document_entries'
            else:raise ValueError('Élément inconnu.')
            self._available_name(db,parent,name,kind,identifier)
            db.execute('UPDATE '+table+' SET name=?,updated=? WHERE id=?',(name,now(),identifier))
        return {'ok':True}

    def move(self, kind, identifier, target):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE');destination=self._folder(db,target)
            if kind=='folder':
                if identifier==ROOT_ID:raise ValueError('Le dossier principal ne peut pas être déplacé.')
                row=self._folder(db,identifier);parent=destination
                while parent:
                    if parent['id']==identifier:raise ValueError('Un dossier ne peut pas être placé à l’intérieur de lui-même.')
                    parent=self._folder(db,parent['parent_id']) if parent['parent_id'] else None
                table,column='document_folders','parent_id'
            elif kind=='entry':row=self._entry(db,identifier);table,column='document_entries','folder_id'
            else:raise ValueError('Élément inconnu.')
            self._available_name(db,target,row['name'],kind,identifier)
            db.execute('UPDATE '+table+' SET '+column+'=?,updated=? WHERE id=?',(target,now(),identifier))
        return {'ok':True}
