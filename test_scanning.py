from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw
from pypdf import PdfReader
from desktop import DesktopBridge
from scanning import ScanService,ScanCancelled
from workspace import Workspace


class FakeScanner:
    def __init__(self): self.count=0; self.failure=None; self.cancelled=False
    def devices(self,folder): return [{'id':'test-device','name':'Scanner de test'}]
    def cancel(self): self.cancelled=True
    def scan(self,folder,destination,options):
        if self.failure: raise self.failure
        self.count+=1
        image=Image.new('RGB',(600,900),'white')
        draw=ImageDraw.Draw(image);draw.rectangle((30,30,570,120),fill=('navy' if self.count%2 else 'teal'))
        draw.text((45,160),f'PAGE {self.count} - TEST NUMERISATION',fill='black',font_size=24)
        image.save(destination,format='BMP',dpi=(150,150))
        return {'dpi_x':150,'dpi_y':150}


class ScanningTests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).parent/'.test-temp';base.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=base);self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'Documents';self.root.mkdir()
        self.workspace=Workspace(self.root);self.backend=FakeScanner()
        self.service=ScanService(lambda:self.workspace,self.backend)
        self.service.set_destination(self.root)
        self.options={'device_id':'test-device','source':'flatbed','dpi':300,'color':'color'}

    def page(self): return self.service.scan_page(self.options)

    def test_multiple_pages_reordered_rotated_and_saved_once_in_named_folder(self):
        first=self.page()['pages'][0]['id'];second=self.page()['pages'][1]['id']
        self.service.edit(second,'up');state=self.service.edit(second,'rotate')
        self.assertEqual([p['id'] for p in state['pages']],[second,first])
        self.assertEqual(state['pages'][0]['rotation'],90)
        saved=self.service.save('2598')
        destination=Path(saved['path']);self.assertEqual(destination.parent,self.root/'client-exemple2598')
        pdf=PdfReader(destination);self.assertEqual(len(pdf.pages),2)
        self.assertAlmostEqual(float(pdf.pages[0].mediabox.width),432)
        self.assertAlmostEqual(float(pdf.pages[0].mediabox.height),288)
        self.assertAlmostEqual(float(pdf.pages[1].mediabox.width),288)
        self.assertEqual(self.service.save('9999'),saved)
        self.assertEqual(len(list(self.root.rglob('*.pdf'))),1)
        self.assertEqual(self.service.status()['pages'],[])
        with self.workspace.store.db() as db:
            row=db.execute('SELECT name,folder_id FROM document_entries WHERE name=?',(saved['name'],)).fetchone()
        self.assertNotEqual(row['folder_id'],'root')

    def test_resume_after_restart_and_failed_scan_retains_previous_pages(self):
        state=self.page();self.backend.failure=ValueError('Scanner hors ligne')
        with self.assertRaisesRegex(ValueError,'hors ligne'): self.page()
        reopened=ScanService(lambda:self.workspace,FakeScanner())
        self.assertEqual(reopened.status()['pages'],state['pages'])
        self.assertEqual(reopened.status()['options'],self.options)
        self.assertEqual(list((self.workspace.private/'scans').glob('*.raw')),[])

    def test_no_overwrite_and_filename_cannot_escape_workspace(self):
        existing=self.root/'client-exemple2598'/'client-exemple2598.pdf'
        existing.parent.mkdir();existing.write_bytes(b'KEEP')
        self.page();saved=self.service.save('2598')
        self.assertEqual(saved['name'],'client-exemple2598 (2).pdf')
        self.assertEqual(Path(saved['path']).parent.name,'client-exemple2598 (2)')
        self.assertEqual(existing.read_bytes(),b'KEEP')
        self.page()
        for invalid in ('', '../../bad', '12/34', 'ABC', '123.pdf'):
            with self.assertRaisesRegex(ValueError,'numéro'):self.service.save(invalid)
        saved=self.service.save('002598')
        self.assertEqual(saved['name'],'client-exemple002598.pdf')

    def test_failed_save_keeps_pages_and_retry_works(self):
        state=self.page()
        with patch.object(self.service,'_publish',side_effect=PermissionError('Disk unavailable')):
            with self.assertRaises(PermissionError):self.service.save('2598')
        self.assertEqual(self.service.status()['pages'],state['pages'])
        self.assertFalse(list(self.root.rglob('*.pdf')))
        self.assertEqual(self.service.save('2598')['name'],'client-exemple2598.pdf')

    def test_publication_is_recovered_after_manifest_write_failure(self):
        self.page();write=self.service._write
        def fail_saved(folder,session):
            if session.get('saved'):raise OSError('Write failure after publication')
            return write(folder,session)
        with patch.object(self.service,'_write',side_effect=fail_saved):
            with self.assertRaises(OSError):self.service.save('2598')
        self.assertEqual(len(list(self.root.rglob('*.pdf'))),1)
        reopened=ScanService(lambda:self.workspace,FakeScanner())
        self.assertEqual(reopened.save('2598')['name'],'client-exemple2598.pdf')
        self.assertEqual(len(list(self.root.rglob('*.pdf'))),1)

    def test_remove_and_discard_affect_only_temporary_pages(self):
        first=self.page()['pages'][0]['id'];second=self.page()['pages'][1]['id']
        state=self.service.edit(first,'remove')
        self.assertEqual([p['id'] for p in state['pages']],[second])
        pdf=self.service.save('1234');self.page();self.service.discard()
        self.assertTrue((Path(pdf['path'])).exists());self.assertEqual(self.service.status()['pages'],[])
        self.assertFalse(list((self.workspace.private/'scans').glob('*.jpg')))

    def test_recovery_before_scanning_another_document_never_loses_new_pages(self):
        self.page();write=self.service._write
        def fail_saved(folder,session):
            if session.get('saved'):raise OSError('Interrupted publication')
            return write(folder,session)
        with patch.object(self.service,'_write',side_effect=fail_saved):
            with self.assertRaises(OSError):self.service.save('1001')
        first=(self.root/'client-exemple1001'/'client-exemple1001.pdf').read_bytes()
        reopened=ScanService(lambda:self.workspace,FakeScanner())
        self.assertEqual(len(reopened.scan_page(self.options)['pages']),1)
        second=reopened.save('1002')
        self.assertEqual(second['pages'],1)
        self.assertEqual((self.root/'client-exemple1001'/'client-exemple1001.pdf').read_bytes(),first)
        self.assertEqual(len(list(self.root.rglob('*.pdf'))),2)

    def test_workspaces_have_independent_sessions(self):
        self.page();original=self.workspace
        other=self.root.parent/'Other';other.mkdir();self.workspace=Workspace(other)
        self.assertEqual(self.service.status()['pages'],[])
        self.service.set_destination(other)
        self.page();self.assertEqual(self.service.save('2000')['path'],str(other/'client-exemple2000'/'client-exemple2000.pdf'))
        self.workspace=original;self.assertEqual(len(self.service.status()['pages']),1)

    def test_destination_required_remembered_and_changeable_outside_workspace(self):
        with self.workspace.store.db() as db:db.execute("DELETE FROM settings WHERE key='scan_destination'")
        self.page()
        with self.assertRaisesRegex(ValueError,'Choisissez où'):self.service.save('2598')
        external=self.root.parent/'Scans';external.mkdir()
        self.service.set_destination(external)
        reopened=ScanService(lambda:self.workspace,FakeScanner())
        self.assertEqual(reopened.status()['destination'],str(external))
        saved=reopened.save('2598')
        self.assertEqual(Path(saved['path']),external/'client-exemple2598'/'client-exemple2598.pdf')
        self.assertFalse((self.root/'client-exemple2598').exists())
        reopened.scan_page(self.options)
        reopened.set_destination(self.root)
        self.assertTrue(Path(reopened.save('2600')['path']).is_relative_to(self.root))
        self.assertTrue(Path(saved['path']).exists())

    def test_cancel_destination_dialog_keeps_pages_and_destination(self):
        state=self.page()
        server=SimpleNamespace(token='secret',workspace=self.workspace)
        bridge=DesktopBridge(server,lambda *args:None,lambda success:None,lambda:None,scan_folder_dialog=lambda initial:None)
        bridge._scanner=self.service
        self.assertTrue(bridge.scanner('secret','choose_destination')['cancelled'])
        self.assertEqual(self.service.status()['pages'],state['pages'])
        self.assertEqual(self.service.status()['destination'],str(self.root))
        with self.assertRaises(ValueError):bridge.scanner('wrong','choose_destination')

    def test_external_publication_recovers_without_duplicate_after_interruption(self):
        external=self.root.parent/'Scans';external.mkdir();self.service.set_destination(external)
        self.page();write=self.service._write
        def fail_saved(folder,session):
            if session.get('saved'):raise OSError('Interrupted')
            return write(folder,session)
        with patch.object(self.service,'_write',side_effect=fail_saved):
            with self.assertRaises(OSError):self.service.save('2598')
        reopened=ScanService(lambda:self.workspace,FakeScanner())
        self.assertEqual(Path(reopened.save('2598')['path']),external/'client-exemple2598'/'client-exemple2598.pdf')
        self.assertEqual(len(list(external.rglob('*.pdf'))),1)

    def test_internal_destination_is_rejected(self):
        with self.assertRaises(ValueError):self.service.set_destination(self.workspace.private)

    def test_publication_stages_on_destination_drive_without_overwriting(self):
        import os
        external=self.root.parent/'Scans';external.mkdir()
        temporary=self.workspace.private/'source.tmp';temporary.write_bytes(b'PDF CONTENT')
        destination=external/'scan.pdf'
        original=os.rename if os.name=='nt' else os.link
        def same_folder(source,target):
            self.assertEqual(Path(source).parent,external)
            return original(source,target)
        with patch('scanning.os.'+('rename' if os.name=='nt' else 'link'),side_effect=same_folder):
            self.service._publish(temporary,destination)
            with self.assertRaises(FileExistsError):self.service._publish(temporary,destination)
        self.assertEqual(destination.read_bytes(),b'PDF CONTENT')
        self.assertFalse(list(external.glob('*.tmp')))

    def test_destination_can_change_after_failed_publication_and_missing_folder(self):
        external=self.root.parent/'Scans';external.mkdir();self.service.set_destination(external)
        self.page()
        with patch.object(self.service,'_publish',side_effect=PermissionError('Unavailable')):
            with self.assertRaises(PermissionError):self.service.save('2598')
        (external/'client-exemple2598').rmdir();external.rmdir()
        self.assertEqual(len(self.service.status()['pages']),1)
        self.service.set_destination(self.root)
        self.assertTrue(Path(self.service.save('2598')['path']).is_relative_to(self.root))

    def test_bad_settings_empty_document_and_page_limit(self):
        with self.assertRaises(ValueError):self.service.save('Empty')
        for options in ({}, {**self.options,'dpi':999},{**self.options,'source':'../../bad'}):
            with self.assertRaises(ValueError):self.service.scan_page(options)
        self.page()
        with patch.object(self.service,'MAX_PAGES',1):
            with self.assertRaisesRegex(ValueError,'100 pages'):self.page()
        self.assertEqual(self.backend.count,1)

    def test_cancel_does_not_delete_other_pages_and_operations_are_serial(self):
        first=self.page();self.backend.failure=ScanCancelled('Arrêtée')
        self.service.cancel()
        with self.assertRaises(ScanCancelled):self.page()
        self.assertTrue(self.backend.cancelled);self.assertEqual(self.service.status()['pages'],first['pages'])
        with self.service.operation():
            with self.assertRaisesRegex(ValueError,'en cours'):self.service.discard()

    def test_bridge_requires_token_and_blocks_workspace_switch_and_close_during_scan(self):
        closed=[];server=SimpleNamespace(token='secret',workspace=self.workspace)
        bridge=DesktopBridge(server,lambda *args:None,lambda success:closed.append(success),lambda:None,choose_workspace=lambda:None)
        bridge._scanner=self.service
        with self.assertRaises(ValueError):bridge.scanner('wrong','devices')
        self.assertEqual(len(bridge.scanner('secret','devices')['devices']),1)
        bridge._export_lock.acquire()
        try:
            with self.assertRaises(ValueError):bridge.choose_workspace('secret')
            with self.assertRaises(ValueError):bridge.close_ready('secret',True)
            self.assertTrue(bridge.scanner('secret','cancel'))
        finally:bridge._export_lock.release()
        self.assertEqual(closed,[])


if __name__=='__main__':unittest.main()
