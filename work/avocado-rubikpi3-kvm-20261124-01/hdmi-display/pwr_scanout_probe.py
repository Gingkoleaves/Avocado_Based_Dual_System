from pathlib import Path
import argparse
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument('--mode', choices=['1080p', '720p'], default='1080p')
args = parser.parse_args()
mode = '1920x1080-60' if args.mode == '1080p' else '1280x720-60'
prefix = 'pwr-pageflip' if args.mode == '1080p' else 'pwr-pageflip-720'
OUT = Path('/var/lib/osyx/hdmi-display')
TRACE = Path('/sys/kernel/tracing/instances/osyx_pwr_scanout')
TRACE.mkdir()
process = None
try:
    (TRACE/'buffer_size_kb').write_text('512')
    for name in ['i2c_write', 'i2c_result']:
        (TRACE/'events/i2c'/name/'filter').write_text('adapter_nr == 9')
        (TRACE/'events/i2c'/name/'enable').write_text('1')
    (TRACE/'tracing_on').write_text('1')
    with (OUT/(prefix+'.log')).open('x') as log:
        process = subprocess.Popen(['/var/lib/osyx/hdmi-runtime/usr/bin/modetest', '-M', 'msm',
                                    '-s', '34@69:'+mode+'@XR24', '-v', '-F', 'tiles,tiles'],
                                   stdin=subprocess.PIPE, stdout=log, stderr=log)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.stdin.write(bytes([10]))
            process.stdin.flush()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
    print('PAGEFLIP_PROBE_EXIT', process.returncode)
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=5)
    (TRACE/'tracing_on').write_text('0')
    (OUT/(prefix+'-i2c.txt')).write_text((TRACE/'trace').read_text())
    for name in ['i2c_write', 'i2c_result']:
        (TRACE/'events/i2c'/name/'enable').write_text('0')
    TRACE.rmdir()
