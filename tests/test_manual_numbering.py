import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from pypdf import PdfReader

from core import Store, document_data
from ledger import Ledger, normalize
from library import Library
from trash import Trash
from test_app import COMPANY, example
from test_ledger import old


class ManualNumberingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).parent / '.test-temp'
        self.root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(self.temp.cleanup)
        for target in ('core.today', 'ledger.today'):
            clock = patch(target, return_value='2026-11-02')
            clock.start()
            self.addCleanup(clock.stop)
        self.store = Store(Path(self.temp.name))
        self.store.save_company(COMPANY)
        self.ledger, self.library, self.trash = Ledger(self.store), Library(self.store), Trash(self.store)

    def draft(self, number='PERSONNALISE-026', when='2026-10-29', kind='invoice'):
        return self.store.new(kind, {**example(), 'date':when, 'numbering_mode':'manual', 'manual_number':number})

    def issue(self, number='PERSONNALISE-026', when='2026-10-29'):
        doc = self.draft(number, when)
        return self.store.issue(doc['id'], doc['revision'])

    def delete(self, kind, identifier):
        plan = self.trash.preview(kind, identifier)
        return self.trash.delete(kind, identifier, plan['signature'])

    def test_manual_number_survives_save_and_pdf_while_automatic_mode_stays_default(self):
        doc = self.draft('  FAC 26/004-B  ')
        self.assertEqual(doc['data']['manual_number'], 'FAC 26/004-B')
        doc = self.store.save(doc['id'], doc['data'], doc['revision'])
        self.assertEqual(self.store.get(doc['id'])['data']['numbering_mode'], 'manual')
        issued = self.store.issue(doc['id'], doc['revision'])
        self.assertEqual(issued['number'], 'FAC 26/004-B')
        body = '\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(self.store.pdf(doc['id']))).pages)
        self.assertIn('FAC 26/004-B', body)
        self.assertEqual(self.store.new('invoice')['data']['numbering_mode'], 'auto')
        self.assertEqual(self.store.numbering()['invoice_next'], 1)
        self.assertEqual(self.store.numbering()['credit_next'], 1)

    def test_empty_or_invalid_manual_number_cannot_be_issued(self):
        draft = self.draft('')
        with self.assertRaisesRegex(ValueError, 'Numéro de facture choisi'):
            self.store.issue(draft['id'], draft['revision'])
        for number in ('x'*101, 'N° <script>', '=FORMULA', '12\\34'):
            with self.assertRaisesRegex(ValueError, 'numéro de facture accepte'):
                self.draft(number)
        # Returning to automatic mode ignores a previously typed invalid value.
        value = {**example(), 'date':'2026-10-29', 'numbering_mode':'auto', 'manual_number':'?'}
        draft = self.store.new('invoice', value)
        self.assertEqual(self.store.issue(draft['id'], draft['revision'])['number'], '20261029')

    def test_manual_duplicate_case_insensitive_and_reuse_preserves_pdf_and_payment_owners(self):
        original = self.issue('Facture-026')
        self.store.add_payment(original['id'], {'date':'2026-10-29', 'amount':'100'})
        original = self.store.get(original['id'])
        pdf = self.store.pdf(original['id'])
        draft = self.draft('facture-026')
        with self.assertRaisesRegex(ValueError, 'document actif'):
            self.store.issue(draft['id'], draft['revision'])
        deleted = self.delete('document', original['id'])
        replacement = self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(replacement['paid_cents'], 0)
        with self.assertRaisesRegex(ValueError, 'Restauration impossible'):
            self.trash.restore(deleted['batch_id'])
        self.assertEqual(self.store.get(replacement['id'])['number'], 'facture-026')
        self.delete('document', replacement['id'])
        self.trash.restore(deleted['batch_id'])
        self.assertEqual(self.store.get(original['id']), original)
        self.assertEqual(self.store.pdf(original['id']), pdf)

    def test_history_number_reuse_and_restoration_are_atomic(self):
        first = self.ledger.save(old('HIST-026'))
        deleted = self.delete('history', first['id'])
        second = self.ledger.save(old('hist-026', label='Autre chantier'))
        with self.assertRaisesRegex(ValueError, 'Restauration impossible'):
            self.trash.restore(deleted['batch_id'])
        self.assertEqual(len(self.trash.rows()), 1)
        self.assertEqual(self.ledger.rows()[0]['id'], second['id'])
        self.delete('history', second['id'])
        self.trash.restore(deleted['batch_id'])
        self.assertEqual(self.ledger.rows()[0]['id'], first['id'])

    def test_reuse_of_earlier_trashed_date_and_free_manual_number(self):
        first = self.issue('20261029')
        self.issue('AUTRE', '2026-10-31')
        self.delete('document', first['id'])
        value = {**example(), 'date':'2026-10-29'}
        draft = self.store.new('invoice', value)
        self.assertEqual(self.store.issue(draft['id'], draft['revision'])['number'], '20261029')
        self.assertEqual(self.issue('NUMERO-LIBRE', '2026-10-28')['number'], 'NUMERO-LIBRE')

    def test_concurrent_manual_duplicate_only_emits_once(self):
        drafts = [self.draft('UNIQUE-026') for _ in range(4)]
        def issue(doc):
            try:
                return self.store.issue(doc['id'], doc['revision'])['number']
            except ValueError as error:
                return str(error)
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(issue, drafts))
        self.assertEqual(results.count('UNIQUE-026'), 1)
        self.assertEqual(sum('document actif' in result for result in results), 3)

    def test_concurrent_restore_and_reuse_leave_only_one_active_number(self):
        original = self.issue('CONFLIT-026')
        deleted = self.delete('document', original['id'])
        replacement = self.draft('CONFLIT-026')
        def restore():
            try:
                self.trash.restore(deleted['batch_id'])
                return 'restored'
            except ValueError:
                return 'blocked'
        def reuse():
            try:
                self.store.issue(replacement['id'], replacement['revision'])
                return 'issued'
            except ValueError:
                return 'blocked'
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [future.result() for future in [executor.submit(restore), executor.submit(reuse)]]
        self.assertEqual(results.count('blocked'), 1)
        active = [doc for doc in self.store.status()['documents'] if doc['number']=='CONFLIT-026']
        self.assertEqual(len(active), 1)

    def test_manual_number_cannot_block_future_automatic_quote_or_credit_counter(self):
        self.issue('DEV-2026-00001')
        quote = self.draft('IGNORED', kind='quote')
        self.assertEqual(self.store.issue(quote['id'], quote['revision'])['number'], 'DEV-2026-00002')
        self.issue('FAC-2026-00001')
        invoice = self.issue('FACTURE-A-CORRIGER')
        credit = self.store.convert(invoice['id'], credit=True)
        self.assertEqual(self.store.issue(credit['id'], credit['revision'])['number'], 'FAC-2026-00002')

    def test_backup_retains_duplicate_trash_numbers_without_merging_records(self):
        first = self.issue('MEME-NUMERO')
        self.delete('document', first['id'])
        second = self.issue('MEME-NUMERO')
        archive = self.library.backup()
        try:
            target = Path(self.temp.name)/'restored'
            target.mkdir()
            with zipfile.ZipFile(archive) as z:
                (target/'facto.sqlite3').write_bytes(z.read('facto.sqlite3'))
            restored = Store(target)
            self.assertEqual(restored.status()['documents'][0]['id'], second['id'])
            with restored.db() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM documents WHERE number='MEME-NUMERO'").fetchone()[0], 2)
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        finally:
            archive.unlink()

    def test_quote_reconversion_after_deleted_invoice_and_credit_do_not_copy_manual_number(self):
        quote = self.draft('IGNORED', kind='quote')
        quote = self.store.issue(quote['id'], quote['revision'])
        invoice = self.store.convert(quote['id'])
        data = {**invoice['data'], 'numbering_mode':'manual', 'manual_number':'DEPUIS-DEVIS'}
        invoice = self.store.save(invoice['id'], data, invoice['revision'])
        invoice = self.store.issue(invoice['id'], invoice['revision'])
        credit = self.store.convert(invoice['id'], credit=True)
        self.assertEqual(credit['data']['numbering_mode'], 'auto')
        self.assertEqual(credit['data']['manual_number'], '')
        self.delete('document', invoice['id'])
        another = self.store.convert(quote['id'])
        self.assertNotEqual(another['id'], invoice['id'])
        self.assertEqual(another['data']['numbering_mode'], 'auto')


class LegacyNumberMigrationTests(unittest.TestCase):
    def test_migration_preserves_rows_pdf_foreign_keys_indexes_and_triggers(self):
        root = Path(__file__).parent/'.test-temp'
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            path = Path(directory)/'facto.sqlite3'
            data = document_data({**example(), 'date':'2026-10-29'}, 'invoice')
            with closing(sqlite3.connect(path)) as db:
                db.executescript('''
                    CREATE TABLE documents(id TEXT PRIMARY KEY,type TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'draft',number TEXT UNIQUE,
                        data TEXT NOT NULL,company TEXT,revision INTEGER NOT NULL DEFAULT 1,created TEXT,updated TEXT,source_id TEXT,demo INTEGER NOT NULL DEFAULT 0,pdf BLOB);
                    CREATE TABLE payments(id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES documents(id),amount INTEGER NOT NULL,date TEXT NOT NULL,method TEXT,reference TEXT,created TEXT);
                    CREATE TABLE ledger_history(id TEXT PRIMARY KEY,number TEXT NOT NULL COLLATE NOCASE UNIQUE,data TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,updated TEXT NOT NULL);
                    CREATE TABLE history_links(id TEXT PRIMARY KEY,history_id TEXT REFERENCES ledger_history(id));
                    CREATE TABLE migration_audit(value TEXT);
                    CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                    CREATE INDEX existing_document_type ON documents(type);
                    CREATE TRIGGER existing_document_audit AFTER UPDATE ON documents BEGIN INSERT INTO migration_audit VALUES(NEW.id); END;
                ''')
                db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', ('legacy','invoice','issued','20261029',json.dumps(data),json.dumps(COMPANY),1,'2026-10-29','2026-10-29',None,0,b'IMMUTABLE PDF'))
                db.execute('INSERT INTO payments VALUES (?,?,?,?,?,?,?)', ('pay','legacy',10000,'2026-10-29','Virement','REF','2026-10-29'))
                db.execute('INSERT INTO ledger_history VALUES (?,?,?,?,?)', ('history','HIST-026',json.dumps(normalize(old('HIST-026'))),1,'2026-10-29'))
                db.execute('INSERT INTO history_links VALUES (?,?)', ('link','history'))
                db.execute('INSERT INTO settings VALUES (?,?)', ('company',json.dumps(COMPANY)))
                db.commit()
                before = {t:db.execute('SELECT * FROM '+t+' ORDER BY 1').fetchall() for t in ('documents','payments','ledger_history','history_links')}
            store = Store(Path(directory))
            Ledger(store)
            Store(Path(directory))  # Migration is idempotent.
            with store.db() as db:
                for table, rows in before.items():
                    self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY 1')], rows)
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertIsNotNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='existing_document_type'").fetchone())
                self.assertIsNotNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='existing_document_audit'").fetchone())
                self.assertEqual(db.execute('SELECT count(*) FROM migration_audit').fetchone()[0], 0)
            self.assertEqual(store.pdf('legacy'), b'IMMUTABLE PDF')
            self.assertEqual(store.get('legacy')['paid_cents'], 10000)
            trash = Trash(store)
            plan = trash.preview('document', 'legacy')
            trash.delete('document', 'legacy', plan['signature'])
            replacement = store.new('invoice', {**example(), 'numbering_mode':'manual', 'manual_number':'20261029'})
            self.assertEqual(store.issue(replacement['id'], replacement['revision'])['number'], '20261029')
            with store.db() as db:
                self.assertEqual(db.execute("SELECT pdf FROM documents WHERE id='legacy'").fetchone()[0], b'IMMUTABLE PDF')


if __name__ == '__main__':
    unittest.main()
