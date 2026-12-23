#!/usr/bin/env python3
"""Build the pinned board-local release and reversible system extension."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from boot import guest_arguments

CURRENT = '/var/lib/osyx/dualos/current'
PYTHON = '/var/lib/osyx/hdmi-runtime/usr/bin/python3.13'
LIBS = '/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu'
HOME = '/var/lib/osyx/hdmi-display/adb-home'
PYENV = f'Environment=LD_LIBRARY_PATH={LIBS}:{LIBS}/android\nEnvironment=HOME={HOME}\n'


def quote(arg):
    # systemd's ExecStart grammar, not a shell. Preserve the %b boot-ID specifier.
    if any(c.isspace() or c in '\\"\'' for c in arg):
        return '"' + arg.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return arg


def render_units(recipe):
    units = {}
    units['osyx-dualos.target'] = '''[Unit]
Description=OSYX standalone dual KVM guests and HDMI
Wants=osyx-dualos-driver.service osyx-windows.service osyx-android.service osyx-android-adb.service osyx-display.service
After=avocado-ensure-extensions.service

[Install]
WantedBy=multi-user.target
'''
    units['osyx-dualos-driver.service'] = f'''[Unit]
Description=Load the verified LT9611 Port B driver
After=avocado-extension.service
RequiresMountsFor=/var/lib/osyx/dualos
PartOf=osyx-dualos.target

[Service]
Type=oneshot
RemainAfterExit=yes
{PYENV}ExecStart={PYTHON} -I {CURRENT}/boot.py driver
TimeoutStartSec=45
'''
    for name, guest in recipe['guests'].items():
        command = ' '.join(quote(a) for a in guest_arguments(guest['args'], name))
        helper = 'Wants=osyx-android-adb.service\n' if name == 'android' else ''
        units[f'osyx-{name}.service'] = f'''[Unit]
Description=OSYX {name} ARM64 KVM guest
{helper}Requires=osyx-dualos-driver.service
After=osyx-dualos-driver.service
RequiresMountsFor=/var/lib/osyx/guests/{name}
PartOf=osyx-dualos.target
StartLimitIntervalSec=120
StartLimitBurst=3

[Service]
Type=exec
Environment=QEMU_MODULE_DIR={recipe['qemu_module_dir']}
ExecStart={command}
ExecStop=/usr/bin/env LD_LIBRARY_PATH={LIBS}:{LIBS}/android {PYTHON} -I {CURRENT}/boot.py stop-{name}
Restart=always
RestartSec=5
TimeoutStopSec=130
KillSignal=SIGTERM
'''
    units['osyx-android-adb.service'] = f'''[Unit]
Description=Prepare Android display transport entirely on the board
Requires=osyx-android.service
BindsTo=osyx-android.service
After=osyx-android.service
PartOf=osyx-dualos.target osyx-android.service

[Service]
Type=oneshot
RemainAfterExit=yes
{PYENV}ExecStart={PYTHON} -I {CURRENT}/boot.py android-adb
TimeoutStartSec=260
TimeoutStopSec=10
'''
    units['osyx-display.service'] = f'''[Unit]
Description=OSYX HDMI display and local input switching
Requires=osyx-dualos-driver.service
Wants=osyx-windows.service osyx-android.service osyx-android-adb.service
After=osyx-dualos-driver.service osyx-windows.service osyx-android.service
Conflicts=osyx-hdmi-goal.service
PartOf=osyx-dualos.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=exec
{PYENV}ExecStartPre={PYTHON} -I -c "from pathlib import Path; Path('/run/osy-hdmi.sock').unlink(missing_ok=True)"
ExecStart={PYTHON} -I {CURRENT}/app/board_display.py --initial windows
Restart=on-failure
RestartSec=3
TimeoutStopSec=15
'''
    return units


def build():
    package = HERE / 'package'
    package.mkdir(exist_ok=False)
    release = package / 'release'
    release.mkdir()
    recipe = json.loads((HERE.parent / 'viewer-recovery-20261128-86aee679/guest-launch.json').read_text())
    (release / 'recipe.json').write_text(json.dumps(recipe, indent=2) + '\n')
    shutil.copy2(HERE / 'boot.py', release / 'boot.py')
    shutil.copy2(HERE / 'driver.json', release / 'driver.json')
    shutil.copy2(HERE.parent / 'lt9611-module-build-01/artifacts/portb/lontium-lt9611.ko', release / 'lontium-lt9611.ko')
    app = release / 'app'
    app.mkdir()
    for name in ['board_display.py', 'display_backends.py', 'display_core.py']:
        shutil.copy2(HERE.parent / 'app' / name, app / name)
    usr = package / 'extension/usr/lib'
    units = usr / 'systemd/system'
    units.mkdir(parents=True)
    for name, text in render_units(recipe).items():
        (units / name).write_text(text)
    wants = units / 'multi-user.target.wants'
    wants.mkdir()
    (wants / 'osyx-dualos.target').symlink_to('../osyx-dualos.target')
    (usr / 'modprobe.d').mkdir()
    (usr / 'modprobe.d/90-osyx-dualos.conf').write_text(
        '# Prevent original LT9611 alias loading; verified service loads the Port B candidate.\n'
        'blacklist lontium_lt9611\n')
    (usr / 'extension-release.d').mkdir()
    (usr / 'extension-release.d/extension-release.osyx-dualos').write_text(
        'ID=avocado\nVERSION_ID=2026.79\nARCHITECTURE=arm64\nSYSEXT_SCOPE="initrd system"\n')
    manifest = {'files': {}, 'symlinks': {}}
    for path in sorted(package.rglob('*')):
        rel = path.relative_to(package).as_posix()
        if path.is_symlink():
            manifest['symlinks'][rel] = str(path.readlink())
        elif path.is_file():
            manifest['files'][rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    (package / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(package)


if __name__ == '__main__':
    build()
