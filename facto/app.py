from __future__ import annotations

import argparse
import csv
import io
import json
import shutil
import secrets
import sqlite3
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, quote, unquote
from urllib.request import urlopen

from core import Store, specimen, today
from ledger import Ledger, parse_odt
from library import Library
from trash import Trash
from explorer import Explorer
import base64

ROOT = Path(__file__).resolve().parent
EDITING_SECONDS = 20
# Commandes POST qui ne modifient pas les données.
READ_ONLY_POSTS = {'/api/editing', '/api/ledger/preview', '/api/trash/preview', '/api/backup-link', '/api/shutdown'}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, store):
        super().__init__(address, Handler)
        self.store = store
        self.ledger = Ledger(store)
        self.library = Library(store)
        self.trash = Trash(store)
        self.explorer = Explorer(store)
        self.token = secrets.token_urlsafe(32)
        self.desktop = False
        self.workspace = None
        self.workspace_pending = False
        self.download_tickets = {}
        self.ticket_lock = threading.Lock()
        self.remote = None
        self.presence_lock = threading.Lock()
        self.changes = {'seq': 0, 'origin': ''}
        self.editing = {}

    def note_change(self, origin):
        with self.presence_lock:
            self.changes = {'seq': self.changes['seq'] + 1, 'origin': origin}

    def mark_editing(self, document_id, origin, name, active):
        """Mémorise qui a un brouillon ouvert, pour prévenir les autres postes."""
        now = time.monotonic()
        with self.presence_lock:
            for key in list(self.editing):
                self.editing[key] = {o: v for o, v in self.editing[key].items() if v[1] > now}
                if not self.editing[key]:
                    del self.editing[key]
            if not document_id:
                return []
            holders = self.editing.setdefault(document_id, {})
            if active:
                holders[origin] = (name, now + EDITING_SECONDS)
            else:
                holders.pop(origin, None)
            others = sorted({v[0] for o, v in holders.items() if o != origin})
            if not holders:
                self.editing.pop(document_id, None)
            return others

    def use_workspace(self, workspace):
        from workspace import WorkspaceExplorer, WorkspaceTrash
        self.store = workspace.store
        self.ledger = Ledger(workspace.store)
        self.library = Library(workspace.store)
        self.explorer = WorkspaceExplorer(workspace)
        self.trash = WorkspaceTrash(workspace)
        self.workspace = workspace
        self.workspace_pending = False
        workspace.export_pending_invoices(force=True)


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *_):
        pass

    def response(self, status, payload, mime='application/json; charset=utf-8', download=''):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        elif isinstance(payload, str):
            payload = payload.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-src blob:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        if download:
            self.send_header('Content-Disposition', "attachment; filename=\"facto-document\"; filename*=UTF-8''" + quote(download, safe=''))
        self.end_headers()
        self.wfile.write(payload)
        if self.command == 'POST' and status == 200 and getattr(self, 'route', '') not in READ_ONLY_POSTS:
            self.server.note_change(self.origin())

    def origin(self):
        """« local » pour ce PC, « remote:<id> » pour un PC admin passé par la passerelle."""
        remote = self.headers.get('X-Facto-Remote', '') if self.authorized() else ''
        return 'remote:' + remote if remote else 'local'

    def origin_name(self):
        if self.origin() == 'local':
            return 'le PC principal'
        return unquote(self.headers.get('X-Facto-Remote-Name', '')) or 'un PC admin'

    def file_response(self, path, mime, download=''):
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(path.stat().st_size))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; sandbox")
        if download:
            self.send_header('Content-Disposition', "attachment; filename=\"facto-document\"; filename*=UTF-8''" + quote(download, safe=''))
        self.end_headers()
        with path.open('rb') as source:
            try:
                shutil.copyfileobj(source, self.wfile, 1024 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def backup_response(self):
        backup = self.server.library.backup()
        try:
            self.file_response(backup, 'application/zip', f'facto-sauvegarde-{today()}.zip')
        finally:
            backup.unlink(missing_ok=True)

    def valid_host(self):
        port = self.server.server_address[1]
        return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

    def authorized(self):
        return self.valid_host() and secrets.compare_digest(self.headers.get('X-Facto-Token', ''), self.server.token)

    def do_GET(self):
        if not self.valid_host():
            return self.response(403, {'error': 'Accès local requis.'})
        url = urlsplit(self.path)
        if url.path == '/health':
            return self.response(200, {'app': 'facto', 'version': 1})
        if url.path == '/':
            page = (ROOT / 'static' / ('workspace-welcome.html' if self.server.workspace_pending else 'index.html')).read_text(encoding='utf-8').replace('__SESSION_TOKEN__', self.server.token).replace('__DESKTOP_MODE__', 'true' if self.server.desktop else 'false')
            return self.response(200, page, 'text/html; charset=utf-8')
        assets = {'/scanner.js': 'text/javascript; charset=utf-8', '/scanner.css': 'text/css; charset=utf-8', '/workspace-welcome.js': 'text/javascript; charset=utf-8', '/desktop.js': 'text/javascript; charset=utf-8', '/app.js': 'text/javascript; charset=utf-8', '/glass.css': 'text/css; charset=utf-8', '/motion.js': 'text/javascript; charset=utf-8', '/ledger.js': 'text/javascript; charset=utf-8', '/library.js': 'text/javascript; charset=utf-8', '/explorer.js': 'text/javascript; charset=utf-8', '/explorer.css': 'text/css; charset=utf-8', '/trash.js': 'text/javascript; charset=utf-8', '/style.css': 'text/css; charset=utf-8',
                  '/remote.js': 'text/javascript; charset=utf-8', '/remote.css': 'text/css; charset=utf-8',
                  '/interface.css': 'text/css; charset=utf-8', '/ledger.css': 'text/css; charset=utf-8', '/library.css': 'text/css; charset=utf-8'}
        if url.path in assets:
            return self.response(200, (ROOT / 'static' / url.path[1:]).read_bytes(), assets[url.path])
        if url.path == '/favicon.ico':
            return self.response(204, b'', 'image/x-icon')
        if url.path == '/download/backup':
            ticket = parse_qs(url.query).get('ticket', [''])[0]
            with self.server.ticket_lock:
                expires = self.server.download_tickets.pop(ticket, 0)
            if expires < time.monotonic():
                return self.response(403, {'error': 'Ce téléchargement a expiré. Relance la sauvegarde depuis Facto.'})
            try:
                return self.backup_response()
            except (OSError, ValueError):
                return self.response(500, {'error': 'La sauvegarde n’a pas pu être préparée.'})
        if not self.authorized():
            return self.response(403, {'error': 'Rouvre Facto pour renouveler la session locale.'})
        try:
            params = parse_qs(url.query)
            document_id = params.get('id', [''])[0]
            if url.path == '/api/status':
                return self.response(200, self.server.store.status())
            if url.path == '/api/changes':
                with self.server.presence_lock:
                    return self.response(200, dict(self.server.changes))
            if url.path == '/api/workspace':
                return self.response(200, self.server.workspace.status() if self.server.workspace else {'path':'','available':False})
            if url.path == '/api/invoice-file':
                return self.response(200,self.server.workspace.invoice_file_status(document_id) if self.server.workspace else {'enabled':False})
            if url.path == '/api/library':
                return self.response(200, self.server.library.status({k: v[0] for k, v in params.items()}))
            if url.path == '/api/explorer':
                return self.response(200,self.server.explorer.status({k:v[0] for k,v in params.items()}))
            if url.path == '/api/library/item':
                return self.response(200, self.server.library.detail(document_id))
            if url.path == '/api/library/file':
                path, name, mime = self.server.library.file(document_id)
                return self.file_response(path, mime, name)
            if url.path == '/api/library/preview':
                return self.file_response(self.server.library.preview(document_id), 'image/jpeg')
            if url.path == '/api/ledger':
                return self.response(200, self.server.ledger.status())
            if url.path == '/api/trash':
                return self.response(200, {'items':self.server.trash.rows()})
            if url.path == '/api/ledger/csv':
                return self.response(200, self.server.ledger.csv({k: v[0] for k, v in params.items()}),
                                     'text/csv; charset=utf-8', 'facto-suivi-paiements.csv')
            if url.path == '/api/document':
                return self.response(200, self.server.store.get(document_id))
            if url.path == '/api/pdf':
                document = self.server.store.get(document_id)
                return self.response(200, self.server.store.pdf(document_id), 'application/pdf', document['download_name'])
            if url.path == '/api/backup':
                return self.backup_response()
            if url.path == '/api/csv':
                output = io.StringIO(newline='')
                writer = csv.writer(output, delimiter=';')
                writer.writerow(['Type', 'Numéro', 'Date', 'Client', 'HT', 'TVA', 'TTC', 'Réglé', 'Statut'])
                for doc in reversed(self.server.store.status()['documents']):
                    if doc['state'] == 'draft' or doc['demo']:
                        continue
                    sign = -1 if doc['type'] == 'credit' else 1
                    cash = lambda amount: f'{amount * sign / 100:.2f}'.replace('.', ',')
                    client = doc['client_name']
                    if client.startswith(('=', '+', '-', '@')):
                        client = "'" + client
                    writer.writerow([{'invoice': 'Facture', 'quote': 'Devis', 'credit': 'Avoir'}[doc['type']], doc['number'], doc['date'], client,
                                     cash(doc['totals']['net_cents']), cash(doc['totals']['vat_cents']), cash(doc['totals']['total_cents']),
                                     cash(doc['paid_cents']), doc['status']])
                return self.response(200, ('\ufeff' + output.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8', 'facto-documents.csv')
            return self.response(404, {'error': 'Page introuvable.'})
        except (ValueError, KeyError) as error:
            return self.response(400, {'error': str(error)})
        except Exception:
            return self.response(500, {'error': 'Le document n’a pas pu être généré. Vérifie les champs puis réessaie.'})

    def do_POST(self):
        if not self.authorized():
            return self.response(403, {'error': 'Session locale requise.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 <= length <= 1_500_000:
                raise ValueError('Données trop volumineuses.')
            payload = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(payload, dict):
                raise ValueError('Données invalides.')
            route = self.route = urlsplit(self.path).path
            store = self.server.store
            if route == '/api/editing':
                others = self.server.mark_editing(str(payload.get('id', '')), self.origin(), self.origin_name(), payload.get('active') is True)
                return self.response(200, {'others': others})
            if route == '/api/shutdown' and self.origin() != 'local':
                return self.response(403, {'error': 'Action réservée au PC principal.'})
            if route == '/api/explorer/folder':
                return self.response(200,self.server.explorer.create_folder(payload.get('parent_id','root'),payload['name']))
            if route == '/api/explorer/rename':
                return self.response(200,self.server.explorer.rename(payload['kind'],payload['id'],payload['name']))
            if route == '/api/explorer/move':
                return self.response(200,self.server.explorer.move(payload['kind'],payload['id'],payload['folder_id']))
            if route == '/api/trash/preview':
                return self.response(200, self.server.trash.preview(payload['kind'],payload['id']))
            if route == '/api/trash/delete':
                return self.response(200, self.server.trash.delete(payload['kind'],payload['id'],payload['signature']))
            if route == '/api/trash/restore':
                return self.response(200, self.server.trash.restore(payload['batch_id']))
            if route == '/api/ledger/order':
                return self.response(200, self.server.ledger.save_order(payload['kind'],payload['id'],payload))
            if route == '/api/library/reuse':
                return self.response(200, self.server.library.reuse(payload['id'], payload.get('type', 'invoice')))
            if route == '/api/backup-link':
                ticket = secrets.token_urlsafe(32)
                with self.server.ticket_lock:
                    self.server.download_tickets = {k: v for k, v in self.server.download_tickets.items() if v > time.monotonic()}
                    self.server.download_tickets[ticket] = time.monotonic() + 120
                return self.response(200, {'url': '/download/backup?ticket=' + ticket})
            if route == '/api/ledger/preview':
                try:
                    content = base64.b64decode(payload.get('content', ''), validate=True)
                except (ValueError, TypeError):
                    raise ValueError('Fichier invalide.')
                return self.response(200, parse_odt(content, payload.get('filename', 'Tableau ODT')))
            if route == '/api/ledger/import':
                return self.response(200, self.server.ledger.import_rows(payload.get('rows')))
            if route == '/api/ledger/save':
                return self.response(200, self.server.ledger.save(payload.get('data', {}), payload.get('id', ''), payload.get('revision')))
            if route == '/api/ledger/payment':
                return self.response(200, self.server.ledger.add_payment(payload['id'], payload))
            if route == '/api/ledger/delete':
                return self.response(200, self.server.ledger.delete(payload['id'], payload['revision']))
            if route == '/api/company':
                return self.response(200, store.save_company(payload))
            if route == '/api/numbering':
                return self.response(200, store.save_numbering(payload))
            if route == '/api/client':
                return self.response(200, store.save_client(payload.get('data', {}), payload.get('id', '')))
            if route == '/api/project':
                return self.response(200, store.save_project(payload.get('data', {}), payload.get('id', '')))
            if route == '/api/new':
                doc_type = payload.get('type', 'invoice')
                if doc_type not in {'invoice', 'quote'}:
                    raise ValueError('Crée un avoir depuis la facture d’origine.')
                return self.response(200, store.new(doc_type))
            if route == '/api/save':
                return self.response(200, store.save(payload['id'], payload['data'], payload['revision']))
            if route == '/api/issue':
                workspace=self.server.workspace
                if workspace:
                    with workspace.lock:
                        document=store.issue(payload['id'],payload['revision'],payload.get('export_details',{}))
                        if document['type']=='invoice':document['pdf_file']=workspace.export_invoice(document['id'])
                else:document=store.issue(payload['id'],payload['revision'],payload.get('export_details',{}))
                return self.response(200,document)
            if route == '/api/invoice-file':
                if not self.server.workspace:raise ValueError('Choisissez votre dossier dans Facto pour enregistrer automatiquement les factures.')
                return self.response(200,self.server.workspace.export_invoice(payload['id'],force=True))
            if route == '/api/convert':
                return self.response(200, store.convert(payload['id']))
            if route == '/api/credit':
                return self.response(200, store.convert(payload['id'], credit=True))
            if route == '/api/payment':
                return self.response(200, store.add_payment(payload['id'], payload))
            if route == '/api/quote-state':
                return self.response(200, store.quote_state(payload['id'], payload['state']))
            if route == '/api/delete-draft':
                store.delete_draft(payload['id'])
                return self.response(200, {'ok': True})
            if route == '/api/specimen':
                return self.response(200, specimen(store, 'quote' if payload.get('type') == 'quote' else 'invoice'))
            if route == '/api/shutdown':
                self.response(200, {'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            return self.response(404, {'error': 'Commande introuvable.'})
        except (ValueError, KeyError, TypeError, sqlite3.IntegrityError) as error:
            return self.response(400, {'error': str(error)})
        except Exception:
            return self.response(500, {'error': 'L’action n’a pas abouti. Réessaie après avoir vérifié les informations.'})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=47833)
    parser.add_argument('--data-dir', type=Path, default=ROOT / '.data')
    parser.add_argument('--open-browser', action='store_true')
    args = parser.parse_args()
    store = Store(args.data_dir)
    try:
        server = Server(('127.0.0.1', args.port), store)
    except OSError:
        if args.open_browser:
            try:
                with urlopen(f'http://127.0.0.1:{args.port}/health', timeout=2) as response:
                    if json.load(response).get('app') == 'facto':
                        webbrowser.open(f'http://127.0.0.1:{args.port}/')
                        return 0
            except Exception:
                pass
        print('Ce port est occupé. Relancer avec --port 47834.', flush=True)
        return 1
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    print('Facto : ' + url, flush=True)
    if args.open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
