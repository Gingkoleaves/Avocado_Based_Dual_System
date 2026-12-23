import io
import queue
import shlex
import socket
import struct
import subprocess
import threading
from PIL import Image


class WindowsVNC:
    def __init__(self, host='127.0.0.1', port=5911):
        self.host,self.port=host,port
        self.socket=None
        self.send_lock=threading.Lock()
        self.width=self.height=0
        self.pixels=bytearray()
        self.ready=False
        self.error=None
        self.active=False
        self.wake_pending=False

    def activate(self):
        with self.send_lock:
            self.active=True
            self.wake_pending=True

    def deactivate(self):
        with self.send_lock:
            self.active=False
            self.wake_pending=False

    def wake(self):
        # Flush after the handshake and before input, so wake cannot release a user's Shift.
        with self.send_lock:
            if self.active and self.wake_pending and self.ready:
                self.socket.sendall(struct.pack('!BBHI',4,1,0,0xffe2)+
                                    struct.pack('!BBHI',4,0,0,0xffe2))
                self.wake_pending=False

    def exact(self,size):
        data=bytearray()
        while len(data)<size:
            part=self.socket.recv(size-len(data))
            if not part:
                raise ConnectionError('VNC connection closed')
            data.extend(part)
        return bytes(data)

    def send(self,data):
        with self.send_lock:
            if self.socket is None:
                raise ConnectionError('VNC is disconnected')
            self.socket.sendall(data)

    def resize(self,width,height):
        if not (0<width<=8192 and 0<height<=8192):
            raise ValueError('Unsupported VNC dimensions')
        self.width,self.height=width,height
        self.pixels=bytearray(width*height*4)

    def connect(self):
        self.socket=socket.create_connection((self.host,self.port),timeout=2)
        self.socket.settimeout(3)
        if self.exact(12)!=b'RFB 003.008\n':
            raise RuntimeError('Expected RFB 3.8')
        self.send(b'RFB 003.008\n')
        methods=self.exact(self.exact(1)[0])
        if 1 not in methods:
            raise RuntimeError('Expected local no-auth VNC')
        self.send(b'\x01')
        if self.exact(4)!=b'\0'*4:
            raise RuntimeError('VNC authentication failed')
        self.send(b'\x01')
        self.resize(*struct.unpack('!HH',self.exact(4)))
        self.exact(16)
        name_len=struct.unpack('!I',self.exact(4))[0]
        if name_len>65536:
            raise ValueError('VNC name too large')
        self.exact(name_len)
        self.send(struct.pack('!BBBBBBBBHHHBBBxxx',0,0,0,0,32,24,0,1,255,255,255,0,8,16))
        self.send(struct.pack('!BBHii',2,0,2,0,-223))
        self.ready=True

    def frame(self):
        try:
            if not self.ready:
                self.connect()
            self.wake()
            self.send(struct.pack('!BBHHHH',3,0,0,0,self.width,self.height))
            while True:
                message=self.exact(1)[0]
                if message==0:
                    self.exact(1)
                    count=struct.unpack('!H',self.exact(2))[0]
                    for _ in range(count):
                        x,y,width,height,encoding=struct.unpack('!HHHHi',self.exact(12))
                        if encoding==-223:
                            self.resize(width,height)
                            continue
                        if encoding!=0 or x+width>self.width or y+height>self.height:
                            raise ValueError('Invalid VNC rectangle')
                        raw=self.exact(width*height*4)
                        for row in range(height):
                            start=((y+row)*self.width+x)*4
                            self.pixels[start:start+width*4]=raw[row*width*4:(row+1)*width*4]
                    self.error=None
                    return Image.frombytes('RGB',(self.width,self.height),bytes(self.pixels),'raw','RGBX')
                if message==2:
                    continue
                if message==3:
                    self.exact(3)
                    size=struct.unpack('!I',self.exact(4))[0]
                    if size>1048576:
                        raise ValueError('VNC clipboard too large')
                    self.exact(size)
                else:
                    raise RuntimeError('Unsupported VNC message')
        except (OSError,ValueError,RuntimeError) as error:
            self.error='VNC '+type(error).__name__
            self.close()
            raise

    def input(self,data):
        if self.ready:
            try:
                self.wake()
                self.send(data)
            except OSError as error:
                self.error='VNC input '+type(error).__name__

    def key(self,keysym,down):
        self.input(struct.pack('!BBHI',4,int(down),0,keysym))

    def pointer(self,x,y,buttons):
        if self.width and self.height:
            self.input(struct.pack('!BBHH',5,buttons,max(0,min(x,self.width-1)),max(0,min(y,self.height-1))))

    def close(self):
        with self.send_lock:
            self.ready=False
            self.wake_pending=self.active
            if self.socket:
                try:
                    self.socket.close()
                except OSError:
                    pass
                self.socket=None


def android_shell_command(args):
    return shlex.join(['input', *args])


class AndroidADB:
    def __init__(self, executable, endpoint='127.0.0.1:6555', server_port=5056):
        self.base=[executable,'-P',str(server_port)]
        self.endpoint=endpoint
        self.connected=False
        self.error=None
        self.active=False
        self.wake_pending=False
        self.generation=0
        self.input_lock=threading.Lock()
        self.input_process=None
        self.actions=queue.Queue(maxsize=64)
        self.stopping=threading.Event()
        self.thread=threading.Thread(target=self.input_loop,daemon=True)
        self.thread.start()

    def run(self,args,timeout=4):
        result=subprocess.run(self.base+args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=timeout)
        if result.returncode:
            raise RuntimeError('ADB command failed')
        return result.stdout

    def wake(self):
        with self.input_lock:
            pending=self.active and self.wake_pending
            generation=self.generation
        if pending:
            # frame() runs in a worker. Never hold the input lock across ADB.
            self.run(['-s',self.endpoint,'shell',android_shell_command(['keyevent','224'])])
            with self.input_lock:
                if generation==self.generation:
                    self.wake_pending=False

    def frame(self):
        try:
            if not self.connected:
                self.run(['connect',self.endpoint])
                self.connected=True
            self.wake()
            png=self.run(['-s',self.endpoint,'exec-out','screencap','-p'])
            with Image.open(io.BytesIO(png)) as image:
                if image.width>8192 or image.height>8192:
                    raise ValueError('Android image dimensions too large')
                result=image.convert('RGB')
            self.error=None
            return result
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
            self.error='ADB frame '+type(error).__name__
            self.connected=False
            with self.input_lock:
                self.wake_pending=self.active
            raise

    def activate(self):
        with self.input_lock:
            self.active=True
            self.wake_pending=True

    def deactivate(self):
        with self.input_lock:
            self.active=False
            self.wake_pending=False
            self.generation+=1
            if self.input_process and self.input_process.poll() is None:
                self.input_process.terminate()

    def android(self,args):
        with self.input_lock:
            if not self.active:
                return
            item=(self.generation,args)
        try:
            self.actions.put_nowait(item)
        except queue.Full:
            self.error='ADB input queue busy'

    def input_loop(self):
        while not self.stopping.is_set():
            try:
                generation,args=self.actions.get(timeout=0.2)
            except queue.Empty:
                continue
            process=None
            try:
                with self.input_lock:
                    if not self.active or generation!=self.generation:
                        continue
                    command=android_shell_command(args)
                    process=subprocess.Popen(self.base+['-s',self.endpoint,'shell',command],
                                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    self.input_process=process
                if process.wait(timeout=2):
                    self.error='ADB input command failed'
            except (OSError,subprocess.TimeoutExpired) as error:
                self.error='ADB input '+type(error).__name__
                if process and process.poll() is None:
                    process.kill()
                    process.wait()
            finally:
                with self.input_lock:
                    if self.input_process is process:
                        self.input_process=None
                self.actions.task_done()

    def close(self):
        self.deactivate()
        self.stopping.set()
        self.thread.join(timeout=3)
