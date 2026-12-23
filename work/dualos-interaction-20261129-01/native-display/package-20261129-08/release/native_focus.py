#!/usr/bin/env python3
"""Wake the focused guest through virtual HID; never capture or route frame data."""
import json
from pathlib import Path
import socket
import struct

GUESTS={'windows':(6442,'OSYX-Windows-ARM64','shift'),
        'android':(6441,'OSYX-Android-ARM64','wake')}
RUNTIME=Path('/run/osyx-wayland')

def focus_target(event):
    if event.get('change')!='focus':return None
    return {1:'windows',2:'android'}.get((event.get('current') or {}).get('num'))

def read_exact(sock,count):
    result=bytearray()
    while len(result)<count:
        data=sock.recv(count-len(result))
        if not data:raise EOFError('IPC closed')
        result.extend(data)
    return bytes(result)

def read_packet(sock):
    header=read_exact(sock,14)
    if header[:6]!=b'i3-ipc':raise ValueError('Invalid IPC header')
    size,kind=struct.unpack('<II',header[6:])
    if size>1024*1024:raise ValueError('IPC packet too large')
    return kind,json.loads(read_exact(sock,size))

def wake_guest(port,expected_name,key):
    with socket.create_connection(('127.0.0.1',port),timeout=2) as sock:
        stream=sock.makefile('rwb',buffering=0)
        try:
            if 'QMP' not in json.loads(stream.readline(65536)):
                raise ValueError('Invalid QMP greeting')
            def request(command,arguments=None):
                stream.write(json.dumps({'execute':command,'arguments':arguments or {}}).encode()+b'\n')
                while True:
                    line=stream.readline(65536)
                    if not line:raise EOFError('QMP closed')
                    response=json.loads(line)
                    if 'error' in response:raise ValueError('QMP rejected wake operation')
                    if 'return' in response:return response['return']
            request('qmp_capabilities')
            if request('query-name').get('name')!=expected_name:
                raise ValueError('Unexpected guest identity')
            # QEMU owns the timed release, so controller exit cannot leave a held key.
            request('send-key',{'keys':[{'type':'qcode','data':key}],'hold-time':100})
        finally:stream.close()

def main():
    paths=[p for p in RUNTIME.glob('sway-ipc.*.sock') if p.is_socket()]
    if len(paths)!=1:raise RuntimeError('Expected one native compositor IPC socket')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.connect(str(paths[0]))
        payload=b'["workspace"]'
        sock.sendall(b'i3-ipc'+struct.pack('<II',len(payload),2)+payload)
        kind,reply=read_packet(sock)
        if kind!=2 or not reply.get('success'):raise RuntimeError('IPC subscription failed')
        sock.sendall(b'i3-ipc'+struct.pack('<II',0,1))
        previous=None
        while True:
            kind,event=read_packet(sock)
            if kind==1:
                # Initial state is observed, not injected into an already active session.
                current=next((w for w in event if w.get('focused')),None)
                previous=focus_target({'change':'focus','current':current})
                continue
            elif kind==0x80000000 and event.get('change')=='focus':
                target=focus_target(event)
            else:continue
            if target==previous:continue
            previous=target
            if target is None:continue
            try:
                wake_guest(*GUESTS[target])
                print('Focused guest wake sent: '+target,flush=True)
            except (OSError,ValueError,EOFError):
                # A stopped/booting guest is not restarted or controlled by this helper.
                print('Focused guest not ready: '+target,flush=True)

if __name__=='__main__':main()
