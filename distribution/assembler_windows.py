"""Assemble a clean Windows release; an explicit private snapshot is optional."""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def app_version():
    import re
    return re.search(r"^VERSION = '([\d.]+)'",(ROOT/'facto'/'desktop.py').read_text(encoding='utf-8'),re.M).group(1)


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def assemble(application, source, destination):
    application,destination=application.resolve(),destination.resolve()
    source=source.resolve() if source else None
    if not (application/'Facto.exe').is_file():raise ValueError('Exécutable Facto manquant.')
    target=application/'Donnees'
    if target.exists():raise ValueError('Le dossier Donnees existe déjà : aucune donnée existante ne sera remplacée.')
    files={};counts={}
    if source:
        if not (source/'facto.sqlite3').is_file():raise ValueError('Base source manquante.')
        target.mkdir()
        with sqlite3.connect(source/'facto.sqlite3') as db:
            with sqlite3.connect(target/'facto.sqlite3') as snapshot:db.backup(snapshot)
        with sqlite3.connect(target/'facto.sqlite3') as db:
            counts={t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('clients','projects','documents','ledger_history','archive_files','document_entries','document_folders')}
            for relative,sha,metadata in db.execute('SELECT path,sha256,data FROM archive_files'):
                files[relative]=sha
                data=json.loads(metadata)
                if data.get('preview_path'):files[data['preview_path']]=data['preview_sha256']
        for index,(relative,expected) in enumerate(files.items(),1):
            original=(source/relative).resolve();output=(target/relative).resolve()
            if not original.is_relative_to(source/'pieces') or not output.is_relative_to(target/'pieces'):raise ValueError('Chemin de pièce invalide.')
            output.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,output)
            if digest(output)!=expected:raise ValueError('La copie d’un original est différente : '+relative)
            if index%300==0:print(f'{index}/{len(files)} fichiers vérifiés',flush=True)
        with sqlite3.connect(target/'facto.sqlite3') as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('La copie de la base est invalide.')
    elif any(p.is_file() and (p.suffix in {'.sqlite3','.db'} or p.name in {'preferences.json','company-preset.json'}) for p in application.rglob('*')):
        raise ValueError('Cette version vide ne doit contenir aucune base ni préférence utilisateur.')
    shutil.copy2(ROOT/'distribution/LISEZ-MOI-WINDOWS.txt',application/'LISEZ-MOI.txt')
    shutil.copy2(ROOT/'distribution/Facto-admin.cmd',application/'Facto-admin.cmd')
    licenses=application/'Licences';licenses.mkdir(exist_ok=True)
    versions={}
    for package in ('reportlab','Pillow','charset-normalizer','tzdata','pywebview','pythonnet','clr_loader','bottle','proxy_tools','cffi','pyinstaller'):
        dist=importlib.metadata.distribution(package);versions[package]=dist.version
        for file in dist.files or []:
            if 'license' not in str(file).lower() and 'copying' not in str(file).lower():continue
            original=Path(dist.locate_file(file))
            if original.is_file():
                out=licenses/(package+'-'+original.name);shutil.copy2(original,out)
    manifest={'application':'Facto pour Windows','version':app_version(),'platform':'Windows x64','components':versions,'database_counts':counts,
              'preloaded_data':bool(source),'folder_selection':'native, remembered per Windows user','original_files_verified':len(files),
              'files_sha256':{p.relative_to(application).as_posix():digest(p) for p in application.rglob('*') if p.is_file() and p.name!='manifeste.json'}}
    if source:manifest['database_sha256']=digest(target/'facto.sqlite3')
    (application/'manifeste.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.exists():raise ValueError('L’archive de sortie existe déjà.')
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as archive:
        for file in application.rglob('*'):
            if file.is_file():archive.write(file,'Facto/'+file.relative_to(application).as_posix())
    with zipfile.ZipFile(destination) as archive:
        bad=archive.testzip()
        if bad:raise ValueError('Archive invalide : '+bad)
    destination.with_suffix('.zip.sha256').write_text(digest(destination)+'  '+destination.name+'\n',encoding='ascii')
    print(json.dumps({'archive':str(destination),'bytes':destination.stat().st_size,'counts':counts,'original_files_verified':len(files)},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--application',type=Path,required=True);parser.add_argument('--donnees',type=Path,help='Option réservée à une archive privée avec données ; omettre pour une application vide.');parser.add_argument('--zip',type=Path,required=True)
    args=parser.parse_args();assemble(args.application,args.donnees,args.zip)
