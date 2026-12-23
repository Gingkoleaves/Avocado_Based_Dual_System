from pathlib import Path
import json
import socket
import subprocess
import sys
import time

OUT = Path('/var/lib/osyx/hdmi-display')
CONTROL = Path('/run/osy-hdmi.sock')
if CONTROL.exists():
    raise SystemExit('An existing display control socket is present')
results = []
process = None


def request(command):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(str(CONTROL))
        client.sendall(command.encode())
        return json.loads(client.recv(16384))


try:
    with (OUT/'display-controlled-smoke.log').open('w') as log:
        process = subprocess.Popen([sys.executable, '-I', str(OUT/'app/board_display.py'),
                                    '--no-input', '--initial', 'windows', '--seconds', '60'],
                                   stdout=log, stderr=log)
        deadline = time.monotonic()+10
        while not CONTROL.exists():
            if process.poll() is not None or time.monotonic()>deadline:
                raise RuntimeError('Display did not become ready')
            time.sleep(0.05)
        for guest in ['windows', 'android', 'windows']:
            previous = request('status')['captures'][guest]
            request(guest)
            deadline = time.monotonic()+10
            while time.monotonic()<deadline:
                result = request('status')
                if result['active']==guest and result['frames'][guest]>previous and result['errors'][guest] is None:
                    results.append(result)
                    print('SOFTWARE_FRAMEBUFFER_SWITCH_PASS', guest, result['frames'][guest], flush=True)
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('Fresh frame missing: '+guest)
        (OUT/'software-switch-result.json').write_text(json.dumps({
            'software_framebuffer_switch_pass': True,
            'physical_hdmi_output_verified': False,
            'physical_input_tested': False,
            'states': results,
        }, indent=2))
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=10)
