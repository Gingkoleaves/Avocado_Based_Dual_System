#!/usr/bin/env python3
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parent
PAYLOAD = ('server.py', 'network.py', 'demo_backend.py', 'index.html', 'style.css', 'app.js')
STATE = '/var/lib/osyx/network-settings'
PYTHON = '/var/lib/osyx/hdmi-runtime/usr/bin/python3.13'
LIBRARIES = '/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu:/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu/android'


def units():
    common = f'''Environment=LD_LIBRARY_PATH={LIBRARIES}
UMask=0077
RuntimeDirectory=osyx-network-settings
RuntimeDirectoryMode=0700
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths={STATE} /run/osyx-network-settings
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_NETLINK
'''
    return {
        'osyx-network-settings-restore.service': f'''[Unit]
Description=Restore the saved shared Wi-Fi network
After=wifi.service systemd-networkd.service
Wants=wifi.service systemd-networkd.service
RequiresMountsFor={STATE}
ConditionPathExists={STATE}/private/network.json

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={PYTHON} -I {STATE}/current/server.py restore
TimeoutStartSec=150
{common}''',
        'osyx-network-settings.service': f'''[Unit]
Description=Shared network settings for Android and Windows
After=avocado-ensure-extensions.service wifi.service systemd-networkd.service osyx-network-settings-restore.service
Wants=wifi.service systemd-networkd.service osyx-network-settings-restore.service
RequiresMountsFor={STATE}

[Service]
Type=simple
ExecStart={PYTHON} -I {STATE}/current/server.py serve
Restart=on-failure
RestartSec=3
TimeoutStopSec=150
{common}
[Install]
WantedBy=multi-user.target
''',
    }


def build(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    release = output / 'release'
    release.mkdir()
    for name in PAYLOAD:
        shutil.copyfile(ROOT / name, release / name)
        (release / name).chmod(0o644)
    lib = output / 'extension/usr/lib'
    unitdir = lib / 'systemd/system'
    unitdir.mkdir(parents=True)
    for name, value in units().items():
        (unitdir / name).write_text(value)
    wants = unitdir / 'multi-user.target.wants'
    wants.mkdir()
    (wants / 'osyx-network-settings.service').symlink_to('../osyx-network-settings.service')
    metadata = lib / 'extension-release.d'
    metadata.mkdir()
    (metadata / 'extension-release.osyx-network-settings').write_text(
        'ID=avocado\nVERSION_ID=2026.79\nARCHITECTURE=arm64\nSYSEXT_SCOPE=system\n')
    manifest = {'schema': 1, 'files': {}, 'links': {}}
    for path in sorted(output.rglob('*')):
        relative = path.relative_to(output).as_posix()
        if path.is_symlink():
            manifest['links'][relative] = str(path.readlink())
        elif path.is_file():
            manifest['files'][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    (output / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    return output


def archive(output):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as stream:
        for path in sorted(Path(output).rglob('*')):
            if path.is_file() or path.is_symlink():
                stream.add(path, arcname=path.relative_to(output).as_posix(), recursive=False)
    return data.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.output)
    print('独立网络设置扩展已生成：' + str(args.output))


if __name__ == '__main__':
    main()
