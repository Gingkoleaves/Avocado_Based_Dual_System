from network import credentials


def escaped(text):
    return ''.join('\\x%02x' % byte for byte in text.encode())


class DemoControl:
    def __init__(self):
        self.current = '0'
        self.state = 'COMPLETED'
        self.enabled = {'0'}
        self.networks = {'0': {'ssid': '当前演示网络'.encode().hex()}}
        self.next_id = 1

    def scan(self):
        entries = [
            ('02:00:00:00:00:01', -38, '[WPA2-PSK-CCMP][ESS]', '实验室 Wi-Fi'),
            ('02:00:00:00:00:02', -53, '[WPA2-PSK-CCMP][ESS]', '手机热点'),
            ('02:00:00:00:00:03', -57, '[WPA2-EAP-CCMP][ESS]', 'TJ-WIFI'),
            ('02:00:00:00:00:04', -62, '[WPA2-SAE-CCMP][ESS]', 'WPA3-only'),
            ('02:00:00:00:00:05', -70, '[WPA2-PSK-CCMP][ESS]', '<img src=x onerror=alert(1)>'),
        ]
        return 'bssid / frequency / signal level / flags / ssid\n' + ''.join(
            f'{bssid}\t2412\t{signal}\t{flags}\t{escaped(name)}\n' for bssid, signal, flags, name in entries)

    def request(self, command):
        if command == 'PING':
            return 'PONG\n'
        if command == 'STATUS':
            record = self.networks.get(self.current, {})
            name = bytes.fromhex(record.get('ssid', '')).decode(errors='replace')
            return f'wpa_state={self.state}\nid={self.current}\nssid={escaped(name)}\nkey_mgmt=WPA2-PSK\n'
        if command == 'SIGNAL_POLL':
            return 'RSSI=-38\nLINKSPEED=72\nFREQUENCY=2412\n'
        if command == 'LIST_NETWORKS':
            return 'network id / ssid / bssid / flags\n' + ''.join(
                f'{key}\tfixture\tany\t' + ('[CURRENT]' if key == self.current else '') +
                ('[DISABLED]' if key not in self.enabled else '') + '\n' for key in self.networks)
        if command == 'ADD_NETWORK':
            key = str(self.next_id)
            self.next_id += 1
            self.networks[key] = {}
            return key + '\n'
        if command.startswith('SET_NETWORK '):
            _, key, field, value = command.split(' ', 3)
            self.networks[key][field] = value
            return 'OK\n'
        if command.startswith('SELECT_NETWORK '):
            key = command.split()[1]
            self.current = key
            self.enabled = {key}
            record = self.networks[key]
            correct = key == '0' or record.get('psk') == credentials(record['ssid'], 'demo-password')['psk']
            self.state = 'COMPLETED' if correct else 'SCANNING'
            return 'OK\n'
        if command.startswith('ENABLE_NETWORK '):
            self.enabled.add(command.split()[1])
            return 'OK\n'
        if command.startswith('REMOVE_NETWORK '):
            key = command.split()[1]
            self.networks.pop(key, None)
            self.enabled.discard(key)
            return 'OK\n'
        if command == 'DISCONNECT':
            self.state = 'DISCONNECTED'
            return 'OK\n'
        if command == 'RECONNECT':
            self.state = 'COMPLETED'
            return 'OK\n'
        return 'FAIL\n'


class DemoAddresses:
    def __init__(self, control):
        self.control = control
        self.generation = 1

    def marker(self):
        return self.generation

    def renew(self):
        self.generation += 1

    def ready(self, marker):
        return self.generation != marker and self.control.state == 'COMPLETED'

    def status(self):
        connected = self.control.state == 'COMPLETED'
        return {'wifi_ipv4': ['192.168.31.196'] if connected else [],
                'ethernet': {'carrier': True, 'ipv4': ['192.168.77.2'], 'internet_verified': False},
                'default_interface': 'wlan0' if connected else None}
