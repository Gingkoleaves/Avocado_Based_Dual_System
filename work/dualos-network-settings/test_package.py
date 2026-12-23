import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'package.py').is_file(), 'independent packaging is missing')
        self.assertTrue((ROOT / 'deploy_remote.py').is_file(), 'deployment validator is missing')
        import package
        import deploy_remote
        self.package = package
        self.remote = deploy_remote
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_built_package_has_verified_payload_and_independent_boot_units(self):
        output = self.root / 'package'
        self.package.build(output)
        manifest = json.loads((output / 'manifest.json').read_text())
        for path, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((output / path).read_bytes()).hexdigest(), digest)
        archive = self.package.archive(output)
        payload = self.remote.validate_archive(archive)
        self.assertIn('release/server.py', payload['files'])
        units = {name: value.decode() for name, value in payload['files'].items() if name.endswith('.service')}
        self.assertEqual(len(units), 2)
        serve = next(value for name, value in units.items() if name.endswith('/osyx-network-settings.service'))
        restore = next(value for name, value in units.items() if name.endswith('/osyx-network-settings-restore.service'))
        self.assertIn('/var/lib/osyx/network-settings/current/server.py serve', serve)
        self.assertIn('After=wifi.service systemd-networkd.service', restore)
        self.assertIn('ConditionPathExists=/var/lib/osyx/network-settings/private/network.json', restore)
        self.assertNotIn('/var/lib/osyx/dualos/current', serve + restore)
        self.assertEqual(payload['links']['extension/usr/lib/systemd/system/multi-user.target.wants/osyx-network-settings.service'], '../osyx-network-settings.service')

    def test_tampered_payload_is_rejected_before_deploy(self):
        output = self.root / 'package'
        self.package.build(output)
        (output / 'release/server.py').write_text('tampered')
        with self.assertRaises(ValueError):
            self.remote.validate_archive(self.package.archive(output))

    def test_archive_path_traversal_and_unexpected_files_are_rejected(self):
        for name in ('../outside', '/etc/passwd', 'release/../../outside', 'release/extra.py'):
            with self.subTest(name=name):
                data = io.BytesIO()
                with tarfile.open(fileobj=data, mode='w') as archive:
                    info = tarfile.TarInfo(name)
                    info.size = 1
                    archive.addfile(info, io.BytesIO(b'x'))
                with self.assertRaises(ValueError):
                    self.remote.validate_archive(data.getvalue())

    def test_archive_cannot_replace_entrypoint_with_symlink(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as archive:
            info = tarfile.TarInfo('release/server.py')
            info.type = tarfile.SYMTYPE
            info.linkname = '/etc/passwd'
            archive.addfile(info)
        with self.assertRaises(ValueError):
            self.remote.validate_archive(data.getvalue())

    def test_native_runner_removes_loader_overrides_and_preserves_other_environment(self):
        from unittest.mock import patch
        overrides = {'LD_LIBRARY_PATH': '/fixture/foreign-libraries',
                     'LD_PRELOAD': '/fixture/foreign-preload.so', 'PRESERVE_NATIVE_TEST': 'kept value'}
        with patch.dict(os.environ, overrides):
            result = self.remote._run(['/usr/bin/env'])
            environment = dict(line.split('=', 1) for line in result.stdout.decode().splitlines() if '=' in line)
            self.assertFalse('LD_LIBRARY_PATH' in environment)
            self.assertFalse('LD_PRELOAD' in environment)
            self.assertEqual(environment['PRESERVE_NATIVE_TEST'], 'kept value')
            self.assertEqual(environment['PATH'], os.environ['PATH'])
            self.assertEqual(os.environ['LD_LIBRARY_PATH'], overrides['LD_LIBRARY_PATH'])
            self.assertEqual(os.environ['LD_PRELOAD'], overrides['LD_PRELOAD'])

    def test_explicit_env_entrypoint_sets_libraries_only_for_target(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {'LD_LIBRARY_PATH': '/fixture/inherited', 'LD_PRELOAD': '/fixture/preload.so'}):
            result = self.remote._run(['/usr/bin/env', 'LD_LIBRARY_PATH=/fixture/target-python', '/usr/bin/env'])
        environment = dict(line.split('=', 1) for line in result.stdout.decode().splitlines() if '=' in line)
        self.assertEqual(environment['LD_LIBRARY_PATH'], '/fixture/target-python')
        self.assertFalse('LD_PRELOAD' in environment)

    def test_build_refuses_existing_directory(self):
        output = self.root / 'package'
        output.mkdir()
        (output / 'keep').write_text('keep')
        with self.assertRaises(FileExistsError):
            self.package.build(output)
        self.assertEqual((output / 'keep').read_text(), 'keep')


if __name__ == '__main__':
    unittest.main(verbosity=2)
