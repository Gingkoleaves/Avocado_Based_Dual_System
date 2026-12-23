"""Board-side integration test: inject one middle click, without host wake/control."""
import fcntl
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time

expected, boot_id = sys.argv[1:]
assert expected in ('windows', 'android')
assert Path('/proc/sys/kernel/random/boot_id').read_text().strip() == boot_id


def status():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect('/run/osy-hdmi.sock')
        sock.sendall(b'status\n')
        return json.loads(sock.makefile().readline())


def qmp(name, port):
    with socket.create_connection(('127.0.0.1', port), timeout=3) as sock:
        stream = sock.makefile('rwb', buffering=0)
        stream.readline()
        def call(command):
            stream.write(json.dumps({'execute': command}).encode() + b'\n')
            while True:
                line = stream.readline()
                if not line:
                    raise ConnectionError('QMP closed')
                reply = json.loads(line)
                if 'error' in reply:
                    raise RuntimeError(reply['error'])
                if 'return' in reply:
                    return reply['return']
        call('qmp_capabilities')
        result = {cmd: call(cmd) for cmd in ['query-name', 'query-status', 'query-kvm', 'query-cpus-fast']}
        assert result['query-status']['running'] and result['query-kvm']['enabled']
        assert result['query-name']['name'] == 'OSYX-' + name.title() + '-ARM64'
        return result


before = status()
assert before['active'] != expected, 'Already selected: cannot prove a toggle'
assert before['input_grabbed']
mouse = []
for item in before['input_devices']:
    path = Path(item['path'])
    identity = Path('/sys/class/input') / path.name / 'device/id'
    if 'mouse' in item['roles'] and (identity / 'vendor').read_text().strip() == '093a' and (identity / 'product').read_text().strip() == '2510':
        mouse.append(path)
assert len(mouse) == 1, 'Expected exactly the verified USB mouse'
fd = os.open(mouse[0], os.O_RDWR | os.O_NONBLOCK)
event = struct.Struct('llHHi')
try:
    keys = bytearray(96)
    fcntl.ioctl(fd, (2 << 30) | (96 << 16) | (ord('E') << 8) | 0x18, keys, True)
    assert not keys[274 // 8] & (1 << (274 % 8)), 'Physical middle button already held'
    try:
        os.write(fd, event.pack(0, 0, 1, 274, 1) + event.pack(0, 0, 0, 0, 0))
        time.sleep(0.15)
    finally:
        os.write(fd, event.pack(0, 0, 1, 274, 0) + event.pack(0, 0, 0, 0, 0))
finally:
    os.close(fd)

end = time.monotonic() + 30
while time.monotonic() < end:
    after = status()
    if after['active'] == expected and after['frames'][expected] > before['frames'][expected] and not after['errors'][expected]:
        break
    time.sleep(0.25)
else:
    raise RuntimeError('Middle-click did not produce a fresh target frame: ' + str(after))

print(json.dumps({
    'method': 'software evdev middle-click injection; not a physical user click',
    'host_wake_command_used': False,
    'boot_id': boot_id,
    'before': before,
    'after': after,
    'guests': {'windows': qmp('windows', 6442), 'android': qmp('android', 6441)},
}, indent=2))
