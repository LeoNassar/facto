from contextlib import closing
import hashlib,json,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from core import Store
from ledger import Ledger
from library import Library
from explorer import Explorer
from trash import Trash
from test_ledger import old

class ExplorerTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).parent/'.test-temp';root.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.store=Store(Path(self.temp.name));self.ledger=Ledger(self.store);self.library=Library(self.store);self.explorer=Explorer(self.store);self.trash=Trash(self.store)

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to((Path(__file__).parent/'.test-temp').resolve())
        self.temp.cleanup()

    def add(self,identifier='file',folder='root',name='Facture 2.pdf',history=''):
        content=('ORIGINAL '+identifier).encode();path=self.store.directory/'pieces'/('source-'+identifier+'.pdf');path.parent.mkdir(exist_ok=True);path.write_bytes(content)
        data={'bytes':len(content),'extension':'.pdf','sources':['SOURCE/'+name],'own':{},'has_text':True}
        with self.store.db() as db:
            db.execute('INSERT INTO archive_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(identifier,hashlib.sha256(content).hexdigest(),'pieces/'+path.name,name,name,'invoice','2025','ClientExemple','H1','2025-01-10','electricite chantier paris',json.dumps(data),history))
            db.execute('INSERT INTO document_entries VALUES (?,?,?,?,?,?)',(identifier+'-entry',folder,identifier,name,'SOURCE/'+name,'2025-02-01T12:00:00'))
        return path

    def delete(self,kind,identifier):
        plan=self.trash.preview(kind,identifier);return self.trash.delete(kind,identifier,plan['signature'])

    def test_tree_breadcrumbs_and_empty_folders_are_preserved(self):
        parent=self.explorer.create_folder('root','Commandes');child=self.explorer.create_folder(parent['id'],'2026')
        state=self.explorer.status({'folder':child['id']})
        self.assertEqual([p['name'] for p in state['breadcrumbs']],['Mes documents','Commandes','2026'])
        self.assertEqual(state['items'],[]);self.assertEqual(state['folder_count'],2)
        self.assertEqual(self.explorer.status({})['items'][0]['name'],'Commandes')

    def test_search_is_scoped_to_folder_and_includes_descendants(self):
        a=self.explorer.create_folder('root','A');b=self.explorer.create_folder('root','B');child=self.explorer.create_folder(a['id'],'Chantier')
        self.add('a',child['id']);self.add('b',b['id'])
        self.assertEqual(len(self.explorer.status({'folder':a['id'],'q':'électricité'})['items']),1)
        self.assertEqual(len(self.explorer.status({'q':'électricité'})['items']),2)
        self.assertEqual(self.explorer.status({'folder':a['id'],'q':'%'})['total'],0)

    def test_rename_move_and_backup_do_not_modify_original(self):
        path=self.add();before=path.read_bytes();folder=self.explorer.create_folder('root','À classer')
        self.explorer.rename('entry','file-entry','Document reçu.pdf');self.explorer.move('entry','file-entry',folder['id'])
        self.assertEqual(self.explorer.status({})['items'][0]['name'],'À classer')
        self.assertEqual(self.explorer.status({'folder':folder['id']})['items'][0]['name'],'Document reçu.pdf')
        self.assertEqual(path.read_bytes(),before)
        backup=self.library.backup()
        try:
            with zipfile.ZipFile(backup) as z:
                restored=self.store.directory/'snapshot.sqlite3';restored.write_bytes(z.read('facto.sqlite3'))
                self.assertEqual(z.read('pieces/source-file.pdf'),before)
            with closing(sqlite3.connect(restored)) as db:
                self.assertEqual(db.execute('SELECT name,source_path FROM document_entries').fetchone(),('Document reçu.pdf','SOURCE/Facture 2.pdf'))
        finally:backup.unlink()

    def test_invalid_names_collisions_and_folder_cycles_are_rejected(self):
        a=self.explorer.create_folder('root','A');b=self.explorer.create_folder(a['id'],'B')
        for name in ('../secret','CON','bad:name','bad/name',''):
            with self.assertRaises(ValueError):self.explorer.create_folder('root',name)
        with self.assertRaises(ValueError):self.explorer.create_folder('root','a')
        with self.assertRaises(ValueError):self.explorer.move('folder',a['id'],b['id'])
        with self.assertRaises(ValueError):self.explorer.move('folder','root',a['id'])

    def test_one_duplicate_location_can_be_removed_without_hiding_the_other(self):
        h=self.ledger.save(old('H1'));self.add(history=h['id'])
        folder=self.explorer.create_folder('root','Autre dossier')
        with self.store.db() as db:db.execute('INSERT INTO document_entries VALUES (?,?,?,?,?,?)',('duplicate',folder['id'],'file','Autre copie.pdf','Autre/Autre copie.pdf','2025-02-01'))
        first=self.delete('entry','file-entry')
        self.assertEqual(self.explorer.status({})['all_file_count'],1);self.assertEqual(len(self.ledger.rows()),1)
        second=self.delete('entry','duplicate')
        self.assertEqual(self.explorer.status({})['all_file_count'],0);self.assertEqual(self.ledger.rows(),[])
        self.trash.restore(second['batch_id']);self.trash.restore(first['batch_id'])
        self.assertEqual(self.explorer.status({})['all_file_count'],2);self.assertEqual(len(self.ledger.rows()),1)

    def test_folder_deletion_restores_contents_and_payment_links(self):
        folder=self.explorer.create_folder('root','2026');child=self.explorer.create_folder(folder['id'],'Vide')
        h=self.ledger.save(old('H1'));path=self.add(folder=folder['id'],history=h['id']);original=path.read_bytes()
        batch=self.delete('folder',folder['id']);self.assertEqual(self.explorer.status({})['folder_count'],0);self.assertEqual(self.ledger.rows(),[])
        self.trash.restore(batch['batch_id'])
        self.assertEqual(self.explorer.status({})['folder_count'],2);self.assertEqual(self.ledger.rows()[0]['archive_id'],'file');self.assertEqual(path.read_bytes(),original)

    def test_restore_never_overwrites_a_new_folder_with_the_same_name(self):
        a=self.explorer.create_folder('root','A');batch=self.delete('folder',a['id']);new=self.explorer.create_folder('root','A')
        with self.assertRaisesRegex(ValueError,'déjà'):self.trash.restore(batch['batch_id'])
        self.explorer.rename('folder',new['id'],'Autre');self.trash.restore(batch['batch_id'])
        self.assertEqual(self.explorer.status({})['folder_count'],2)

    def test_natural_sort_and_pagination(self):
        self.add('ten',name='Facture 10.pdf');self.add('two',name='Facture 2.pdf')
        self.assertEqual([r['name'] for r in self.explorer.status({})['items']],['Facture 2.pdf','Facture 10.pdf'])
        for i in range(80):self.explorer.create_folder('root','Dossier '+str(i))
        state=self.explorer.status({'page':'2'});self.assertEqual(state['total'],82);self.assertEqual(len(state['items']),2)

if __name__=='__main__':unittest.main()
