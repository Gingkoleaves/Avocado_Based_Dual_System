import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager


class NetworkError(Exception):
    def __init__(self, code, rollback_succeeded=None):
        self.code = code
        self.rollback_succeeded = rollback_succeeded
        super().__init__(code)


def fields(text):
    return dict(line.split('=', 1) for line in text.splitlines() if '=' in line)


def decode_ssid(value):
    data = bytearray()
    index = 0
    escapes = {'n': 10, 'r': 13, 't': 9, 'e': 27, '\\': 92, '"': 34}
    while index < len(value):
        if value[index:index + 2] == '\\x' and re.fullmatch('[0-9a-fA-F]{2}', value[index + 2:index + 4]):
            data.append(int(value[index + 2:index + 4], 16))
            index += 4
        elif value[index] == '\\' and index + 1 < len(value) and value[index + 1] in escapes:
            data.append(escapes[value[index + 1]])
            index += 2
        else:
            data.extend(value[index].encode('utf-8'))
            index += 1
    return bytes(data)


def parse_scan(text):
    result = []
    seen = set()
    for line in text.splitlines()[1:]:
        parts = line.split('\t', 4)
        if len(parts) != 5:
            continue
        bssid, frequency, level, flags, value = parts
        if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', bssid):
            continue
        try:
            raw = decode_ssid(value)
            signal = int(level)
            freq = int(frequency)
        except (ValueError, UnicodeError):
            continue
        if not 1 <= len(raw) <= 32 or bssid.lower() in seen:
            continue
        seen.add(bssid.lower())
        supported = any(re.fullmatch(r'(?:WPA2|RSN)-PSK(?:\+SAE)?-CCMP(?:\+GCMP)?(?:-preauth)?', flag)
                        for flag in re.findall(r'\[([^]]+)\]', flags))
        if 'EAP' in flags:
            security = '企业认证（暂不支持）'
            supported = False
        elif supported:
            security = 'WPA2-Personal'
        elif 'SAE' in flags:
            security = 'WPA3（暂不支持）'
        else:
            security = '未支持的认证方式'
        result.append({'bssid': bssid.lower(), 'ssid': raw.decode('utf-8', errors='replace'),
                       'ssid_hex': raw.hex(), 'signal_dbm': signal, 'frequency': freq,
                       'security': security, 'supported': supported})
    return sorted(result, key=lambda item: -item['signal_dbm'])


def validate_record(record):
    if not isinstance(record, dict) or set(record) != {'ssid_hex', 'psk'}:
        raise NetworkError('invalid_saved_network')
    if not isinstance(record['ssid_hex'], str) or not re.fullmatch(r'(?:[0-9a-f]{2}){1,32}', record['ssid_hex']):
        raise NetworkError('invalid_saved_network')
    if not isinstance(record['psk'], str) or not re.fullmatch(r'[0-9a-f]{64}', record['psk']):
        raise NetworkError('invalid_saved_network')
    return dict(record)


def credentials(ssid_hex, password):
    if not isinstance(ssid_hex, str) or not re.fullmatch(r'(?:[0-9a-f]{2}){1,32}', ssid_hex):
        raise NetworkError('invalid_ssid')
    if not isinstance(password, str) or not 8 <= len(password) <= 63 or any(ord(c) < 32 or ord(c) > 126 for c in password):
        raise NetworkError('invalid_password')
    psk = hashlib.pbkdf2_hmac('sha1', password.encode('ascii'), bytes.fromhex(ssid_hex), 4096, 32).hex()
    return {'ssid_hex': ssid_hex, 'psk': psk}


class Store:
    def __init__(self, root):
        self.root = Path(root).absolute()
        if self.root.is_symlink():
            raise NetworkError('unsafe_storage')
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.root.stat().st_uid != os.getuid():
            raise NetworkError('unsafe_storage')
        self.root.chmod(0o700)

    def _read(self, name, maximum):
        try:
            fd = os.open(self.root / name, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise NetworkError('unsafe_storage')
            data = stream.read(maximum + 1)
            if len(data) > maximum:
                raise NetworkError('invalid_saved_network')
            return data

    def _write(self, name, data):
        fd, temporary = tempfile.mkstemp(prefix='.tmp-', dir=self.root)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.root / name)
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def admin_token(self):
        raw = self._read('admin.token', 128)
        if raw is None:
            token = secrets.token_urlsafe(32)
            fd = os.open(self.root / 'admin.token', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write(token + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            return token
        try:
            token = raw.decode('ascii').strip()
        except UnicodeError:
            raise NetworkError('invalid_admin_token') from None
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            raise NetworkError('invalid_admin_token')
        return token

    def load_network(self):
        raw = self._read('network.json', 1024)
        if raw is None:
            return None
        try:
            return validate_record(json.loads(raw))
        except (ValueError, UnicodeError):
            raise NetworkError('invalid_saved_network') from None

    def save_network(self, record):
        self._write('network.json', (json.dumps(validate_record(record), sort_keys=True) + '\n').encode())


class WpaControl:
    def __init__(self, path='/run/wpa_supplicant/wlan0', runtime='/run/osyx-network-settings', timeout=3):
        self.path = str(path)
        self.runtime = Path(runtime)
        self.timeout = timeout

    @contextmanager
    def _socket(self):
        self.runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        local = self.runtime / ('wpa-' + secrets.token_hex(6))
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.settimeout(self.timeout)
            try:
                sock.bind(str(local))
                os.chmod(local, 0o600)
                sock.connect(self.path)
                yield sock
            except (OSError, TimeoutError):
                raise NetworkError('control_unavailable') from None
            finally:
                local.unlink(missing_ok=True)

    def _receive(self, sock):
        data, _, flags, _ = sock.recvmsg(65536)
        if flags & socket.MSG_TRUNC:
            raise NetworkError('control_response_too_large')
        return data.decode('utf-8', errors='replace')

    def _exchange(self, sock, command):
        sock.send(command.encode('ascii'))
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            sock.settimeout(max(0.001, deadline - time.monotonic()))
            result = self._receive(sock)
            if not result.startswith('<'):
                return result
        raise NetworkError('control_timeout')

    def request(self, command):
        simple = {'PING', 'STATUS', 'SIGNAL_POLL', 'LIST_NETWORKS', 'ADD_NETWORK', 'DISCONNECT', 'RECONNECT'}
        patterns = (
            r'(?:SELECT_NETWORK|REMOVE_NETWORK) [0-9]+',
            r'ENABLE_NETWORK [0-9]+ no-connect',
            r'SET_NETWORK [0-9]+ ssid (?:[0-9a-f]{2}){1,32}',
            r'SET_NETWORK [0-9]+ psk [0-9a-f]{64}',
            r'SET_NETWORK [0-9]+ key_mgmt WPA-PSK',
            r'SET_NETWORK [0-9]+ proto RSN',
            r'SET_NETWORK [0-9]+ pairwise CCMP',
        )
        if command not in simple and not any(re.fullmatch(p, command) for p in patterns):
            raise NetworkError('invalid_control_command')
        with self._socket() as sock:
            return self._exchange(sock, command)

    def scan(self):
        with self._socket() as sock:
            if self._exchange(sock, 'ATTACH').strip() != 'OK':
                raise NetworkError('scan_failed')
            if self._exchange(sock, 'SCAN').strip() != 'OK':
                raise NetworkError('scan_busy')
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                event = self._receive(sock)
                if 'CTRL-EVENT-SCAN-FAILED' in event:
                    raise NetworkError('scan_failed')
                if 'CTRL-EVENT-SCAN-RESULTS' in event:
                    return self._exchange(sock, 'SCAN_RESULTS')
            raise NetworkError('scan_timeout')


class NetworkAddresses:
    def __init__(self, sysroot='/sys', runroot='/run/systemd/netif'):
        self.sysroot = Path(sysroot)
        self.runroot = Path(runroot)

    def _lease(self):
        index = (self.sysroot / 'class/net/wlan0/ifindex').read_text().strip()
        if not index.isdecimal():
            raise NetworkError('address_unavailable')
        return self.runroot / 'leases' / index

    def marker(self):
        try:
            info = self._lease().stat()
            return (info.st_ino, info.st_mtime_ns, info.st_size)
        except FileNotFoundError:
            return None

    @staticmethod
    def _native_env():
        return {key: value for key, value in os.environ.items() if key not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}

    def renew(self):
        try:
            result = subprocess.run(['networkctl', 'renew', 'wlan0'], capture_output=True, timeout=8, env=self._native_env())
        except (OSError, subprocess.TimeoutExpired):
            raise NetworkError('dhcp_renew_failed') from None
        if result.returncode:
            raise NetworkError('dhcp_renew_failed')

    def _ipv4(self, interface):
        try:
            result = subprocess.run(['ip', '-4', 'addr', 'show', 'dev', interface], capture_output=True, text=True, timeout=3, env=self._native_env())
        except (OSError, subprocess.TimeoutExpired):
            raise NetworkError('address_unavailable') from None
        return re.findall(r'\binet ([0-9.]+)/[0-9]+', result.stdout) if result.returncode == 0 else []

    def ready(self, marker):
        try:
            if self.marker() is None or self.marker() == marker:
                return False
            lease = fields(self._lease().read_text())
            address = lease.get('ADDRESS', '')
            parsed = ipaddress.IPv4Address(address)
            return not (parsed.is_link_local or parsed.is_unspecified or parsed.is_loopback) and address in self._ipv4('wlan0')
        except (OSError, ValueError):
            return False

    def status(self):
        try:
            carrier = (self.sysroot / 'class/net/eth0/carrier').read_text().strip() == '1'
        except OSError:
            carrier = False
        try:
            route = subprocess.run(['ip', '-4', 'route', 'show', 'default'], capture_output=True, text=True, timeout=3, env=self._native_env())
            match = re.search(r'\bdev ([a-zA-Z0-9_.-]+)', route.stdout)
            default = match.group(1) if match else None
        except (OSError, subprocess.TimeoutExpired):
            default = None
        return {'wifi_ipv4': self._ipv4('wlan0'), 'ethernet': {'carrier': carrier, 'ipv4': self._ipv4('eth0'),
                'internet_verified': False}, 'default_interface': default}


class Manager:
    def __init__(self, control, addresses, store, timeout=45, poll_interval=0.5):
        self.control = control
        self.addresses = addresses
        self.store = store
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._action = threading.Lock()
        self._state = threading.Lock()
        self._operation = {'id': None, 'action': None, 'state': 'idle'}
        self._scan = {}
        self._scan_time = 0
        self._owned = set()
        self._last_id = None
        self._closing = False

    def close(self):
        with self._state:
            self._closing = True
        with self._action:
            pass

    def _acquire(self):
        with self._state:
            if self._closing:
                raise NetworkError('service_stopping')
            if not self._action.acquire(blocking=False):
                raise NetworkError('busy')

    def _update(self, **values):
        with self._state:
            self._operation.update(values)

    def status(self):
        with self._state:
            operation = dict(self._operation)
        saved = self.store.load_network()
        try:
            data = fields(self.control.request('STATUS'))
            state = data.get('wpa_state', 'UNKNOWN')
            raw_ssid = decode_ssid(data.get('ssid', ''))
            signal = None
            if state == 'COMPLETED':
                try:
                    value = fields(self.control.request('SIGNAL_POLL')).get('RSSI', '')
                    if re.fullmatch(r'-?[0-9]+', value) and -127 <= int(value) <= 0:
                        signal = int(value)
                except NetworkError:
                    pass
            wifi = {'state': state, 'ssid': raw_ssid.decode('utf-8', errors='replace'),
                    'security': data.get('key_mgmt', ''), 'signal_dbm': signal, 'internet_verified': False}
            addresses = self.addresses.status()
            available = True
        except (NetworkError, OSError):
            wifi = {'state': 'UNAVAILABLE', 'ssid': '', 'internet_verified': False}
            addresses = {'wifi_ipv4': [], 'ethernet': {'carrier': False, 'ipv4': [], 'internet_verified': False}, 'default_interface': None}
            available = False
        return {'wifi': wifi, **addresses, 'control_available': available, 'operation': operation,
                'remembered_ssid': bytes.fromhex(saved['ssid_hex']).decode('utf-8', errors='replace') if saved else None,
                'shared_wifi': True}

    def scan(self):
        self._acquire()
        try:
            results = parse_scan(self.control.scan())
            with self._state:
                self._scan = {r['bssid']: r for r in results}
                self._scan_time = time.monotonic()
            return results
        finally:
            self._action.release()

    def _ok(self, command):
        if self.control.request(command).strip() != 'OK':
            raise NetworkError('control_rejected')

    def _snapshot(self):
        current = fields(self.control.request('STATUS')).get('id')
        if current is not None and not current.isdecimal():
            raise NetworkError('control_invalid_response')
        enabled = []
        for line in self.control.request('LIST_NETWORKS').splitlines()[1:]:
            parts = line.split('\t')
            if len(parts) != 4 or not parts[0].isdecimal():
                raise NetworkError('control_invalid_response')
            if '[DISABLED]' not in parts[3]:
                enabled.append(parts[0])
        return {'current': current, 'enabled': enabled}

    def _enabled(self, snapshot):
        for network in snapshot['enabled']:
            self._ok('ENABLE_NETWORK ' + network + ' no-connect')

    def _wait(self, expected, marker, update=True):
        deadline = time.monotonic() + self.timeout
        renewed = False
        while time.monotonic() < deadline:
            data = fields(self.control.request('STATUS'))
            if data.get('wpa_state') == 'COMPLETED' and (expected is None or data.get('id') == expected):
                if not renewed:
                    if update:
                        self._update(state='address')
                    marker = self.addresses.marker()
                    self.addresses.renew()
                    renewed = True
                if self.addresses.ready(marker):
                    return
            time.sleep(self.poll_interval)
        raise NetworkError('dhcp_timeout' if renewed else 'association_timeout')

    def _rollback(self, snapshot, created):
        self._update(state='restoring')
        success = True
        if created is not None:
            try:
                self._ok('REMOVE_NETWORK ' + created)
            except (NetworkError, OSError):
                success = False
        try:
            if snapshot['current'] is not None:
                marker = self.addresses.marker()
                self._ok('SELECT_NETWORK ' + snapshot['current'])
                self._enabled(snapshot)
                self._wait(snapshot['current'], marker, update=False)
            else:
                self._ok('DISCONNECT')
                self._enabled(snapshot)
        except (NetworkError, OSError):
            success = False
        return success

    def _connect(self, record, remember):
        record = validate_record(record)
        snapshot = self._snapshot()
        marker = self.addresses.marker()
        created = None
        try:
            created = self.control.request('ADD_NETWORK').strip()
            if not created.isdecimal():
                created = None
                raise NetworkError('control_rejected')
            for key, value in (('ssid', record['ssid_hex']), ('psk', record['psk']),
                               ('key_mgmt', 'WPA-PSK'), ('proto', 'RSN'), ('pairwise', 'CCMP')):
                self._ok(f'SET_NETWORK {created} {key} {value}')
            self._ok('SELECT_NETWORK ' + created)
            self._wait(created, marker)
            self._enabled(snapshot)
            if remember:
                self.store.save_network(record)
        except (NetworkError, OSError) as exc:
            restored = self._rollback(snapshot, created)
            code = exc.code if isinstance(exc, NetworkError) else 'storage_failed'
            raise NetworkError(code, rollback_succeeded=restored) from None
        self._owned.add(created)
        self._last_id = created
        for old in list(self._owned - {created}):
            try:
                self._ok('REMOVE_NETWORK ' + old)
                self._owned.remove(old)
            except (NetworkError, OSError):
                pass

    def start(self, action, data):
        if action not in ('connect', 'disconnect', 'reconnect') or not isinstance(data, dict):
            raise NetworkError('invalid_action')
        expected = {'confirm_shared', 'bssid', 'password', 'remember'} if action == 'connect' else {'confirm_shared'}
        if set(data) != expected or data.get('confirm_shared') is not True:
            raise NetworkError('shared_confirmation_required')
        record = None
        if action == 'connect':
            if type(data['remember']) is not bool or not isinstance(data['bssid'], str):
                raise NetworkError('invalid_request')
            with self._state:
                network = self._scan.get(data['bssid'])
                fresh = time.monotonic() - self._scan_time <= 60
            if not network or not fresh:
                raise NetworkError('scan_required')
            if not network['supported']:
                raise NetworkError('unsupported_security')
            record = credentials(network['ssid_hex'], data['password'])
        self._acquire()
        operation_id = secrets.token_hex(12)
        with self._state:
            self._operation = {'id': operation_id, 'action': action, 'state': 'queued'}
        worker = threading.Thread(target=self._run, args=(action, record, data.get('remember', False)), daemon=True)
        worker.start()
        return {'id': operation_id, 'state': 'queued'}

    def _run(self, action, record, remember):
        try:
            self._update(state='connecting')
            if action == 'connect':
                self._connect(record, remember)
            elif action == 'disconnect':
                snapshot = self._snapshot()
                self._last_id = snapshot['current']
                self._ok('DISCONNECT')
                if fields(self.control.request('STATUS')).get('wpa_state') == 'COMPLETED':
                    raise NetworkError('disconnect_failed')
            else:
                marker = self.addresses.marker()
                self._ok('RECONNECT')
                self._wait(self._last_id, marker)
            self._update(state='succeeded')
        except NetworkError as exc:
            self._update(state='failed', error=exc.code, rollback_succeeded=exc.rollback_succeeded)
        except (OSError, ValueError):
            self._update(state='failed', error='operation_failed', rollback_succeeded=None)
        finally:
            self._action.release()

    def restore(self):
        record = self.store.load_network()
        if record is None:
            return False
        networks = self.scan()
        if not any(n['ssid_hex'] == record['ssid_hex'] and n['supported'] for n in networks):
            raise NetworkError('saved_network_unavailable')
        with self._action:
            self._connect(record, remember=False)
        return True
