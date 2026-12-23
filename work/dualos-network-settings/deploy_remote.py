import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile

STATE = Path('/var/lib/osyx/network-settings')
EXTENSION = Path('/var/lib/extensions/osyx-network-settings')
PYTHON = '/var/lib/osyx/hdmi-runtime/usr/bin/python3.13'
LIBRARIES = '/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu:/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu/android'
UNIT_NAMES = ('osyx-network-settings-restore.service', 'osyx-network-settings.service')
ALLOWED_FILES = {'release/' + name for name in ('server.py', 'network.py', 'demo_backend.py', 'index.html', 'style.css', 'app.js')}
ALLOWED_FILES |= {'extension/usr/lib/systemd/system/' + name for name in UNIT_NAMES}
ALLOWED_FILES.add('extension/usr/lib/extension-release.d/extension-release.osyx-network-settings')
ALLOWED_LINKS = {'extension/usr/lib/systemd/system/multi-user.target.wants/osyx-network-settings.service': '../osyx-network-settings.service'}


def validate_archive(data):
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('Package exceeds size limit')
    files, links = {}, {}
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:*') as archive:
            for index, entry in enumerate(archive):
                if index > 20:
                    raise ValueError('Too many package entries')
                path = PurePosixPath(entry.name)
                if path.is_absolute() or '..' in path.parts or path.as_posix() != entry.name or entry.name in files or entry.name in links:
                    raise ValueError('Invalid package path')
                if entry.issym() and ALLOWED_LINKS.get(entry.name) == entry.linkname:
                    links[entry.name] = entry.linkname
                elif entry.isfile() and entry.name in ALLOWED_FILES | {'manifest.json'}:
                    total += entry.size
                    if entry.size < 0 or total > 4 * 1024 * 1024:
                        raise ValueError('Package exceeds size limit')
                    stream = archive.extractfile(entry)
                    files[entry.name] = stream.read()
                else:
                    raise ValueError('Unexpected package entry')
        manifest_raw = files.pop('manifest.json')
        manifest = json.loads(manifest_raw)
    except (tarfile.TarError, KeyError, UnicodeError, json.JSONDecodeError):
        raise ValueError('Invalid package archive') from None
    if set(files) != ALLOWED_FILES or links != ALLOWED_LINKS:
        raise ValueError('Incomplete package')
    if not isinstance(manifest, dict) or set(manifest) != {'schema', 'files', 'links'} or manifest['schema'] != 1:
        raise ValueError('Invalid package manifest')
    actual = {name: hashlib.sha256(value).hexdigest() for name, value in files.items()}
    if manifest['files'] != actual or manifest['links'] != links:
        raise ValueError('Package checksum mismatch')
    return {'files': files, 'links': links, 'manifest': manifest_raw,
            'version': hashlib.sha256(manifest_raw).hexdigest()[:20]}


def _run(argv, check=True):
    environment = {key: value for key, value in os.environ.items() if key not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}
    return subprocess.run(argv, check=check, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=150, env=environment)


def install(payload):
    if os.getuid() != 0:
        raise ValueError('Deployment requires root on the board')
    if STATE.is_symlink() or EXTENSION.exists() or EXTENSION.is_symlink() or (STATE / 'current').exists() or (STATE / 'current').is_symlink():
        raise ValueError('Existing installation detected; this initial-install helper will not replace it')
    runtime_units = Path('/run/systemd/system')
    for name in UNIT_NAMES:
        if (runtime_units / name).exists() or (runtime_units / name).is_symlink():
            raise ValueError('A runtime network-settings unit already exists')
    for parent in (STATE.parent, EXTENSION.parent, runtime_units):
        if not parent.is_dir():
            raise ValueError('Required parent directory is missing: ' + str(parent))
    _run(['/usr/bin/env', 'LD_LIBRARY_PATH=' + LIBRARIES, PYTHON, '-I', '-c',
          'import argparse,hashlib,http.server,json,socket,ssl,threading; assert hasattr(hashlib,"pbkdf2_hmac")'])
    STATE.mkdir(mode=0o700, exist_ok=True)
    STATE.chmod(0o700)
    releases = STATE / 'releases'
    releases.mkdir(mode=0o700, exist_ok=True)
    if releases.is_symlink():
        raise ValueError('Unsafe release directory')
    target = releases / payload['version']
    if target.exists() or target.is_symlink():
        raise ValueError('Release already exists; inspect it before retrying')
    temporary = Path(tempfile.mkdtemp(prefix='.install-', dir=STATE))
    created_units = []
    linked_current = linked_extension = False
    try:
        for name, contents in payload['files'].items():
            path = temporary / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            path.chmod(0o644)
        for name, destination in payload['links'].items():
            path = temporary / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(destination)
        (temporary / 'manifest.json').write_bytes(payload['manifest'])
        os.rename(temporary, target)
        (STATE / 'current').symlink_to('releases/' + payload['version'] + '/release')
        linked_current = True
        EXTENSION.symlink_to(target / 'extension')
        linked_extension = True
        for name in UNIT_NAMES:
            path = runtime_units / name
            with path.open('xb') as stream:
                stream.write(payload['files']['extension/usr/lib/systemd/system/' + name])
            path.chmod(0o644)
            created_units.append(path)
        os.sync()
        _run(['systemctl', 'daemon-reload'])
        _run(['systemctl', 'start', 'osyx-network-settings.service'])
        _run(['systemctl', 'is-active', '--quiet', 'osyx-network-settings.service'])
        print(json.dumps({'installed': payload['version'], 'service': 'osyx-network-settings.service',
                          'guest_url': 'http://10.0.2.2:8765',
                          'admin_token_file': str(STATE / 'private/admin.token'),
                          'reboot_verified': False, 'guest_access_verified': False}))
    except Exception:
        _run(['systemctl', 'stop', 'osyx-network-settings.service', 'osyx-network-settings-restore.service'], check=False)
        for path in created_units:
            path.unlink(missing_ok=True)
        if linked_extension:
            EXTENSION.unlink()
        if linked_current:
            (STATE / 'current').unlink()
        _run(['systemctl', 'daemon-reload'], check=False)
        raise
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


if __name__ == '__main__':
    try:
        install(validate_archive(sys.stdin.buffer.read(4 * 1024 * 1024 + 1)))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print('Network settings installation failed: ' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
