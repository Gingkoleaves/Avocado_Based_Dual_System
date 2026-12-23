import http.client
import importlib.util
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


class HTTPTests(unittest.TestCase):
    def setUp(self):
        source = ROOT / 'server.py'
        self.assertTrue(source.is_file(), 'server.py implementation is missing')
        spec = importlib.util.spec_from_file_location('network_server', source)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        from network import Store, Manager
        from test_network import ControlFixture, AddressFixture
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / 'private')
        self.manager = Manager(ControlFixture(), AddressFixture(), self.store, timeout=0.1, poll_interval=0.005)
        self.server = self.module.make_server(self.manager, self.store, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.port = self.server.server_address[1]
        self.host = f'127.0.0.1:{self.port}'
        self.origin = 'http://' + self.host
        self.cookie = None
        self.csrf = None

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, method, path, data=None, headers=None):
        combined = {'Host': self.host}
        if self.cookie:
            combined['Cookie'] = self.cookie
        if data is not None:
            combined['Content-Type'] = 'application/json'
            combined['Origin'] = self.origin
            combined['X-CSRF-Token'] = self.csrf or ''
        combined.update(headers or {})
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        connection.request(method, path, body=json.dumps(data) if data is not None else None, headers=combined)
        response = connection.getresponse()
        body = response.read()
        output_headers = dict(response.getheaders())
        status = response.status
        connection.close()
        if output_headers.get('Content-Type', '').startswith('application/json'):
            body = json.loads(body)
        return status, output_headers, body

    def bootstrap(self):
        status, headers, body = self.request('GET', '/api/session')
        self.assertEqual(status, 200)
        self.cookie = headers['Set-Cookie'].split(';')[0]
        self.csrf = body['csrf']
        return headers, body

    def login(self):
        self.bootstrap()
        status, headers, body = self.request('POST', '/api/login', {'token': self.store.admin_token()})
        self.assertEqual(status, 200)
        self.cookie = headers['Set-Cookie'].split(';')[0]
        self.csrf = body['csrf']
        return headers, body

    def test_authentication_is_required_for_status_scan_and_mutation(self):
        for method, route, data in [('GET', '/api/status', None), ('POST', '/api/scan', {}),
                                    ('POST', '/api/disconnect', {'confirm_shared': True})]:
            with self.subTest(route=route):
                status, _, _ = self.request(method, route, data)
                self.assertIn(status, (401, 403))
        self.assertEqual(self.manager.control.commands, [])

    def test_login_rotates_session_and_cookie_is_protected(self):
        self.bootstrap()
        old_cookie = self.cookie
        status, headers, body = self.request('POST', '/api/login', {'token': self.store.admin_token()})
        self.assertEqual(status, 200)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        self.assertIn('Path=/', headers['Set-Cookie'])
        self.assertNotEqual(old_cookie, headers['Set-Cookie'].split(';')[0])
        self.assertNotIn(self.store.admin_token(), json.dumps(body))
        status, _, _ = self.request('GET', '/api/status')
        self.assertEqual(status, 401)

    def test_authenticated_status_and_scan_have_no_passwords(self):
        self.login()
        self.assertEqual(self.request('GET', '/api/status')[0], 200)
        status, headers, body = self.request('POST', '/api/scan', {})
        self.assertEqual(status, 200)
        self.assertEqual(body['networks'][0]['ssid'], 'Test WiFi')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertNotIn('Access-Control-Allow-Origin', headers)
        self.assertNotIn('password', json.dumps(body))

    def test_origin_csrf_host_and_fetch_metadata_are_enforced(self):
        self.login()
        for headers in ({'Origin': 'http://evil.test'}, {'Origin': ''}, {'Origin': 'null'},
                        {'X-CSRF-Token': 'bad'}, {'Host': 'evil.test'},
                        {'Host': self.host + '.evil.test'}, {'Sec-Fetch-Site': 'cross-site'}):
            with self.subTest(headers=headers):
                status, _, _ = self.request('POST', '/api/disconnect', {'confirm_shared': True}, headers)
                self.assertEqual(status, 403)
        self.assertNotIn('DISCONNECT', self.manager.control.commands)

    def test_login_itself_requires_same_origin_and_bootstrap_csrf(self):
        self.bootstrap()
        for extra in ({'Origin': 'http://evil.test'}, {'X-CSRF-Token': ''}):
            self.assertEqual(self.request('POST', '/api/login', {'token': self.store.admin_token()}, extra)[0], 403)

    def test_session_is_bound_to_authority_and_expires(self):
        self.login()
        other = f'10.0.2.2:{self.port}'
        self.assertEqual(self.request('GET', '/api/status', headers={'Host': other})[0], 401)
        with self.server.auth.lock:
            for entry in self.server.auth.sessions.values():
                entry['expires'] = time.monotonic() - 1
        self.assertEqual(self.request('GET', '/api/status')[0], 401)

    def test_logout_invalidates_session(self):
        self.login()
        self.assertEqual(self.request('POST', '/api/logout', {})[0], 200)
        self.assertEqual(self.request('GET', '/api/status')[0], 401)

    def test_wrong_token_is_rate_limited_without_logging_secret(self):
        self.bootstrap()
        for _ in range(5):
            status, _, body = self.request('POST', '/api/login', {'token': 'not-the-password'})
            self.assertEqual(status, 401)
            self.assertNotIn('not-the-password', json.dumps(body))
        self.assertEqual(self.request('POST', '/api/login', {'token': self.store.admin_token()})[0], 429)

    def test_oversized_body_and_unknown_fields_are_rejected(self):
        self.login()
        self.assertEqual(self.request('POST', '/api/connect', {'payload': 'x' * 9000})[0], 413)
        self.assertEqual(self.request('POST', '/api/scan', {'command': 'TERMINATE'})[0], 400)
        self.assertEqual(self.request('POST', '/api/unknown', {})[0], 404)
        self.assertEqual(self.request('POST', '/api/disconnect', {'confirm_shared': True}, {'Content-Type': 'text/plain'})[0], 415)

    def test_conflicting_body_framing_is_rejected(self):
        with socket.create_connection(('127.0.0.1', self.port), timeout=3) as stream:
            stream.sendall((f'POST /api/login HTTP/1.1\r\nHost: {self.host}\r\nContent-Length: 2\r\nContent-Length: 4\r\n\r\n{{}}').encode())
            self.assertIn(b' 400 ', stream.recv(4096).split(b'\r\n')[0])
        with socket.create_connection(('127.0.0.1', self.port), timeout=3) as stream:
            stream.sendall((f'POST /api/login HTTP/1.1\r\nHost: {self.host}\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n').encode())
            self.assertIn(b' 400 ', stream.recv(4096).split(b'\r\n')[0])

    def test_connect_is_async_and_real_state_machine_persists_success(self):
        self.login()
        self.request('POST', '/api/scan', {})
        status, _, body = self.request('POST', '/api/connect', {'bssid': '11:22:33:44:55:66', 'password': 'correct-password', 'remember': True, 'confirm_shared': True})
        self.assertEqual(status, 202)
        self.assertIn('id', body)
        end = time.monotonic() + 2
        while time.monotonic() < end:
            result = self.request('GET', '/api/status')[2]
            if result['operation']['state'] == 'succeeded':
                break
            time.sleep(0.01)
        self.assertEqual(result['operation']['state'], 'succeeded')
        self.assertEqual(result['remembered_ssid'], 'Test WiFi')
        self.assertNotIn('correct-password', json.dumps(result))

    def test_static_routes_cannot_read_credentials_or_traverse(self):
        for path in ('/../admin.token', '/%2e%2e/admin.token', '/network.json', '/app.js?token=oops'):
            self.assertEqual(self.request('GET', path)[0], 404)
        status, headers, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'<!doctype html>', body.lower())
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertIn("default-src 'self'", headers['Content-Security-Policy'])

    def test_non_loopback_listen_is_refused(self):
        with self.assertRaises(ValueError):
            self.module.make_server(self.manager, self.store, host='0.0.0.0', port=0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
