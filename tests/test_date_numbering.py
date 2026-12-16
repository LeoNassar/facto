import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from pypdf import PdfReader

from core import Store
from ledger import Ledger
from library import Library
from trash import Trash
from test_app import COMPANY, example
from test_ledger import old


class DateNumberingTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / '.test-temp'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.clock = patch('core.today', return_value='2026-11-02')
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.ledger_clock = patch('ledger.today', return_value='2026-11-02')
        self.ledger_clock.start()
        self.addCleanup(self.ledger_clock.stop)
        self.store = Store(Path(self.temp.name))
        self.store.save_company(COMPANY)
        self.ledger = Ledger(self.store)
        self.library = Library(self.store)
        self.trash = Trash(self.store)

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to((Path(__file__).parent / '.test-temp').resolve())
        self.temp.cleanup()

    def draft(self, when='2026-10-29', kind='invoice'):
        return self.store.new(kind, {**example(), 'date': when})

    def issue(self, when='2026-10-29', kind='invoice'):
        draft = self.draft(when, kind)
        return self.store.issue(draft['id'], draft['revision'])

    def delete(self, kind, identifier):
        plan = self.trash.preview(kind, identifier)
        return self.trash.delete(kind, identifier, plan['signature'])

    def test_exact_date_number_pdf_idempotence_and_next_day(self):
        self.assertEqual(self.store.numbering()['invoice_format'], 'date')
        doc = self.issue()
        self.assertEqual(doc['number'], '20261029')
        self.assertEqual(self.store.issue(doc['id'], 1)['number'], '20261029')
        body = '\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(self.store.pdf(doc['id']))).pages)
        self.assertIn('20261029', body)
        self.assertEqual(self.issue('2026-10-30')['number'], '20261030')

    def test_same_date_is_blocked_until_invoice_is_trashed(self):
        doc = self.issue()
        draft = self.draft()
        before = self.store.get(draft['id'])
        with self.assertRaisesRegex(ValueError, '20261029.*document actif'):
            self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(self.store.get(draft['id']), before)
        deleted = self.delete('document', doc['id'])
        replacement = self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(replacement['number'], '20261029')
        with self.assertRaisesRegex(ValueError, 'Restauration impossible'):
            self.trash.restore(deleted['batch_id'])
        self.delete('document', replacement['id'])
        self.trash.restore(deleted['batch_id'])
        self.assertEqual(self.store.get(doc['id']), doc)

    def test_imported_number_is_reusable_after_trash(self):
        row = self.ledger.save(old('20261029', date='2026-10-29'))
        draft = self.draft()
        with self.assertRaisesRegex(ValueError, '20261029.*document actif'):
            self.store.issue(draft['id'], draft['revision'])
        deleted = self.delete('history', row['id'])
        self.assertEqual(self.store.issue(draft['id'], draft['revision'])['number'], '20261029')
        with self.assertRaisesRegex(ValueError, 'Restauration impossible'):
            self.trash.restore(deleted['batch_id'])

    def test_original_without_history_also_reserves_number(self):
        with self.store.db() as db:
            db.execute('INSERT INTO archive_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('original', 'test-sha', 'pieces/test.pdf', 'Facture.pdf', 'Travaux', 'invoice',
                        '2026', 'Client', '20261029', '2026-10-29', '', json.dumps({'bytes':0}), ''))
        draft = self.draft()
        with self.assertRaisesRegex(ValueError, '20261029.*document actif'):
            self.store.issue(draft['id'], draft['revision'])
        deleted = self.delete('archive', 'original')
        self.assertEqual(self.store.issue(draft['id'], draft['revision'])['number'], '20261029')
        with self.assertRaisesRegex(ValueError, 'Restauration impossible'):
            self.trash.restore(deleted['batch_id'])

    def test_transition_keeps_old_number_pdf_and_separate_credit_series(self):
        self.store.save_numbering({'invoice_format':'sequence'})
        old_doc = self.issue('2026-10-28')
        before = copy.deepcopy(self.store.get(old_doc['id']))
        pdf = self.store.pdf(old_doc['id'])
        self.store.save_numbering({'invoice_format':'date'})
        doc = self.issue()
        self.assertEqual(doc['number'], '20261029')
        self.assertEqual(self.store.get(old_doc['id']), before)
        self.assertEqual(self.store.pdf(old_doc['id']), pdf)
        quote = self.issue(kind='quote')
        self.assertTrue(quote['number'].startswith('DEV-2026-'))
        credit = self.store.convert(doc['id'], credit=True)
        credit = self.store.issue(credit['id'], credit['revision'])
        self.assertEqual(credit['number'], 'FAC-2026-00002')
        with self.assertRaisesRegex(ValueError, 'figée'):
            self.store.save_numbering({'invoice_format':'sequence'})

    def test_chronology_includes_imported_and_issued_invoices(self):
        self.ledger.save(old('HISTORIQUE', date='2026-10-30'))
        draft = self.draft('2026-10-29')
        with self.assertRaisesRegex(ValueError, 'chronologique'):
            self.store.issue(draft['id'], draft['revision'])
        self.issue('2026-10-31')
        draft = self.draft('2026-10-30')
        with self.assertRaisesRegex(ValueError, 'chronologique'):
            self.store.issue(draft['id'], draft['revision'])

    def test_pdf_failure_does_not_reserve_date(self):
        draft = self.draft()
        with patch('pdf_export.render_pdf', side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError):
                self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(self.store.get(draft['id'])['state'], 'draft')
        self.assertEqual(self.store.numbering()['invoice_next'], 1)
        self.assertEqual(self.store.issue(draft['id'], draft['revision'])['number'], '20261029')

    def test_concurrent_issues_only_assign_one_date_number(self):
        drafts = [self.draft() for _ in range(4)]
        def issue(draft):
            try:
                return self.store.issue(draft['id'], draft['revision'])['number']
            except ValueError as error:
                return str(error)
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(issue, drafts))
        self.assertEqual(results.count('20261029'), 1)
        self.assertEqual(sum('déjà utilisé par un document actif' in r for r in results), 3)
        self.assertEqual(self.store.numbering()['invoice_next'], 2)


if __name__ == '__main__':
    unittest.main()
