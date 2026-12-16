"""Local Windows scanning, recoverable pages, and atomic publication of one PDF."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime
import io
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid

from PIL import Image, ImageOps
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader


ERRORS = {
    '80210002': 'Du papier est coincé dans le chargeur. Retirez-le puis réessayez.',
    '80210003': 'Le chargeur est vide. Ajoutez une feuille ou choisissez la vitre.',
    '80210005': 'Le scanner est hors ligne. Vérifiez son alimentation et son câble.',
    '80210006': 'Le scanner est occupé. Fermez les autres logiciels de numérisation puis réessayez.',
    '80210007': 'Le scanner chauffe encore. Patientez quelques instants puis réessayez.',
    '8021000A': 'La connexion au scanner a été interrompue. Vérifiez le câble puis réessayez.',
    '8021000D': 'Le scanner est utilisé par une autre application. Fermez-la puis réessayez.',
    '80210015': 'Aucun scanner détecté. Allumez-le et vérifiez son branchement et son pilote Windows.',
    '80210016': 'Un capot du scanner est ouvert. Fermez-le puis réessayez.',
    '80070005': 'Windows refuse l’accès au scanner. Vérifiez son pilote et les autorisations de votre compte.',
    '80070422': 'Le service de numérisation Windows (WIA) est désactivé.',
}


class ScanCancelled(ValueError):
    pass


class WiaBackend:
    """COM lives in a disposable STA process, never on the WebView/UI thread."""
    def __init__(self):
        self._lock = threading.Lock()
        self._process_lock = threading.Lock()
        self._process = None
        self._cancelled = threading.Event()

    def cancel(self):
        with self._process_lock:
            self._cancelled.set()
            if self._process and self._process.poll() is None:
                self._process.terminate()

    def _run(self, folder, request):
        if os.name != 'nt':
            raise ValueError('La numérisation est disponible dans Facto pour Windows.')
        if not self._lock.acquire(blocking=False):
            raise ValueError('Le scanner est déjà utilisé par Facto.')
        try:
            self._cancelled.clear()
            script = (Path(__file__).resolve().parent/'native'/'scan-wia.ps1').read_text(encoding='utf8')
            with tempfile.TemporaryDirectory(prefix='job-', dir=folder) as temporary:
                request_path = Path(temporary)/'request.json'
                response_path = Path(temporary)/'response.json'
                request_path.write_text(json.dumps(request, ensure_ascii=False), encoding='utf8')
                environment = os.environ.copy()
                environment.update(FACTO_SCAN_REQUEST=str(request_path), FACTO_SCAN_RESPONSE=str(response_path))
                powershell = Path(os.environ.get('SystemRoot', r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
                with self._process_lock:
                    if self._cancelled.is_set():
                        raise ScanCancelled('Numérisation arrêtée. Les pages précédentes sont conservées.')
                    self._process = subprocess.Popen(
                        [str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-STA', '-Command', script],
                        env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                    process = self._process
                try:
                    process.wait(timeout=180 if request['action']=='scan' else 35)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait()
                    raise ValueError('Le scanner ne répond plus. Vérifiez son branchement puis réessayez.')
                finally:
                    with self._process_lock:
                        self._process = None
                if self._cancelled.is_set():
                    raise ScanCancelled('Numérisation arrêtée. Les pages précédentes sont conservées.')
                try:
                    result = json.loads(response_path.read_text(encoding='utf-8-sig'))
                except (OSError, ValueError) as error:
                    raise ValueError('Windows n’a pas pu communiquer avec le scanner. Vérifiez le pilote WIA de votre imprimante.') from error
                if not result.get('ok'):
                    code = str(result.get('code', '')).upper().removeprefix('0X')
                    logging.warning('WIA failed: %s %s', code, result.get('error', ''))
                    raise ValueError(ERRORS.get(code, result.get('message') or 'La numérisation a échoué. Vérifiez le scanner et son pilote Windows, puis réessayez.'))
                return result
        finally:
            self._lock.release()

    def devices(self, folder):
        return self._run(folder, {'action':'devices'}).get('devices', [])

    def scan(self, folder, destination, options):
        return self._run(folder, {'action':'scan', 'destination':str(destination), **options})


def pdf_name(value):
    name = str(value or '').strip()
    if name.lower().endswith('.pdf'): name = name[:-4]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', name).strip(' .')[:140].rstrip(' .')
    if not name: name = 'Document scanné '+datetime.now().strftime('%Y-%m-%d %Hh%M')
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL', *('COM'+str(i) for i in range(1,10)), *('LPT'+str(i) for i in range(1,10))}:
        name = 'Scan - '+name
    return name


class ScanService:
    MAX_PAGES = 100

    def __init__(self, workspace, backend=None):
        self.workspace = workspace
        self.backend = backend or WiaBackend()
        self._operation = threading.Lock()

    def destination(self, workspace):
        with workspace.store.db() as db:
            row=db.execute("SELECT value FROM settings WHERE key='scan_destination'").fetchone()
        return row['value'] if row else ''

    def _destination_path(self, workspace, root, relative):
        base=Path(root)
        if not base.is_absolute() or not base.is_dir():
            raise ValueError('Le dossier d’enregistrement est indisponible. Choisissez un autre emplacement.')
        if not isinstance(relative,str) or '\\' in relative or Path(relative).is_absolute() or Path(relative).drive or '..' in Path(relative).parts:
            raise ValueError('Emplacement de numérisation invalide.')
        target=base/relative
        for part in (target,*target.parents):
            if part.name.casefold()=='.facto' or part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction()):
                raise ValueError('Choisissez un dossier ordinaire, hors du dossier interne .facto.')
        if not target.resolve().is_relative_to(base.resolve()):
            raise ValueError('Emplacement de numérisation invalide.')
        return target

    def set_destination(self, root):
        with self.operation():
            workspace,folder=self.folder()
            session=self._load(folder)
            path=self._destination_path(workspace,str(root),'')
            if session.pop('publishing',None):
                self._write(folder,session)
            with workspace.store.db() as db:
                db.execute("INSERT INTO settings VALUES ('scan_destination',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(path),))
            return self._status(workspace,folder,session)

    @contextmanager
    def operation(self):
        if not self._operation.acquire(blocking=False):
            raise ValueError('Une numérisation ou un enregistrement est déjà en cours.')
        try: yield
        finally: self._operation.release()

    def folder(self):
        workspace = self.workspace()
        if not workspace:
            raise ValueError('Choisissez d’abord le dossier de documents à utiliser avec Facto.')
        folder = workspace.private/'scans'
        if folder.is_symlink() or (hasattr(folder, 'is_junction') and folder.is_junction()):
            raise ValueError('Le dossier des pages scannées ne doit pas être un lien.')
        folder.mkdir(exist_ok=True)
        return workspace, folder

    def _page_path(self, folder, identifier):
        if not re.fullmatch(r'[0-9a-f]{32}', str(identifier)):
            raise ValueError('Page de numérisation invalide.')
        path = folder/(identifier+'.jpg')
        if path.is_symlink(): raise ValueError('Page de numérisation invalide.')
        return path

    def _load(self, folder):
        path = folder/'session.json'
        if not path.exists(): return {'pages':[], 'options':{}}
        if path.is_symlink(): raise ValueError('Session de numérisation invalide.')
        try:
            session = json.loads(path.read_text(encoding='utf8'))
            if not isinstance(session.get('pages'), list) or len(session['pages'])>self.MAX_PAGES: raise ValueError()
            for page in session['pages']:
                self._page_path(folder, page['id'])
                if page['rotation'] not in (0,90,180,270) or not 50<=page['dpi']<=1200: raise ValueError()
            pending=session.get('publishing')
            if pending:
                workspace=self.workspace()
                if pending.get('destination_root'):
                    if pending['destination_root']!=self.destination(workspace):
                        raise ValueError('Le dossier de publication ne correspond plus au dossier choisi.')
                    if not Path(pending['destination_root']).is_dir():
                        return session
                    destination=self._destination_path(workspace,pending['destination_root'],pending['relative'])
                else:
                    destination=workspace.path(pending.get('relative',pending['name']))
                if destination.is_file() and hashlib.sha256(destination.read_bytes()).hexdigest()==pending['sha256']:
                    saved={key:pending[key] for key in ('name','pages')};saved['path']=str(destination)
                    self._finish_save(workspace,folder,session,saved)
                    return {'pages':[],'options':session.get('options',{}),'saved':saved}
            return session
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError('Le document scanné en cours est illisible. Ses images restent conservées dans .facto/scans.') from error

    def _write(self, folder, session):
        temporary = folder/('session-'+uuid.uuid4().hex+'.tmp')
        try:
            with temporary.open('x', encoding='utf8') as stream:
                json.dump(session, stream, ensure_ascii=False); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, folder/'session.json')
        finally:
            temporary.unlink(missing_ok=True)

    def _status(self, workspace, folder, session):
        pages = []
        for page in session['pages']:
            with Image.open(self._page_path(folder,page['id'])) as image:
                image = image.rotate(-page['rotation'], expand=True)
                image.thumbnail((720,900))
                buffer = io.BytesIO(); image.save(buffer, format='JPEG', quality=75)
            pages.append({'id':page['id'], 'rotation':page['rotation'],
                          'preview':'data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')})
        destination=self.destination(workspace)
        return {'pages':pages, 'options':session.get('options',{}), 'destination':destination,
                'destination_configured':bool(destination),
                'folder_name':workspace.root.name, 'saved':session.get('saved')}

    def status(self):
        with self.operation():
            workspace, folder = self.folder()
            return self._status(workspace,folder,self._load(folder))

    def devices(self):
        with self.operation():
            _, folder = self.folder()
            return {'devices':self.backend.devices(folder)}

    def scan_page(self, options):
        if not isinstance(options,dict): raise ValueError('Réglages de numérisation invalides.')
        options = {key:options.get(key) for key in ('device_id','source','dpi','color')}
        if not isinstance(options['device_id'],str) or not 1<=len(options['device_id'])<=2000:
            raise ValueError('Choisissez un scanner.')
        if options['source'] not in ('flatbed','feeder') or options['dpi'] not in (150,300,600) or options['color'] not in ('color','gray'):
            raise ValueError('Réglages de numérisation invalides.')
        with self.operation():
            workspace, folder = self.folder(); session = self._load(folder)
            if session.get('saved'): session = {'pages':[], 'options':options}
            if len(session['pages'])>=self.MAX_PAGES:
                raise ValueError('Ce document contient déjà 100 pages. Enregistrez-le avant de commencer un autre PDF.')
            identifier = uuid.uuid4().hex
            raw = folder/(identifier+'.raw'); image_path = self._page_path(folder,identifier)
            try:
                result = self.backend.scan(folder,raw,options)
                with Image.open(raw) as image:
                    image = ImageOps.exif_transpose(image)
                    image = image.convert('RGB' if options['color']=='color' else 'L')
                    image.save(image_path, format='JPEG', quality=95, dpi=(result.get('dpi_x',options['dpi']),result.get('dpi_y',options['dpi'])))
                dpi = float(result.get('dpi_x') or options['dpi'])
                dpi_y = float(result.get('dpi_y') or dpi)
                if not 50<=dpi<=1200 or not 50<=dpi_y<=1200: raise ValueError('Résolution renvoyée par le scanner invalide.')
                session['pages'].append({'id':identifier,'rotation':0,'dpi':dpi,'dpi_y':dpi_y})
                session['options'] = options
                self._write(folder,session)
            except Exception:
                image_path.unlink(missing_ok=True)
                raise
            finally:
                raw.unlink(missing_ok=True)
            return self._status(workspace,folder,session)

    def edit(self, identifier, action):
        with self.operation():
            workspace, folder = self.folder(); session = self._load(folder)
            pages = session['pages']
            index = next((i for i,p in enumerate(pages) if p['id']==identifier),None)
            if index is None: raise ValueError('Cette page n’existe plus.')
            if action=='rotate': pages[index]['rotation']=(pages[index]['rotation']+90)%360
            elif action in ('up','down'):
                other=index+(-1 if action=='up' else 1)
                if 0<=other<len(pages): pages[index],pages[other]=pages[other],pages[index]
            elif action=='remove': pages.pop(index)
            else: raise ValueError('Action de numérisation inconnue.')
            self._write(folder,session)
            if action=='remove': self._page_path(folder,identifier).unlink(missing_ok=True)
            return self._status(workspace,folder,session)

    @staticmethod
    def _publish(temporary,destination):
        # Stage beside the final file so a chosen folder on another drive works too.
        staged=None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent,prefix='.facto-scan-',suffix='.tmp',delete=False) as output:
                staged=Path(output.name)
                with temporary.open('rb') as source:shutil.copyfileobj(source,output)
                output.flush();os.fsync(output.fileno())
            if os.name=='nt':os.rename(staged,destination)
            else:os.link(staged,destination)
        finally:
            if staged:staged.unlink(missing_ok=True)

    def save(self, name):
        with self.operation():
            workspace, folder = self.folder(); session = self._load(folder)
            if session.get('saved'): return session['saved']
            if not session['pages']: raise ValueError('Scannez au moins une page avant d’enregistrer le PDF.')
            destination_root=self.destination(workspace)
            if not destination_root:
                raise ValueError('Choisissez où enregistrer les documents scannés.')
            self._destination_path(workspace,destination_root,'')
            number = str(name or '').strip()
            if not re.fullmatch(r'[0-9]{1,100}', number):
                raise ValueError('Saisissez le numéro du document (uniquement des chiffres).')
            stem = 'client-exemple'+number
            temporary = folder/('pdf-'+uuid.uuid4().hex+'.tmp')
            try:
                pdf = canvas.Canvas(str(temporary), pageCompression=1)
                pdf.setTitle(stem); pdf.setCreator('Facto - Numérisation')
                for page in session['pages']:
                    with Image.open(self._page_path(folder,page['id'])) as image:
                        width,height=image.width*72/page['dpi'],image.height*72/page.get('dpi_y',page['dpi'])
                        if page['rotation'] in (90,270): width,height=height,width
                        image=image.rotate(-page['rotation'],expand=True)
                        buffer=io.BytesIO(); image.save(buffer,format='JPEG',quality=95)
                        pdf.setPageSize((width,height))
                        pdf.drawImage(ImageReader(buffer),0,0,width=width,height=height)
                        pdf.showPage()
                pdf.save()
                with temporary.open('r+b') as stream: os.fsync(stream.fileno())
                sha=hashlib.sha256(temporary.read_bytes()).hexdigest()
                with workspace.lock:
                    for index in range(1000):
                        directory=stem+(f' ({index+1})' if index else '')
                        target_folder=self._destination_path(workspace,destination_root,directory)
                        if target_folder.exists() and not target_folder.is_dir(): continue
                        target_folder.mkdir(exist_ok=True)
                        filename=directory+'.pdf'
                        relative=directory+'/'+filename
                        destination=self._destination_path(workspace,destination_root,relative)
                        if destination.exists(): continue
                        session['publishing']={'name':filename,'relative':relative,'destination_root':destination_root,'sha256':sha,'pages':len(session['pages'])}
                        self._write(folder,session)
                        try: self._publish(temporary,destination); break
                        except FileExistsError: continue
                    else: raise ValueError('Ce nom est déjà trop utilisé. Choisissez un autre nom de document.')
                    saved={'name':filename,'path':str(destination),'pages':len(session['pages'])}
                    self._finish_save(workspace,folder,session,saved)
                return saved
            finally:
                temporary.unlink(missing_ok=True)

    def _finish_save(self,workspace,folder,session,saved):
        # Publication intent lets a retry recover a PDF even if this write failed.
        old_pages=session['pages']
        self._write(folder,{'pages':[],'options':session.get('options',{}),'saved':saved})
        try: workspace.sync(force=True)
        except (OSError,ValueError): logging.exception('Scanned PDF saved; indexing will retry')
        for page in old_pages:
            try: self._page_path(folder,page['id']).unlink(missing_ok=True)
            except OSError: logging.exception('Could not clean up a saved scan page')

    def discard(self):
        with self.operation():
            workspace, folder = self.folder(); session=self._load(folder)
            self._write(folder,{'pages':[], 'options':session.get('options',{})})
            for page in session['pages']:
                self._page_path(folder,page['id']).unlink(missing_ok=True)
            return self._status(workspace,folder,self._load(folder))

    def cancel(self):
        self.backend.cancel()
        return True
