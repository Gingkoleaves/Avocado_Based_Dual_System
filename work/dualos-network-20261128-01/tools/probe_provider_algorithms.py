#!/usr/bin/env python3
"""Check public MD4/NT-hash and DES vectors on the board; no user credentials."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[3]
SSH = ['ssh', '-F', str(ROOT / 'work/avocado-rubikpi3-kvm-20261124-01/ssh-direct/config'),
       '-p', '22', '-o', 'HostKeyAlias=[192.168.77.2]:2222', 'rubik-direct']
OPENSSL = '/run/osyx-openssl-3.5.9'

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--provider-path')
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
assert not args.output.exists(), 'Do not overwrite a previous probe receipt'
providers = (['-provider-path', args.provider_path] if args.provider_path else []) + ['-provider', 'default', '-provider', 'legacy']
cases = [
    ('MSCHAPV2_NT_HASH', [OPENSSL, 'dgst', *providers, '-md4'],
     'password'.encode('utf-16le'), b'8846f7eaee8fb117ad06bdd830b7586c', False),
    ('DES_ECB_PUBLIC_VECTOR', [OPENSSL, 'enc', '-des-ecb', *providers, '-nopad', '-nosalt', '-K', '133457799BBCDFF1'],
     bytes.fromhex('0123456789abcdef'), bytes.fromhex('85e813540f0ab405'), True),
]
results = []
for name, command, data, expected, binary in cases:
    result = subprocess.run(SSH + [shlex.join(command)], input=data, capture_output=True, timeout=15)
    passed = result.returncode == 0 and (result.stdout == expected if binary else result.stdout.strip().endswith(expected))
    results.append({'case': name, 'passed': passed, 'exit': result.returncode,
                    'error': result.stderr.decode(errors='replace') if not passed else ''})
    print(name, 'PASS' if passed else 'FAIL')
with args.output.open('x') as f:
    json.dump({'public_vectors_only': True, 'provider_path': args.provider_path, 'cases': results}, f, indent=2)
raise SystemExit(0 if all(x['passed'] for x in results) else 1)
