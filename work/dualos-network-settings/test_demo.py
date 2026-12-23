import importlib.util
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'demo_backend.py').exists(), 'demo backend is missing')
        from demo_backend import DemoControl, DemoAddresses
        from network import Manager, Store
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.control = DemoControl()
        self.manager = Manager(self.control, DemoAddresses(self.control), Store(Path(self.temp.name)), timeout=0.1, poll_interval=0.01)

    def wait(self):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            status = self.manager.status()
            if status['operation']['state'] in ('succeeded', 'failed'):
                return status
            time.sleep(0.01)
        self.fail('demo operation never finished')

    def test_demo_success_and_wrong_password_rollback_use_real_manager(self):
        networks = self.manager.scan()
        target = next(n for n in networks if n['ssid'] == '实验室 Wi-Fi')
        self.manager.start('connect', {'bssid': target['bssid'], 'password': 'wrong-password', 'remember': True, 'confirm_shared': True})
        result = self.wait()
        self.assertEqual(result['operation']['state'], 'failed')
        self.assertEqual(result['wifi']['ssid'], '当前演示网络')
        self.assertTrue(result['operation']['rollback_succeeded'])
        self.manager.start('connect', {'bssid': target['bssid'], 'password': 'demo-password', 'remember': True, 'confirm_shared': True})
        result = self.wait()
        self.assertEqual(result['operation']['state'], 'succeeded')
        self.assertEqual(result['remembered_ssid'], '实验室 Wi-Fi')
        self.assertEqual(result['ethernet']['ipv4'], ['192.168.77.2'])

    def test_demo_includes_unsupported_and_html_like_ssid(self):
        networks = self.manager.scan()
        self.assertTrue(any(not n['supported'] for n in networks))
        self.assertTrue(any('<' in n['ssid'] for n in networks))


if __name__ == '__main__':
    unittest.main(verbosity=2)
