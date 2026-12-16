"""A selected Windows folder, indexed in place without importing its bytes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import logging
from pathlib import Path, PurePosixPath
import shutil
import threading
import time
import uuid
import zipfile

from core import Store, now
from document_names import invoice_export_filename
from explorer import Explorer, item_name
from library import Library, search_key
from trash import Trash

EXTERNAL_BATCH = 'workspace-external'


class WorkspacePreferences:
    def __init__(self, directory):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.path=self.directory/'preferences.json'

    def selected(self):
        try:
            value=json.loads(self.path.read_text(encoding='utf8'))
            return str(value.get('selected_folder') or '')
        except (OSError,ValueError,AttributeError):return ''

    def remember(self, root):
        value={'selected_folder':str(Path(root).resolve())}
        temporary=self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
        os.replace(temporary,self.path)


def file_hash(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            result.update(chunk)
    return result.hexdigest()


class Workspace:
    def __init__(self, root, excluded=()):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir() or self.root == Path(self.root.anchor):
            raise ValueError('Choisissez un dossier de documents, plutôt que la racine du disque.')
        self.private = self.root/'.facto'
        if self.private.is_symlink() or (hasattr(self.private,'is_junction') and self.private.is_junction()):
            raise ValueError('Le dossier interne .facto ne doit pas être un lien.')
        self.excluded = [Path(p).resolve() for p in excluded]
        self.lock = threading.RLock()
        self.revision = 0
        self.last_scan = 0
        self.available = True
        self.skipped = 0
        self.last_export_attempt = 0
        if any(self.root == path or self.root.is_relative_to(path) for path in self.excluded):
            raise ValueError('Choisissez un dossier de documents distinct du dossier de l’application.')
        self.private.mkdir(exist_ok=True)
        if os.name == 'nt':
            import ctypes
            attributes = ctypes.windll.kernel32.GetFileAttributesW(str(self.private))
            if attributes != -1:
                ctypes.windll.kernel32.SetFileAttributesW(str(self.private), attributes | 2)
        probe = self.private/('.write-'+uuid.uuid4().hex)
        try:
            probe.write_bytes(b'');probe.unlink()
        except OSError as error:
            raise ValueError('Facto doit pouvoir enregistrer ses informations dans ce dossier.') from error
        self.store = Store(self.private)
        self.store.workspace = self
        with self.store.db() as db:
            # Each physical file has its own identity, including identical copies.
            db.executescript('''CREATE TABLE IF NOT EXISTS archive_files(
                id TEXT PRIMARY KEY,sha256 TEXT NOT NULL,path TEXT NOT NULL,name TEXT NOT NULL,
                title TEXT NOT NULL,category TEXT NOT NULL,year TEXT NOT NULL DEFAULT '',
                client_name TEXT NOT NULL DEFAULT '',number TEXT NOT NULL DEFAULT '',date TEXT NOT NULL DEFAULT '',
                search TEXT NOT NULL DEFAULT '',data TEXT NOT NULL,ledger_id TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS workspace_files(relative TEXT PRIMARY KEY,entry_id TEXT NOT NULL,
                    file_id TEXT NOT NULL,size INTEGER NOT NULL,mtime INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS workspace_folders(relative TEXT PRIMARY KEY,id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS invoice_exports(document_id TEXT PRIMARY KEY,relative TEXT NOT NULL,
                    sha256 TEXT NOT NULL,status TEXT NOT NULL,error TEXT NOT NULL,updated TEXT NOT NULL);''')
            db.execute("INSERT OR REPLACE INTO settings VALUES ('document_source',?)",(json.dumps({'name':self.root.name,'path':str(self.root),'linked':True}),))
        Library(self.store)
        Explorer(self.store)
        self.sync(force=True)

    def path(self, relative):
        if not isinstance(relative,str) or '\\' in relative or Path(relative).drive:
            raise ValueError('Emplacement hors du dossier suivi.')
        value=PurePosixPath(relative)
        if value.is_absolute() or '..' in value.parts or not value.parts or value.parts[0].casefold()=='.facto':
            raise ValueError('Emplacement hors du dossier suivi.')
        raw=self.root.joinpath(*value.parts)
        # Never traverse links or junctions, including links created after indexing.
        at=raw
        while at != self.root:
            if at.is_symlink() or (hasattr(at,'is_junction') and at.is_junction()):
                raise ValueError('Les liens vers d’autres emplacements ne sont pas suivis.')
            at=at.parent
        resolved=raw.resolve()
        if not resolved.is_relative_to(self.root) or resolved.is_relative_to(self.private):
            raise ValueError('Emplacement hors du dossier suivi.')
        return resolved

    def walk(self):
        directories=[''];files={};skipped=0
        if not self.root.is_dir():
            self.available=False
            raise ValueError('Le dossier suivi est indisponible. Reconnectez-le ou choisissez un autre dossier.')
        for parent,names,filenames in os.walk(self.root,followlinks=False):
            base=Path(parent)
            allowed=[]
            for name in names:
                path=base/name
                if name.casefold()=='.facto' or path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):continue
                if any(path.resolve()==excluded for excluded in self.excluded):continue
                allowed.append(name)
                directories.append(path.relative_to(self.root).as_posix())
                if len(directories)>10000:
                    raise ValueError('Ce dossier est très volumineux. Choisissez un sous-dossier contenant vos documents.')
            names[:]=allowed
            for name in filenames:
                if name.startswith('~$'):continue
                path=base/name
                if path.is_symlink():continue
                try:
                    stat=path.stat()
                    if not path.is_file():continue
                    files[path.relative_to(self.root).as_posix()]=(stat.st_size,stat.st_mtime_ns)
                except OSError:skipped+=1
                if len(files)>50000 or len(directories)>10000:
                    raise ValueError('Ce dossier est très volumineux. Choisissez un sous-dossier contenant vos documents.')
        self.available=True;self.skipped=skipped
        return directories,files

    def sync(self, force=False):
        with self.lock:
            if not force and time.monotonic()-self.last_scan<2:return False
            directories,files=self.walk();changed=False
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                folders={r['relative']:r['id'] for r in db.execute('SELECT * FROM workspace_folders')}
                known={r['relative']:dict(r) for r in db.execute('SELECT * FROM workspace_files')}
                folder_ids={'':'root'}
                for relative in directories:
                    if not relative:continue
                    identifier=folders.get(relative)
                    if not identifier:
                        old=db.execute("SELECT id FROM document_folders WHERE source_path=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='folder')",(relative,)).fetchone()
                        identifier=old['id'] if old else uuid.uuid4().hex
                        parent=PurePosixPath(relative).parent.as_posix();parent='' if parent=='.' else parent
                        db.execute('INSERT OR REPLACE INTO document_folders VALUES (?,?,?,?,?)',(identifier,folder_ids[parent],PurePosixPath(relative).name,relative,now()))
                        db.execute('INSERT INTO workspace_folders VALUES (?,?)',(relative,identifier));changed=True
                    folder_ids[relative]=identifier
                for relative,(size,mtime) in files.items():
                    previous=known.get(relative)
                    if previous and previous['size']==size and previous['mtime']==mtime:continue
                    path=self.path(relative)
                    try:sha=file_hash(path)
                    except OSError:self.skipped+=1;continue
                    if previous:
                        file_id,entry_id=previous['file_id'],previous['entry_id']
                    else:
                        old=db.execute("SELECT id,file_id FROM document_entries WHERE source_path=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='entry')",(relative,)).fetchone()
                        entry_id=old['id'] if old else uuid.uuid4().hex
                        file_id=old['file_id'] if old else uuid.uuid4().hex
                    name=PurePosixPath(relative).name;parent=PurePosixPath(relative).parent.as_posix();parent='' if parent=='.' else parent
                    data={'workspace':True,'bytes':size,'extension':path.suffix.lower(),'sources':[relative],'own':{},'has_text':False}
                    db.execute('INSERT OR REPLACE INTO archive_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(file_id,sha,relative,name,name,'technical','','','','',search_key(relative),json.dumps(data),''))
                    db.execute('INSERT OR REPLACE INTO document_entries VALUES (?,?,?,?,?,?)',(entry_id,folder_ids[parent],file_id,name,relative,now()))
                    db.execute('INSERT OR REPLACE INTO workspace_files VALUES (?,?,?,?,?)',(relative,entry_id,file_id,size,mtime))
                    db.execute("DELETE FROM trash_items WHERE batch_id=? AND ((kind='entry' AND entity_id=?) OR (kind='archive' AND entity_id=?))",(EXTERNAL_BATCH,entry_id,file_id))
                    changed=True
                for relative,row in known.items():
                    if relative in files:continue
                    for kind,identifier in [('entry',row['entry_id']),('archive',row['file_id'])]:
                        db.execute('INSERT OR IGNORE INTO trash_items VALUES (?,?,?,?,?)',(kind,identifier,EXTERNAL_BATCH,'',now()))
                    db.execute('DELETE FROM workspace_files WHERE relative=?',(relative,));changed=True
                for relative,identifier in folders.items():
                    if relative in folder_ids:continue
                    db.execute('INSERT OR IGNORE INTO trash_items VALUES (?,?,?,?,?)',('folder',identifier,EXTERNAL_BATCH,'',now()))
                    db.execute('DELETE FROM workspace_folders WHERE relative=?',(relative,));changed=True
            self.last_scan=time.monotonic()
            if changed:self.revision+=1
            return changed

    def invoice_file_status(self, identifier):
        with self.store.db() as db:
            active=db.execute("SELECT 1 FROM documents WHERE id=? AND type='invoice' AND state='issued' AND demo=0 AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')",(identifier,)).fetchone()
            row=db.execute('SELECT * FROM invoice_exports WHERE document_id=?',(identifier,)).fetchone()
        if not active:return {'enabled':False}
        if not row:return {'enabled':True,'status':'pending','name':'','error':''}
        return {'enabled':True,'status':row['status'],'name':row['relative'],'error':row['error']}

    @staticmethod
    def _publish_invoice(temporary, destination):
        # Windows rename is atomic and refuses to replace an existing file.
        if os.name=='nt':os.rename(temporary,destination)
        else:os.link(temporary,destination)

    def export_invoice(self, identifier, force=False):
        with self.lock:
            status=self.invoice_file_status(identifier)
            if not status['enabled']:raise ValueError('Choisissez une facture validée et active.')
            if status['status']=='saved' and not force:return status
            document=self.store.get(identifier)
            pdf=self.store.pdf(identifier);sha=hashlib.sha256(pdf).hexdigest()
            temporary=None
            try:
                self.sync(force=True)
                with self.store.db() as db:
                    candidates=[r['path'] for r in db.execute("SELECT path FROM archive_files WHERE sha256=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')",(sha,))]
                relative=''
                for candidate in candidates:
                    try:
                        path=self.path(candidate)
                        if path.suffix.lower()=='.pdf' and path.is_file() and file_hash(path)==sha:
                            relative=candidate;break
                    except (OSError,ValueError):continue
                if not relative:
                    reference=document['data'].get('work_reference') or document['data'].get('title') or ''
                    export_name=invoice_export_filename(document['data'])
                    name=export_name[:-4] if export_name else 'Facture '+document['number']+(' - '+reference if reference else '')
                    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','-',name).strip(' .')[:230 if export_name else 160].rstrip(' .')
                    temporary=self.private/('.invoice-'+uuid.uuid4().hex+'.tmp')
                    with temporary.open('xb') as stream:
                        stream.write(pdf);stream.flush();os.fsync(stream.fileno())
                    for index in range(1000):
                        relative=name+(' ('+str(index+1)+')' if index else '')+'.pdf'
                        destination=self.root/relative
                        if destination.exists() or destination.is_symlink():continue
                        try:self._publish_invoice(temporary,destination)
                        except FileExistsError:continue
                        break
                    else:raise ValueError('Trop de fichiers portent déjà ce nom dans ce dossier.')
                with self.store.db() as db:
                    db.execute('INSERT OR REPLACE INTO invoice_exports VALUES (?,?,?,?,?,?)',(identifier,relative,sha,'saved','',now()))
                self.sync(force=True)
            except (OSError,ValueError):
                logging.exception('Automatic invoice PDF export failed: %s',identifier)
                message='Le PDF n’a pas pu être enregistré dans le dossier choisi. Vérifiez que ce dossier est accessible.'
                with self.store.db() as db:
                    db.execute('INSERT OR REPLACE INTO invoice_exports VALUES (?,?,?,?,?,?)',(identifier,'',sha,'error',message,now()))
            finally:
                if temporary:
                    try:temporary.unlink(missing_ok=True)
                    except OSError:logging.exception('Temporary invoice file could not be removed')
            return self.invoice_file_status(identifier)

    def export_pending_invoices(self, force=False):
        with self.lock:
            if not force and time.monotonic()-self.last_export_attempt<30:return 0
            self.last_export_attempt=time.monotonic()
            with self.store.db() as db:
                identifiers=[r['id'] for r in db.execute("SELECT id FROM documents WHERE type='invoice' AND state='issued' AND demo=0 AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document') AND id NOT IN (SELECT document_id FROM invoice_exports WHERE status='saved')")]
            return sum(self.export_invoice(identifier)['status']=='saved' for identifier in identifiers)

    def original(self, file_id):
        with self.store.db() as db:
            row=db.execute("SELECT path FROM archive_files WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive')",(file_id,)).fetchone()
        if not row:raise ValueError('Ce fichier n’est plus disponible.')
        path=self.path(row['path'])
        if not path.is_file():raise ValueError('Ce fichier a été déplacé ou supprimé dans Windows. Actualisez le dossier.')
        return path

    def status(self):
        return {'path':str(self.root),'name':self.root.name,'available':self.root.is_dir(),'revision':self.revision,'skipped':self.skipped}

    def backup(self):
        with self.lock:
            self.sync(force=True)
            suffix=uuid.uuid4().hex;snapshot=self.private/('.backup-'+suffix+'.sqlite3');output=self.private/('.backup-'+suffix+'.zip')
            try:
                snapshot.write_bytes(self.store.backup())
                _,files=self.walk()
                with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as archive:
                    archive.write(snapshot,'etat/facto.sqlite3')
                    for relative in files:archive.write(self.path(relative),'fichiers/'+relative)
                    trash=self.private/'corbeille'
                    if trash.exists():
                        for file in trash.rglob('*'):
                            if file.is_file() and not file.is_symlink():archive.write(file,'etat/'+file.relative_to(self.private).as_posix())
                    archive.writestr('LIRE-MOI.txt','Fermer Facto avant restauration. Restaurer fichiers/ dans le dossier choisi et etat/ dans son sous-dossier .facto. Conserver une copie des données actuelles.\n')
                return output
            except Exception:
                output.unlink(missing_ok=True);raise
            finally:snapshot.unlink(missing_ok=True)


class WorkspaceExplorer(Explorer):
    def __init__(self, workspace):
        self.workspace=workspace
        super().__init__(workspace.store)

    def status(self, params):
        self.workspace.sync()
        return super().status(params)

    def create_folder(self, parent, name):
        name=item_name(name)
        with self.workspace.lock:
            self.workspace.sync(force=True)
            with self.store.db() as db:
                folder=self._folder(db,parent);self._available_name(db,parent,name)
            relative=(PurePosixPath(folder['source_path'])/name).as_posix()
            path=self.workspace.path(relative)
            path.mkdir()
            self.workspace.sync(force=True)
            with self.store.db() as db:identifier=db.execute('SELECT id FROM workspace_folders WHERE relative=?',(relative,)).fetchone()[0]
            return {'id':identifier,'name':name}

    def _relocate(self, kind, identifier, parent, name):
        with self.workspace.lock:
            self.workspace.sync(force=True)
            with self.store.db() as db:
                row=self._folder(db,identifier) if kind=='folder' else self._entry(db,identifier)
                if kind=='folder' and identifier=='root':raise ValueError('Le dossier suivi ne peut pas être déplacé ou renommé.')
                destination=self._folder(db,parent)
                self._available_name(db,parent,name,kind,identifier)
                old=row['source_path'];new=(PurePosixPath(destination['source_path'])/name).as_posix()
                if kind=='folder' and (new==old or new.startswith(old+'/')):
                    if new==old:return {'ok':True}
                    raise ValueError('Un dossier ne peut pas être déplacé dans lui-même.')
                source,target=self.workspace.path(old),self.workspace.path(new)
                if target.exists() and not os.path.samefile(source,target):raise ValueError('Un élément porte déjà ce nom dans le dossier Windows.')
                folders=[dict(r) for r in db.execute('SELECT * FROM workspace_folders') if r['relative']==old or r['relative'].startswith(old+'/')]
                files=[dict(r) for r in db.execute('SELECT * FROM workspace_files') if r['relative']==old or r['relative'].startswith(old+'/')]
            source.rename(target)
            try:
                with self.store.db() as db:
                    db.execute('BEGIN IMMEDIATE')
                    for folder in folders:
                        updated=new+folder['relative'][len(old):]
                        db.execute('UPDATE workspace_folders SET relative=? WHERE id=?',(updated,folder['id']))
                        db.execute('UPDATE document_folders SET source_path=?,updated=? WHERE id=?',(updated,now(),folder['id']))
                    for file in files:
                        updated=new+file['relative'][len(old):]
                        db.execute('UPDATE workspace_files SET relative=? WHERE entry_id=?',(updated,file['entry_id']))
                        db.execute('UPDATE document_entries SET source_path=?,updated=? WHERE id=?',(updated,now(),file['entry_id']))
                        db.execute('UPDATE archive_files SET path=? WHERE id=?',(updated,file['file_id']))
                    if kind=='folder':db.execute('UPDATE document_folders SET name=?,parent_id=?,updated=? WHERE id=?',(name,parent,now(),identifier))
                    else:
                        db.execute('UPDATE document_entries SET name=?,folder_id=?,updated=? WHERE id=?',(name,parent,now(),identifier))
                        db.execute('UPDATE archive_files SET name=?,title=? WHERE id=?',(name,name,row['file_id']))
            except Exception:
                target.rename(source);raise
            self.workspace.last_scan=0;self.workspace.sync(force=True);self.workspace.revision+=1
            return {'ok':True}

    def rename(self, kind, identifier, name):
        name=item_name(name)
        with self.store.db() as db:row=self._folder(db,identifier) if kind=='folder' else self._entry(db,identifier)
        return self._relocate(kind,identifier,row['parent_id'] if kind=='folder' else row['folder_id'],name)

    def move(self, kind, identifier, target):
        with self.store.db() as db:row=self._folder(db,identifier) if kind=='folder' else self._entry(db,identifier)
        return self._relocate(kind,identifier,target,row['name'])


class WorkspaceTrash(Trash):
    def __init__(self, workspace):
        self.workspace=workspace
        super().__init__(workspace.store)

    def rows(self):
        return [row for row in super().rows() if row['batch_id']!=EXTERNAL_BATCH]

    def preview(self, kind, identifier):
        self.workspace.sync(force=True)
        result=super().preview(kind,identifier)
        if kind in {'folder','entry','archive'}:result['detail']+=' Les fichiers seront déplacés dans la corbeille de ce dossier.'
        return result

    def delete(self, kind, identifier, signature):
        with self.workspace.lock:
            self.workspace.sync(force=True)
            with self.store.db() as db:
                plan,items=self._plan(db,kind,identifier)
                if signature!=plan['signature']:raise ValueError('Cet élément a changé. Rouvrez la suppression.')
                relatives=[]
                if kind=='folder':relatives=[self._folder_path(db,identifier)]
                elif kind=='entry':relatives=[db.execute('SELECT source_path FROM document_entries WHERE id=?',(identifier,)).fetchone()[0]]
                elif kind=='archive':relatives=[db.execute('SELECT path FROM archive_files WHERE id=?',(identifier,)).fetchone()[0]]
            batch=uuid.uuid4().hex;recovery=self.workspace.private/'corbeille'/batch;recovery.mkdir(parents=True)
            moved=[]
            try:
                for index,relative in enumerate(relatives):
                    original=self.workspace.path(relative);saved=recovery/str(index)
                    if original.exists():original.rename(saved);moved.append({'relative':relative,'saved':str(index)})
                (recovery/'manifest.json').write_text(json.dumps(moved),encoding='utf8')
                result=super().delete(kind,identifier,signature,batch_id=batch)
            except Exception:
                for row in reversed(moved):
                    saved=recovery/row['saved']
                    if saved.exists():saved.rename(self.workspace.path(row['relative']))
                raise
            self.workspace.sync(force=True)
            return result

    def _folder_path(self, db, identifier):
        if identifier=='root':raise ValueError('Le dossier suivi ne peut pas être supprimé.')
        return db.execute('SELECT source_path FROM document_folders WHERE id=?',(identifier,)).fetchone()[0]

    def restore(self, batch_id):
        if not isinstance(batch_id,str) or not batch_id.isalnum():raise ValueError('Élément de corbeille invalide.')
        with self.workspace.lock:
            recovery=self.workspace.private/'corbeille'/batch_id
            moved=json.loads((recovery/'manifest.json').read_text(encoding='utf8')) if (recovery/'manifest.json').is_file() else []
            for row in moved:
                if not isinstance(row.get('saved'),str) or not row['saved'].isdigit():
                    raise ValueError('Emplacement de corbeille invalide.')
                saved=recovery/row['saved']
                if saved.is_symlink() or (hasattr(saved,'is_junction') and saved.is_junction()):
                    raise ValueError('Emplacement de corbeille invalide.')
                target=self.workspace.path(row['relative'])
                if target.exists():raise ValueError('Restauration impossible : un élément porte déjà ce nom dans le dossier Windows.')
                if not target.parent.is_dir():raise ValueError('Restaurez d’abord le dossier parent.')
            restored=[]
            try:
                for row in moved:
                    target=self.workspace.path(row['relative']);(recovery/row['saved']).rename(target);restored.append(row)
                result=super().restore(batch_id)
            except Exception:
                for row in reversed(restored):self.workspace.path(row['relative']).rename(recovery/row['saved'])
                raise
            self.workspace.sync(force=True)
            return result
