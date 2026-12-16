"""Facto's Windows desktop host. Business data remains in the ordinary SQLite store."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import threading
import time
from urllib.parse import parse_qs, quote, urlsplit
import uuid

from app import Server
from core import Store, today
from provisioning import PRESET_NAME, apply_company_preset

VERSION = '1.4.0'
RESOURCES = Path(__file__).resolve().parent
HOME = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else RESOURCES


def safe_filename(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', str(value)).strip(' .')[:180]
    if not value or value.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *('COM'+str(i) for i in range(1,10)), *('LPT'+str(i) for i in range(1,10))}:
        value = 'facto-document' + Path(value).suffix
    return value


def atomic_write(destination, content=None, source=None):
    destination = Path(destination)
    temporary = destination.with_name('.' + destination.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('wb') as output:
            if source is not None:
                with Path(source).open('rb') as input_file:
                    shutil.copyfileobj(input_file, output, 1024*1024)
            else:
                output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


class DesktopBridge:
    """Only authenticated, bounded actions are exposed to the local web view."""
    def __init__(self, server, save_dialog, close_callback, ready_callback, open_folder=None, choose_workspace=None, scan_folder_dialog=None, remote=None):
        self._server, self._dialog = server, save_dialog
        self._remote = remote
        self._close, self._ready = close_callback, ready_callback
        self._open_folder = open_folder or os.startfile
        self._export_lock = threading.Lock()
        self._choose_workspace = choose_workspace
        self._scan_folder_dialog = scan_folder_dialog
        from scanning import ScanService
        self._scanner = ScanService(lambda:getattr(self._server,'workspace',None))

    def scanner(self, token, action, data=None):
        self._authorize(token)
        if action=='cancel': return self._scanner.cancel()
        if not self._export_lock.acquire(blocking=False):
            raise ValueError('Une numérisation ou un enregistrement est en cours. Patientez.')
        try:
            if action=='status': return self._scanner.status()
            if action=='choose_destination':
                if not self._scan_folder_dialog: raise ValueError('Le choix d’emplacement est indisponible.')
                state=self._scanner.status()
                selected=self._scan_folder_dialog(state['destination'])
                if not selected:return {'cancelled':True}
                return {'cancelled':False,'status':self._scanner.set_destination(selected)}
            if action=='devices': return self._scanner.devices()
            if action=='scan': return self._scanner.scan_page(data)
            if action=='edit' and isinstance(data,dict): return self._scanner.edit(data.get('id'),data.get('action'))
            if action=='save' and isinstance(data,dict): return self._scanner.save(data.get('name'))
            if action=='discard': return self._scanner.discard()
            raise ValueError('Action de numérisation inconnue.')
        finally: self._export_lock.release()

    def _authorize(self, token):
        if not isinstance(token, str) or not hmac.compare_digest(token, self._server.token):
            raise ValueError('Session locale expirée. Relancez Facto.')

    def ready(self, token):
        self._authorize(token)
        self._ready()
        workspace=getattr(self._server,'workspace',None)
        return {'version':VERSION, 'data_directory':str(self._server.store.directory.resolve()),
                'workspace':workspace.status() if workspace else None,'can_choose_workspace':self._choose_workspace is not None,
                'workspace_error':getattr(self._server,'workspace_error',''),'remote_access':self._remote is not None,'admin':False}

    # Accès à distance : réglages modifiables uniquement depuis la fenêtre du PC principal.
    def _remote_access(self, token):
        self._authorize(token)
        if self._remote is None:raise ValueError('L’accès à distance n’est pas disponible dans ce mode.')
        return self._remote

    def remote_status(self, token):
        return self._remote_access(token).status()

    def remote_enable(self, token, enabled):
        return self._remote_access(token).set_enabled(enabled is True)

    def remote_pairing(self, token, action):
        remote=self._remote_access(token)
        if action=='start':return remote.start_pairing()
        if action=='cancel':return remote.cancel_pairing()
        raise ValueError('Action inconnue.')

    def remote_revoke(self, token, device_id):
        return self._remote_access(token).revoke(str(device_id))

    def choose_workspace(self, token):
        self._authorize(token)
        if not self._choose_workspace:raise ValueError('Le choix de dossier n’est pas disponible dans ce mode.')
        if not self._export_lock.acquire(blocking=False):raise ValueError('Un enregistrement est en cours. Patientez avant de changer de dossier.')
        try:return self._choose_workspace()
        finally:self._export_lock.release()

    def open_original(self, token, identifier):
        self._authorize(token)
        path,_,_=self._server.library.file(identifier)
        if path.suffix.lower() not in {'.pdf','.png','.jpg','.jpeg','.txt','.odt','.docx','.xlsx','.csv'}:
            raise ValueError('Ce type de fichier peut être enregistré, mais ne sera pas exécuté par Facto.')
        self._open_folder(str(path))
        return True

    def close_ready(self, token, success):
        self._authorize(token)
        if success is True and self._export_lock.locked():
            raise ValueError('Patientez pendant la numérisation ou l’enregistrement en cours.')
        self._close(success is True)
        return True

    def open_data_folder(self, token):
        self._authorize(token)
        workspace=getattr(self._server,'workspace',None)
        self._open_folder(str(workspace.root if workspace else self._server.store.directory.resolve()))
        return True

    def export(self, token, route, suggested_name):
        self._authorize(token)
        url = urlsplit(str(route))
        if url.scheme or url.netloc or url.fragment:
            raise ValueError('Export local invalide.')
        permitted = {'/api/pdf', '/api/library/file', '/api/csv', '/api/ledger/csv', '/api/backup'}
        if url.path not in permitted:
            raise ValueError('Ce document ne peut pas être exporté.')
        if not self._export_lock.acquire(blocking=False):
            raise ValueError('Un enregistrement est déjà en cours.')
        backup = None
        try:
            filename = safe_filename(suggested_name)
            suffix = Path(filename).suffix.lower()
            filters = {'pdf':'Document PDF (*.pdf)', 'csv':'Tableau CSV (*.csv)', 'zip':'Sauvegarde Facto (*.zip)'}
            chosen = self._dialog(filename, (filters.get(suffix[1:], 'Tous les fichiers (*.*)'),))
            if not chosen:
                return {'cancelled':True}
            destination = Path(chosen)
            if suffix and not destination.suffix:
                destination = destination.with_suffix(suffix)
            if destination.resolve().is_relative_to(self._server.store.directory.resolve()):
                raise ValueError('Choisissez un dossier d’export différent du dossier de données de Facto.')
            params = parse_qs(url.query)
            identifier = params.get('id', [''])[0]
            if url.path == '/api/pdf':
                atomic_write(destination, self._server.store.pdf(identifier))
            elif url.path == '/api/library/file':
                original, _, _ = self._server.library.file(identifier)
                if original.resolve() == destination.resolve():
                    raise ValueError('Choisissez un emplacement différent de l’original conservé par Facto.')
                atomic_write(destination, source=original)
            elif url.path == '/api/backup':
                backup = self._server.library.backup()
                atomic_write(destination, source=backup)
            elif url.path == '/api/ledger/csv':
                atomic_write(destination, self._server.ledger.csv({k:v[0] for k,v in params.items()}))
            else:
                # Reuse the browser endpoint for its CSV escaping and formatting.
                from urllib.request import Request, urlopen
                base = f'http://127.0.0.1:{self._server.server_address[1]}'
                with urlopen(Request(base+'/api/csv', headers={'X-Facto-Token':token}), timeout=20) as response:
                    atomic_write(destination, response.read())
            return {'cancelled':False, 'name':destination.name}
        finally:
            if backup:
                backup.unlink(missing_ok=True)
            self._export_lock.release()


class AdminBridge(DesktopBridge):
    """Pont du PC admin : les fichiers viennent du PC principal, rien n'est stocké en base ici."""
    EXPORTS = {'/api/pdf', '/api/library/file', '/api/csv', '/api/ledger/csv', '/api/backup'}

    def __init__(self, server, save_dialog, close_callback, ready_callback, temp_directory, open_folder=None):
        super().__init__(server, save_dialog, close_callback, ready_callback, open_folder=open_folder)
        self._temp = Path(temp_directory)

    def ready(self, token):
        self._authorize(token)
        self._ready()
        connection=self._server.connection
        return {'version':VERSION,'admin':True,'remote':dict(connection.info),'workspace':None,
                'can_choose_workspace':False,'remote_access':False,'data_directory':''}

    def scanner(self, token, action, data=None):
        self._authorize(token)
        raise ValueError('Le scanner fonctionne uniquement sur le PC principal.')

    def choose_workspace(self, token):
        self._authorize(token)
        raise ValueError('Le dossier se change uniquement sur le PC principal.')

    def open_data_folder(self, token):
        self._authorize(token)
        raise ValueError('Le dossier de documents est sur le PC principal.')

    def _download(self, route):
        from remote import RemoteError
        connection=self._server.connection
        if not connection.configured:raise ValueError('Ce PC n’est connecté à aucun PC principal.')
        try:status,content,_=connection.client.fetch('GET',route,timeout=300)
        except ConnectionError as error:raise ValueError(str(error))
        if status!=200:
            try:message=json.loads(content).get('error')
            except ValueError:message=''
            raise ValueError(message or 'Le PC principal n’a pas pu fournir ce fichier.')
        return content

    def open_original(self, token, identifier):
        self._authorize(token)
        detail=self._server.connection.client.json('GET','/api/library/item?id='+quote(str(identifier),safe=''))
        name=safe_filename(detail.get('name') or detail.get('filename') or 'document')
        if Path(name).suffix.lower() not in {'.pdf','.png','.jpg','.jpeg','.txt','.odt','.docx','.xlsx','.csv'}:
            raise ValueError('Ce type de fichier peut être enregistré, mais ne sera pas exécuté par Facto.')
        content=self._download('/api/library/file?id='+quote(str(identifier),safe=''))
        folder=self._temp/uuid.uuid4().hex;folder.mkdir(parents=True,exist_ok=True)
        destination=folder/name;atomic_write(destination,content)
        self._open_folder(str(destination))
        return True

    def export(self, token, route, suggested_name):
        self._authorize(token)
        url=urlsplit(str(route))
        if url.scheme or url.netloc or url.fragment or url.path not in self.EXPORTS:
            raise ValueError('Ce document ne peut pas être exporté.')
        if not self._export_lock.acquire(blocking=False):
            raise ValueError('Un enregistrement est déjà en cours.')
        try:
            filename=safe_filename(suggested_name);suffix=Path(filename).suffix.lower()
            filters={'pdf':'Document PDF (*.pdf)','csv':'Tableau CSV (*.csv)','zip':'Sauvegarde Facto (*.zip)'}
            chosen=self._dialog(filename,(filters.get(suffix[1:],'Tous les fichiers (*.*)'),))
            if not chosen:return {'cancelled':True}
            destination=Path(chosen)
            if suffix and not destination.suffix:destination=destination.with_suffix(suffix)
            path=url.path+('?'+url.query if url.query else '')
            atomic_write(destination,self._download(path))
            return {'cancelled':False,'name':destination.name}
        finally:self._export_lock.release()


class SingleInstance:
    def __init__(self, directory):
        tag = hashlib.sha256(str(Path(directory).resolve()).casefold().encode()).hexdigest()[:24]
        self._kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self._kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        self._kernel.CreateMutexW.restype = ctypes.c_void_p
        self._kernel.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p]
        self._kernel.CreateEventW.restype = ctypes.c_void_p
        self._kernel.SetEvent.argtypes = [ctypes.c_void_p]
        self._kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        self._kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._mutex = self._kernel.CreateMutexW(None, False, 'Local\\Facto-'+tag)
        self.already_running = ctypes.get_last_error() == 183
        self._event = self._kernel.CreateEventW(None, False, False, 'Local\\Facto-Activate-'+tag)
        self._stop = threading.Event()

    def activate(self):
        self._kernel.SetEvent(self._event)

    def watch(self, callback):
        while not self._stop.is_set():
            if self._kernel.WaitForSingleObject(self._event, 400) == 0:
                callback()

    def close(self):
        self._stop.set()
        self._kernel.CloseHandle(self._event)
        self._kernel.CloseHandle(self._mutex)


class DesktopHost:
    title='Facto · Factures & devis'

    def __init__(self, server, directory, instance, preferences=None, remote=None):
        self.server, self.directory, self.instance = server, directory, instance
        self.window = None
        self.ready = False
        self.allow_close = False
        self.close_pending = False
        self.preferences=preferences
        self.remote=remote
        self.state_path = preferences.directory/'window.json' if preferences else directory/'.desktop'/'window.json'
        self.bridge = self.make_bridge()
        self.watch_stop=threading.Event()
        self.seen_changes=0

    def make_bridge(self):
        return DesktopBridge(self.server, self.save_dialog, self.close_ready, self.page_ready,choose_workspace=self.choose_workspace if self.preferences else None,scan_folder_dialog=self.scan_folder_dialog,remote=self.remote)

    def remote_changes(self):
        """Vrai quand un PC admin a modifié des données depuis le dernier passage."""
        changes=getattr(self.server,'changes',None)
        if not changes:return False
        seq,origin=changes['seq'],changes['origin']
        changed=seq!=self.seen_changes and origin!='local'
        self.seen_changes=seq
        return changed

    def scan_folder_dialog(self, previous):
        import webview
        workspace=getattr(self.server,'workspace',None)
        initial=previous if previous and Path(previous).is_dir() else str(workspace.root if workspace else Path.home()/'Documents')
        selected=self.window.create_file_dialog(webview.FileDialog.FOLDER,directory=initial)
        return (selected[0] if isinstance(selected,(list,tuple)) else selected) if selected else None

    def choose_workspace(self):
        import webview
        from workspace import Workspace
        previous=self.preferences.selected()
        initial=previous if previous and Path(previous).is_dir() else str(Path.home()/'Documents')
        selected=self.window.create_file_dialog(webview.FileDialog.FOLDER,directory=initial)
        if not selected:return {'cancelled':True}
        root=selected[0] if isinstance(selected,(list,tuple)) else selected
        workspace=Workspace(root,excluded=[HOME,RESOURCES])
        apply_company_preset(workspace.store,HOME/PRESET_NAME)
        self.preferences.remember(workspace.root)
        self.server.use_workspace(workspace)
        self.directory=workspace.private
        self.write_state({'export_directory':str(workspace.root)})
        return {'cancelled':False,'workspace':workspace.status()}

    def watch_workspace(self):
        ticks=0
        while not self.watch_stop.wait(4):
            ticks+=1
            if self.remote and ticks%8==0:
                try:self.remote.ensure()
                except Exception:logging.exception('Remote access check failed')
            workspace=getattr(self.server,'workspace',None)
            if not workspace or not self.ready:continue
            try:
                changed=workspace.sync()
                exported=workspace.export_pending_invoices()
                if changed or exported or self.remote_changes():self.window.run_js('if(window.factoDesktop)window.factoDesktop.workspaceChanged();')
            except Exception:
                if workspace.available:
                    workspace.available=False
                    logging.exception('Watched folder is unavailable')

    def save_dialog(self, filename, filters):
        import webview
        last = self.read_state().get('export_directory', '')
        if not last or not Path(last).is_dir():
            workspace=getattr(self.server,'workspace',None)
            last = str(workspace.root if workspace else Path.home()/'Documents')
        selected = self.window.create_file_dialog(webview.FileDialog.SAVE, directory=last, save_filename=filename, file_types=filters)
        if not selected:
            return None
        path = selected[0] if isinstance(selected, (list,tuple)) else selected
        self.write_state({'export_directory':str(Path(path).parent)})
        return path

    def read_state(self):
        try:
            state = json.loads(self.state_path.read_text(encoding='utf-8'))
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def write_state(self, update):
        state = self.read_state()
        state.update(update)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.state_path, json.dumps(state).encode('utf-8'))

    def page_ready(self):
        self.ready = True

    def close_ready(self, success):
        self.close_pending = False
        if success:
            self.allow_close = True
            self.window.destroy()

    def closing(self):
        if self.allow_close or not self.ready:
            try:
                self.write_state({'width':self.window.width, 'height':self.window.height})
            except Exception:
                logging.exception('Window state could not be saved')
            return True
        if not self.close_pending:
            self.close_pending = True
            def request():
                try:
                    self.window.run_js('window.factoDesktop.requestClose();')
                except Exception:
                    self.close_pending = False
                    logging.exception('Close handshake failed')
            threading.Thread(target=request, daemon=True).start()
        return False

    def activate(self):
        try:
            self.window.restore()
            self.window.show()
        except Exception:
            logging.exception('Window activation failed')

    def configure_native(self):
        # Keep the bridge in the local origin; external links use the browser.
        def navigation(sender, event):
            uri = str(event.Uri)
            origin = f'http://127.0.0.1:{self.server.server_address[1]}/'
            if not uri.startswith(origin) and uri != 'about:blank':
                event.Cancel = True
        self.window.native.webview.NavigationStarting += navigation
        self._navigation_handler = navigation

    def run(self):
        import webview
        webview.settings['ALLOW_DOWNLOADS'] = False
        webview.settings['ALLOW_FILE_URLS'] = False
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
        state = self.read_state()
        width = max(940, min(1440, int(state.get('width',1280))))
        height = max(650, min(1000, int(state.get('height',820))))
        self.window = webview.create_window(self.title,
            f'http://127.0.0.1:{self.server.server_address[1]}/', js_api=self.bridge,
            width=width, height=height, min_size=(940,650), background_color='#eaf1ff',
            text_select=True, zoomable=True, localization={
                'global.quitConfirmation':'Fermer Facto ?', 'global.ok':'OK', 'global.cancel':'Annuler',
                'global.saveFile':'Enregistrer le document', 'global.save':'Enregistrer',
                'global.allFiles':'Tous les fichiers'})
        self.window.events.closing += self.closing
        self.window.events.before_show += self.configure_native
        threading.Thread(target=self.instance.watch, args=(self.activate,), daemon=True).start()
        threading.Thread(target=self.watch_workspace,daemon=True).start()
        cache = (self.preferences.directory if self.preferences else self.directory/'.desktop')/'webview'
        cache.mkdir(parents=True,exist_ok=True)
        webview.start(gui='edgechromium', debug=False, private_mode=False,
                      storage_path=str(cache), icon=str(RESOURCES/'assets'/'facto.ico'))
        self.watch_stop.set()


class AdminHost(DesktopHost):
    """Fenêtre du PC admin : affiche le Facto du PC principal à travers le relais local."""
    title='Facto · Admin'

    def __init__(self, proxy, directory, instance):
        self.temp_directory=Path(directory)/'fichiers-ouverts'
        super().__init__(proxy, directory, instance)

    def make_bridge(self):
        return AdminBridge(self.server, self.save_dialog, self.close_ready, self.page_ready, self.temp_directory)

    def save_dialog(self, filename, filters):
        import webview
        last=self.read_state().get('export_directory','')
        if not last or not Path(last).is_dir():last=str(Path.home()/'Documents')
        selected=self.window.create_file_dialog(webview.FileDialog.SAVE,directory=last,save_filename=filename,file_types=filters)
        if not selected:return None
        path=selected[0] if isinstance(selected,(list,tuple)) else selected
        self.write_state({'export_directory':str(Path(path).parent)})
        return path

    def watch_workspace(self):
        from remote import RemoteError
        last=None
        while not self.watch_stop.wait(4):
            connection=self.server.connection
            if not self.ready or not connection.configured:continue
            try:changes=connection.client.json('GET','/api/changes',timeout=6)
            except (ConnectionError,RemoteError):continue
            mine='remote:'+connection.client.device_id
            if last is not None and changes.get('seq')!=last and changes.get('origin')!=mine:
                try:self.window.run_js('if(window.factoDesktop)window.factoDesktop.workspaceChanged();')
                except Exception:logging.exception('Admin refresh failed')
            last=changes.get('seq')

    def run(self):
        try:super().run()
        finally:shutil.rmtree(self.temp_directory,ignore_errors=True)


def run_admin(profile):
    from remote import AdminConnection, AdminProxy
    directory=(profile/'admin').resolve();directory.mkdir(parents=True,exist_ok=True)
    logs=directory/'logs';logs.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(logs/'facto-admin.log',maxBytes=1_000_000,backupCount=3,encoding='utf-8')])
    if sys.stderr is None:sys.stderr=(logs/'console.log').open('a',encoding='utf-8')
    if sys.stdout is None:sys.stdout=sys.stderr
    instance=proxy=None
    try:
        instance=SingleInstance(directory)
        if instance.already_running:
            instance.activate();return 0
        proxy=AdminProxy(('127.0.0.1',0),AdminConnection(directory))
        threading.Thread(target=proxy.serve_forever,daemon=True).start()
        AdminHost(proxy,directory,instance).run()
        return 0
    except Exception as error:
        logging.exception('Facto admin startup failed')
        ctypes.windll.user32.MessageBoxW(None,'Facto admin n’a pas pu démarrer.\n\n'+str(error)+'\n\nLe journal se trouve dans :\n'+str(logs),'Facto',0x10)
        return 1
    finally:
        if proxy:proxy.shutdown();proxy.server_close()
        if instance:instance.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--profile-dir', type=Path)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--admin', action='store_true', help='Piloter à distance le Facto du PC principal')
    parser.add_argument('--remote-bind', help=argparse.SUPPRESS)
    parser.add_argument('--remote-port', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    from workspace import Workspace, WorkspacePreferences
    profile=(args.profile_dir or Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'Facto').resolve()
    if args.admin:
        return run_admin(profile)
    preferences=None if args.data_dir else WorkspacePreferences(profile)
    workspace=None;workspace_error=''
    if preferences and preferences.selected():
        try:
            candidate=Workspace(preferences.selected(),excluded=[HOME,RESOURCES])
            apply_company_preset(candidate.store,HOME/PRESET_NAME)
            workspace=candidate
        except Exception as error:workspace_error='Le dossier mémorisé est indisponible. Reconnectez-le ou choisissez un autre dossier.'
    directory = (args.data_dir or (workspace.private if workspace else profile/'initial')).resolve()
    directory.mkdir(parents=True,exist_ok=True)
    logs = profile/'logs' if preferences else directory/'.desktop'/'logs'
    logs.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(logs/'facto.log',maxBytes=1_000_000,backupCount=3,encoding='utf-8')])
    if sys.stderr is None:
        sys.stderr = (logs/'console.log').open('a',encoding='utf-8')
    if sys.stdout is None:
        sys.stdout = sys.stderr
    instance = None
    server = None
    try:
        if os.name != 'nt':
            raise ValueError('Cette version de Facto est conçue pour Windows.')
        if args.check:
            store = Store(directory)
            with store.db() as db:
                integrity = db.execute('PRAGMA integrity_check').fetchone()[0]
                counts = {t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('documents','clients','projects')}
            result = {'application':'Facto', 'version':VERSION, 'integrity':integrity, 'data_directory':str(directory), 'counts':counts, 'frozen':bool(getattr(sys,'frozen',False))}
            if args.report:
                args.report.write_text(json.dumps(result,indent=2),encoding='utf-8')
            return 0 if integrity=='ok' else 1
        instance = SingleInstance(profile if preferences else directory)
        if instance.already_running:
            instance.activate()
            return 0
        server = Server(('127.0.0.1',0), Store(directory))
        server.desktop = True
        server.workspace_pending = preferences is not None and workspace is None
        server.workspace_error = workspace_error
        if workspace:server.use_workspace(workspace)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        remote=None
        if preferences:
            from remote import REMOTE_PORT, RemoteAccess
            remote=RemoteAccess(profile,port=args.remote_port or REMOTE_PORT,
                                bind_hosts=[args.remote_bind] if args.remote_bind else None,version=VERSION)
            remote.attach(server)
        host = DesktopHost(server,directory,instance,preferences,remote=remote)
        try:host.run()
        finally:
            if remote:remote.close()
        return 0
    except Exception as error:
        logging.exception('Facto desktop startup failed')
        if args.report:
            args.report.write_text(json.dumps({'error':str(error)}),encoding='utf-8')
        if not args.check:
            ctypes.windll.user32.MessageBoxW(None,
                'Facto n’a pas pu démarrer.\n\n'+str(error)+'\n\nLe journal se trouve dans :\n'+str(logs), 'Facto', 0x10)
        return 1
    finally:
        if server:
            server.shutdown()
            server.server_close()
        if instance:
            instance.close()


if __name__ == '__main__':
    raise SystemExit(main())
