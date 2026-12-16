"""Accès admin à distance : appairage, sécurité de la passerelle et parcours complet sur base fictive."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from app import Server
from core import Store
from remote import (AdminConnection, AdminProxy, RemoteAccess, RemoteClient, RemoteError, _peer_allowed,
                    parse_host, PAIRING_ATTEMPTS)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class RemoteTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / '.test-temp'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.clock = Clock()
        # PC principal fictif : base isolée, passerelle sur la boucle locale.
        self.server = Server(('127.0.0.1', 0), Store(self.root / 'principal'))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.access = RemoteAccess(self.root / 'profil-principal', port=0, bind_hosts=['127.0.0.1'], clock=self.clock, version='test')
        self.access.attach(self.server)
        self.addCleanup(self.access.close)

    # Outils -------------------------------------------------------------------------
    def gateway_port(self):
        self.assertIsNotNone(self.access.gateway)
        return self.access.gateway.server_address[1]

    def pair_admin(self, name='PC de test'):
        self.access.set_enabled(True)
        code = self.access.start_pairing()['pairing']['code']
        connection = AdminConnection(self.root / 'profil-admin')
        connection.pair(f'127.0.0.1:{self.gateway_port()}', code, name)
        return connection

    def start_proxy(self, connection):
        proxy = AdminProxy(('127.0.0.1', 0), connection)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        return proxy

    def call(self, port, path, payload=None, token=None):
        headers = {'Host': f'127.0.0.1:{port}'}
        if token:
            headers['X-Facto-Token'] = token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers['Content-Type'] = 'application/json'
        request = Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def local(self, path, payload=None):
        status, body = self.call(self.server.server_address[1], path, payload, self.server.token)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    # Appairage ----------------------------------------------------------------------
    def test_gateway_stays_closed_until_enabled(self):
        self.assertIsNone(self.access.gateway)
        with self.assertRaises(ValueError):
            self.access.start_pairing()
        self.access.set_enabled(True)
        self.assertIsNotNone(self.access.gateway)
        self.access.set_enabled(False)
        self.assertIsNone(self.access.gateway)

    def test_pairing_code_is_single_use_limited_and_expires(self):
        self.access.set_enabled(True)
        code = self.access.start_pairing()['pairing']['code']
        with self.assertRaisesRegex(PermissionError, 'incorrect'):
            self.access.pair('ZZZZ-ZZZZ', 'Intrus')
        result = self.access.pair(code.lower(), 'PC admin')
        self.assertTrue(result['secret'])
        with self.assertRaisesRegex(PermissionError, 'Aucun code'):
            self.access.pair(code, 'Second essai')
        # Trop d'essais : le code est détruit.
        code = self.access.start_pairing()['pairing']['code']
        for _ in range(PAIRING_ATTEMPTS - 1):
            with self.assertRaises(PermissionError):
                self.access.pair('ZZZZZZZZ', 'Intrus')
        with self.assertRaisesRegex(PermissionError, 'Trop'):
            self.access.pair('ZZZZZZZZ', 'Intrus')
        with self.assertRaises(PermissionError):
            self.access.pair(code, 'Trop tard')
        # Expiration après 10 minutes.
        code = self.access.start_pairing()['pairing']['code']
        self.clock.now += 601
        with self.assertRaisesRegex(PermissionError, 'Aucun code'):
            self.access.pair(code, 'Trop tard')
        self.assertEqual(len(self.access.status()['devices']), 1)

    def test_secrets_are_never_stored_in_clear(self):
        connection = self.pair_admin()
        secret = connection.client.secret
        principal = (self.root / 'profil-principal' / 'remote-access.json').read_text(encoding='utf-8')
        admin = (self.root / 'profil-admin' / 'admin-connection.json').read_text(encoding='utf-8')
        self.assertNotIn(secret, principal)
        self.assertNotIn(secret, admin)
        self.assertIn('dpapi:', admin)
        # Le secret chiffré se relit sur le même compte Windows.
        self.assertEqual(AdminConnection(self.root / 'profil-admin').client.secret, secret)

    # Sécurité de la passerelle ------------------------------------------------------
    def test_gateway_refuses_unknown_revoked_or_disabled_access(self):
        connection = self.pair_admin()
        port = self.gateway_port()
        with self.assertRaises(RemoteError) as caught:
            RemoteClient('127.0.0.1', port).json('GET', '/api/status')
        self.assertEqual(caught.exception.status, 401)
        with self.assertRaises(RemoteError):
            RemoteClient('127.0.0.1', port, connection.client.device_id, 'mauvais-secret').json('GET', '/api/status')
        self.assertIn('documents', connection.client.json('GET', '/api/status'))
        # Actions réservées au PC principal.
        for path in ('/api/shutdown', '/api/backup-link'):
            with self.assertRaises(RemoteError) as caught:
                connection.client.json('POST', path, {})
            self.assertEqual(caught.exception.status, 403)
        self.access.revoke(connection.client.device_id)
        with self.assertRaises(RemoteError) as caught:
            connection.client.json('GET', '/api/status')
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(connection.state()['revoked'], True)

    def test_only_private_network_peers_and_valid_addresses(self):
        self.assertTrue(_peer_allowed('100.101.102.103'))
        self.assertTrue(_peer_allowed('127.0.0.1'))
        self.assertFalse(_peer_allowed('192.168.1.20'))
        self.assertFalse(_peer_allowed('8.8.8.8'))
        self.assertEqual(parse_host('pc-bureau'), ('pc-bureau', 47900))
        self.assertEqual(parse_host('http://100.64.1.2:5000/'), ('100.64.1.2', 5000))
        for bad in ('', 'pc bureau', 'pc/../x', 'a:99999'):
            with self.assertRaises(ValueError):
                parse_host(bad)

    def test_gateway_page_never_reveals_principal_session_token(self):
        connection = self.pair_admin()
        status, page, _ = connection.client.fetch('GET', '/')
        self.assertEqual(status, 200)
        self.assertNotIn(self.server.token.encode(), page)
        self.assertIn(b'__SESSION_TOKEN__', page)

    # Parcours complet via le relais du PC admin ------------------------------------
    def test_admin_works_on_the_same_database(self):
        connection = self.pair_admin('PC de Léo')
        proxy = self.start_proxy(connection)
        port = proxy.server_address[1]
        # La page reçue par l'admin porte le jeton du relais, pas celui du PC principal.
        status, page = self.call(port, '/')
        self.assertEqual(status, 200)
        self.assertIn(proxy.token.encode(), page)
        self.assertNotIn(self.server.token.encode(), page)
        # Sans jeton du relais, rien ne passe.
        self.assertEqual(self.call(port, '/api/status')[0], 403)
        # L'admin crée un brouillon : il apparaît immédiatement sur le PC principal.
        status, body = self.call(port, '/api/new', {'type': 'invoice'}, proxy.token)
        self.assertEqual(status, 200, body)
        created = json.loads(body)
        ids = [d['id'] for d in self.local('/api/status')['documents']]
        self.assertIn(created['id'], ids)
        changes = self.local('/api/changes')
        self.assertEqual(changes['origin'], 'remote:' + connection.client.device_id)
        # « Arrêter Facto » côté admin ne coupe jamais le PC principal.
        self.assertEqual(self.call(port, '/api/shutdown', {}, proxy.token)[0], 200)
        self.assertIn('documents', self.local('/api/status'))
        # Le PC principal enregistre : l'ancienne révision de l'admin est refusée, sans écrasement.
        saved = self.local('/api/save', {'id': created['id'], 'data': created['data'], 'revision': created['revision']})
        status, body = self.call(port, '/api/save', {'id': created['id'], 'data': created['data'], 'revision': created['revision']}, proxy.token)
        self.assertEqual(status, 400)
        self.assertIn('autre PC', json.loads(body)['error'])
        self.assertEqual(self.local('/api/document?id=' + created['id'])['revision'], saved['revision'])

    def test_both_sides_see_who_has_a_draft_open(self):
        connection = self.pair_admin('PC de Léo')
        proxy = self.start_proxy(connection)
        port = proxy.server_address[1]
        draft = self.local('/api/new', {'type': 'quote'})
        self.assertEqual(self.local('/api/editing', {'id': draft['id'], 'active': True})['others'], [])
        status, body = self.call(port, '/api/editing', {'id': draft['id'], 'active': True}, proxy.token)
        self.assertEqual(json.loads(body)['others'], ['le PC principal'])
        self.assertEqual(self.local('/api/editing', {'id': draft['id'], 'active': True})['others'], ['PC de Léo'])
        self.assertEqual(self.access.active_devices()[0]['name'], 'PC de Léo')
        # L'admin ferme le brouillon : le PC principal n'est plus prévenu.
        self.call(port, '/api/editing', {'id': draft['id'], 'active': False}, proxy.token)
        self.assertEqual(self.local('/api/editing', {'id': draft['id'], 'active': True})['others'], [])
        # La présence ne compte pas comme une modification des données.
        before = self.local('/api/changes')['seq']
        self.local('/api/editing', {'id': draft['id'], 'active': True})
        self.assertEqual(self.local('/api/changes')['seq'], before)

    def test_admin_shows_connect_page_when_principal_is_off(self):
        connection = self.pair_admin()
        proxy = self.start_proxy(connection)
        self.access.set_enabled(False)
        status, page = self.call(proxy.server_address[1], '/')
        self.assertEqual(status, 200)
        self.assertIn(b'admin-connect.js', page)
        state = connection.state()
        self.assertFalse(state['reachable'])
        self.assertTrue(state['error'])


if __name__ == '__main__':
    unittest.main()
