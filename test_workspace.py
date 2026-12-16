from pathlib import Path
import json
import os
import tempfile
import unittest
import zipfile
import threading
from unittest.mock import patch
from urllib.request import Request,urlopen

from library import Library
from workspace import Workspace, WorkspaceExplorer, WorkspaceTrash, WorkspacePreferences
from test_app import COMPANY,example


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).parent/'.test-temp';root.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'Dossier de travail';self.root.mkdir()
        (self.root/'Chantier').mkdir();(self.root/'Chantier/facture.pdf').write_bytes(b'PDF ORIGINAL')
        (self.root/'notes.txt').write_text('Note originale',encoding='utf8')
        self.workspace=Workspace(self.root);self.store=self.workspace.store
        self.explorer=WorkspaceExplorer(self.workspace);self.trash=WorkspaceTrash(self.workspace)

    def entry(self, name):
        with self.store.db() as db:
            row=db.execute("SELECT * FROM document_entries WHERE name=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry')",(name,)).fetchone()
            return dict(row)

    def folder(self, name):
        with self.store.db() as db:
            return db.execute("SELECT id FROM document_folders WHERE name=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='folder')",(name,)).fetchone()[0]

    def delete(self, kind, identifier):
        plan=self.trash.preview(kind,identifier)
        return self.trash.delete(kind,identifier,plan['signature'])

    def invoice(self, number='QA-AUTO-001', reference='REF123 Exempleville'):
        self.store.save_company(COMPANY)
        return self.store.new('invoice',{**example(),'numbering_mode':'manual','manual_number':number,'work_reference':reference})

    def serve(self):
        from app import Server
        server=Server(('127.0.0.1',0),self.store);server.use_workspace(self.workspace)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        return server

    def request(self, server, route, payload):
        request=Request(f'http://127.0.0.1:{server.server_address[1]}'+route,data=json.dumps(payload).encode(),
            headers={'X-Facto-Token':server.token,'Content-Type':'application/json'})
        with urlopen(request,timeout=10) as response:return json.load(response)

    def test_http_issue_saves_exact_frozen_pdf_and_repeated_click_does_not_duplicate(self):
        server=self.serve();draft=self.invoice()
        issued=self.request(server,'/api/issue',{'id':draft['id'],'revision':draft['revision'],'export_details':{'number':'2598','city':'Exempleville'}})
        self.assertEqual(issued['pdf_file']['status'],'saved')
        path=self.root/issued['pdf_file']['name']
        self.assertEqual(path.name,'Facture Client-Exemple 2598 Exempleville.pdf')
        self.assertEqual(path.read_bytes(),self.store.pdf(draft['id']))
        again=self.request(server,'/api/issue',{'id':draft['id'],'revision':draft['revision']})
        self.assertEqual(again['pdf_file'],issued['pdf_file'])
        self.assertEqual(len(list(self.root.glob('Facture*.pdf'))),1)
        self.assertEqual(self.explorer.status({})['all_file_count'],3)

    def test_export_failure_keeps_invoice_issued_then_retries_same_number_and_pdf(self):
        server=self.serve();draft=self.invoice()
        with patch.object(self.workspace,'_publish_invoice',side_effect=PermissionError('Dossier non accessible')):
            with self.assertLogs(level='ERROR'):
                issued=self.request(server,'/api/issue',{'id':draft['id'],'revision':draft['revision'],'export_details':{'number':'2598','city':'Exempleville'}})
        self.assertEqual(issued['state'],'issued');self.assertEqual(issued['pdf_file']['status'],'error')
        original=self.store.pdf(draft['id'])
        self.assertFalse(list(self.root.glob('Facture*.pdf')))
        self.assertEqual(self.workspace.export_pending_invoices(force=True),1)
        status=self.workspace.invoice_file_status(draft['id'])
        self.assertEqual(status['status'],'saved')
        self.assertEqual((self.root/status['name']).read_bytes(),original)
        self.assertEqual(self.store.get(draft['id'])['number'],issued['number'])
        self.assertEqual(self.request(server,'/api/invoice-file',{'id':draft['id']})['name'],status['name'])
        self.assertEqual(len(list(self.root.glob('Facture*.pdf'))),1)

    def test_api_requires_export_details_before_issuing_a_new_invoice(self):
        from urllib.error import HTTPError
        server=self.serve();draft=self.invoice()
        with self.assertRaises(HTTPError) as caught:
            self.request(server,'/api/issue',{'id':draft['id'],'revision':draft['revision']})
        self.assertEqual(caught.exception.code,400)
        self.assertEqual(self.store.get(draft['id'])['state'],'draft')

    def test_collision_is_preserved_and_filename_cannot_escape_selected_folder(self):
        draft=self.invoice('QA/26-001','REF123 Exempleville / chantier')
        issued=self.store.issue(draft['id'],draft['revision'])
        occupied=self.root/'Facture QA-26-001 - REF123 Exempleville - chantier.pdf'
        occupied.write_bytes(b'FICHIER EXISTANT A CONSERVER')
        status=self.workspace.export_invoice(issued['id'])
        self.assertEqual(status['status'],'saved')
        self.assertEqual(occupied.read_bytes(),b'FICHIER EXISTANT A CONSERVER')
        self.assertEqual(status['name'],'Facture QA-26-001 - REF123 Exempleville - chantier (2).pdf')
        self.assertEqual((self.root/status['name']).read_bytes(),self.store.pdf(issued['id']))

    def test_identical_existing_copy_is_reused_and_deleted_saved_copy_is_not_recreated(self):
        draft=self.invoice();issued=self.store.issue(draft['id'],draft['revision'])
        existing=self.root/'Chantier/Copie déjà téléchargée.pdf';existing.write_bytes(self.store.pdf(issued['id']))
        result=self.workspace.export_invoice(issued['id'])
        self.assertEqual(result['name'],'Chantier/Copie déjà téléchargée.pdf')
        self.assertFalse(list(self.root.glob('Facture*.pdf')))
        existing.unlink()
        reopened=Workspace(self.root)
        self.assertEqual(reopened.export_pending_invoices(force=True),0)
        self.assertFalse(existing.exists());self.assertFalse(list(self.root.glob('Facture*.pdf')))
        self.assertEqual(reopened.export_invoice(issued['id'],force=True)['status'],'saved')

    def test_startup_backfills_only_active_validated_invoices(self):
        old=self.invoice('QA-OLD');old=self.store.issue(old['id'],old['revision']);self.delete('document',old['id'])
        active=self.invoice('QA-NEW');self.store.issue(active['id'],active['revision'])
        self.invoice('QA-DRAFT')
        quote=self.store.new('quote',example());self.store.issue(quote['id'],quote['revision'])
        self.serve()
        self.assertEqual(len(list(self.root.glob('Facture*.pdf'))),1)
        self.assertEqual(self.workspace.invoice_file_status(active['id'])['status'],'saved')
        self.assertFalse(self.workspace.invoice_file_status(old['id'])['enabled'])

    def test_automatic_exports_stay_with_each_workspaces_selected_folder(self):
        draft=self.invoice();issued=self.store.issue(draft['id'],draft['revision'])
        first=self.workspace.export_invoice(issued['id'])
        other=Path(self.temp.name)/'Deuxième dossier';other.mkdir();second=Workspace(other)
        second.store.save_company(COMPANY)
        draft2=second.store.new('invoice',{**example(),'numbering_mode':'manual','manual_number':'QA-SECOND'})
        issued2=second.store.issue(draft2['id'],draft2['revision']);saved=second.export_invoice(issued2['id'])
        self.assertTrue((other/saved['name']).is_file());self.assertTrue((self.root/first['name']).is_file())
        self.assertFalse((self.root/saved['name']).exists())

    def test_index_in_place_and_private_state_is_excluded(self):
        state=self.explorer.status({})
        self.assertEqual(state['all_file_count'],2)
        self.assertEqual(state['folder_count'],1)
        entry=self.entry('facture.pdf')
        original,_,_=Library(self.store).file(entry['file_id'])
        self.assertEqual(original,self.root/'Chantier/facture.pdf')
        self.assertEqual(original.read_bytes(),b'PDF ORIGINAL')
        self.assertFalse((self.workspace.private/'pieces').exists())
        self.assertEqual(self.store.status()['documents'],[])

    def test_external_add_update_delete_and_identical_files(self):
        (self.root/'copie.pdf').write_bytes(b'PDF ORIGINAL')
        self.workspace.sync(force=True)
        self.assertEqual(self.explorer.status({})['all_file_count'],3)
        with self.store.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM archive_files').fetchone()[0],3)
        (self.root/'notes.txt').write_text('Texte modifié et plus long',encoding='utf8')
        self.workspace.sync(force=True)
        entry=self.entry('notes.txt')
        self.assertEqual(Library(self.store).file(entry['file_id'])[0].read_text(encoding='utf8'),'Texte modifié et plus long')
        (self.root/'notes.txt').unlink();self.workspace.sync(force=True)
        self.assertEqual(self.explorer.status({})['all_file_count'],2)
        self.assertEqual(self.trash.rows(),[])

    def test_create_rename_move_affect_real_files_and_keep_ids(self):
        created=self.explorer.create_folder('root','Classement')
        self.assertTrue((self.root/'Classement').is_dir())
        entry=self.entry('notes.txt');identifier=entry['id']
        self.explorer.rename('entry',identifier,'Note renommée.txt')
        self.assertFalse((self.root/'notes.txt').exists())
        self.assertEqual((self.root/'Note renommée.txt').read_text(encoding='utf8'),'Note originale')
        self.explorer.move('entry',identifier,created['id'])
        self.assertTrue((self.root/'Classement/Note renommée.txt').is_file())
        self.explorer.rename('folder',created['id'],'Archives')
        self.assertTrue((self.root/'Archives/Note renommée.txt').is_file())
        self.assertEqual(self.entry('Note renommée.txt')['id'],identifier)
        self.assertEqual(Library(self.store).file(entry['file_id'])[0],self.root/'Archives/Note renommée.txt')

    def test_entry_delete_restore_and_name_collision_preserve_both_contents(self):
        entry=self.entry('notes.txt');deleted=self.delete('entry',entry['id'])
        self.assertFalse((self.root/'notes.txt').exists())
        self.assertEqual(self.explorer.status({})['all_file_count'],1)
        (self.root/'notes.txt').write_text('Nouveau fichier',encoding='utf8');self.workspace.sync(force=True)
        with self.assertRaisesRegex(ValueError,'déjà ce nom'):self.trash.restore(deleted['batch_id'])
        self.assertEqual((self.root/'notes.txt').read_text(encoding='utf8'),'Nouveau fichier')
        replacement=self.entry('notes.txt');self.delete('entry',replacement['id'])
        self.trash.restore(deleted['batch_id'])
        self.assertEqual((self.root/'notes.txt').read_text(encoding='utf8'),'Note originale')

    def test_folder_delete_restore_preserves_nested_files_and_empty_directories(self):
        (self.root/'Chantier/Vide').mkdir();self.workspace.sync(force=True)
        identifier=self.folder('Chantier');deleted=self.delete('folder',identifier)
        self.assertFalse((self.root/'Chantier').exists())
        self.trash.restore(deleted['batch_id'])
        self.assertEqual((self.root/'Chantier/facture.pdf').read_bytes(),b'PDF ORIGINAL')
        self.assertTrue((self.root/'Chantier/Vide').is_dir())
        self.assertEqual(self.folder('Chantier'),identifier)

    def test_workspace_backup_includes_real_files_and_recoverable_trash(self):
        deleted=self.delete('entry',self.entry('notes.txt')['id'])
        backup=Library(self.store).backup()
        try:
            with zipfile.ZipFile(backup) as z:
                self.assertEqual(z.read('fichiers/Chantier/facture.pdf'),b'PDF ORIGINAL')
                self.assertEqual(z.read('etat/corbeille/'+deleted['batch_id']+'/0'),'Note originale'.encode())
                self.assertTrue(z.read('etat/facto.sqlite3').startswith(b'SQLite format 3'))
                self.assertFalse(any('webview' in name for name in z.namelist()))
        finally:backup.unlink()

    def test_changed_folder_has_separate_data_and_choice_is_remembered(self):
        preferences=WorkspacePreferences(Path(self.temp.name)/'profil')
        self.assertEqual(preferences.selected(),'')
        preferences.remember(self.root)
        self.assertEqual(WorkspacePreferences(preferences.directory).selected(),str(self.root.resolve()))
        other=Path(self.temp.name)/'Autre dossier';other.mkdir()
        second=Workspace(other)
        self.assertEqual(second.store.status()['clients'],[])
        self.assertEqual(WorkspaceExplorer(second).status({})['all_file_count'],0)
        preferences.remember(other)
        self.assertEqual(WorkspacePreferences(preferences.directory).selected(),str(other.resolve()))
        self.assertEqual(WorkspaceExplorer(Workspace(self.root)).status({})['all_file_count'],2)

    def test_traversal_internal_state_and_folder_cycles_are_rejected(self):
        for relative in ('../outside','.facto/facto.sqlite3','/absolute','C:/outside','..\\outside','\\\\server\\share'):
            with self.assertRaises(ValueError):self.workspace.path(relative)
        child=self.explorer.create_folder(self.folder('Chantier'),'Enfant')
        with self.assertRaises(ValueError):self.explorer.move('folder',self.folder('Chantier'),child['id'])
        with self.assertRaises(ValueError):self.explorer.rename('folder','root','Autre')

    def test_reopening_missing_selected_folder_does_not_recreate_it(self):
        missing=Path(self.temp.name)/'Déconnecté'
        preferences=WorkspacePreferences(Path(self.temp.name)/'profil')
        preferences.remember(missing)
        with self.assertRaises(FileNotFoundError):Workspace(preferences.selected())
        self.assertFalse(missing.exists())


if __name__=='__main__':unittest.main()
