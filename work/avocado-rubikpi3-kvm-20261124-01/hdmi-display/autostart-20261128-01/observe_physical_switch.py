"""Observe two physical-user selections. Never sends input or source/wake commands."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / 'coldboot-01'
remote = '''import json,socket,time
from pathlib import Path
assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()=='0573300f-b483-474f-9906-4c223c74f04e'
def status():
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(3);s.connect('/run/osy-hdmi.sock');s.sendall(b'status\\n')
  return json.loads(s.makefile().readline())
end=time.monotonic()+180
for target in ['android','windows']:
 first=None
 while time.monotonic()<end:
  state=status()
  if state['active']==target:
   if first is None:first=state['frames'][target]
   if state['frames'][target]>=first+2 and not state['errors'][target]:
    print(json.dumps({'target':target,'status':state,'input_injected':False}),flush=True)
    break
  else:first=None
  time.sleep(.25)
 else:
  print(json.dumps({'error':'physical selection timeout','expected':target}),flush=True)
  raise SystemExit(2)
'''
ssh = ['ssh', '-F', str(ROOT / 'ssh-direct/config'), '-p', '22',
       '-o', 'HostKeyAlias=[192.168.77.2]:2222', 'rubik-direct']
command = ('LD_LIBRARY_PATH=/var/lib/osyx/hdmi-runtime/usr/lib/aarch64-linux-gnu '
           '/var/lib/osyx/hdmi-runtime/usr/bin/python3.13 -I -c ' + shlex.quote(remote))
with subprocess.Popen(ssh + [command], stdin=subprocess.DEVNULL,
                      stdout=subprocess.PIPE, text=True) as process:
    for line in process.stdout:
        item = json.loads(line)
        if 'error' in item:
            print('PHYSICAL_OBSERVER_FAILED ' + item['expected'], flush=True)
            continue
        name = 'physical-middle-' + item['target']
        image = OUT / (name + '.png')
        assert not image.exists()
        subprocess.run(['import', '-window', '0x4c0002e', str(image)], check=True, timeout=8)
        item['captured_utc'] = datetime.now(timezone.utc).isoformat()
        item['physical_hdmi_viewer_capture'] = image.name
        item['image_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
        with (OUT / (name + '.json')).open('x') as f:
            json.dump(item, f, indent=2)
        print('PHYSICAL_SELECTION_RECORDED ' + item['target'], flush=True)
    code = process.wait()
if code:
    raise SystemExit(code)
print('PHYSICAL_ROUNDTRIP_RECORDED_NO_INPUT_INJECTION', flush=True)
