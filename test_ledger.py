from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from core import Store
from ledger import Ledger, editable, filter_rows, normalize, parse_odt, work_presentation
from test_app import COMPANY, example


def old(number='OLD-2025-1', **extra):
    return {'number': number, 'label': 'Chantier / Contact / BC123', 'date': '2025-01-10',
            'net': '1500', 'vat': '300', 'payments': [], **extra}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent / '.test-temp')
        self.store = Store(Path(self.temp.name))
        self.ledger = Ledger(self.store)

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to((Path(__file__).parent / '.test-temp').resolve())
        self.temp.cleanup()

    def test_old_invoices_never_issue_or_consume_a_number(self):
        row = self.ledger.save(old())
        self.assertEqual(row['remaining_cents'], 180000)
        self.assertEqual(self.store.status()['documents'], [])
        self.assertEqual(self.store.numbering()['invoice_next'], 1)
        self.assertEqual(self.ledger.status()['years'], ['2025'])
        with self.assertRaisesRegex(ValueError, 'déjà présent'):
            self.ledger.save(old('old-2025-1'))

    def test_issued_work_reference_is_presented_in_requested_order_without_editing_invoice(self):
        self.store.save_company(COMPANY)
        value=example()
        value.update(work_reference='REF123 Exempleville',title='Travaux électriques')
        value['client']['contact']='Mr Martin Alex'
        draft=self.store.new('invoice',value)
        invoice=self.store.issue(draft['id'],draft['revision'])
        original=self.store.pdf(invoice['id'])
        row=self.ledger.rows()[0]
        self.assertEqual(row['work_display_lines'],['Exempleville','REF123','Alex'])
        self.assertEqual(row['work_reference'],'REF123 Exempleville')
        self.assertEqual(row['contact'],'Mr Martin Alex')
        self.assertEqual(row['work_display_label'],'Exempleville / REF123 / Alex')
        for query in ('Exempleville','REF123','Alex','Martin'):
            self.assertEqual(len(filter_rows([row],{'q':query})),1)
        exported=list(csv.reader(io.StringIO(self.ledger.csv({}).decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(exported[1][1],'Exempleville / REF123 / Alex')
        self.ledger.save_order('document',invoice['id'],{'number':'CF3380067564','received_date':invoice['data']['date'],'revision':0})
        saved=self.ledger.rows()[0]
        self.assertEqual(saved['work_display_lines'],row['work_display_lines'])
        self.assertEqual(saved['order_number'],'CF3380067564')
        self.assertEqual(self.store.pdf(invoice['id']),original)
        self.assertEqual(self.store.get(invoice['id'])['data'],invoice['data'])

    def test_work_reference_places_whole_location_first_and_preserves_hyphenated_first_names(self):
        cases=[('S000016 Ville Exemple','Martin Alex',['Ville Exemple','S000016','Alex']),
               ('  REF123   Exempleville  ','  Mr   Martin   Alex  ',['Exempleville','REF123','Alex']),
               ('S000016 Ville avec plusieurs mots','Mme Dupont Anne-Laure',['Ville avec plusieurs mots','S000016','Anne-Laure']),
               ('REF123 Exempleville','Alex',['Exempleville','REF123','Alex']),
               ('REF123 Exempleville','',['Exempleville','REF123']),
               ('S000016','M.',['S000016']),
               ('Ville Exemple','Mr Martin Alex',['Ville Exemple','Alex'])]
        for reference,contact,expected in cases:
            with self.subTest(reference=reference,contact=contact):
                self.assertEqual(work_presentation({'work_reference':reference,'contact':contact})['work_display_lines'],expected)
        legacy={'label':'Ancien libellé libre / chantier / chef','client_name':'Client historique'}
        self.assertEqual(work_presentation(legacy)['work_display_label'],legacy['label'])

    def test_partial_payments_idempotency_and_bounds(self):
        row = self.ledger.save(old())
        raw = {'request_id': 'unique', 'amount': '1000,50', 'date': '2025-02-12', 'method': 'Virement'}
        self.ledger.add_payment(row['id'], raw)
        self.ledger.add_payment(row['id'], raw)
        saved = self.ledger.rows()[0]
        self.assertEqual(saved['paid_cents'], 100050)
        self.assertEqual(saved['remaining_cents'], 79950)
        self.assertEqual(saved['status'], 'Partiellement payée')
        for change in [{'amount': '800'}, {'amount': '0'}, {'date': '2025-01-01'}, {'date': '2099-01-01'}]:
            with self.assertRaises(ValueError):
                self.ledger.add_payment(row['id'], {**raw, 'request_id': 'other', **change})
        self.ledger.add_payment(row['id'], {**raw, 'request_id': 'last', 'amount': '799.50'})
        self.assertEqual(self.ledger.rows()[0]['status'], 'Payée')

    def test_paid_and_remaining_tax_preserve_totals_and_rounding(self):
        cases=[('100.00','20.00','60.00',5000,1000),
               ('100.00','0.00','33.33',3333,0),
               ('0.03','0.01','0.02',2,0),
               ('100.00','10.00','110.00',10000,1000),
               ('300.00','40.00','85.00',7500,1000)]
        for i,(net,vat,paid,paid_net,paid_vat) in enumerate(cases):
            with self.subTest(net=net,vat=vat,paid=paid):
                row=self.ledger.save(old('TAX-'+str(i),net=net,vat=vat,payments=[{'date':'2025-02-01','amount':paid}]))
                self.assertEqual((row['paid_net_cents'],row['paid_vat_cents']),(paid_net,paid_vat))
                self.assertEqual(row['paid_net_cents']+row['paid_vat_cents'],row['paid_cents'])
                self.assertEqual(row['remaining_net_cents']+row['remaining_vat_cents'],row['remaining_cents'])
                self.assertEqual(row['paid_net_cents']+row['remaining_net_cents'],row['net_cents'])
                self.assertEqual(row['paid_vat_cents']+row['remaining_vat_cents'],row['vat_cents'])

    def test_review_is_not_invented_debt_and_can_be_resolved(self):
        row = self.ledger.save(old(needs_review=True, notes='Deux dates à confirmer'))
        self.assertIsNone(row['remaining_cents'])
        self.assertIsNone(row['remaining_net_cents'])
        self.assertIsNone(row['remaining_vat_cents'])
        self.assertEqual(row['status'], 'À vérifier')
        with self.assertRaisesRegex(ValueError, 'Vérifie'):
            self.ledger.add_payment(row['id'], {'amount': '1800', 'date': '2025-03-01'})
        form = editable(row)
        form.update(needs_review=False, payments=[{'date': '2025-02-01', 'amount': '1200'}, {'date': '2025-03-01', 'amount': '600'}])
        resolved = self.ledger.save(form, row['id'], row['revision'])
        self.assertEqual(resolved['remaining_cents'], 0)
        with self.assertRaisesRegex(ValueError, 'changé'):
            self.ledger.save(form, row['id'], row['revision'])
        with self.assertRaises(ValueError):
            self.ledger.delete(row['id'], row['revision'])
        self.ledger.delete(row['id'], resolved['revision'])
        self.assertEqual(self.ledger.rows(), [])

    def test_import_is_atomic_deduplicated_and_backup_contains_it(self):
        result = self.ledger.import_rows([old(), old(), old('SECOND')])
        self.assertEqual(result, {'imported': 2, 'skipped': 1})
        with self.assertRaises(ValueError):
            self.ledger.import_rows([old('THIRD'), old('BAD', net='-1')])
        self.assertEqual(len(self.ledger.rows()), 2)
        import sqlite3
        target = Path(self.temp.name) / 'copy.sqlite3'
        target.write_bytes(self.store.backup())
        db = sqlite3.connect(target)
        try:
            self.assertEqual(db.execute('select count(*) from ledger_history').fetchone()[0], 2)
        finally:
            db.close()

    def test_actual_invoices_sync_and_credits_close_balance(self):
        self.store.save_company(COMPANY)
        draft = self.store.new('invoice', example())
        self.store.new('quote', example())
        self.assertEqual(self.ledger.rows(), [])
        invoice = self.store.issue(draft['id'], draft['revision'])
        self.store.add_payment(invoice['id'], {'amount': '200', 'date': invoice['data']['date']})
        row = self.ledger.rows()[0]
        self.assertEqual(row['paid_cents'], 20000)
        self.assertEqual(row['kind'], 'document')
        with self.assertRaises(ValueError):
            self.ledger.save(old(invoice['number']))
        credit = self.store.convert(invoice['id'], credit=True)
        self.store.issue(credit['id'], credit['revision'])
        self.assertEqual(self.ledger.rows()[0]['remaining_cents'], 0)
        self.assertEqual(self.ledger.rows()[0]['status'], 'Avoir total')
        self.assertEqual(self.ledger.rows()[0]['remaining_net_cents'],0)
        self.assertEqual(self.ledger.rows()[0]['remaining_vat_cents'],0)

    def test_date_filters_and_csv_escape_formula_cells(self):
        self.ledger.save(old('=1+2', date='2024-12-01', label='=HYPERLINK("test")',
                             payments=[{'date': '2025-01-15', 'amount': '1800'}]))
        self.assertEqual(len(filter_rows(self.ledger.rows(), {'year': '2025', 'basis': 'payment'})), 1)
        self.assertEqual(len(filter_rows(self.ledger.rows(), {'year': '2025', 'basis': 'invoice'})), 0)
        self.assertEqual(len(filter_rows(self.ledger.rows(), {'status': 'due'})), 0)
        content = self.ledger.csv({}).decode('utf-8-sig')
        self.assertIn("'=1+2", content)
        self.assertIn("'=HYPERLINK", content)

    def test_odt_parser_preserves_ambiguities_and_skips_total_rows(self):
        xml = '''<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><table:table>'''
        for values in [['N° fac','Chantier','HT','TVA','Date','payer le'],
                       ['A1','Essai','1 500,00 €','300,00 €','10/01/25','12/02/25'],
                       ['A2','Deux versements 1000 et 500','1500','300','10/01/25','12/02/25\n14/03/25'],
                       ['','','3000','','','']]:
            xml += '<table:table-row>' + ''.join('<table:table-cell><text:p>' + v + '</text:p></table:table-cell>' for v in values) + '</table:table-row>'
        xml += '</table:table></office:document-content>'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('content.xml', xml)
        preview = parse_odt(buffer.getvalue())
        self.assertEqual(preview['count'], 2)
        self.assertEqual(preview['review_count'], 1)
        self.assertEqual(preview['rows'][0]['payments'][0]['amount'], '1800.00')
        self.assertEqual(preview['rows'][1]['payments'], [])
        self.assertIn('14/03/25', preview['rows'][1]['notes'])
        with self.assertRaises(ValueError):
            parse_odt(b'not an ODT')


if __name__ == '__main__':
    unittest.main()
