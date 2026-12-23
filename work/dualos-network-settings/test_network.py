import importlib.util
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'network.py'


def load():
    assert SOURCE.is_file(), 'network.py implementation is missing'
    spec = importlib.util.spec_from_file_location('network', SOURCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules['network'] = module
    spec.loader.exec_module(module)
    return module


class ControlFixture:
    def __init__(self):
        self.current = '0'
        self.state = 'COMPLETED'
        self.enabled = {'0', '1'}
        self.networks = {'0': {}, '1': {}}
        self.next_id = 2
        self.fail_auth = False
        self.fail_remove = False
        self.commands = []

    def request(self, command):
        self.commands.append(command)
        if command == 'PING':
            return 'PONG\n'
        if command == 'STATUS':
            return f'wpa_state={self.state}\nid={self.current}\nssid=fixture\nkey_mgmt=WPA2-PSK\n'
        if command == 'SIGNAL_POLL':
            return 'RSSI=-44\nLINKSPEED=72\nFREQUENCY=2412\n'
        if command == 'LIST_NETWORKS':
            return 'network id / ssid / bssid / flags\n' + ''.join(
                f'{i}\told{i}\tany\t' + ('[CURRENT]' if i == self.current else '') +
                ('[DISABLED]' if i not in self.enabled else '') + '\n' for i in self.networks)
        if command == 'ADD_NETWORK':
            result = str(self.next_id)
            self.next_id += 1
            self.networks[result] = {}
            return result + '\n'
        if command.startswith('SET_NETWORK '):
            _, i, key, value = command.split(' ', 3)
            self.networks[i][key] = value
            return 'OK\n'
        if command.startswith('SELECT_NETWORK '):
            self.current = command.split()[1]
            self.enabled = {self.current}
            self.state = 'SCANNING' if self.fail_auth and self.current not in ('0', '1') else 'COMPLETED'
            return 'OK\n'
        if command.startswith('ENABLE_NETWORK '):
            self.enabled.add(command.split()[1])
            return 'OK\n'
        if command.startswith('REMOVE_NETWORK '):
            if self.fail_remove:
                return 'FAIL\n'
            i = command.split()[1]
            self.networks.pop(i, None)
            self.enabled.discard(i)
            return 'OK\n'
        if command == 'DISCONNECT':
            self.state = 'DISCONNECTED'
            return 'OK\n'
        if command == 'RECONNECT':
            self.state = 'COMPLETED'
            return 'OK\n'
        raise AssertionError('Unexpected control command: ' + command)

    def scan(self):
        return 'bssid / frequency / signal level / flags / ssid\n11:22:33:44:55:66\t2412\t-44\t[WPA2-PSK-CCMP][ESS]\tTest\\x20WiFi\n'


class AddressFixture:
    def __init__(self):
        self.available = True
        self.renewed = 0

    def marker(self):
        return 1

    def renew(self):
        self.renewed += 1

    def ready(self, marker):
        return self.available and self.renewed > 0

    def status(self):
        return {'wifi_ipv4': ['192.168.31.10'], 'ethernet': {'carrier': True, 'ipv4': ['192.168.77.2'], 'internet_verified': False}, 'default_interface': 'wlan0'}


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = self.m.Store(self.root / 'private')
        self.control = ControlFixture()
        self.address = AddressFixture()
        self.manager = self.m.Manager(self.control, self.address, self.store, timeout=0.06, poll_interval=0.005)

    def finish(self):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            operation = self.manager.status()['operation']
            if operation['state'] not in ('queued', 'connecting', 'address', 'restoring'):
                return operation
            time.sleep(0.005)
        self.fail('operation did not finish')

    def start_connect(self, remember=True):
        self.manager.scan()
        return self.manager.start('connect', {'bssid': '11:22:33:44:55:66', 'password': 'correct-password', 'remember': remember, 'confirm_shared': True})

    def test_status_reports_signal_without_exposing_credentials(self):
        value = self.manager.status()
        self.assertEqual(value['wifi']['signal_dbm'], -44)
        self.assertNotIn('psk', value['wifi'])
        self.assertNotIn('password', value['wifi'])

    def test_wpa2_scan_preserves_ssid_bytes_and_labels_unsupported_security(self):
        result = self.m.parse_scan('bssid / frequency / signal level / flags / ssid\n'
            '11:22:33:44:55:66\t2412\t-44\t[WPA2-PSK-CCMP][ESS]\tA\\x20\\xe4\\xb8\\xad\\x22\n'
            '11:22:33:44:55:67\t2412\t-50\t[WPA2-EAP-CCMP][ESS]\tEnterprise\n'
            '11:22:33:44:55:68\t2412\t-51\t[WPA2-SAE-CCMP][ESS]\tWPA3\n'
            '11:22:33:44:55:69\t2412\t-52\t[ESS]\tOpen\n')
        self.assertEqual(result[0]['ssid_hex'], '4120e4b8ad22')
        self.assertEqual(result[0]['ssid'], 'A 中"')
        self.assertEqual([n['supported'] for n in result], [True, False, False, False])

    def test_protocol_settings_derive_psk_and_encode_ssid_not_shell(self):
        record = self.m.credentials('49454545', 'password')
        self.assertEqual(record['psk'], 'f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e')
        self.assertNotIn('password', record)
        for password in ('short', 'x' * 64, 'valid\npassword', 'valid\rpassword', 'valid\0password'):
            with self.subTest(password=repr(password)), self.assertRaises(self.m.NetworkError):
                self.m.credentials('49454545', password)
        with self.assertRaises(self.m.NetworkError):
            self.m.credentials('61' * 33, 'correct-password')

    def test_connect_saves_only_after_association_and_fresh_address(self):
        self.start_connect()
        self.assertEqual(self.finish()['state'], 'succeeded')
        saved = self.store.load_network()
        self.assertEqual(saved['ssid_hex'], '546573742057694669')
        self.assertEqual(len(saved['psk']), 64)
        self.assertEqual(self.control.current, '2')
        self.assertTrue({'0', '1', '2'} <= self.control.enabled)
        self.assertEqual(self.control.networks['2']['ssid'], '546573742057694669')
        self.assertEqual(self.control.networks['2']['proto'], 'RSN')
        self.assertEqual(self.control.networks['2']['key_mgmt'], 'WPA-PSK')
        self.assertEqual(self.control.networks['2']['pairwise'], 'CCMP')
        self.assertNotIn('correct-password', json.dumps(self.manager.status()))
        self.assertFalse(any('SAVE_CONFIG' in c or 'RECONFIGURE' in c for c in self.control.commands))

    def test_auth_timeout_restores_previous_network_without_saving(self):
        self.control.fail_auth = True
        self.start_connect()
        outcome = self.finish()
        self.assertEqual(outcome['state'], 'failed')
        self.assertTrue(outcome['rollback_succeeded'])
        self.assertEqual(self.control.current, '0')
        self.assertEqual(self.control.enabled, {'0', '1'})
        self.assertIsNone(self.store.load_network())
        self.assertNotIn('2', self.control.networks)

    def test_dhcp_failure_is_not_connection_success(self):
        self.address.available = False
        self.start_connect()
        self.assertEqual(self.finish()['state'], 'failed')
        self.assertEqual(self.control.current, '0')
        self.assertIsNone(self.store.load_network())

    def test_failed_rollback_is_explicit_not_reported_as_recovered(self):
        self.control.fail_auth = True
        self.control.fail_remove = True
        self.start_connect()
        self.assertFalse(self.finish()['rollback_succeeded'])
        self.assertEqual(self.control.current, '0')

    def test_unscanned_or_unsupported_network_never_changes_wpa(self):
        for bssid in ('11:22:33:44:55:66', 'x\nDISCONNECT'):
            with self.assertRaises(self.m.NetworkError):
                self.manager.start('connect', {'bssid': bssid, 'password': 'correct-password', 'remember': False, 'confirm_shared': True})
        self.assertNotIn('ADD_NETWORK', self.control.commands)
        self.control.scan = lambda: 'bssid / frequency / signal level / flags / ssid\n11:22:33:44:55:66\t2412\t-44\t[WPA2-EAP-CCMP][ESS]\tEnterprise\n'
        self.manager.scan()
        with self.assertRaises(self.m.NetworkError):
            self.manager.start('connect', {'bssid': '11:22:33:44:55:66', 'password': 'correct-password', 'remember': False, 'confirm_shared': True})
        self.assertNotIn('ADD_NETWORK', self.control.commands)

    def test_shutdown_finishes_rollback_and_refuses_new_operations(self):
        self.control.fail_auth = True
        self.start_connect()
        self.manager.close()
        self.assertEqual(self.manager.status()['operation']['state'], 'failed')
        self.assertEqual(self.control.current, '0')
        with self.assertRaises(self.m.NetworkError) as caught:
            self.manager.start('disconnect', {'confirm_shared': True})
        self.assertEqual(caught.exception.code, 'service_stopping')
        with self.assertRaises(self.m.NetworkError):
            self.manager.scan()

    def test_concurrent_mutations_are_rejected(self):
        self.control.fail_auth = True
        self.start_connect()
        with self.assertRaises(self.m.NetworkError) as caught:
            self.manager.start('disconnect', {'confirm_shared': True})
        self.assertEqual(caught.exception.code, 'busy')
        self.finish()

    def test_disconnect_reconnect_are_explicit_and_do_not_touch_eth0(self):
        self.manager.start('disconnect', {'confirm_shared': True})
        self.assertEqual(self.finish()['state'], 'succeeded')
        self.assertEqual(self.control.state, 'DISCONNECTED')
        self.manager.start('reconnect', {'confirm_shared': True})
        self.assertEqual(self.finish()['state'], 'succeeded')
        self.assertEqual(self.control.state, 'COMPLETED')
        self.assertEqual(self.manager.status()['ethernet']['ipv4'], ['192.168.77.2'])

    def test_confirmation_and_boolean_types_are_required(self):
        self.manager.scan()
        for data in ({'confirm_shared': False}, {'confirm_shared': 'true'}, {'confirm_shared': True, 'unexpected': 'x'}):
            with self.assertRaises(self.m.NetworkError):
                self.manager.start('disconnect', data)
        with self.assertRaises(self.m.NetworkError):
            self.manager.start('connect', {'bssid': '11:22:33:44:55:66', 'password': 'correct-password', 'remember': 'false', 'confirm_shared': True})

    def test_private_atomic_storage_and_token_survive_new_process(self):
        token = self.store.admin_token()
        self.assertGreaterEqual(len(token), 40)
        second = self.m.Store(self.root / 'private')
        self.assertEqual(second.admin_token(), token)
        self.store.save_network(self.m.credentials('49454545', 'password'))
        self.assertEqual(second.load_network()['ssid_hex'], '49454545')
        self.assertEqual(stat.S_IMODE(self.store.root.stat().st_mode), 0o700)
        for path in self.store.root.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertFalse(any(p.name.startswith('.tmp-') for p in self.store.root.iterdir()))

    def test_secret_file_symlink_is_rejected(self):
        outside = self.root / 'outside'
        outside.write_text('do-not-touch')
        (self.store.root / 'admin.token').symlink_to(outside)
        with self.assertRaises((OSError, self.m.NetworkError)):
            self.store.admin_token()
        self.assertEqual(outside.read_text(), 'do-not-touch')

    def test_restore_saved_connection_validates_and_uses_saved_psk(self):
        self.store.save_network(self.m.credentials('546573742057694669', 'correct-password'))
        self.assertTrue(self.manager.restore())
        self.assertEqual(self.control.current, '2')
        self.assertEqual(self.control.networks['2']['psk'], self.store.load_network()['psk'])

    def test_restore_without_saved_configuration_is_noop(self):
        self.assertFalse(self.manager.restore())
        self.assertEqual(self.control.commands, [])

    def test_corrupt_saved_credentials_never_reach_supplicant(self):
        (self.store.root / 'network.json').write_text('{"ssid_hex":"41","psk":"x\\nDISCONNECT"}')
        os.chmod(self.store.root / 'network.json', 0o600)
        with self.assertRaises(self.m.NetworkError):
            self.manager.restore()
        self.assertEqual(self.control.commands, [])

    def test_dhcp_lease_must_change_after_association_not_just_after_request(self):
        class Addresses(AddressFixture):
            def __init__(self):
                super().__init__()
                self.generation = 1
            def marker(self):
                result = self.generation
                self.generation += 1
                return result
            def ready(self, marker):
                return marker >= 2
        self.manager.addresses = Addresses()
        self.start_connect()
        self.assertEqual(self.finish()['state'], 'succeeded')

    def test_remember_failure_restores_old_network_and_keeps_previous_saved_record(self):
        original = self.m.credentials('49454545', 'password')
        self.store.save_network(original)
        def no_space(record):
            raise OSError('No space left on device')
        self.store.save_network = no_space
        self.start_connect()
        outcome = self.finish()
        self.assertEqual(outcome['state'], 'failed')
        self.assertTrue(outcome['rollback_succeeded'])
        self.assertEqual(self.control.current, '0')
        self.assertEqual(self.store.load_network(), original)

    def native_command_fixture(self):
        directory = self.root / 'native-bin'
        directory.mkdir()
        guard = '#!/bin/sh\n[ "${LD_LIBRARY_PATH+x}" != x ] || exit 70\n[ "${LD_PRELOAD+x}" != x ] || exit 71\n[ "$PRESERVE_NATIVE_TEST" = "kept value" ] || exit 72\n'
        (directory / 'networkctl').write_text(guard + '[ "$1 $2" = "renew wlan0" ] || exit 73\n')
        (directory / 'ip').write_text(guard + 'if [ "$2" = route ]; then printf "default via 192.168.31.1 dev wlan0\\n"; elif [ "$5" = wlan0 ]; then printf " inet 192.168.31.10/24 scope global wlan0\\n"; else printf " inet 192.168.77.2/30 scope global eth0\\n"; fi\n')
        for path in directory.iterdir():
            path.chmod(0o700)
        return {'PATH': str(directory) + ':' + os.environ['PATH'],
                'LD_LIBRARY_PATH': '/fixture/foreign-libraries', 'LD_PRELOAD': '/fixture/foreign-preload.so',
                'PRESERVE_NATIVE_TEST': 'kept value'}

    def test_native_dhcp_renew_does_not_inherit_foreign_loader_environment(self):
        from unittest.mock import patch
        overrides = self.native_command_fixture()
        probe = self.m.NetworkAddresses(self.root / 'sys', self.root / 'netif')
        with patch.dict(os.environ, overrides):
            probe.renew()
            self.assertEqual(os.environ['LD_LIBRARY_PATH'], overrides['LD_LIBRARY_PATH'])
            self.assertEqual(os.environ['LD_PRELOAD'], overrides['LD_PRELOAD'])

    def test_native_address_and_route_commands_use_clean_loader_environment(self):
        from unittest.mock import patch
        overrides = self.native_command_fixture()
        probe = self.m.NetworkAddresses(self.root / 'sys', self.root / 'netif')
        with patch.dict(os.environ, overrides):
            status = probe.status()
        self.assertEqual(status['wifi_ipv4'], ['192.168.31.10'])
        self.assertEqual(status['ethernet']['ipv4'], ['192.168.77.2'])
        self.assertEqual(status['default_interface'], 'wlan0')

    def test_address_ready_requires_new_lease_and_matching_interface_ip(self):
        import unittest.mock
        sysroot = self.root / 'sys'
        (sysroot / 'class/net/wlan0').mkdir(parents=True)
        (sysroot / 'class/net/wlan0/ifindex').write_text('2\n')
        runroot = self.root / 'netif'
        (runroot / 'leases').mkdir(parents=True)
        lease = runroot / 'leases/2'
        lease.write_text('ADDRESS=192.168.31.10\n')
        probe = self.m.NetworkAddresses(sysroot, runroot)
        old = probe.marker()
        reply = self.m.subprocess.CompletedProcess([], 0, ' inet 192.168.31.10/24 scope global wlan0\n')
        with unittest.mock.patch.object(self.m.subprocess, 'run', return_value=reply):
            self.assertFalse(probe.ready(old))
            lease.write_text('ADDRESS=192.168.31.10\nSERVER_ADDRESS=192.168.31.1\n')
            self.assertTrue(probe.ready(old))
            lease.write_text('ADDRESS=192.168.99.10\n')
            self.assertFalse(probe.ready(old))

    def test_unix_scan_waits_for_results_event(self):
        socket_path = self.root / 'supplicant'
        errors = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as service:
            service.bind(str(socket_path))
            service.settimeout(1)
            def respond():
                try:
                    for expected, reply in ((b'ATTACH', b'OK\n'), (b'SCAN', b'OK\n'), (b'SCAN_RESULTS', b'bssid / frequency / signal level / flags / ssid\n')):
                        command, peer = service.recvfrom(4096)
                        if command != expected:
                            errors.append((command, expected))
                        service.sendto(reply, peer)
                        if command == b'SCAN':
                            service.sendto(b'<3>CTRL-EVENT-SCAN-RESULTS\n', peer)
                except OSError as error:
                    errors.append(str(error))
            thread = threading.Thread(target=respond)
            thread.start()
            control = self.m.WpaControl(socket_path, self.root / 'sockets', timeout=0.2)
            self.assertEqual(control.scan(), 'bssid / frequency / signal level / flags / ssid\n')
            thread.join(2)
        self.assertEqual(errors, [])
        self.assertEqual(list((self.root / 'sockets').iterdir()), [])

    def test_unix_socket_request_is_bounded_and_client_path_removed(self):
        socket_path = self.root / 'supplicant'
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as service:
            service.bind(str(socket_path))
            def respond():
                command, peer = service.recvfrom(4096)
                self.assertEqual(command, b'STATUS')
                service.sendto(b'wpa_state=COMPLETED\n', peer)
            thread = threading.Thread(target=respond)
            thread.start()
            control = self.m.WpaControl(socket_path, self.root / 'sockets', timeout=0.1)
            self.assertEqual(control.request('STATUS'), 'wpa_state=COMPLETED\n')
            thread.join(1)
        self.assertEqual(list((self.root / 'sockets').iterdir()), [])
        for text in ('STATUS\nDISCONNECT', 'SET_NETWORK 0 psk "raw-password"', 'TERMINATE', 'SELECT_NETWORK 0; reboot'):
            with self.assertRaises(self.m.NetworkError):
                control.request(text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
