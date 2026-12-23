import copy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if (HERE / 'windows_network.py').exists():
    from windows_network import configure
else:
    configure = None

ROOT = HERE.parents[2]
RECIPE = ROOT / 'work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/package/release/recipe.json'
ISO = '/var/lib/osyx/guests/windows/inputs/netkvm-0.1.302-arm64.iso'


class WindowsNetworkTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(configure, 'network configuration is not implemented')
        self.original = json.loads(RECIPE.read_text())

    def test_adds_separate_user_nat_and_modern_arm64_virtio_nic(self):
        updated = configure(self.original, ISO)
        args = updated['guests']['windows']['args']
        self.assertNotIn('-nic', args)
        self.assertEqual(args[args.index('-netdev') + 1], 'user,id=winwifi')
        self.assertIn('virtio-net-pci,id=winwifi0,netdev=winwifi,bus=pcie.0,addr=0x4,disable-legacy=on,mac=52:54:00:12:34:57,romfile=', args)

    def test_keeps_android_recipe_and_all_original_storage(self):
        updated = configure(self.original, ISO)
        self.assertEqual(updated['guests']['android'], self.original['guests']['android'])
        args = updated['guests']['windows']['args']
        for arg in self.original['guests']['windows']['args']:
            if 'working.qcow2' in arg or 'pflash' in arg:
                self.assertIn(arg, args)
        self.assertEqual(args[args.index('-accel') + 1], 'kvm')

    def test_driver_media_is_read_only_and_uses_existing_usb_bus(self):
        args = configure(self.original, ISO)['guests']['windows']['args']
        self.assertIn('file=' + ISO + ',format=raw,if=none,id=win-net-drivers,media=cdrom,readonly=on', args)
        self.assertIn('usb-storage,drive=win-net-drivers,bus=usb.0', args)

    def test_normal_runtime_does_not_keep_installer_media(self):
        try:
            args = configure(self.original, None)['guests']['windows']['args']
        except TypeError:
            self.fail('Runtime without installer media is not supported')
        self.assertFalse(any('win-net-drivers' in arg for arg in args))
        self.assertIn('user,id=winwifi', args)

    def test_does_not_mutate_archived_recipe(self):
        before = copy.deepcopy(self.original)
        configure(self.original, ISO)
        self.assertEqual(self.original, before)

    def test_rejects_unexpected_existing_network_configuration(self):
        args = self.original['guests']['windows']['args']
        args[args.index('-nic') + 1] = 'user'
        with self.assertRaisesRegex(ValueError, 'existing network'):
            configure(self.original, ISO)

    def test_does_not_expose_management_ports(self):
        args = configure(self.original, ISO)['guests']['windows']['args']
        self.assertEqual(args[args.index('-qmp') + 1], 'tcp:127.0.0.1:6442,server=on,wait=off')
        self.assertEqual(args[args.index('-vnc') + 1], '127.0.0.1:11')
        self.assertNotIn('hostfwd', args[args.index('-netdev') + 1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
