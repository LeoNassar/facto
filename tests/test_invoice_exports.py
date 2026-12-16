import tempfile
import unittest
from pathlib import Path
from pypdf import PdfReader
import io

from core import Store, today
from document_names import invoice_export_filename, site_city
from test_app import COMPANY, example
from workspace import Workspace


class InvoiceExportTests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).parent/'.test-temp';base.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=base);self.addCleanup(temp.cleanup)
        self.workspace=Workspace(Path(temp.name))
        self.store=self.workspace.store
        self.store.save_company({**COMPANY,'pdf_template':'chantier'})

    def draft(self, **extra):
        data={**example(),'pricing_mode':'global','work_entries':['Premier travail','Deuxième travail','Dernier travail'],
              'items':[{'description':'','quantity':'1','unit_price':'5660','vat':'20'}],
              'work_reference':'REF123 Exempleville','layout':'chantier',**extra}
        return self.store.new('invoice',data)

    def test_filename_does_not_change_invoice_number_and_is_frozen(self):
        draft=self.draft()
        invoice=self.store.issue(draft['id'],draft['revision'],{'number':'002598','city':'Ville Exemple'})
        self.assertEqual(invoice['number'],today().replace('-',''))
        self.assertEqual(invoice['download_name'],'Facture Client-Exemple 002598 Ville Exemple.pdf')
        saved=self.workspace.export_invoice(invoice['id'])
        self.assertEqual(saved['name'],invoice['download_name'])
        frozen=self.store.pdf(invoice['id'])
        self.assertEqual((self.workspace.root/saved['name']).read_bytes(),frozen)
        repeated=self.store.issue(invoice['id'],draft['revision'],{'number':'9999','city':'Autre ville'})
        self.assertEqual(repeated['download_name'],invoice['download_name'])
        self.store.save_company({**COMPANY,'pdf_template':'modern'})
        self.assertEqual(self.store.pdf(invoice['id']),frozen)
        duplicate=self.store.new('invoice',invoice['data'])
        self.assertNotIn('invoice_export',duplicate['data'])

    def test_invalid_export_details_never_issue_or_consume_number(self):
        draft=self.draft()
        for details in ({},{'number':'','city':'Paris'},{'number':'../1','city':'Paris'},
                        {'number':'2598','city':''},{'number':'1'*81,'city':'Paris'}):
            with self.subTest(details=details):
                with self.assertRaises(ValueError):self.store.issue(draft['id'],draft['revision'],details)
                self.assertEqual(self.store.get(draft['id'])['state'],'draft')
        self.assertEqual(self.store.issue(draft['id'],draft['revision'],{'number':'2598','city':'Exempleville'})['number'],today().replace('-',''))

    def test_city_and_filename_are_safe_and_multiword_locations_are_preserved(self):
        self.assertEqual(site_city('REF123 Exempleville'),'Exempleville')
        self.assertEqual(site_city('S000016 Ville Exemple'),'Ville Exemple')
        self.assertEqual(site_city('Ville sans numéro'),'Ville sans numéro')
        self.assertEqual(invoice_export_filename({'invoice_export':{'number':'2598','city':'../../Paris/Évry'}}),
                         'Facture Client-Exemple 2598 -..-Paris-Évry.pdf')
        self.assertEqual(invoice_export_filename({}),'')

    def test_existing_filename_is_not_overwritten(self):
        draft=self.draft();invoice=self.store.issue(draft['id'],draft['revision'],{'number':'2598','city':'Exempleville'})
        existing=self.workspace.root/invoice['download_name'];existing.write_bytes(b'ORIGINAL')
        saved=self.workspace.export_invoice(invoice['id'])
        self.assertEqual(existing.read_bytes(),b'ORIGINAL')
        self.assertEqual(saved['name'],'Facture Client-Exemple 2598 Exempleville (2).pdf')

    def test_global_amount_aligns_with_last_work_and_long_documents_render(self):
        draft=self.draft()
        data=self.store.pdf(draft['id'])
        reader=PdfReader(io.BytesIO(data));positions=[]
        for page_number,page in enumerate(reader.pages):
            def record(text,cm,tm,font,size):
                if text.strip():positions.append((page_number,text.strip(),cm[4]+tm[4],cm[5]+tm[5]))
            page.extract_text(visitor_text=record)
        last=next(p for p in positions if p[1]=='Dernier travail')
        amounts=[p for p in positions if '5 660,00' in p[1] or '5\u202f660,00' in p[1] or '5\xa0660,00' in p[1]]
        self.assertTrue(any(p[0]==last[0] and abs(p[3]-last[3])<1 for p in amounts),positions)
        entries=['Travail '+str(i)+' : '+('Description complète des travaux. '*10) for i in range(30)]
        long=self.draft(work_entries=entries)
        pages=PdfReader(io.BytesIO(self.store.pdf(long['id']))).pages
        self.assertGreater(len(pages),1)
        text='\n'.join(page.extract_text() for page in pages)
        self.assertIn('Travail 29',text)
        self.assertIn('TOTAL H.T.',text)


if __name__=='__main__':unittest.main()
