"""Accès admin à distance.

Le Facto principal (celui qui possède la base) peut ouvrir une passerelle sur son
adresse Tailscale. Un PC admin appairé s'y connecte et utilise la même interface,
sur la même base : il n'existe jamais de seconde copie des factures.

Sécurité :
- la passerelle n'écoute que sur l'adresse du réseau privé Tailscale (100.64.0.0/10) ;
- chaque PC admin est autorisé une fois, avec un code à usage unique affiché sur le
  PC principal (10 minutes, 5 essais) ;
- le PC principal ne garde que l'empreinte SHA-256 du secret de chaque PC admin ;
- côté admin, le secret est chiffré pour le compte Windows (DPAPI) ;
- les réglages de l'accès à distance ne sont modifiables que sur le PC principal.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

REMOTE_PORT = 47900
PAIRING_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
PAIRING_LIFETIME = 600
PAIRING_ATTEMPTS = 5
PRESENCE_SECONDS = 20
TAILSCALE_NET = ipaddress.ip_network('100.64.0.0/10')
STATIC = Path(__file__).resolve().parent / 'static'
MAX_BODY = 1_500_000
FORWARDED_HEADERS = ('Content-Type', 'Content-Disposition', 'Content-Security-Policy', 'Cache-Control',
                     'X-Content-Type-Options', 'Referrer-Policy')
UNREACHABLE = ('Impossible de joindre le PC principal. Vérifiez qu’il est allumé, que Facto y est ouvert '
               'avec l’accès à distance activé, et que Tailscale est connecté sur les deux PC.')
NOT_AUTHORIZED = 'Ce PC n’est pas (ou plus) autorisé sur le PC principal. Refaites l’appairage.'


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('wb') as output:
            output.write(json.dumps(value, ensure_ascii=False, indent=1).encode('utf-8'))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _hash(secret):
    return hashlib.sha256(str(secret).encode('utf-8')).hexdigest()


def clean_device_name(value):
    name = re.sub(r'[\x00-\x1f<>]', '', str(value or '')).strip()[:40]
    return name or 'PC admin'


def tailscale_addresses():
    """Adresses IPv4 de ce PC sur le réseau privé Tailscale."""
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:
        # Adresse source utilisée pour joindre le DNS interne de Tailscale (aucun paquet n'est envoyé).
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('100.100.100.100', 53))
            found.add(probe.getsockname()[0])
    except OSError:
        pass
    result = []
    for address in found:
        try:
            if ipaddress.ip_address(address) in TAILSCALE_NET and address != '100.100.100.100':
                result.append(address)
        except ValueError:
            continue
    return sorted(result)


class RemoteAccess:
    """Réglages et état de l'accès à distance sur le PC principal."""

    def __init__(self, profile, port=REMOTE_PORT, bind_hosts=None, clock=time.time, addresses=tailscale_addresses, version=''):
        self.path = Path(profile) / 'remote-access.json'
        self.version = version
        self.port = port
        self.bind_hosts = list(bind_hosts) if bind_hosts else None
        self.clock = clock
        self._addresses = addresses
        self.lock = threading.RLock()
        self.pairing = None
        self.seen = {}
        self.gateway = None
        self.local_server = None
        self.error = ''
        self.config = self._load()

    def _load(self):
        data = _read_json(self.path)
        devices = [d for d in data.get('devices', []) if isinstance(d, dict)
                   and isinstance(d.get('id'), str) and isinstance(d.get('secret_hash'), str)]
        return {'enabled': data.get('enabled') is True, 'devices': devices}

    def _save(self):
        _write_json(self.path, self.config)

    @property
    def enabled(self):
        return self.config['enabled']

    def set_enabled(self, value):
        with self.lock:
            self.config['enabled'] = value is True
            if not self.config['enabled']:
                self.pairing = None
            self._save()
        self.ensure()
        return self.status()

    def start_pairing(self):
        with self.lock:
            if not self.enabled:
                raise ValueError('Activez d’abord l’accès à distance.')
            code = ''.join(secrets.choice(PAIRING_ALPHABET) for _ in range(8))
            self.pairing = {'code': code, 'expires': self.clock() + PAIRING_LIFETIME, 'attempts': 0}
        return self.status()

    def cancel_pairing(self):
        with self.lock:
            self.pairing = None
        return self.status()

    def pair(self, code, name):
        with self.lock:
            pairing = self.pairing
            if not self.enabled or not pairing or pairing['expires'] < self.clock():
                self.pairing = None
                raise PermissionError('Aucun code n’est actif sur le PC principal. Affichez un nouveau code dans '
                                      '« Accès à distance ».')
            pairing['attempts'] += 1
            given = re.sub(r'[^A-Z0-9]', '', str(code or '').upper())
            if not hmac.compare_digest(given.encode(), pairing['code'].encode()):
                if pairing['attempts'] >= PAIRING_ATTEMPTS:
                    self.pairing = None
                    raise PermissionError('Trop d’essais. Affichez un nouveau code sur le PC principal.')
                raise PermissionError('Code incorrect. Vérifiez le code affiché sur le PC principal.')
            self.pairing = None
            secret = secrets.token_urlsafe(32)
            device = {'id': uuid.uuid4().hex, 'name': clean_device_name(name), 'secret_hash': _hash(secret),
                      'created': datetime.now().isoformat(timespec='seconds')}
            self.config['devices'].append(device)
            self._save()
            self.seen[device['id']] = self.clock()
        return {'device_id': device['id'], 'secret': secret, 'name': device['name']}

    def authenticate(self, header):
        """Vérifie l'en-tête « Authorization: Facto <id>:<secret> » et renvoie le PC autorisé."""
        if not self.enabled or not isinstance(header, str) or not header.startswith('Facto '):
            return None
        device_id, _, secret = header[6:].strip().partition(':')
        if not device_id or not secret:
            return None
        expected = _hash(secret)
        with self.lock:
            for device in self.config['devices']:
                same_id = hmac.compare_digest(device['id'].encode(), device_id.encode())
                if same_id and hmac.compare_digest(device['secret_hash'].encode(), expected.encode()):
                    self.seen[device['id']] = self.clock()
                    return {'id': device['id'], 'name': device['name']}
        return None

    def revoke(self, device_id):
        with self.lock:
            before = len(self.config['devices'])
            self.config['devices'] = [d for d in self.config['devices'] if d['id'] != device_id]
            if len(self.config['devices']) == before:
                raise ValueError('Ce PC n’est plus dans la liste.')
            self.seen.pop(device_id, None)
            self._save()
        return self.status()

    def active_devices(self):
        limit = self.clock() - PRESENCE_SECONDS
        with self.lock:
            return [{'id': d['id'], 'name': d['name']} for d in self.config['devices']
                    if self.seen.get(d['id'], 0) >= limit]

    def status(self):
        with self.lock:
            pairing = None
            if self.pairing and self.pairing['expires'] >= self.clock():
                code = self.pairing['code']
                pairing = {'code': code[:4] + '-' + code[4:],
                           'seconds_left': int(self.pairing['expires'] - self.clock())}
            active = {d['id'] for d in self.active_devices()}
            gateway = self.gateway
            return {
                'enabled': self.enabled,
                'running': gateway is not None,
                'address': gateway.server_address[0] if gateway else '',
                'port': self.port,
                'hostname': socket.gethostname(),
                'error': self.error if self.enabled and not gateway else '',
                'pairing': pairing,
                'devices': [{'id': d['id'], 'name': d['name'], 'created': d.get('created', ''),
                             'active': d['id'] in active} for d in self.config['devices']],
            }

    # Passerelle réseau ---------------------------------------------------------------
    def attach(self, local_server):
        self.local_server = local_server
        local_server.remote = self
        self.ensure()

    def ensure(self):
        """Ouvre, garde ou ferme la passerelle selon les réglages et l'état de Tailscale."""
        with self.lock:
            if not self.enabled or self.local_server is None:
                self._stop()
                return
            hosts = self.bind_hosts or self._addresses()
            if self.gateway and self.gateway.server_address[0] in hosts:
                return
            self._stop()
            if not hosts:
                self.error = ('Tailscale n’est pas connecté sur ce PC. Ouvrez Tailscale et connectez-vous : '
                              'l’accès à distance démarrera tout seul.')
                return
            try:
                gateway = Gateway((hosts[0], self.port), self, self.local_server)
            except OSError:
                self.error = f'Le port {self.port} est déjà utilisé sur ce PC. Fermez l’autre Facto puis réessayez.'
                return
            self.gateway, self.error = gateway, ''
            threading.Thread(target=gateway.serve_forever, daemon=True).start()
            logging.info('Remote gateway listening on %s:%s', hosts[0], self.port)

    def _stop(self):
        gateway, self.gateway = self.gateway, None
        if gateway:
            threading.Thread(target=lambda: (gateway.shutdown(), gateway.server_close()), daemon=True).start()

    def close(self):
        with self.lock:
            self._stop()


class Gateway(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, access, local_server):
        super().__init__(address, GatewayHandler)
        self.access = access
        self.local = local_server


def _peer_allowed(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip in TAILSCALE_NET or ip.is_loopback


class GatewayHandler(BaseHTTPRequestHandler):
    server: Gateway
    protocol_version = 'HTTP/1.0'

    def log_message(self, *_):
        pass

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get('Content-Length', '0') or 0)
        if not 0 <= length <= MAX_BODY:
            raise ValueError('Données trop volumineuses.')
        return self.rfile.read(length) if length else b''

    def handle_request(self, method):
        if not _peer_allowed(self.client_address[0]):
            return self.send_json(403, {'error': 'Accès réservé au réseau privé.'})
        path = urlsplit(self.path).path
        if method == 'POST' and path == '/remote/pair':
            try:
                payload = json.loads(self.read_body() or b'{}')
                if not isinstance(payload, dict):
                    raise ValueError
                result = self.server.access.pair(payload.get('code'), payload.get('name'))
            except PermissionError as error:
                return self.send_json(403, {'error': str(error)})
            except ValueError:
                return self.send_json(400, {'error': 'Demande invalide.'})
            result['company'] = self.company_name()
            return self.send_json(200, result)
        device = self.server.access.authenticate(self.headers.get('Authorization', ''))
        if not device:
            return self.send_json(401, {'error': NOT_AUTHORIZED})
        local = self.server.local
        if path == '/remote/hello':
            return self.send_json(200, {'app': 'facto', 'version': self.server.access.version, 'company': self.company_name(),
                                        'device': device['name'], 'workspace_ready': not local.workspace_pending})
        if path in {'/api/shutdown', '/download/backup', '/api/backup-link'}:
            return self.send_json(403, {'error': 'Action réservée au PC principal.'})
        if method == 'GET' and path == '/':
            if local.workspace_pending:
                return self.send_json(409, {'error': 'Le PC principal n’a pas encore choisi son dossier Facto.'})
            page = (STATIC / 'index.html').read_text(encoding='utf-8').replace('__DESKTOP_MODE__', 'true')
            body = page.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return self.wfile.write(body)
        return self.forward(method, device)

    def forward(self, method, device):
        try:
            body = self.read_body() if method == 'POST' else None
        except ValueError as error:
            return self.send_json(413, {'error': str(error)})
        port = self.server.local.server_address[1]
        headers = {'Host': f'127.0.0.1:{port}', 'X-Facto-Token': self.server.local.token,
                   'X-Facto-Remote': device['id'], 'X-Facto-Remote-Name': quote(device['name'], safe='')}
        if body is not None:
            headers['Content-Type'] = self.headers.get('Content-Type', 'application/json')
            headers['Content-Length'] = str(len(body))
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=300)
        try:
            connection.request(method, self.path, body=body, headers=headers)
            response = connection.getresponse()
            self.send_response(response.status)
            for name in FORWARDED_HEADERS:
                value = response.getheader(name)
                if value:
                    self.send_header(name, value)
            length = response.getheader('Content-Length')
            if length:
                self.send_header('Content-Length', length)
            self.end_headers()
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.send_json(502, {'error': 'Facto ne répond pas sur le PC principal.'})
        finally:
            connection.close()

    def company_name(self):
        try:
            return self.server.local.store.status()['company'].get('name', '')
        except Exception:
            return ''

    def do_GET(self):
        self.handle_request('GET')

    def do_POST(self):
        self.handle_request('POST')


# Côté PC admin ---------------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_ulong), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    """Chiffre ou déchiffre pour le compte Windows courant."""
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(data, len(data))
    source, output = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not function(ctypes.byref(source), None, None, None, None, 0x01, ctypes.byref(output)):
        raise OSError('Le secret de connexion n’a pas pu être lu sur ce compte Windows.')
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def protect_secret(secret):
    if os.name != 'nt':
        return 'plain:' + secret
    return 'dpapi:' + base64.b64encode(_dpapi(secret.encode('utf-8'), True)).decode('ascii')


def unprotect_secret(value):
    if value.startswith('plain:'):
        return value[6:]
    if value.startswith('dpapi:'):
        return _dpapi(base64.b64decode(value[6:]), False).decode('utf-8')
    raise OSError('Secret de connexion illisible.')


def parse_host(value):
    """Accepte « pc-bureau », « 100.101.102.103 » ou « pc-bureau:47900 »."""
    text = str(value or '').strip()
    text = re.sub(r'^https?://', '', text, flags=re.I).rstrip('/')
    host, port = text, REMOTE_PORT
    match = re.fullmatch(r'(.+):(\d{1,5})', text)
    if match and ':' not in match.group(1):
        host, port = match.group(1), int(match.group(2))
    if not re.fullmatch(r'[A-Za-z0-9.\-]{1,253}', host) or not 0 < port < 65536:
        raise ValueError('Adresse invalide. Saisissez le nom Tailscale du PC principal (ex. pc-bureau) ou son adresse 100.x.x.x.')
    return host, port


class RemoteClient:
    def __init__(self, host, port, device_id='', secret='', timeout=20):
        self.host, self.port, self.device_id, self.secret, self.timeout = host, port, device_id, secret, timeout

    def request(self, method, path, body=None, headers=None, timeout=None):
        """Renvoie (statut, en-têtes, réponse HTTP ouverte, connexion). L'appelant ferme la connexion."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=timeout or self.timeout)
        sent = dict(headers or {})
        if self.device_id:
            sent['Authorization'] = f'Facto {self.device_id}:{self.secret}'
        if body is not None:
            sent.setdefault('Content-Type', 'application/json')
            sent['Content-Length'] = str(len(body))
        try:
            connection.request(method, path, body=body, headers=sent)
            response = connection.getresponse()
        except (OSError, http.client.HTTPException):
            connection.close()
            raise ConnectionError(UNREACHABLE)
        return response, connection

    def fetch(self, method, path, body=None, timeout=None):
        response, connection = self.request(method, path, body, timeout=timeout)
        try:
            return response.status, response.read(), {k: v for k, v in response.getheaders()}
        except (OSError, http.client.HTTPException):
            raise ConnectionError(UNREACHABLE)
        finally:
            connection.close()

    def json(self, method, path, payload=None, timeout=None):
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        status, content, _ = self.fetch(method, path, body, timeout)
        try:
            data = json.loads(content or b'{}')
        except ValueError:
            data = {}
        if status != 200:
            raise RemoteError(status, data.get('error') or 'Le PC principal a refusé la demande.')
        return data


class RemoteError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class AdminConnection:
    """Connexion mémorisée du PC admin vers le PC principal."""

    def __init__(self, profile):
        self.path = Path(profile) / 'admin-connection.json'
        self.lock = threading.RLock()
        self.client = None
        self.info = {}
        self.load()

    def load(self):
        data = _read_json(self.path)
        self.client, self.info = None, {}
        if not all(isinstance(data.get(k), str) and data.get(k) for k in ('host', 'device_id', 'secret')):
            return
        try:
            secret = unprotect_secret(data['secret'])
            port = int(data.get('port', REMOTE_PORT))
        except (OSError, ValueError, TypeError):
            return
        self.client = RemoteClient(data['host'], port, data['device_id'], secret)
        self.info = {'host': data['host'], 'port': port, 'name': data.get('name', ''), 'company': data.get('company', '')}

    @property
    def configured(self):
        return self.client is not None

    def pair(self, address, code, name):
        host, port = parse_host(address)
        if not re.sub(r'[^A-Za-z0-9]', '', str(code or '')):
            raise ValueError('Saisissez le code affiché sur le PC principal.')
        result = RemoteClient(host, port).json('POST', '/remote/pair', {'code': code, 'name': clean_device_name(name)})
        with self.lock:
            _write_json(self.path, {'host': host, 'port': port, 'device_id': result['device_id'],
                                    'secret': protect_secret(result['secret']), 'name': result['name'],
                                    'company': result.get('company', '')})
            self.load()
        return self.info

    def forget(self):
        with self.lock:
            self.path.unlink(missing_ok=True)
            self.load()

    def state(self):
        if not self.configured:
            return {'configured': False}
        result = {'configured': True, **self.info, 'reachable': False, 'error': ''}
        try:
            hello = self.client.json('GET', '/remote/hello', timeout=8)
            result.update(reachable=True, company=hello.get('company', ''), version=hello.get('version', ''),
                          workspace_ready=hello.get('workspace_ready', True))
            if not hello.get('workspace_ready', True):
                result['error'] = 'Le PC principal n’a pas encore choisi son dossier Facto.'
        except RemoteError as error:
            result['error'] = str(error)
            result['revoked'] = error.status == 401
        except ConnectionError as error:
            result['error'] = str(error)
        return result


class AdminProxy(ThreadingHTTPServer):
    """Serveur local du PC admin : l'interface parle à lui, il relaie vers le PC principal."""
    daemon_threads = True

    def __init__(self, address, connection):
        super().__init__(address, AdminProxyHandler)
        self.connection = connection
        self.token = secrets.token_urlsafe(32)
        self.desktop = True


LOCAL_ADMIN_ASSETS = {'/admin-connect.js': 'text/javascript; charset=utf-8', '/style.css': 'text/css; charset=utf-8',
                      '/glass.css': 'text/css; charset=utf-8', '/remote.css': 'text/css; charset=utf-8'}


class AdminProxyHandler(BaseHTTPRequestHandler):
    server: AdminProxy
    protocol_version = 'HTTP/1.0'

    def log_message(self, *_):
        pass

    def send_body(self, status, body, mime):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if mime.startswith('text/html'):
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-src blob:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, payload):
        self.send_body(status, payload, 'application/json; charset=utf-8')

    def valid_host(self):
        port = self.server.server_address[1]
        return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

    def authorized(self):
        return self.valid_host() and hmac.compare_digest(self.headers.get('X-Facto-Token', ''), self.server.token)

    def connect_page(self):
        page = (STATIC / 'admin-connect.html').read_text(encoding='utf-8').replace('__SESSION_TOKEN__', self.server.token)
        self.send_body(200, page, 'text/html; charset=utf-8')

    def read_payload(self):
        length = int(self.headers.get('Content-Length', '0') or 0)
        if not 0 <= length <= MAX_BODY:
            raise ValueError('Données trop volumineuses.')
        return self.rfile.read(length) if length else b''

    def do_GET(self):
        self.relay('GET')

    def do_POST(self):
        self.relay('POST')

    def relay(self, method):
        if not self.valid_host():
            return self.send_json(403, {'error': 'Accès local requis.'})
        path = urlsplit(self.path).path
        connection = self.server.connection
        if method == 'GET' and path == '/':
            if not connection.configured:
                return self.connect_page()
            try:
                status, content, _ = connection.client.fetch('GET', '/', timeout=10)
            except ConnectionError:
                return self.connect_page()
            if status != 200:
                return self.connect_page()
            page = content.decode('utf-8').replace('__SESSION_TOKEN__', self.server.token)
            return self.send_body(200, page, 'text/html; charset=utf-8')
        if path == '/favicon.ico':
            return self.send_body(204, b'', 'image/x-icon')
        if method == 'GET' and not path.startswith(('/api/', '/admin/')):
            return self.static_asset(path)
        if not self.authorized():
            return self.send_json(403, {'error': 'Rouvrez Facto admin pour renouveler la session.'})
        try:
            body = self.read_payload() if method == 'POST' else None
        except ValueError as error:
            return self.send_json(413, {'error': str(error)})
        if path.startswith('/admin/'):
            return self.admin_route(method, path, body)
        if path == '/api/shutdown':
            return self.send_json(200, {'ok': True})
        if not connection.configured:
            return self.send_json(409, {'error': 'Ce PC n’est connecté à aucun PC principal.'})
        try:
            response, remote = connection.client.request(method, self.path, body,
                                                         {'Content-Type': self.headers.get('Content-Type', 'application/json')} if body is not None else None,
                                                         timeout=300)
        except ConnectionError as error:
            return self.send_json(502, {'error': str(error)})
        try:
            self.send_response(response.status)
            for name in FORWARDED_HEADERS:
                value = response.getheader(name)
                if value:
                    self.send_header(name, value)
            length = response.getheader('Content-Length')
            if length:
                self.send_header('Content-Length', length)
            self.end_headers()
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (OSError, http.client.HTTPException):
            pass
        finally:
            remote.close()

    def static_asset(self, path):
        connection = self.server.connection
        if connection.configured and path not in {'/admin-connect.js'}:
            try:
                status, content, headers = connection.client.fetch('GET', path, timeout=15)
                if status == 200:
                    return self.send_body(200, content, headers.get('Content-Type', 'application/octet-stream'))
            except ConnectionError:
                pass
        if path in LOCAL_ADMIN_ASSETS:
            return self.send_body(200, (STATIC / path[1:]).read_bytes(), LOCAL_ADMIN_ASSETS[path])
        return self.send_json(404, {'error': 'Page introuvable.'})

    def admin_route(self, method, path, body):
        connection = self.server.connection
        try:
            if method == 'GET' and path == '/admin/state':
                return self.send_json(200, connection.state())
            if method == 'POST' and path == '/admin/pair':
                payload = json.loads(body or b'{}')
                if not isinstance(payload, dict):
                    raise ValueError('Données invalides.')
                return self.send_json(200, connection.pair(payload.get('host'), payload.get('code'), payload.get('name')))
            if method == 'POST' and path == '/admin/forget':
                connection.forget()
                return self.send_json(200, {'ok': True})
            return self.send_json(404, {'error': 'Commande introuvable.'})
        except RemoteError as error:
            return self.send_json(400, {'error': str(error)})
        except (ConnectionError, ValueError) as error:
            return self.send_json(400, {'error': str(error)})
