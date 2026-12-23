import argparse
from dataclasses import asdict
import fcntl
import json
import mmap
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import sys
import threading
import time
from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parent))
from display_core import FrameLayout, InputRouter, compose, input_roles, write_canvas
from display_backends import AndroidADB, WindowsVNC


class Framebuffer:
    def __init__(self,path,tty='/dev/tty1'):
        self.fd=self.tty=None
        self.mapping=None
        self.original=None
        self.original_mode=None
        try:
            if sys.byteorder!='little':
                raise RuntimeError('Little-endian framebuffer required')
            self.fd=os.open(path,os.O_RDWR)
            var,fixed=bytearray(160),bytearray(80)
            fcntl.ioctl(self.fd,0x4600,var,True)
            fcntl.ioctl(self.fd,0x4602,fixed,True)
            self.layout=FrameLayout.parse(var,fixed)
            if self.layout.memory>256*1024*1024:
                raise ValueError('Framebuffer mapping exceeds supported size')
            self.mapping=mmap.mmap(self.fd,self.layout.memory,access=mmap.ACCESS_WRITE)
            self.original=self.mapping[:]
            self.tty=os.open(tty,os.O_RDWR|os.O_NOCTTY)
            mode=bytearray(4)
            fcntl.ioctl(self.tty,0x4b3b,mode,True)
            self.original_mode=struct.unpack('i',mode)[0]
            fcntl.ioctl(self.tty,0x4b3a,1)
        except BaseException:
            self.close()
            raise

    def show(self,canvas):
        write_canvas(self.mapping,self.layout,canvas)

    def close(self):
        try:
            if self.mapping is not None:
                if self.original is not None:
                    self.mapping[:]=self.original
                self.mapping.close()
                self.mapping=None
        finally:
            try:
                if self.tty is not None and self.original_mode is not None:
                    fcntl.ioctl(self.tty,0x4b3a,self.original_mode)
            finally:
                if self.tty is not None:
                    os.close(self.tty)
                    self.tty=None
                if self.fd is not None:
                    os.close(self.fd)
                    self.fd=None


def capability(fd,event,size):
    data=bytearray(size)
    fcntl.ioctl(fd,(2<<30)|(size<<16)|(ord('E')<<8)|(0x20+event),data,True)
    return {i for i in range(size*8) if data[i//8]&(1<<(i%8))}


class Inputs:
    event=struct.Struct('llHHi')
    def __init__(self,selector,router,grab=True):
        self.selector,self.router,self.grab=selector,router,grab
        self.devices={}
        self.errors={}

    def scan(self):
        present=set(Path('/dev/input').glob('event*'))
        for path in set(self.devices)-present:
            self.remove(path)
        for path in present-set(self.devices):
            fd=None
            try:
                fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK)
                roles=input_roles(capability(fd,0,8),capability(fd,1,96),capability(fd,2,8))
                if not roles:
                    os.close(fd)
                    continue
                if self.grab:
                    fcntl.ioctl(fd,0x40044590,1)
                self.devices[path]=(fd,roles,bytearray())
                self.selector.register(fd,selectors.EVENT_READ,('input',path))
                self.errors.pop(str(path),None)
            except OSError as error:
                if fd is not None:
                    os.close(fd)
                self.errors[str(path)]=type(error).__name__

    def remove(self,path):
        fd,_,_=self.devices.pop(path)
        self.router.device_removed(path)
        try:
            self.selector.unregister(fd)
        except KeyError:
            pass
        if self.grab:
            try:
                fcntl.ioctl(fd,0x40044590,0)
            except OSError:
                pass
        os.close(fd)

    def read(self,path):
        fd,roles,pending=self.devices[path]
        try:
            data=os.read(fd,4096)
            if not data:
                self.remove(path)
                return
            pending.extend(data)
            while len(pending)>=self.event.size:
                seconds,microseconds,kind,code,value=self.event.unpack(pending[:self.event.size])
                del pending[:self.event.size]
                if kind==1 and code<256 and 'keyboard' in roles:
                    self.router.key_event(code,value,seconds+microseconds/1000000)
                elif kind==1 and 'mouse' in roles:
                    self.router.mouse_button(code,value,path)
                elif kind==2 and 'mouse' in roles:
                    if code==0:
                        self.router.motion(value,0)
                    elif code==1:
                        self.router.motion(0,value)
                    elif code==8:
                        self.router.scroll(value)
        except BlockingIOError:
            pass
        except OSError:
            self.remove(path)

    def close(self):
        for path in list(self.devices):
            self.remove(path)


class DisplayApp:
    def __init__(self,args,framebuffer):
        self.args,self.framebuffer=args,framebuffer
        self.windows=WindowsVNC()
        self.android=AndroidADB(args.adb)
        self.router=InputRouter(self.windows,self.android,(framebuffer.layout.width,framebuffer.layout.height),args.initial)
        self.stop=threading.Event()
        self.lock=threading.Lock()
        self.latest={}
        self.counts={'windows':0,'android':0}
        self.presented={'windows':0,'android':0}
        self.errors={'windows':None,'android':None}
        self.threads=[]
        self.selector=selectors.DefaultSelector()
        self.inputs=None if args.no_input else Inputs(self.selector,self.router,not args.no_grab)
        self.control=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.control_owned=False
        try:
            mask=os.umask(0o177)
            try:
                self.control.bind(args.control)
                self.control_owned=True
            finally:
                os.umask(mask)
            self.control.listen(4)
            self.control.setblocking(False)
            self.selector.register(self.control,selectors.EVENT_READ,('control',None))
        except BaseException:
            self.close()
            raise

    def frame_loop(self,name,backend):
        while not self.stop.is_set():
            if self.router.active!=name:
                self.stop.wait(0.1)
                continue
            generation=self.router.generation
            started=time.monotonic()
            try:
                image=backend.frame()
                if generation==self.router.generation and self.router.active==name:
                    with self.lock:
                        self.counts[name]+=1
                        self.latest[name]=(self.counts[name],image)
                        self.errors[name]=None
            except Exception as error:
                with self.lock:
                    self.errors[name]=name+' frame '+type(error).__name__
            self.stop.wait(max(0.05,0.5-(time.monotonic()-started)))

    def status(self):
        with self.lock:
            result={'active':self.router.active,'frames':dict(self.presented),'captures':dict(self.counts),
                    'errors':dict(self.errors),'framebuffer':asdict(self.framebuffer.layout)}
        result['backend_errors']={'windows':self.windows.error,'android':self.android.error}
        result['input_devices']=[{'path':str(path),'roles':sorted(value[1])} for path,value in self.inputs.devices.items()] if self.inputs else []
        result['input_errors']=dict(self.inputs.errors) if self.inputs else {}
        result['input_grabbed']=bool(self.inputs and self.inputs.grab and self.inputs.devices)
        return result

    def control_request(self):
        client,_=self.control.accept()
        with client:
            client.settimeout(0.2)
            try:
                command=client.recv(65).decode('ascii').strip()
                if command=='toggle':
                    self.router.switch('android' if self.router.active=='windows' else 'windows')
                elif command in ('windows','android'):
                    self.router.switch(command)
                elif command!='status':
                    client.sendall(b'{"error":"unsupported command"}\n')
                    return
                client.sendall(json.dumps(self.status()).encode()+b'\n')
            except (OSError,UnicodeError):
                return

    def run(self):
        for name,backend in [('windows',self.windows),('android',self.android)]:
            thread=threading.Thread(target=self.frame_loop,args=(name,backend),daemon=True)
            thread.start()
            self.threads.append(thread)
        started=time.monotonic()
        next_scan=0
        last_key=None
        while not self.stop.is_set() and (not self.args.seconds or time.monotonic()-started<self.args.seconds):
            if self.inputs and time.monotonic()>=next_scan:
                self.inputs.scan()
                next_scan=time.monotonic()+1
            for selected,_ in self.selector.select(timeout=0.03):
                kind,path=selected.data
                if kind=='control':
                    self.control_request()
                else:
                    self.inputs.read(path)
            name=self.router.active
            with self.lock:
                frame=self.latest.get(name)
                error=self.errors[name]
            version=frame[0] if frame else 0
            key=(name,version,self.router.position,error)
            if key==last_key:
                continue
            if frame:
                self.router.set_size(name,frame[1].size)
                canvas=compose(frame[1],self.router.display_size)
            else:
                canvas=Image.new('RGB',self.router.display_size,'black')
            draw=ImageDraw.Draw(canvas)
            label=name.title()+(' | '+error if error else (' | waiting for frame' if not frame else ''))
            draw.rectangle((4,4,4+len(label)*7,23),fill='black')
            draw.text((8,7),label,fill='white')
            if self.inputs and self.inputs.devices:
                x,y=self.router.position
                draw.line((x-7,y,x+7,y),fill='white',width=3)
                draw.line((x,y-7,x,y+7),fill='white',width=3)
                draw.line((x-7,y,x+7,y),fill='black',width=1)
                draw.line((x,y-7,x,y+7),fill='black',width=1)
            self.framebuffer.show(canvas)
            if frame:
                self.presented[name]=version
            last_key=key
        return self.status()

    def close(self):
        self.stop.set()
        if self.inputs:
            self.inputs.close()
        self.router.release()
        for thread in self.threads:
            thread.join(timeout=5)
        self.windows.close()
        self.android.close()
        self.selector.close()
        self.control.close()
        if self.control_owned:
            Path(self.args.control).unlink(missing_ok=True)
            self.control_owned=False


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--initial',choices=['windows','android'],default='windows')
    parser.add_argument('--framebuffer',default='/dev/fb0')
    parser.add_argument('--tty',default='/dev/tty1')
    parser.add_argument('--adb',default='/var/lib/osyx/hdmi-runtime/usr/bin/adb')
    parser.add_argument('--control',default='/run/osy-hdmi.sock')
    parser.add_argument('--no-input',action='store_true')
    parser.add_argument('--no-grab',action='store_true')
    parser.add_argument('--seconds',type=float,default=0)
    args=parser.parse_args()
    if args.seconds<0:
        parser.error('--seconds must not be negative')
    framebuffer=Framebuffer(args.framebuffer,args.tty)
    app=None
    try:
        app=DisplayApp(args,framebuffer)
        def stop(*_):
            app.stop.set()
        signal.signal(signal.SIGINT,stop)
        signal.signal(signal.SIGTERM,stop)
        print(json.dumps({'event':'DISPLAY_STARTED','control':args.control,'initial':args.initial,
                          'framebuffer':asdict(framebuffer.layout)}),flush=True)
        print(json.dumps({'event':'DISPLAY_STOPPED','status':app.run()}),flush=True)
    finally:
        try:
            if app:
                app.close()
        finally:
            framebuffer.close()


if __name__=='__main__':
    main()
