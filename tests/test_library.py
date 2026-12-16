from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

from core import Store
from library import Library, search_key
from ledger import Ledger
from test_app import COMPANY, CLIENT


class LibraryTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / '.test-temp'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.store = Store(Path(self.temp.name))
        self.store.save_company(COMPANY)
        self.library = Library(self.store)
        self.original = b'%PDF-1.4\nORIGINAL EXACT TEST\n'
        path = self.store.directory / 'pieces' / 'test.pdf'
        path.parent.mkdir()
        path.write_bytes(self.original)
        self.insert('one')

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to((Path(__file__).parent / '.test-temp').resolve())
        self.temp.cleanup()

    def insert(self, file_id, path='pieces/test.pdf', ledger_id=''):
        data = {'bytes': len(self.original), 'extension': '.pdf', 'sources': ['Dossier/Électricité.pdf'], 'pages': 1,
                'has_text': True, 'needs_review': False, 'client': CLIENT,
                'own': {'description': 'Remplacement du luminaire', 'net_cents': 50000, 'vat_cents': 0,
                        'total_cents': 50000, 'exempt': True, 'work_reference': 'CHANTIER-TEST'}}
        with self.store.db() as db:
            db.execute('INSERT INTO archive_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (file_id, hashlib.sha256(self.original if file_id == 'one' else self.original + file_id.encode()).hexdigest(), path, 'Électricité.pdf',
                        'Facture originale test', 'invoice', '2021', 'Client test', 'OLD-1', '2021-01-01',
                        search_key('Électricité chantier CF3380067564'), json.dumps(data), ledger_id))

    def test_accent_search_literal_wildcards_and_pagination(self):
        self.assertEqual(self.library.status({'q': 'electricite CF3380067564'})['total'], 1)
        self.assertEqual(self.library.status({'q': '%'})['total'], 0)
        self.assertEqual(self.library.status({'category': 'purchase'})['total'], 0)
        for i in range(41):
            self.insert(str(i))
        page = self.library.status({'page': '2'})
        self.assertEqual(page['total'], 42)
        self.assertEqual(len(page['items']), 2)

    def test_original_path_is_bounded_and_bytes_unchanged(self):
        path, name, mime = self.library.file('one')
        self.assertEqual(path.read_bytes(), self.original)
        self.assertEqual(mime, 'application/pdf')
        self.insert('escape', '../outside.pdf')
        with self.assertRaises(ValueError):
            self.library.file('escape')

    def test_reuse_proposes_current_vat_and_never_issues_or_changes_original(self):
        before = self.store.numbering()
        invoice = self.library.reuse('one')
        self.assertEqual(invoice['state'], 'draft')
        self.assertEqual(float(invoice['data']['items'][0]['vat']), 20)
        self.assertEqual(invoice['data']['totals']['total_cents'], 60000)
        self.assertEqual(invoice['data']['work_reference'], 'CHANTIER-TEST')
        self.assertEqual(self.store.numbering(), before)
        self.assertEqual(self.library.file('one')[0].read_bytes(), self.original)

    def test_backup_contains_database_and_originals_and_cleans_temporary_snapshot(self):
        target = self.library.backup()
        try:
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.read('pieces/test.pdf'), self.original)
                self.assertTrue(archive.read('facto.sqlite3').startswith(b'SQLite format 3'))
                self.assertIn('pieces/test.pdf', json.loads(archive.read('empreintes-originals.json')))
                self.assertIsNone(archive.testzip())
        finally:
            target.unlink()
        self.assertEqual(list(self.store.directory.glob('.backup-*')), [])

    def test_payment_record_links_to_original(self):
        ledger = Ledger(self.store)
        old = ledger.save({'number': 'OLD-1', 'date': '2021-01-01', 'label': 'Client test', 'net': '500', 'vat': '0'})
        with self.store.db() as db:
            db.execute('UPDATE archive_files SET ledger_id=? WHERE id=?', (old['id'], 'one'))
        self.assertEqual(ledger.rows()[0]['archive_id'], 'one')

    def test_portable_preview_is_bounded_and_included_in_backup(self):
        from PIL import Image
        preview = self.store.directory / 'pieces' / 'preview.jpg'
        Image.new('RGB', (10, 10), 'blue').save(preview)
        with self.store.db() as db:
            row = db.execute("SELECT data FROM archive_files WHERE id='one'").fetchone()
            data = json.loads(row['data'])
            data.update(preview_path='pieces/preview.jpg', preview_sha256=hashlib.sha256(preview.read_bytes()).hexdigest())
            db.execute("UPDATE archive_files SET data=? WHERE id='one'", (json.dumps(data),))
        self.assertEqual(self.library.preview('one'), preview.resolve())
        archive = self.library.backup()
        try:
            with zipfile.ZipFile(archive) as saved:
                self.assertEqual(saved.read('pieces/preview.jpg'), preview.read_bytes())
        finally:
            archive.unlink()

    def test_http_file_authentication_and_single_use_backup_ticket(self):
        from app import Server
        server = Server(('127.0.0.1', 0), self.store)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_address[1])
        headers = {'X-Facto-Token': server.token, 'Content-Type': 'application/json'}
        try:
            with self.assertRaises(HTTPError) as denied:
                urlopen(base + '/api/library/file?id=one')
            self.assertEqual(denied.exception.code, 403)
            with urlopen(Request(base + '/api/library/file?id=one', headers=headers)) as response:
                self.assertEqual(response.read(), self.original)
                self.assertIn("filename*=UTF-8''%C3%89lectricit%C3%A9.pdf", response.headers['Content-Disposition'])
            with urlopen(Request(base + '/api/backup-link', data=b'{}', method='POST', headers=headers)) as response:
                link = json.load(response)['url']
            with urlopen(base + link) as response:
                with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
                    self.assertEqual(archive.read('pieces/test.pdf'), self.original)
            with self.assertRaises(HTTPError) as replay:
                urlopen(base + link)
            self.assertEqual(replay.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
