import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('native_units',HERE/'native_units.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class NativeUnits(unittest.TestCase):
    def setUp(self):
        self.original=json.loads((HERE.parent/'recipe-before.json').read_text())
        self.recipe=m.native_recipe(self.original)
    def test_uses_native_gpu_and_high_resolution(self):
        w=self.recipe['guests']['windows']['args']
        self.assertNotIn('ramfb',w)
        self.assertTrue(any(a.startswith('virtio-gpu-pci,') and 'xres=1920,yres=1080' in a for a in w))
        self.assertEqual(w[w.index('-display')+1],'sdl,gl=off,window-close=off')
        self.assertIn('-full-screen',w)
        self.assertIn('-full-screen',self.recipe['guests']['android']['args'])
    def test_preserves_kvm_network_and_original(self):
        for name in ['windows','android']:
            args=self.recipe['guests'][name]['args'];old=self.original['guests'][name]['args']
            self.assertEqual(args[args.index('-accel')+1],'kvm')
            self.assertEqual(args[args.index('-netdev')+1],old[old.index('-netdev')+1])
        self.assertIn('ramfb',self.original['guests']['windows']['args'])
    def test_android_has_native_input(self):
        a=self.recipe['guests']['android']['args']
        self.assertIn('virtio-keyboard-device,bus=virtio-mmio-bus.10',a)
        self.assertIn('virtio-mouse-device,bus=virtio-mmio-bus.11',a)
        self.assertEqual(a[a.index('-m')+1],'2560')
    def test_promoted_disks_are_separate(self):
        for name in ['windows','android']:
            self.assertTrue(any('/'+name+'/stable-working.qcow2' in a for a in self.recipe['guests'][name]['args']))
        w=self.recipe['guests']['windows']['args']
        self.assertIn('if=pflash,format=raw,unit=1,file=/var/lib/osyx/guests/windows/stable-vars.fd',w)
        self.assertFalse(any('hibernate-off-trial' in a or 'native-2d-working' in a for a in w))
    def test_windows_promotion_changes_only_two_service_paths(self):
        old=HERE/'package-20261129-07/extension/usr/lib/systemd/system'
        units=m.render_units(self.recipe)
        changed=[]
        for name,text in units.items():
            before=(old/name).read_text()
            if before!=text:changed.append(name)
            if name=='osyx-windows.service':
                self.assertEqual(text,before.replace('/windows/native-2d-working.qcow2','/windows/stable-working.qcow2').replace('/windows/native-2d-vars.fd','/windows/stable-vars.fd'))
            else:self.assertEqual(text,before)
        self.assertEqual(changed,['osyx-windows.service'])
    def test_stability_kernel_is_pinned_and_packaged_without_private_key(self):
        args=self.recipe['guests']['android']['args']
        self.assertEqual(args[args.index('-kernel')+1],m.CURRENT+'/android-kernel/Image')
        self.assertIn('/var/lib/osyx/guests/android/inputs/Image',self.original['guests']['android']['args'])
        with tempfile.TemporaryDirectory() as td:
            out=m.build_package(self.recipe,Path(td)/'package')
            kernel=out/'release/android-kernel'
            self.assertEqual({p.name for p in kernel.iterdir()},{'Image','receipt.json'})
            manifest=json.loads((out/'manifest.json').read_text())
            self.assertEqual(manifest['files']['release/android-kernel/Image'],
                '8ca83d60d3b85623bf78a6bd03a717ef45388c469f690c29e36d0b215144b79a')
            meta=json.loads((kernel/'receipt.json').read_text())
            self.assertTrue(meta['module_sig_force'])
            self.assertEqual(meta['build_version'],4)
            self.assertFalse(any(p.suffix=='.pem' for p in out.rglob('*')))
    def test_units_use_nonroot_compositor_not_capture(self):
        u=m.render_units(self.recipe)
        self.assertNotIn('osyx-display.service',u)
        self.assertIn('User=osyx-ui',u['osyx-native-display.service'])
        self.assertIn('Type=notify',u['osyx-native-display.service'])
        self.assertIn('NotifyAccess=all',u['osyx-native-display.service'])
        self.assertIn('osyx-native-focus.service',u)
        self.assertNotIn('adb',u['osyx-native-focus.service'])
        self.assertNotIn('--debug',u['osyx-native-display.service'])
        self.assertIn('ExecStartPre=/usr/bin/systemd-sysusers',u['osyx-seatd.service'])
        self.assertIn('TimeoutStopSec=330',u['osyx-windows.service'])
        self.assertIn('TimeoutStopSec=130',u['osyx-android.service'])
        for name in ['windows','android']:
            self.assertIn('After=osyx-dualos-driver.service osyx-native-display.service',u['osyx-'+name+'.service'])
            self.assertIn('EnvironmentFile=/run/osyx-wayland/guest.env',u['osyx-'+name+'.service'])
            self.assertNotIn('board_display.py',u['osyx-'+name+'.service'])
    def test_package_contains_native_units_and_no_capture_app(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'package'
            m.build_package(self.recipe,out)
            self.assertTrue((out/'release/recipe.json').exists())
            self.assertTrue((out/'release/native_focus.py').exists())
            self.assertIn("300 if name == 'windows' else 100",(out/'release/boot.py').read_text())
            self.assertFalse((out/'release/app').exists())
            self.assertTrue((out/'extension/usr/lib/systemd/system/osyx-native-display.service').exists())
            self.assertTrue((out/'ui/sway/bin/notify-ready.sh').exists())
            self.assertTrue((out/'ui/sway/bin/double-scrolllock.sh').exists())
            config=(out/'ui/sway/etc/osyx.conf').read_text()
            self.assertNotIn('button2 workspace next',config)
            self.assertNotIn('Ctrl+Alt+Scroll_Lock workspace next',config)
            self.assertEqual(config.count('workspace next'),1)
            self.assertIn('bindsym --release --inhibited Scroll_Lock exec',config)
            self.assertTrue((out/'manifest.json').exists())
    def test_android_uses_isolated_focus_fix_modules(self):
        units=m.render_units(self.recipe)
        override='Environment=QEMU_MODULE_DIR=/var/lib/osyx/dualos/current/qemu-modules'
        self.assertIn(override,units['osyx-android.service'])
        self.assertNotIn(override,units['osyx-windows.service'])
        with tempfile.TemporaryDirectory() as td:
            out=m.build_package(self.recipe,Path(td)/'package')
            modules=out/'release/qemu-modules'
            self.assertEqual((modules/'ui-sdl.so').read_bytes(),
                             (HERE.parent/'native-sdl-build/artifacts/ui-sdl.so').read_bytes())
            for name in ('ui-opengl.so','hw-display-virtio-gpu.so'):
                self.assertEqual(str((modules/name).readlink()),m.SDL+'/modules/'+name)
            manifest=json.loads((out/'manifest.json').read_text())
            self.assertEqual(manifest['files']['release/qemu-modules/ui-sdl.so'],
                '65d9f6ec53d1f30398f0945abb0038dcbe84b47f32a805b1216ca979a85c7cc8')
    def test_package_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td);(out/'keep').write_text('unchanged')
            with self.assertRaises(FileExistsError):m.build_package(self.recipe,out)
            self.assertEqual((out/'keep').read_text(),'unchanged')
    def test_unexpected_original_fails_before_changing(self):
        self.original['guests']['windows']['args'].remove('ramfb')
        with self.assertRaises(ValueError):m.native_recipe(self.original)
if __name__=='__main__':unittest.main()
