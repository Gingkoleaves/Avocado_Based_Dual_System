import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if (HERE / 'boot.py').exists():
    import boot
else:
    boot = None


class BootTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(boot, 'boot implementation does not exist')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.module = self.root / 'driver.ko'
        self.module.write_bytes(b'pinned module fixture')
        self.sys_module = self.root / 'sys-module'
        self.manifest = {
            'kernel_release': 'pinned-kernel',
            'sha256': hashlib.sha256(self.module.read_bytes()).hexdigest(),
            'build_id': '00112233445566778899aabbccddeeff00112233',
        }

    def loaded(self, parameter='Y', build_id=None):
        (self.sys_module / 'parameters').mkdir(parents=True)
        (self.sys_module / 'notes').mkdir()
        (self.sys_module / 'parameters/input_port_b').write_text(parameter + '\n')
        (self.sys_module / 'notes/.note.gnu.build-id').write_bytes(
            b'GNU\0' + bytes.fromhex(build_id or self.manifest['build_id']))

    def test_verified_absent_module_requests_load(self):
        self.assertFalse(boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest))

    def test_verified_loaded_module_is_reused(self):
        self.loaded()
        self.assertTrue(boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest))

    def test_other_kernel_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'kernel'):
            boot.verify_driver('other-kernel', self.module, self.sys_module, self.manifest)

    def test_modified_candidate_is_rejected(self):
        self.module.write_bytes(b'different module')
        with self.assertRaisesRegex(RuntimeError, 'SHA256'):
            boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest)

    def test_original_loaded_module_is_not_hot_replaced(self):
        self.sys_module.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'cold boot'):
            boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest)

    def test_wrong_port_or_build_id_requires_cold_boot(self):
        self.loaded(parameter='N')
        with self.assertRaisesRegex(RuntimeError, 'cold boot'):
            boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest)
        (self.sys_module / 'parameters/input_port_b').write_text('Y\n')
        (self.sys_module / 'notes/.note.gnu.build-id').write_bytes(b'wrong-build')
        with self.assertRaisesRegex(RuntimeError, 'cold boot'):
            boot.verify_driver('pinned-kernel', self.module, self.sys_module, self.manifest)

    def test_guest_recipe_stays_kvm_and_foreground(self):
        original = json.loads((HERE.parent / 'viewer-recovery-20261128-86aee679/guest-launch.json').read_text())
        for name, entry in original['guests'].items():
            with self.subTest(name=name):
                args = boot.guest_arguments(entry['args'], name)
                self.assertNotIn('-daemonize', args)
                self.assertNotIn('-pidfile', args)
                self.assertEqual(args[args.index('-accel') + 1], 'kvm')
                self.assertEqual(args[args.index('-machine') + 1], entry['args'][entry['args'].index('-machine') + 1])
                self.assertEqual(args[args.index('-m') + 1], entry['args'][entry['args'].index('-m') + 1])
                self.assertIn('autostart-%b.log', args[args.index('-D') + 1])
                self.assertEqual([a for a in args if 'working.qcow2' in a], [a for a in entry['args'] if 'working.qcow2' in a])
                self.assertEqual(args[args.index('-qmp') + 1], entry['args'][entry['args'].index('-qmp') + 1])
                if name == 'android':
                    self.assertIn('serial-autostart-%b.log', args[args.index('-chardev') + 1])

    def test_native_insmod_does_not_inherit_private_python_libraries(self):
        with patch.dict(boot.os.environ, {'LD_LIBRARY_PATH': '/private/python/libs'}, clear=True), \
                patch.object(boot, 'verify_driver', side_effect=[False, True]), \
                patch.object(boot.subprocess, 'run') as run, \
                patch.object(boot.Path, 'exists', return_value=True):
            boot.load_driver()
            child_env = run.call_args.kwargs.get('env', dict(boot.os.environ))
            self.assertNotIn('LD_LIBRARY_PATH', child_env)
            self.assertEqual(run.call_args.args[0][0], '/usr/sbin/insmod')

    def test_android_boot_wait_retries_early_adb_timeouts(self):
        ready = boot.subprocess.CompletedProcess([], 0, b'1\n', b'')
        connected = boot.subprocess.CompletedProcess([], 0, b'connected', b'')
        for results in ([boot.subprocess.TimeoutExpired(['adb', 'connect'], 8), connected, ready],
                        [connected, boot.subprocess.TimeoutExpired(['adb', 'shell'], 8), connected, ready]):
            with self.subTest(stage=str(results[0])), \
                    patch.object(boot, 'console_command'), \
                    patch.object(boot.subprocess, 'run', side_effect=results), \
                    patch.object(boot.time, 'sleep'):
                boot.android_adb()

    def test_tcg_recipe_is_not_accepted(self):
        with self.assertRaisesRegex(ValueError, 'KVM'):
            boot.guest_arguments(['qemu', '-accel', 'tcg'], 'windows')

    def test_console_prompt_requires_actual_prompt_line(self):
        self.assertTrue(boot.console_ready(b'\r\nconsole:/ $ '))
        self.assertTrue(boot.console_ready(b'q6a:/ # '))
        self.assertFalse(boot.console_ready(b'[boot] value=$ shell not ready\n'))
        self.assertFalse(boot.console_ready(b'echo "console:/ $ "\n'))

    def test_completion_marker_is_not_command_echo(self):
        self.assertFalse(boot.has_line(b"printf '\\nOSYX_ADB_READY\\n'\r\n", 'OSYX_ADB_READY'))
        self.assertTrue(boot.has_line(b'\r\nOSYX_ADB_READY\r\nconsole:/ $ ', 'OSYX_ADB_READY'))

    def test_unit_graph_is_local_and_driver_ordered(self):
        self.assertTrue((HERE / 'build_package.py').exists(), 'unit generator does not exist')
        import build_package
        recipe = json.loads((HERE.parent / 'viewer-recovery-20261128-86aee679/guest-launch.json').read_text())
        units = build_package.render_units(recipe)
        self.assertEqual(set(units), {'osyx-dualos.target', 'osyx-dualos-driver.service',
                         'osyx-windows.service', 'osyx-android.service', 'osyx-android-adb.service', 'osyx-display.service'})
        for text in units.values():
            self.assertNotIn('network-online.target', text)
            self.assertNotIn('192.168.77.', text)
            self.assertNotIn('ssh ', text)
        for name in ('windows', 'android'):
            unit = units['osyx-' + name + '.service']
            self.assertIn('Type=exec', unit)
            self.assertIn('Requires=osyx-dualos-driver.service', unit)
            self.assertIn('After=osyx-dualos-driver.service', unit)
            self.assertIn(' -accel kvm ', unit)
            self.assertNotIn('-daemonize', unit)
            self.assertIn('Restart=always', unit)
            self.assertNotIn('Environment=LD_LIBRARY_PATH=', unit)
            self.assertNotIn('LD_LIBRARY_PATH=', next(line for line in unit.splitlines() if line.startswith('ExecStart=')))
        self.assertIn('After=osyx-android.service', units['osyx-android-adb.service'])
        self.assertIn('BindsTo=osyx-android.service', units['osyx-android-adb.service'])
        self.assertIn('Wants=osyx-android-adb.service', units['osyx-android.service'])
        self.assertNotIn('After=osyx-android-adb.service', units['osyx-display.service'])
        self.assertIn('Conflicts=osyx-hdmi-goal.service', units['osyx-display.service'])
        self.assertIn('ExecStartPre=' + build_package.PYTHON + ' -I -c ', units['osyx-display.service'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
