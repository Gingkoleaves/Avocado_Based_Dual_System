#!/usr/bin/env python3
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import package
from deploy_remote import LIBRARIES, PYTHON, validate_archive


def main():
    parser = argparse.ArgumentParser(description='Validate or explicitly install the independent network-settings package')
    parser.add_argument('package', type=Path)
    parser.add_argument('--host', default='root@192.168.77.2')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*', args.host):
        parser.error('Invalid SSH host')
    data = package.archive(args.package)
    validated = validate_archive(data)
    if not args.apply:
        print(f'已验证独立扩展 {validated["version"]}；未连接 {args.host}。加 --apply 才会安装并启动服务。')
        return
    helper = (ROOT / 'deploy_remote.py').read_text()
    command = shlex.join(['/usr/bin/env', 'LD_LIBRARY_PATH=' + LIBRARIES, PYTHON, '-I', '-c', helper])
    subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', args.host, command], input=data, check=True, timeout=180)


if __name__ == '__main__':
    main()
