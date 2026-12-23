from pathlib import Path
import json
import subprocess

OUT = Path('/var/lib/osyx/hdmi-display')
TRACE = Path('/sys/kernel/tracing/instances/osyx_hdmi_once')
TRACE.mkdir()
process = None
try:
    (TRACE/'buffer_size_kb').write_text('512')
    for name in ['i2c_write', 'i2c_result']:
        event = TRACE/'events/i2c'/name
        (event/'filter').write_text('adapter_nr == 9')
        (event/'enable').write_text('1')
    (TRACE/'tracing_on').write_text('1')
    with (OUT/'modetest-traced.log').open('w') as log:
        process = subprocess.Popen(['/var/lib/osyx/hdmi-runtime/usr/bin/modetest', '-M', 'msm',
                                    '-s', '34@69:1280x720-60@XR24'], stdin=subprocess.PIPE,
                                   stdout=log, stderr=log)
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.stdin.write(bytes([10]))
            process.stdin.flush()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
    print('MODESET_TRACE_EXIT', process.returncode)
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=5)
    (TRACE/'tracing_on').write_text('0')
    (OUT/'lt9611-i2c-trace.txt').write_text((TRACE/'trace').read_text())
    for name in ['i2c_write', 'i2c_result']:
        (TRACE/'events/i2c'/name/'enable').write_text('0')
    TRACE.rmdir()
