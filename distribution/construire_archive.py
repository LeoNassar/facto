"""Create private transfer archives from an online-consistent SQLite snapshot."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'facto'
sys.path.insert(0, str(SRC))
from core import Store, now
from library import Library

OUTPUT = ROOT / 'output' / 'transfert'
STAGE = ROOT / '.qa' / ('transfert-' + uuid.uuid4().hex[:10]) / 'Facto'
RUNTIME_SOURCE = Path(sys.base_prefix)
PACKAGES = ('reportlab', 'Pillow', 'charset-normalizer', 'tzdata')


def copy(source, relative):
    target = STAGE / relative
    if not target.resolve().is_relative_to(STAGE.resolve()):
        raise ValueError('Chemin de sortie hors du dossier de préparation.')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def write(relative, content):
    target = STAGE / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding='utf-8')


def archive(destination, include_runtime):
    with zipfile.ZipFile(destination, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for file in sorted(STAGE.rglob('*')):
            if not file.is_file():
                continue
            relative = file.relative_to(STAGE)
            if not include_runtime and relative.parts[0] == 'runtime':
                continue
            name = 'Facto/' + relative.as_posix()
            info = zipfile.ZipInfo.from_file(file, arcname=name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if file.suffix in {'.command', '.sh'} else 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            output.writestr(info, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    with zipfile.ZipFile(destination) as check:
        bad = check.testzip()
        if bad:
            raise RuntimeError('Archive corrompue : ' + bad)
        for name in check.namelist():
            parts = PurePosixPath(name).parts
            if PurePosixPath(name).is_absolute() or '..' in parts or parts[0] != 'Facto':
                raise RuntimeError('Chemin dangereux dans le ZIP.')
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(destination.suffix + '.sha256').write_text(digest + '  ' + destination.name + '\n', encoding='ascii')
    return {'path': str(destination), 'bytes': destination.stat().st_size, 'sha256': digest}


def main():
    if sys.platform != 'win32' or sys.maxsize <= 2**32:
        raise RuntimeError('Construire la version Windows depuis Python Windows x64.')
    STAGE.mkdir(parents=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in ('app.py', 'core.py', 'numbering.py', 'ledger.py', 'library.py', 'trash.py', 'explorer.py', 'workspace.py', 'pdf_export.py', 'chantier_pdf.py', 'requirements.txt', 'requirements-dev.txt', 'test_app.py', 'test_ledger.py', 'test_library.py', 'test_workflow.py', 'test_explorer.py', 'test_date_numbering.py', 'test_manual_numbering.py'):
        copy(SRC / name if (SRC / name).exists() else ROOT / 'tests' / name, name)
    for name in ('index.html', 'workspace-welcome.html', 'workspace-welcome.js', 'desktop.js', 'app.js', 'ledger.js', 'ledger.css', 'library.js', 'library.css', 'trash.js', 'explorer.js', 'explorer.css', 'glass.css', 'motion.js', 'style.css', 'interface.css'):
        copy(SRC / 'static' / name, 'static/' + name)
    for name in ('demarrer.py', 'LANCER.cmd', 'LANCER.command', 'LISEZ-MOI.txt', 'NOTICE-COMPOSANTS.txt'):
        copy(ROOT / 'distribution' / name, name)
    copy(ROOT / 'distribution' / 'LANCER.command', 'LANCER.sh')
    readme = (ROOT / 'docs' / 'GUIDE.md').read_text(encoding='utf-8')
    readme = readme.replace('Le lanceur utilise le Python fourni avec Codex sur ce PC. Avec un autre Python : installer `reportlab` et `Pillow`, puis lancer `python app.py --open-browser`.',
        'Dans cette archive, le lanceur Windows utilise le Python inclus dans `runtime` ; Codex n’est pas nécessaire. Pour les sources sur Mac ou Linux : lancer `python3 demarrer.py` avec Python 3.10 ou plus récent. Les dépendances sont préparées dans `.venv` au premier lancement.')
    readme = readme.replace('Les exemples et rendus de contrôle se trouvent dans `.qa/`, sans modifier les données réelles de `.data/`.',
        'Pour les tests : installer aussi `requirements-dev.txt`. Les dossiers de travail et de test de l’appareil d’origine ne sont pas inclus dans cette archive.')
    readme = readme.replace('Les prix unitaires, quantités et taux restent affichés dans le détail des travaux, même avec la présentation à deux colonnes.',
        'La présentation affiche les descriptions et un montant global ; les quantités et les prix individuels ne sont pas affichés.')
    write('README.md', readme)
    write('.gitignore', '.data/\n.venv/\nruntime/\n__pycache__/\n.test-temp/\n')
    store = Store(SRC / '.data')
    Library(store)
    snapshot = store.backup()
    (STAGE / '.data').mkdir()
    (STAGE / '.data' / 'facto.sqlite3').write_bytes(snapshot)
    with sqlite3.connect(STAGE / '.data' / 'facto.sqlite3') as database:
        if database.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('La copie SQLite n’est pas cohérente.')
        counts = {name: database.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                  for name in ('documents', 'clients', 'projects', 'payments', 'ledger_history', 'archive_files')}
    with sqlite3.connect(STAGE / '.data' / 'facto.sqlite3') as database:
        for relative, digest, metadata in database.execute('SELECT path,sha256,data FROM archive_files'):
            original = (SRC / '.data' / relative).resolve()
            if not original.is_relative_to((SRC / '.data' / 'pieces').resolve()):
                raise ValueError('Original hors du dossier des pièces.')
            if hashlib.sha256(original.read_bytes()).hexdigest() != digest:
                raise ValueError('Original différent de son empreinte : ' + relative)
            copy(original, '.data/' + relative)
            data = json.loads(metadata)
            if data.get('preview_path'):
                preview = (SRC / '.data' / data['preview_path']).resolve()
                if not preview.is_relative_to((SRC / '.data' / 'pieces').resolve()) or hashlib.sha256(preview.read_bytes()).hexdigest() != data['preview_sha256']:
                    raise ValueError('Aperçu invalide dans le transfert.')
                copy(preview, '.data/' + data['preview_path'])
    runtime = STAGE / 'runtime'
    runtime.mkdir()
    for name in ('python.exe', 'pythonw.exe', 'python3.dll', 'python312.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt'):
        copy(RUNTIME_SOURCE / name, 'runtime/' + name)
    # Standard library only; unrelated installed packages and personal files are excluded.
    for directory in ('Lib', 'DLLs'):
        for file in (RUNTIME_SOURCE / directory).rglob('*'):
            if not file.is_file():
                continue
            relative = file.relative_to(RUNTIME_SOURCE)
            parts = relative.parts
            if any(part in {'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo'} for part in parts):
                continue
            if file.suffix == '.pyc' or file.name.startswith('_test') or file.name in {'_tkinter.pyd', '_ctypes_test.pyd'}:
                continue
            copy(file, 'runtime/' + relative.as_posix())
    versions = {}
    for name in PACKAGES:
        distribution = importlib.metadata.distribution(name)
        versions[name] = distribution.version
        for relative in distribution.files or []:
            parts = PurePosixPath(str(relative).replace('\\', '/')).parts
            if '..' in parts or '__pycache__' in parts or str(relative).endswith('.pyc'):
                continue
            file = Path(distribution.locate_file(relative))
            if file.is_file():
                copy(file, 'runtime/Lib/site-packages/' + '/'.join(parts))
    write('runtime/python312._pth', '.\nLib\nDLLs\nLib/site-packages\n..\nimport site\n')
    manifest = {'created_at': now(), 'application': 'Facto', 'runtime_platform': 'Windows x64',
                'python_version': sys.version.split()[0], 'dependencies': versions, 'database_counts': counts,
                'database_sha256': hashlib.sha256(snapshot).hexdigest(),
                'files_sha256': {file.relative_to(STAGE).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
                                 for file in STAGE.rglob('*') if file.is_file() and 'runtime' not in file.relative_to(STAGE).parts}}
    write('manifeste.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    print(json.dumps({'stage': str(STAGE), 'archives': [archive(OUTPUT / 'Facto-Projet-sources.zip', False),
          archive(OUTPUT / 'Facto-Windows-autonome.zip', True)], 'database_counts': counts}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
