#!/usr/bin/env python3
import argparse
from collections import deque
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import signal
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from network import Manager, NetworkAddresses, NetworkError, Store, WpaControl


class HTTPFailure(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


class Auth:
    def __init__(self, token):
        self.digest = hashlib.sha256(token.encode()).digest()
        self.sessions = {}
        self.failures = deque()
        self.lock = threading.Lock()

    def _prune(self):
        now = time.monotonic()
        self.sessions = {key: value for key, value in self.sessions.items() if value['expires'] > now}
        while self.failures and self.failures[0] < now - 60:
            self.failures.popleft()

    def _new(self, authority, authenticated):
        if len(self.sessions) >= 64:
            candidates = [key for key, value in self.sessions.items() if not value['authenticated']]
            if not candidates:
                raise HTTPFailure(429, 'too_many_sessions')
            del self.sessions[candidates[0]]
        sid = secrets.token_urlsafe(32)
        record = {'authority': authority, 'authenticated': authenticated, 'csrf': secrets.token_urlsafe(32),
                  'expires': time.monotonic() + (3600 if authenticated else 300)}
        self.sessions[sid] = record
        return sid, dict(record)

    def session(self, sid, authority):
        with self.lock:
            self._prune()
            record = self.sessions.get(sid)
            if not record or record['authority'] != authority:
                return None
            return dict(record)

    def bootstrap(self, sid, authority):
        with self.lock:
            self._prune()
            record = self.sessions.get(sid)
            if record and record['authority'] == authority:
                return sid, dict(record)
            return self._new(authority, False)

    def login(self, sid, authority, token):
        with self.lock:
            self._prune()
            if len(self.failures) >= 5:
                raise HTTPFailure(429, 'login_rate_limited')
            candidate = hashlib.sha256(token.encode('utf-8')).digest()
            if not hmac.compare_digest(self.digest, candidate):
                self.failures.append(time.monotonic())
                raise HTTPFailure(401, 'invalid_token')
            self.sessions.pop(sid, None)
            return self._new(authority, True)

    def logout(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)


class SettingsServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, address, manager, store, demo=False):
        self.manager = manager
        self.auth = Auth(store.admin_token())
        self.demo = demo
        self.slots = threading.BoundedSemaphore(16)
        self.assets = {
            '/': ('text/html; charset=utf-8', (Path(__file__).parent / 'index.html').read_bytes()),
            '/app.js': ('application/javascript; charset=utf-8', (Path(__file__).parent / 'app.js').read_bytes()),
            '/style.css': ('text/css; charset=utf-8', (Path(__file__).parent / 'style.css').read_bytes()),
        }
        super().__init__(address, Handler)
        port = self.server_address[1]
        self.authorities = {f'{host}:{port}' for host in ('127.0.0.1', 'localhost', '10.0.2.2')}

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = 'OSYX-Network'
    sys_version = ''
    protocol_version = 'HTTP/1.0'

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        pass

    def _reply(self, status, payload, content_type='application/json; charset=utf-8', cookie=None):
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode() if isinstance(payload, dict) else payload
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if cookie is not None:
            self.send_header('Set-Cookie', 'osyx_session=' + cookie + '; Path=/; HttpOnly; SameSite=Strict' + ('; Max-Age=0' if not cookie else ''))
        self.end_headers()
        self.wfile.write(raw)

    def _context(self):
        hosts = self.headers.get_all('Host', [])
        if len(hosts) != 1 or hosts[0] not in self.server.authorities:
            raise HTTPFailure(403, 'invalid_host')
        if self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            raise HTTPFailure(403, 'cross_site_request')
        cookies = self.headers.get_all('Cookie', [])
        if len(cookies) > 1:
            raise HTTPFailure(400, 'invalid_cookie')
        try:
            jar = SimpleCookie()
            jar.load(cookies[0] if cookies else '')
            sid = jar['osyx_session'].value if 'osyx_session' in jar else ''
        except CookieError:
            sid = ''
        return hosts[0], sid, self.server.auth.session(sid, hosts[0])

    def _body(self):
        lengths = self.headers.get_all('Content-Length', [])
        if self.headers.get_all('Transfer-Encoding') or len(lengths) != 1 or not lengths[0].isdecimal():
            raise HTTPFailure(400, 'invalid_framing')
        length = int(lengths[0])
        if length > 8192:
            raise HTTPFailure(413, 'body_too_large')
        types = self.headers.get_all('Content-Type', [])
        if len(types) != 1 or types[0].lower().split(';')[0].strip() != 'application/json':
            raise HTTPFailure(415, 'json_required')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise HTTPFailure(400, 'incomplete_request')
        def object_pairs(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError('duplicate field')
                value[key] = item
            return value
        try:
            value = json.loads(raw.decode('utf-8'), object_pairs_hook=object_pairs,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError('constant')))
        except (ValueError, UnicodeError, RecursionError):
            raise HTTPFailure(400, 'invalid_json') from None
        if not isinstance(value, dict):
            raise HTTPFailure(400, 'json_object_required')
        return value

    def _get(self):
        authority, sid, session = self._context()
        if self.path in self.server.assets:
            kind, raw = self.server.assets[self.path]
            return self._reply(200, raw, kind)
        if self.path == '/api/session':
            sid, session = self.server.auth.bootstrap(sid, authority)
            return self._reply(200, {'authenticated': session['authenticated'], 'csrf': session['csrf'],
                                      'demo': self.server.demo}, cookie=sid)
        if self.path == '/api/status':
            if not session or not session['authenticated']:
                raise HTTPFailure(401, 'authentication_required')
            return self._reply(200, {**self.server.manager.status(), 'demo': self.server.demo})
        raise HTTPFailure(404, 'not_found')

    def _post(self):
        authority, sid, session = self._context()
        data = self._body()
        if self.path not in ('/api/login', '/api/logout', '/api/scan', '/api/connect', '/api/disconnect', '/api/reconnect'):
            raise HTTPFailure(404, 'not_found')
        if self.headers.get_all('Origin', []) != ['http://' + authority]:
            raise HTTPFailure(403, 'invalid_origin')
        tokens = self.headers.get_all('X-CSRF-Token', [])
        if not session or len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode(), session['csrf'].encode()):
            raise HTTPFailure(403, 'invalid_csrf')
        if self.path == '/api/login':
            if set(data) != {'token'} or not isinstance(data['token'], str) or len(data['token']) > 128:
                raise HTTPFailure(400, 'invalid_request')
            sid, record = self.server.auth.login(sid, authority, data['token'])
            return self._reply(200, {'authenticated': True, 'csrf': record['csrf']}, cookie=sid)
        if not session['authenticated']:
            raise HTTPFailure(401, 'authentication_required')
        if self.path == '/api/logout':
            if data:
                raise HTTPFailure(400, 'invalid_request')
            self.server.auth.logout(sid)
            return self._reply(200, {'authenticated': False}, cookie='')
        if self.path == '/api/scan':
            if data:
                raise HTTPFailure(400, 'invalid_request')
            return self._reply(200, {'networks': self.server.manager.scan()})
        result = self.server.manager.start(self.path.removeprefix('/api/'), data)
        self._reply(202, result)

    def _dispatch(self, function):
        try:
            function()
        except HTTPFailure as exc:
            self._reply(exc.status, {'error': exc.code})
        except NetworkError as exc:
            status = 409 if exc.code in ('busy', 'scan_required', 'scan_busy') else 400
            if exc.code in ('control_unavailable', 'control_timeout', 'scan_timeout'):
                status = 503
            self._reply(status, {'error': exc.code})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except (OSError, ValueError):
            self._reply(503, {'error': 'service_unavailable'})

    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)


def make_server(manager, store, host='127.0.0.1', port=8765, demo=False):
    if host != '127.0.0.1':
        raise ValueError('Only IPv4 loopback listening is supported')
    return SettingsServer((host, port), manager, store, demo=demo)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('serve', 'restore', 'init'), nargs='?', default='serve')
    parser.add_argument('--state-dir', type=Path)
    parser.add_argument('--runtime-dir', type=Path, default=Path('/run/osyx-network-settings'))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--demo', action='store_true')
    args = parser.parse_args()
    if args.demo and args.state_dir is None:
        parser.error('--demo requires a separate --state-dir')
    store = Store(args.state_dir or '/var/lib/osyx/network-settings/private')
    if args.action == 'init':
        store.admin_token()
        print('管理口令已保存于：' + str(store.root / 'admin.token'))
        return
    if args.demo:
        from demo_backend import DemoAddresses, DemoControl
        control = DemoControl()
        manager = Manager(control, DemoAddresses(control), store, timeout=3, poll_interval=0.2)
    else:
        manager = Manager(WpaControl(runtime=args.runtime_dir), NetworkAddresses(), store)
    if args.action == 'restore':
        try:
            changed = manager.restore()
            print('Saved network restored' if changed else 'No saved network; existing Wi-Fi configuration unchanged')
        except NetworkError as exc:
            print('Network restore: ' + exc.code, file=sys.stderr)
            return 1
        return 0
    with make_server(manager, store, port=args.port, demo=args.demo) as server:
        print(f'网络设置已启动：http://127.0.0.1:{server.server_address[1]}（仅回环）', flush=True)
        print('管理口令文件：' + str(store.root / 'admin.token'), flush=True)
        def stop(signum, frame):
            threading.Thread(target=server.shutdown, daemon=True).start()
        previous = signal.signal(signal.SIGTERM, stop)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            manager.close()
            signal.signal(signal.SIGTERM, previous)
    return 0


if __name__ == '__main__':
    sys.exit(main())
