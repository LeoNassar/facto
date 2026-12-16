from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from desktop import DesktopBridge, DesktopHost, atomic_write, safe_filename


class DesktopTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).parent/'.test-temp';root.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.data=self.root/'Donnees';self.data.mkdir()
        self.output=self.root/'export.pdf'
        self.server=SimpleNamespace(token='local-secret',store=SimpleNamespace(directory=self.data,pdf=lambda identifier:b'%PDF-TEST-'+identifier.encode()),
            ledger=SimpleNamespace(csv=lambda params:b'CSV-EXACT'))
        self.bridge=DesktopBridge(self.server,lambda *args:str(self.output),lambda *args:None,lambda:None,open_folder=lambda path:None)

    def test_local_token_and_route_boundary(self):
        for route in ('https://example.com/api/pdf','//example.com/api/pdf','/api/shutdown','/api/pdf#fragment'):
            with self.assertRaises(ValueError):self.bridge.export('local-secret',route,'test.pdf')
        with self.assertRaises(ValueError):self.bridge.export('wrong','/api/pdf?id=one','test.pdf')
        self.assertFalse(self.output.exists())

    def test_pdf_save_and_cancel(self):
        result=self.bridge.export('local-secret','/api/pdf?id=invoice-id','invoice.pdf')
        self.assertFalse(result['cancelled']);self.assertEqual(self.output.read_bytes(),b'%PDF-TEST-invoice-id')
        self.bridge._dialog=lambda *args:None
        self.assertTrue(self.bridge.export('local-secret','/api/pdf?id=other','other.pdf')['cancelled'])
        self.assertEqual(self.output.read_bytes(),b'%PDF-TEST-invoice-id')

    def test_internal_data_cannot_be_overwritten_by_export(self):
        protected=self.data/'facto.sqlite3';protected.write_bytes(b'ORIGINAL DATABASE')
        self.bridge._dialog=lambda *args:str(protected)
        with self.assertRaises(ValueError):self.bridge.export('local-secret','/api/pdf?id=one','test.pdf')
        self.assertEqual(protected.read_bytes(),b'ORIGINAL DATABASE')

    def test_atomic_failure_preserves_existing_file(self):
        self.output.write_bytes(b'KEEP')
        with self.assertRaises(FileNotFoundError):atomic_write(self.output,source=self.root/'missing')
        self.assertEqual(self.output.read_bytes(),b'KEEP')
        self.assertEqual(list(self.root.glob('*.tmp')),[])

    def test_original_and_backup_copy_without_changing_source(self):
        original=self.data/'original.pdf';original.write_bytes(b'IMMUTABLE')
        backup=self.root/'temporary.zip';backup.write_bytes(b'BACKUP')
        self.server.library=SimpleNamespace(file=lambda identifier:(original,'original.pdf','application/pdf'),backup=lambda:backup)
        self.bridge.export('local-secret','/api/library/file?id=original','original.pdf')
        self.assertEqual(self.output.read_bytes(),b'IMMUTABLE');self.assertEqual(original.read_bytes(),b'IMMUTABLE')
        self.bridge.export('local-secret','/api/backup','backup.zip')
        self.assertEqual(self.output.read_bytes(),b'BACKUP');self.assertFalse(backup.exists())

    def test_simultaneous_export_is_refused_and_filename_is_windows_safe(self):
        self.bridge._export_lock.acquire()
        try:
            with self.assertRaisesRegex(ValueError,'en cours'):self.bridge.export('local-secret','/api/pdf?id=a','x.pdf')
        finally:self.bridge._export_lock.release()
        self.assertEqual(safe_filename('FAC 26/004-B.pdf'),'FAC 26-004-B.pdf')
        self.assertEqual(safe_filename('CON.pdf'),'facto-document.pdf')

    def test_close_requires_successful_save_handshake(self):
        requested=threading.Event();destroyed=[]
        host=DesktopHost(self.server,self.data,None)
        host.window=SimpleNamespace(run_js=lambda script:requested.set(),destroy=lambda:destroyed.append(True),width=1100,height=750)
        host.ready=True
        self.assertFalse(host.closing());self.assertTrue(requested.wait(2));self.assertEqual(destroyed,[])
        host.close_ready(False);self.assertFalse(host.allow_close)
        self.assertFalse(host.closing());host.close_ready(True)
        self.assertEqual(destroyed,[True]);self.assertTrue(host.closing())
        self.assertEqual(host.read_state()['width'],1100)


if __name__=='__main__':unittest.main()
