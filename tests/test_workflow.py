import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing

from core import Store
from ledger import Ledger, editable, filter_rows, order_reference
from library import Library
from trash import Trash
from test_app import CLIENT, COMPANY, example
from test_ledger import old


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).parent/'.test-temp'
        root.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root)
        self.store=Store(Path(self.temp.name));self.store.save_company(COMPANY)
        self.ledger=Ledger(self.store);self.library=Library(self.store);self.trash=Trash(self.store)

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to((Path(__file__).parent/'.test-temp').resolve())
        self.temp.cleanup()

    def issue(self,kind='invoice'):
        d=self.store.new(kind,example())
        return self.store.issue(d['id'],d['revision'])

    def delete(self,kind,identifier):
        p=self.trash.preview(kind,identifier)
        return self.trash.delete(kind,identifier,p['signature'])

    def original(self,history_id):
        path=self.store.directory/'pieces/old.pdf';path.parent.mkdir(exist_ok=True);path.write_bytes(b'ORIGINAL UNCHANGED')
        data={'bytes':path.stat().st_size,'extension':'.pdf','sources':['old.pdf'],'own':{}}
        with self.store.db() as db:
            db.execute('INSERT INTO archive_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',('original',hashlib.sha256(path.read_bytes()).hexdigest(),'pieces/old.pdf','old.pdf','Old invoice','invoice','2025','','OLD-2025-1','2025-01-10','test',json.dumps(data),history_id))
        return path

    def test_issued_invoice_and_payment_restore_exactly(self):
        doc=self.issue();self.store.add_payment(doc['id'],{'amount':'100','date':doc['data']['date']})
        original=self.store.get(doc['id']);pdf=self.store.pdf(doc['id']);next_number=self.store.numbering()['invoice_next']
        result=self.delete('document',doc['id'])
        self.assertEqual(self.store.status()['documents'],[]);self.assertEqual(self.ledger.rows(),[])
        for method in (self.store.get,self.store.pdf):
            with self.assertRaises(ValueError):method(doc['id'])
        self.assertEqual(self.store.numbering()['invoice_next'],next_number)
        self.trash.restore(result['batch_id'])
        self.assertEqual(self.store.get(doc['id']),original);self.assertEqual(self.store.pdf(doc['id']),pdf)
        self.assertEqual(self.ledger.rows()[0]['paid_cents'],10000)

    def test_quotes_drafts_and_credit_group_restore(self):
        quote=self.store.new('quote');result=self.delete('document',quote['id']);self.trash.restore(result['batch_id'])
        self.assertEqual(self.store.get(quote['id'])['state'],'draft')
        invoice=self.issue();credit=self.store.convert(invoice['id'],credit=True)
        self.store.issue(credit['id'],credit['revision'])
        result=self.delete('document',invoice['id']);self.assertEqual(result['count'],2)
        self.assertEqual(len(self.store.status()['documents']),1)
        self.trash.restore(result['batch_id']);self.assertEqual(self.ledger.rows()[0]['status'],'Avoir total')

    def test_history_and_all_originals_delete_and_restore_together(self):
        history=self.ledger.save(old());path=self.original(history['id']);before=path.read_bytes()
        result=self.delete('archive','original')
        self.assertEqual(self.library.status({})['total'],0);self.assertEqual(self.ledger.rows(),[])
        with self.assertRaises(ValueError):self.library.file('original')
        self.assertEqual(path.read_bytes(),before)
        self.trash.restore(result['batch_id']);self.assertEqual(self.ledger.rows()[0]['archive_id'],'original')

    def test_deletion_preview_rejects_newer_edits(self):
        doc=self.store.new('quote');preview=self.trash.preview('document',doc['id'])
        self.store.save(doc['id'],doc['data'],doc['revision'])
        with self.assertRaisesRegex(ValueError,'changé'):self.trash.delete('document',doc['id'],preview['signature'])
        self.assertEqual(len(self.store.status()['documents']),1)

    def test_client_trash_hides_projects_but_preserves_documents_and_payments(self):
        client = self.store.save_client(CLIENT)
        value = {**example(), 'client_id': client['id'], 'work_reference': 'CHANTIER-CLIENT'}
        project = self.store.save_project(value)
        doc = self.store.new('invoice', value)
        doc = self.store.issue(doc['id'], doc['revision'])
        self.store.add_payment(doc['id'], {'amount':'100', 'date':doc['data']['date']})
        before, pdf = self.store.get(doc['id']), self.store.pdf(doc['id'])
        ledger = self.ledger.rows()
        numbering = self.store.numbering()
        result = self.delete('client', client['id'])
        self.assertEqual(self.store.status()['clients'], [])
        self.assertEqual(self.store.status()['projects'], [])
        self.assertEqual(self.store.get(doc['id']), before)
        self.assertEqual(self.store.pdf(doc['id']), pdf)
        self.assertEqual(self.ledger.rows(), ledger)
        self.assertEqual(self.store.numbering(), numbering)
        with self.assertRaisesRegex(ValueError, 'corbeille'):
            self.store.save_client(CLIENT, client['id'])
        with self.assertRaisesRegex(ValueError, 'client n’existe plus'):
            self.store.save_project(value, project['id'])
        # Existing drafts retain their independent recipient snapshot.
        draft = self.store.new('quote', value)
        self.store.save(draft['id'], draft['data'], draft['revision'])
        backup = self.library.backup()
        try:
            with zipfile.ZipFile(backup) as z:
                restored = self.store.directory/'client-restored.sqlite3'
                restored.write_bytes(z.read('facto.sqlite3'))
            with closing(sqlite3.connect(restored)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM trash_items WHERE kind='client'").fetchone()[0], 1)
                self.assertEqual(db.execute('SELECT count(*) FROM projects').fetchone()[0], 1)
        finally:
            backup.unlink()
        self.trash.restore(result['batch_id'])
        self.assertEqual(self.store.status()['clients'][0]['id'], client['id'])
        self.assertEqual(self.store.status()['projects'][0]['id'], project['id'])

    def test_client_deletion_plan_detects_client_and_project_edits(self):
        client = self.store.save_client(CLIENT)
        plan = self.trash.preview('client', client['id'])
        self.store.save_client({**CLIENT, 'contact':'Autre contact'}, client['id'])
        with self.assertRaisesRegex(ValueError, 'changé'):
            self.trash.delete('client', client['id'], plan['signature'])
        plan = self.trash.preview('client', client['id'])
        self.store.save_project({**example(), 'client_id':client['id'], 'work_reference':'NOUVEAU'})
        with self.assertRaisesRegex(ValueError, 'changé'):
            self.trash.delete('client', client['id'], plan['signature'])

    def test_received_order_after_issue_changes_neither_pdf_nor_invoice(self):
        doc=self.issue();before=self.store.get(doc['id']);pdf=self.store.pdf(doc['id'])
        self.ledger.save_order('document',doc['id'],{'number':'CF3380096978','received_date':doc['data']['date'],'revision':0})
        row=self.ledger.rows()[0];self.assertEqual(row['order_number'],'CF3380096978');self.assertEqual(row['order_status'],'received')
        self.assertEqual(self.store.get(doc['id']),before);self.assertEqual(self.store.pdf(doc['id']),pdf)
        self.assertEqual(len(filter_rows(self.ledger.rows(),{'q':'CF3380096978'})),1)
        self.assertEqual(filter_rows(self.ledger.rows(),{'status':'order_missing'}),[])
        self.assertIn('CF3380096978',self.ledger.csv({}).decode('utf-8-sig'))
        with self.assertRaisesRegex(ValueError,'changé'):self.ledger.save_order('document',doc['id'],{'number':'OTHER','revision':0})
        self.ledger.save_order('document',doc['id'],{'number':'','received_date':'','revision':1})
        self.assertEqual(self.ledger.rows()[0]['order_number'],'')

    def test_order_date_validation_and_trash_cannot_be_edited(self):
        doc=self.issue()
        for raw in [{'number':'','received_date':doc['data']['date']},{'number':'BC','received_date':'2099-01-01'}]:
            with self.assertRaises(ValueError):self.ledger.save_order('document',doc['id'],{'revision':0,**raw})
        self.delete('document',doc['id'])
        with self.assertRaises(ValueError):self.ledger.save_order('document',doc['id'],{'number':'BC','revision':0})

    def test_historical_order_survives_payment_edits_delete_restore_and_backup(self):
        h=self.ledger.save(old());self.original(h['id'])
        self.ledger.save_order('history',h['id'],{'number':'338CS296089','revision':0})
        self.ledger.save(editable(h),h['id'],h['revision'])
        self.assertEqual(self.ledger.rows()[0]['order_number'],'338CS296089')
        result=self.delete('history',h['id']);backup=self.library.backup()
        try:
            with zipfile.ZipFile(backup) as z:
                self.assertEqual(z.read('pieces/old.pdf'),b'ORIGINAL UNCHANGED')
                target=self.store.directory/'restored.sqlite3';target.write_bytes(z.read('facto.sqlite3'))
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute('SELECT number FROM ledger_orders').fetchone()[0],'338CS296089')
                self.assertEqual(db.execute('SELECT COUNT(*) FROM trash_items').fetchone()[0],2)
        finally:backup.unlink()
        self.trash.restore(result['batch_id']);self.assertEqual(self.ledger.rows()[0]['order_number'],'338CS296089')

    def test_only_explicit_order_codes_are_recognised(self):
        self.assertEqual(order_reference('Chantier 600626 / David / CF338N0306293 + 338CS244000'),'CF338N0306293 / 338CS244000')
        self.assertEqual(order_reference('S000016 / 652525 / 20261024'),'')


if __name__=='__main__':unittest.main()
