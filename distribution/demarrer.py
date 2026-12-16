"""Start the transferable Facto project, with its runtime or a private virtualenv."""
from __future__ import annotations

import importlib
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent


def dependencies_ready():
    try:
        for name in ('reportlab', 'PIL.Image', 'charset_normalizer', 'tzdata'):
            importlib.import_module(name)
        from zoneinfo import ZoneInfo
        ZoneInfo('Europe/Paris')
        return True
    except Exception:
        # Missing native libraries are handled like missing Python modules.
        return False


def main():
    os.chdir(ROOT)
    if sys.version_info < (3, 10):
        print('Facto nécessite Python 3.10 ou plus récent.', flush=True)
        return 1
    if not dependencies_ready():
        if os.environ.get('FACTO_BOOTSTRAP_ATTEMPT') == '1':
            print('Les bibliothèques ne peuvent pas être chargées. Vérifiez la version de Python et relancez la préparation.', flush=True)
            return 1
        environment = ROOT / '.venv'
        python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        try:
            print('Préparation de Facto dans son dossier privé…', flush=True)
            if not python.is_file():
                venv.EnvBuilder(with_pip=True).create(environment)
            subprocess.run([str(python), '-X', 'utf8', '-m', 'pip', 'install', '--disable-pip-version-check',
                            '-r', str(ROOT / 'requirements.txt')], check=True)
            return subprocess.run([str(python), '-X', 'utf8', str(ROOT / 'demarrer.py'), *sys.argv[1:]], cwd=ROOT,
                                  env={**os.environ, 'FACTO_BOOTSTRAP_ATTEMPT': '1'}).returncode
        except (OSError, subprocess.CalledProcessError) as error:
            print('La préparation a échoué. Vérifiez Python et la connexion Internet, puis relancez.\n' + str(error), flush=True)
            return 1
    sys.path.insert(0, str(ROOT))
    if '--check' in sys.argv:
        import importlib.metadata
        from core import Store
        store = Store(ROOT / '.data')
        with store.db() as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('La base de données est endommagée.')
        versions = {name: importlib.metadata.version(name) for name in ('reportlab', 'Pillow', 'charset-normalizer', 'tzdata')}
        print('Facto prêt. Dépendances : ' + str(versions), flush=True)
        return 0
    from app import main as start_app
    sys.argv = [str(ROOT / 'app.py'), '--open-browser', *sys.argv[1:]]
    return start_app()


if __name__ == '__main__':
    raise SystemExit(main())
