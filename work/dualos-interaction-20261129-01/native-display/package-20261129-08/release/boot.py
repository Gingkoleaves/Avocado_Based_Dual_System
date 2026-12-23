#!/usr/bin/env python3
"""Board-local boot helpers. No host connection, Internet, or login credential."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time

HERE = Path(__file__).resolve().parent
ADB = '/var/lib/osyx/hdmi-runtime/usr/bin/adb'
PORTS = {'windows': 6442, 'android': 6441}
NAMES = {'windows': 'OSYX-Windows-ARM64', 'android': 'OSYX-Android-ARM64'}


def verify_driver(kernel, module_path, sys_module, manifest):
    if kernel != manifest['kernel_release']:
        raise RuntimeError('Unsupported kernel; leave original BSP untouched')
    if hashlib.sha256(Path(module_path).read_bytes()).hexdigest() != manifest['sha256']:
        raise RuntimeError('LT9611 SHA256 mismatch')
    sys_module = Path(sys_module)
    if not sys_module.exists():
        return False
    try:
        parameter = (sys_module / 'parameters/input_port_b').read_text().strip()
        note = (sys_module / 'notes/.note.gnu.build-id').read_bytes()
    except OSError as exc:
        raise RuntimeError('Different LT9611 loaded; cold boot required, never hot replace') from exc
    if parameter != 'Y' or bytes.fromhex(manifest['build_id']) not in note:
        raise RuntimeError('Different LT9611 loaded; cold boot required, never hot replace')
    return True


def guest_arguments(original, name):
    args = list(original)
    if '-accel' not in args or args[args.index('-accel') + 1] != 'kvm':
        raise ValueError('Explicit KVM required')
    result = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '-daemonize':
            index += 1
            continue
        if arg == '-pidfile':
            index += 2
            continue
        if arg == '-D':
            result.extend([arg, f'/var/lib/osyx/guests/{name}/run/qemu-autostart-%b.log'])
            index += 2
            continue
        if arg == '-chardev' and name == 'android':
            value = re.sub(r'logfile=[^,]+',
                           'logfile=/var/lib/osyx/guests/android/run/serial-autostart-%b.log', args[index + 1])
            result.extend([arg, value + ',logappend=on'])
            index += 2
            continue
        result.append(arg)
        index += 1
    return result


def console_ready(data):
    return re.search(rb'(?:^|[\r\n])(?:console|q6a):[^\s]* [#$] $', data) is not None


def has_line(data, marker):
    return marker.encode() in data.replace(b'\r', b'').split(b'\n')


def console_command(command, deadline, marker=None):
    """Wait for the existing debug guest shell, not a host login or bootloader."""
    with socket.create_connection(('127.0.0.1', 6451), timeout=3) as sock:
        sock.settimeout(0.5)
        sock.sendall(b'\n')
        data = b''
        sent = False
        while time.monotonic() < deadline:
            try:
                chunk = sock.recv(16384)
                if not chunk:
                    if sent and marker is None:
                        return
                    raise ConnectionError('Android console closed')
                data = (data + chunk)[-65536:]
            except socket.timeout:
                pass
            if not sent and console_ready(data):
                sock.sendall(command.encode() + b'\n')
                sent = True
                data = b''
                if marker is None:
                    return
            if sent and marker and has_line(data, marker):
                return
    raise TimeoutError('Android console did not become ready')


def qmp(name, command):
    with socket.create_connection(('127.0.0.1', PORTS[name]), timeout=3) as sock:
        stream = sock.makefile('rwb', buffering=0)
        if not stream.readline():
            raise ConnectionError('QMP greeting missing')
        def request(cmd):
            stream.write(json.dumps({'execute': cmd}).encode() + b'\n')
            while True:
                line = stream.readline()
                if not line:
                    raise ConnectionError('QMP closed')
                reply = json.loads(line)
                if 'error' in reply:
                    raise RuntimeError('QMP: ' + str(reply['error']))
                if 'return' in reply:
                    return reply['return']
        request('qmp_capabilities')
        if request('query-name')['name'] != NAMES[name]:
            raise RuntimeError('Unexpected guest identity; refusing control')
        return request(command)


def load_driver():
    manifest = json.loads((HERE / 'driver.json').read_text())
    module = HERE / 'lontium-lt9611.ko'
    sys_module = Path('/sys/module/lontium_lt9611')
    if not verify_driver(os.uname().release, module, sys_module, manifest):
        native_env = dict(os.environ)
        native_env.pop('LD_LIBRARY_PATH', None)
        subprocess.run(['/usr/sbin/insmod', str(module), 'input_port_b=1'],
                       check=True, timeout=15, env=native_env)
    if not verify_driver(os.uname().release, module, sys_module, manifest):
        raise RuntimeError('LT9611 did not load')
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if Path('/dev/fb0').exists() and Path('/dev/kvm').exists():
            print('DRIVER_READY port_b=Y framebuffer=fb0 kvm=present', flush=True)
            return
        time.sleep(0.25)
    raise TimeoutError('Framebuffer or KVM unavailable')


def android_adb():
    deadline = time.monotonic() + 240
    marker = 'OSYX_ADB_READY'
    command = ('su 0 setprop service.adb.tcp.port 5555; su 0 stop adbd; '
               'su 0 start adbd; printf "\\n' + marker + '\\n"')
    last_error = ''
    while time.monotonic() < deadline:
        try:
            console_command(command, min(deadline, time.monotonic() + 12), marker)
            break
        except (OSError, TimeoutError) as exc:
            last_error = str(exc)
            time.sleep(2)
    else:
        raise TimeoutError('Android shell unavailable: ' + last_error)
    while time.monotonic() < deadline:
        try:
            subprocess.run([ADB, '-P', '5056', 'connect', '127.0.0.1:6555'],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=8)
            result = subprocess.run([ADB, '-P', '5056', '-s', '127.0.0.1:6555',
                                     'shell', 'getprop', 'sys.boot_completed'],
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
        except subprocess.TimeoutExpired:
            print('ADB not ready yet; retry within boot deadline', flush=True)
            time.sleep(2)
            continue
        if result.returncode == 0 and result.stdout.strip() == b'1':
            print('ANDROID_READY boot_completed=1 adb=127.0.0.1:6555', flush=True)
            return
        time.sleep(2)
    raise TimeoutError('Android ADB/boot completion timeout')


def stop_guest(name):
    try:
        qmp(name, 'query-status')
    except (ConnectionError, ConnectionRefusedError):
        return
    if name == 'android':
        console_command('su 0 reboot -p', time.monotonic() + 12)
    else:
        try:
            qmp(name, 'system_powerdown')
        except ConnectionError:
            return
    deadline = time.monotonic() + (300 if name == 'windows' else 100)
    while time.monotonic() < deadline:
        try:
            qmp(name, 'query-status')
        except (ConnectionError, ConnectionRefusedError):
            print(name + ' powered off', flush=True)
            return
        time.sleep(1)
    raise TimeoutError(name + ' did not shut down; systemd stop timeout is the fallback')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['driver', 'android-adb', 'stop-windows', 'stop-android'])
    args = parser.parse_args()
    if args.action == 'driver':
        load_driver()
    elif args.action == 'android-adb':
        android_adb()
    else:
        stop_guest(args.action.removeprefix('stop-'))


if __name__ == '__main__':
    main()
