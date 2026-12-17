import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import Store
from provisioning import apply_company_preset
from test_app import COMPANY, example


class ProvisioningTests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).parent/'.test-temp';base.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=base);self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.store=Store(self.root/'data')
        self.preset=self.root/'company-preset.json'
        self.preset.write_text(json.dumps({'schema':1,'company':COMPANY}),encoding='utf8')

    def test_new_space_is_initialized_and_later_edits_are_preserved(self):
        self.assertTrue(apply_company_preset(self.store,self.preset))
        self.assertEqual(self.store.company()['name'],COMPANY['name'])
        self.assertEqual(self.store.status()['documents'],[])
        self.store.save_company({**COMPANY,'phone':'01 02 03 04 05'})
        self.assertFalse(apply_company_preset(self.store,self.preset))
        self.assertEqual(self.store.company()['phone'],'01 02 03 04 05')

    def test_existing_documents_or_company_are_never_overwritten(self):
        self.store.new('invoice',example())
        self.assertFalse(apply_company_preset(self.store,self.preset))
        self.assertEqual(self.store.company()['name'],'')
        other=Store(self.root/'other');other.save_company({**COMPANY,'name':'Autre entreprise'})
        self.assertFalse(apply_company_preset(other,self.preset))
        self.assertEqual(other.company()['name'],'Autre entreprise')

    def test_missing_preset_leaves_generic_distribution_empty(self):
        self.assertFalse(apply_company_preset(self.store,self.root/'missing.json'))
        self.assertEqual(self.store.company()['name'],'')

    def test_invalid_preset_does_not_modify_data_or_block_existing_company(self):
        self.preset.write_text('{invalid',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'préconfigurées'):
            apply_company_preset(self.store,self.preset)
        self.assertEqual(self.store.company()['name'],'')
        self.store.save_company(COMPANY)
        self.assertFalse(apply_company_preset(self.store,self.preset))

    def test_first_folder_selection_applies_preset_in_chosen_space(self):
        from desktop import DesktopHost
        from app import Server
        from workspace import WorkspacePreferences
        profile=WorkspacePreferences(self.root/'profile')
        server=Server(('127.0.0.1',0),self.store);self.addCleanup(server.server_close)
        host=DesktopHost(server,self.store.directory,None,profile)
        target=self.root/'Documents';target.mkdir()
        from types import SimpleNamespace
        host.window=SimpleNamespace(create_file_dialog=lambda *args,**kwargs:[str(target)])
        application=self.root/'application';application.mkdir()
        (application/'company-preset.json').write_bytes(self.preset.read_bytes())
        # pywebview n'est pas une dépendance de test : on fournit juste la constante utilisée.
        fake_webview=SimpleNamespace(FileDialog=SimpleNamespace(FOLDER='folder'))
        with patch.dict('sys.modules',{'webview':fake_webview}),patch('desktop.HOME',application),patch('desktop.RESOURCES',application):
            host.choose_workspace()
        self.assertEqual(server.store.company()['name'],COMPANY['name'])
        self.assertEqual(profile.selected(),str(target.resolve()))


if __name__=='__main__':unittest.main()
