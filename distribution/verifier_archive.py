from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen
import uuid
import zipfile

sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'output' / 'transfert' / 'Facto-Windows-autonome.zip'
TARGET = ROOT / '.qa' / ('Verification transfert ' + uuid.uuid4().hex[:8])


def main():
    TARGET.mkdir()
    with zipfile.ZipFile(ARCHIVE) as archive:
        for name in archive.namelist():
            if PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts:
                raise ValueError('Chemin dangereux.')
        archive.extractall(TARGET)
    project = TARGET / 'Facto'
    manifest = json.loads((project / 'manifeste.json').read_text(encoding='utf-8'))
    for relative, expected in manifest['files_sha256'].items():
        if hashlib.sha256((project / relative).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Fichier différent après extraction : ' + relative)
    python = project / 'runtime' / 'python.exe'
    environment = {**os.environ, 'PYTHONPATH': str(TARGET / 'absent'), 'PYTHONHOME': str(TARGET / 'absent')}
    startup = subprocess.run([str(python), '-X', 'utf8', '-I', 'demarrer.py', '--check'], cwd=project, env=environment,
                             capture_output=True, text=True, encoding='utf-8', errors='replace', check=True)
    print(startup.stdout.strip(), flush=True)
    subprocess.run(['cmd.exe', '/d', '/c', 'LANCER.cmd', '--check'], cwd=project, env=environment,
                   capture_output=True, text=True, encoding='utf-8', errors='replace', input='', timeout=20, check=True)
    probe = subprocess.run([str(python), '-X', 'utf8', '-I', '-c', 'import sys,json; print(json.dumps(sys.path))'], cwd=project,
                           env=environment, capture_output=True, text=True, check=True)
    paths = json.loads(probe.stdout)
    if any('.cache' in path or 'codex-runtimes' in path for path in paths):
        raise RuntimeError('Le runtime portable utilise encore une dépendance externe.')
    # Exercise native Pillow, embedded fonts, PDF rendering and the Paris timezone offline.
    smoke = '''
from pathlib import Path
import base64, io
from PIL import Image
from core import Store, document_data, today
from pdf_export import render_pdf
image=Image.new('RGB',(40,20),'blue')
buffer=io.BytesIO(); image.save(buffer,format='PNG')
company=Store(Path('.data')).company()
company['logo']='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')
data=document_data({'date':today(),'pricing_mode':'global','work_entries':['Vérification du transfert','Un seul prix global'],
 'items':[{'description':'','quantity':'1','unit_price':'500','vat':'20'}],
 'client':{'name':'TEST DE TRANSFERT FICTIF'},'layout':'chantier'},'invoice')
document={'type':'invoice','state':'draft','number':None,'demo':True,'data':data,'company':company}
for layout in ('chantier','modern'):
 document['data']['layout']=layout
 output=render_pdf(document)
 assert output.startswith(b'%PDF') and len(output)>1000
 print(layout+': PDF hors ligne avec logo vérifié')
assert data['totals']['total_cents']==60000
'''
    result = subprocess.run([str(python), '-X', 'utf8', '-I', '-c', smoke], cwd=project, env=environment,
                            capture_output=True, text=True, encoding='utf-8', errors='replace', check=True)
    print(result.stdout.strip(), flush=True)
    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1', 0))
        port = port_socket.getsockname()[1]
    process = subprocess.Popen([str(python), '-X', 'utf8', '-I', 'app.py', '--port', str(port)], cwd=project, env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    base = f'http://127.0.0.1:{port}'
    try:
        ready = False
        for attempt in range(50):
            if process.poll() is not None:
                raise RuntimeError('Le serveur portable a quitté : ' + process.stderr.read().decode('utf-8', errors='replace'))
            try:
                with urlopen(base + '/health', timeout=1) as response:
                    ready = json.load(response).get('app') == 'facto'
                if ready:
                    break
            except OSError:
                time.sleep(.15)
        if not ready:
            raise RuntimeError('Le serveur portable ne répond pas.')
        with urlopen(base + '/', timeout=3) as response:
            page = response.read().decode('utf-8')
        token = re.search(r'name="facto-token" content="([^"]+)"', page).group(1)
        with urlopen(Request(base + '/api/status', headers={'X-Facto-Token': token}), timeout=3) as response:
            state = json.load(response)
        if len(state['documents']) != manifest['database_counts']['documents'] or len(state['projects']) != manifest['database_counts']['projects']:
            raise RuntimeError('Les données transférées ne correspondent pas à la copie source.')
        with urlopen(base + '/app.js', timeout=3) as response:
            script = response.read().decode('utf-8')
        if 'syncWorkFields' not in script or 'focusout' not in script:
            raise RuntimeError('Les dernières corrections de saisie ne sont pas présentes.')
        with urlopen(Request(base + '/api/ledger', headers={'X-Facto-Token': token}), timeout=3) as response:
            ledger = json.load(response)
        histories = [row for row in ledger['rows'] if row['kind'] == 'history']
        if len(histories) != manifest['database_counts']['ledger_history']:
            raise RuntimeError('Le suivi des anciennes factures manque dans le transfert.')
        for asset in ('ledger.js', 'ledger.css'):
            with urlopen(base + '/' + asset, timeout=3) as response:
                if len(response.read()) < 100:
                    raise RuntimeError('Fichier de suivi manquant : ' + asset)
        with urlopen(Request(base + '/api/backup', headers={'X-Facto-Token': token}), timeout=3) as response:
            backup = response.read()
        with zipfile.ZipFile(io.BytesIO(backup)) as archive:
            if not archive.read('facto.sqlite3').startswith(b'SQLite format 3'):
                raise RuntimeError('La sauvegarde du projet transféré ne fonctionne pas.')
        with urlopen(Request(base + '/api/shutdown', method='POST', data=b'{}',
                             headers={'X-Facto-Token': token, 'Content-Type': 'application/json'}), timeout=3):
            pass
        process.wait(timeout=5)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
    with zipfile.ZipFile(ROOT / 'output' / 'transfert' / 'Facto-Projet-sources.zip') as source:
        if any(name.startswith('Facto/runtime/') for name in source.namelist()):
            raise RuntimeError('La version source contient un runtime Windows.')
        if source.getinfo('Facto/LANCER.command').external_attr >> 16 & 0o111 == 0:
            raise RuntimeError('Le lanceur Mac n’est pas marqué exécutable.')
    print(json.dumps({'ok': True, 'extracted_project': str(project), 'runtime_independent': True,
                      'server_verified': True, 'database_counts': manifest['database_counts'],
                      'source_archive_verified': True}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
