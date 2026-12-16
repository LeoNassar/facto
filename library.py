"""Local source documents, with original bytes and searchable metadata."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import unicodedata
import uuid
import zipfile


CATEGORIES = {'invoice': 'Factures clients', 'quote': 'Devis', 'order': 'Commandes et interventions',
              'purchase': 'Achats et remboursements', 'tax': 'Comptabilité et paiements',
              'business': 'Entreprise et assurances', 'technical': 'Documents de chantier', 'review': 'À classer'}


def search_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value)) if not unicodedata.combining(c)).casefold()


class Library:
    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS archive_files(
                id TEXT PRIMARY KEY,sha256 TEXT NOT NULL UNIQUE,path TEXT NOT NULL,name TEXT NOT NULL,
                title TEXT NOT NULL,category TEXT NOT NULL,year TEXT NOT NULL DEFAULT '',
                client_name TEXT NOT NULL DEFAULT '',number TEXT NOT NULL DEFAULT '',date TEXT NOT NULL DEFAULT '',
                search TEXT NOT NULL DEFAULT '',data TEXT NOT NULL,ledger_id TEXT NOT NULL DEFAULT '');
                CREATE INDEX IF NOT EXISTS archive_category ON archive_files(category,year);
                CREATE INDEX IF NOT EXISTS archive_ledger ON archive_files(ledger_id);''')

    def status(self, params):
        conditions, values = ["id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')"], []
        if params.get('category'):
            conditions.append('category=?')
            values.append(params['category'])
        if params.get('year'):
            conditions.append('year=?')
            values.append(params['year'])
        if params.get('review') == '1':
            conditions.append("json_extract(data,'$.needs_review')=1")
        for word in search_key(params.get('q', '')).split()[:12]:
            conditions.append("search LIKE ? ESCAPE '\\'")
            values.append('%' + word.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%')
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        page = max(1, min(10000, int(params.get('page', 1))))
        limit = 40
        with self.store.db() as db:
            count = db.execute('SELECT COUNT(*) FROM archive_files' + where, values).fetchone()[0]
            category_counts = {r['category']: r['n'] for r in db.execute("SELECT category,count(*) n FROM archive_files WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive') GROUP BY category")}
            years = [r['year'] for r in db.execute("SELECT DISTINCT year FROM archive_files WHERE year!='' AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive') ORDER BY year DESC")]
            records = []
            for row in db.execute('SELECT * FROM archive_files' + where + ' ORDER BY date DESC,year DESC,title LIMIT ? OFFSET ?', values + [limit, (page - 1) * limit]):
                data = json.loads(row['data'])
                records.append({key: row[key] for key in ('id', 'name', 'title', 'category', 'year', 'client_name', 'number', 'date', 'ledger_id')} | {
                    'bytes': data['bytes'], 'extension': data['extension'], 'pages': data.get('pages', 0),
                    'needs_review': bool(data.get('needs_review')), 'review_reasons': data.get('review_reasons', []),
                    'source_count': len(data.get('sources', [])), 'has_text': bool(data.get('has_text')),
                    'can_reuse': bool(data.get('own', {}).get('description') and 'net_cents' in data.get('own', {})),
                    'snippet': data.get('snippet', '')})
            row = db.execute("SELECT value FROM settings WHERE key='legacy_import_summary'").fetchone()
            summary = json.loads(row['value']) if row else {}
            summary['kept_files'] = sum(category_counts.values())
        return {'items': records, 'total': count, 'page': page, 'pages': max(1, (count + limit - 1) // limit),
                'categories': CATEGORIES, 'category_counts': category_counts, 'years': years, 'summary': summary}

    def detail(self, file_id):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM archive_files WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')", (file_id,)).fetchone()
            if not row:
                raise ValueError('Ce fichier n’est plus disponible dans la bibliothèque.')
            result = dict(row)
            result.pop('search')
            result['data'] = json.loads(result['data'])
            result.pop('path')
            return result

    def file(self, file_id):
        with self.store.db() as db:
            row = db.execute("SELECT path,name FROM archive_files WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')", (file_id,)).fetchone()
        if not row:
            raise ValueError('Fichier introuvable.')
        root = self.store.directory.resolve()
        path = self.store.workspace.original(file_id) if hasattr(self.store,'workspace') else (root / row['path']).resolve()
        if (not hasattr(self.store,'workspace') and not path.is_relative_to(root / 'pieces')) or not path.is_file():
            raise ValueError('Le fichier original n’est pas disponible dans ce dossier de données.')
        mime = {'.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
                '.odt': 'application/vnd.oasis.opendocument.text', '.txt': 'text/plain; charset=utf-8'}.get(path.suffix.lower(), 'application/octet-stream')
        return path, row['name'], mime

    def preview(self, file_id):
        item = self.detail(file_id)
        relative = item['data'].get('preview_path', '')
        root = self.store.directory.resolve()
        path = (root / relative).resolve()
        if not relative or not path.is_relative_to(root / 'pieces') or not path.is_file():
            raise ValueError('Aperçu indisponible. L’original reste téléchargeable.')
        return path

    def reuse(self, file_id, doc_type='invoice'):
        item = self.detail(file_id)
        data, company = item['data'], self.store.company()
        own = data.get('own', {})
        if not own.get('description') or 'net_cents' not in own:
            raise ValueError('Ce fichier ne contient pas de travaux et de montant reconnus à reprendre.')
        if doc_type not in {'invoice', 'quote'}:
            raise ValueError('Choisis une facture ou un devis.')
        client = data.get('client', {})
        client_id = data.get('client_id', '')
        if client_id:
            with self.store.db() as db:
                saved = db.execute('SELECT data FROM clients WHERE id=?', (client_id,)).fetchone()
                if saved:
                    client = {**json.loads(saved['data']), 'contact': own.get('contact', '')}
                else:
                    client_id = ''
        # Current company VAT is proposed when copying an old exempt invoice.
        rate = company.get('default_vat', '20')
        entries, pending = [], own['description'].strip()
        while pending and len(entries) < 50:
            if len(pending) <= 1200:
                entries.append(pending)
                break
            split = max(pending.rfind('\n', 0, 1200), pending.rfind(' ', 0, 1200))
            split = split if split > 0 else 1200
            entries.append(pending[:split].strip())
            pending = pending[split:].strip()
        document = self.store.new(doc_type)
        value = document['data']
        value.update(client=client, client_id=client_id, title=own.get('title', ''), work_reference=own.get('work_reference', ''),
                     order_number=own.get('order_number', ''), work_entries=entries, pricing_mode='global', layout=company.get('pdf_template', 'chantier'))
        value['items'] = [{'description': '\n\n'.join(entries), 'quantity': '1', 'unit': 'forfait',
                           'unit_price': f"{own['net_cents'] / 100:.2f}", 'vat': rate, 'discount': '0'}]
        return self.store.save(document['id'], value, document['revision'])

    def backup(self):
        """Snapshot the DB first, then include the immutable originals it references."""
        if hasattr(self.store,'workspace'):
            return self.store.workspace.backup()
        suffix = uuid.uuid4().hex
        snapshot = self.store.directory / ('.backup-' + suffix + '.sqlite3')
        output = self.store.directory / ('.backup-' + suffix + '.zip')
        try:
            snapshot.write_bytes(self.store.backup())
            db = sqlite3.connect(snapshot)
            try:
                files = list(db.execute('SELECT path,sha256,data FROM archive_files'))
            finally:
                db.close()
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
                archive.write(snapshot, 'facto.sqlite3')
                hashes = {}
                root = self.store.directory.resolve()
                for relative, digest, metadata in files:
                    path = (root / relative).resolve()
                    if not path.is_relative_to(root / 'pieces') or not path.is_file():
                        raise ValueError('Un original manque à la sauvegarde : ' + relative)
                    archive.write(path, path.relative_to(root).as_posix())
                    hashes[relative] = digest
                    data = json.loads(metadata)
                    if data.get('preview_path'):
                        preview = (root / data['preview_path']).resolve()
                        if not preview.is_relative_to(root / 'pieces') or not preview.is_file():
                            raise ValueError('Un aperçu manque à la sauvegarde.')
                        archive.write(preview, preview.relative_to(root).as_posix())
                        hashes[data['preview_path']] = data['preview_sha256']
                archive.writestr('empreintes-originals.json', json.dumps(hashes, ensure_ascii=False, indent=2))
                archive.writestr('LIRE-MOI.txt', 'Sauvegarde Facto avec documents originaux.\nArrêter Facto avant restauration. Conserver les données actuelles, puis remplacer .data/facto.sqlite3 et restaurer le dossier pieces/ dans .data/. Relancer Facto.\n')
            return output
        except Exception:
            output.unlink(missing_ok=True)
            raise
        finally:
            snapshot.unlink(missing_ok=True)
