from dataclasses import dataclass
import struct
from PIL import Image


def fit_rect(source, target):
    sw, sh = source
    tw, th = target
    if min(sw, sh, tw, th) <= 0:
        raise ValueError('Invalid image geometry')
    scale = min(tw / sw, th / sh)
    width, height = max(1, int(sw * scale)), max(1, int(sh * scale))
    return ((tw - width)//2, (th - height)//2, width, height)


def map_pointer(position, source, target):
    x, y, width, height = fit_rect(source, target)
    px, py = position
    if not (x <= px < x + width and y <= py < y + height):
        return None
    return min(source[0]-1, int((px-x)*source[0]/width)), min(source[1]-1, int((py-y)*source[1]/height))


@dataclass(frozen=True)
class FrameLayout:
    width: int
    height: int
    virtual_width: int
    virtual_height: int
    xoffset: int
    yoffset: int
    stride: int
    memory: int

    @classmethod
    def parse(cls, var, fixed):
        if len(var) < 80 or len(fixed) < 52:
            raise ValueError('Incomplete framebuffer information')
        w, h, vw, vh, x, y, bpp, grey = struct.unpack_from('<8I', var)
        channels = [struct.unpack_from('<3I', var, offset) for offset in (32,44,56)]
        memory = struct.unpack_from('<I', fixed, 24)[0]
        stride = struct.unpack_from('<I', fixed, 48)[0]
        if bpp != 32 or grey or channels != [(16,8,0),(8,8,0),(0,8,0)]:
            raise ValueError('Framebuffer must be little-endian XRGB8888')
        if not w or not h or x+w > vw or y+h > vh or stride < vw*4:
            raise ValueError('Invalid framebuffer geometry or stride')
        if (y+h-1)*stride + (x+w)*4 > memory:
            raise ValueError('Visible framebuffer extends beyond memory')
        return cls(w,h,vw,vh,x,y,stride,memory)


def compose(image, size):
    canvas = Image.new('RGB', size, 'black')
    x,y,width,height = fit_rect(image.size,size)
    canvas.paste(image.convert('RGB').resize((width,height),Image.Resampling.BILINEAR),(x,y))
    return canvas


def write_canvas(buffer, layout, canvas):
    if canvas.size != (layout.width,layout.height) or len(buffer) < layout.memory:
        raise ValueError('Framebuffer canvas or buffer has unexpected size')
    pixels = canvas.convert('RGB').tobytes('raw','BGRX')
    row_bytes=layout.width*4
    for row in range(layout.height):
        offset=(layout.yoffset+row)*layout.stride+layout.xoffset*4
        buffer[offset:offset+row_bytes]=pixels[row*row_bytes:(row+1)*row_bytes]


class DoubleScroll:
    def __init__(self):
        self.last=None
        self.held=False

    def event(self, code, value, now):
        if code != 70:
            return False
        if value == 0:
            self.held=False
            return False
        if value != 1 or self.held:
            return False
        self.held=True
        if self.last is not None and 0 <= now-self.last <= 0.6:
            self.last=None
            return True
        self.last=now
        return False


def input_roles(events, keys, relative):
    result=set()
    if 1 in events and {30,28} <= keys:
        result.add('keyboard')
    if {1,2} <= events and 272 in keys and {0,1} <= relative:
        result.add('mouse')
    return result


PRINTABLE = dict(zip(range(2,12),'1234567890'))
PRINTABLE.update(dict(zip(range(16,26),'qwertyuiop')))
PRINTABLE.update(dict(zip(range(30,39),'asdfghjkl')))
PRINTABLE.update(dict(zip(range(44,51),'zxcvbnm')))
PRINTABLE.update({12:'-',13:'=',26:'[',27:']',39:';',40:"'",41:'`',43:'\\',51:',',52:'.',53:'/',57:' '})
KEYSYM={code:ord(char) for code,char in PRINTABLE.items()}
KEYSYM.update({1:0xff1b,14:0xff08,15:0xff09,28:0xff0d,29:0xffe3,42:0xffe1,54:0xffe2,
               56:0xffe9,58:0xffe5,69:0xff7f,96:0xff8d,97:0xffe4,98:0xffaf,100:0xffea,
               102:0xff50,103:0xff52,104:0xff55,105:0xff51,106:0xff53,107:0xff57,
               108:0xff54,109:0xff56,110:0xff63,111:0xffff,125:0xffeb,126:0xffec,
               127:0xff67,99:0xff61,119:0xff13})
KEYSYM.update({59+i:0xffbe+i for i in range(10)})
KEYSYM.update({87:0xffc8,88:0xffc9})
KEYSYM.update(dict(zip([71,72,73,75,76,77,79,80,81,82],[0xffb7,0xffb8,0xffb9,0xffb4,0xffb5,0xffb6,0xffb1,0xffb2,0xffb3,0xffb0])))
KEYSYM.update({55:0xffaa,74:0xffad,78:0xffab,83:0xffae})
SHIFTED=dict(zip('1234567890-=[];\'`,./\\','!@#$%^&*()_+{}:"~<>?|'))
ANDROID_KEYS={1:4,14:67,15:61,28:66,96:66,102:122,103:19,104:92,105:21,106:22,
              107:123,108:20,109:93,110:124,111:112,114:25,115:24}
MODIFIERS={29,42,54,56,97,100,125,126}


class InputRouter:
    def __init__(self,windows,android,display_size,initial='windows'):
        self.windows,self.android=windows,android
        self.backends={'windows':windows,'android':android}
        self.display_size=display_size
        self.active=initial
        self.sizes={'windows':None,'android':None}
        self.position=(display_size[0]//2,display_size[1]//2)
        self.pressed=set()
        self.physical=set()
        self.buttons=0
        self.hotkey=DoubleScroll()
        self.middle_held=set()
        self.android_press=None
        self.last_guest_position=(0,0)
        self.generation=0
        self.backends[initial].activate()

    def set_size(self,name,size):
        self.sizes[name]=size

    def release(self):
        if self.active=='windows':
            for keysym in self.pressed:
                self.windows.key(keysym,False)
            self.windows.pointer(*self.last_guest_position,0)
        self.pressed.clear()
        self.buttons=0
        self.physical.clear()
        self.android_press=None

    def device_removed(self,device):
        self.release()
        self.middle_held.discard(device)

    def switch(self,name):
        if name not in self.sizes:
            raise ValueError('Unknown guest')
        if name==self.active:
            return
        self.release()
        self.backends[self.active].deactivate()
        self.active=name
        self.generation+=1
        self.backends[name].activate()

    def key_event(self,code,value,now):
        if code==70:
            if self.hotkey.event(code,value,now):
                self.switch('android' if self.active=='windows' else 'windows')
            return
        if value==0:
            self.physical.discard(code)
        elif value in (1,2):
            self.physical.add(code)
        else:
            return
        if self.active=='windows':
            keysym=KEYSYM.get(code)
            if keysym is not None:
                if value==0:
                    self.pressed.discard(keysym)
                else:
                    self.pressed.add(keysym)
                self.windows.key(keysym,value!=0)
        elif value in (1,2) and code not in MODIFIERS:
            if self.physical & {29,56,97,100,125,126}:
                return
            if code in PRINTABLE:
                text=PRINTABLE[code]
                if self.physical & {42,54}:
                    text=text.upper() if text.isalpha() else SHIFTED.get(text,text)
                self.android.android(['text',text])
            elif code in ANDROID_KEYS:
                self.android.android(['keyevent',str(ANDROID_KEYS[code])])

    def guest_position(self):
        size=self.sizes[self.active]
        return map_pointer(self.position,size,self.display_size) if size else None

    def motion(self,dx,dy):
        self.position=(max(0,min(self.display_size[0]-1,self.position[0]+dx)),
                       max(0,min(self.display_size[1]-1,self.position[1]+dy)))
        point=self.guest_position()
        if self.active=='windows' and point is not None:
            self.last_guest_position=point
            self.windows.pointer(*point,self.buttons)

    def mouse_button(self,code,value,device=None):
        if code==274:
            # Keep the physical latch across switch/release; only up or unplug rearms it.
            if value==0:
                self.middle_held.discard(device)
            elif value==1 and device not in self.middle_held:
                self.middle_held.add(device)
                self.switch('android' if self.active=='windows' else 'windows')
            return
        mask={272:1,273:4}.get(code)
        if mask is None or value not in (0,1):
            return
        point=self.guest_position()
        if self.active=='windows':
            if value and point is None:
                return
            self.buttons=self.buttons|mask if value else self.buttons&~mask
            if point is not None:
                self.last_guest_position=point
            self.windows.pointer(*self.last_guest_position,self.buttons)
        elif code==272:
            if value:
                self.android_press=point
            elif self.android_press is not None:
                start=self.android_press
                self.android_press=None
                if point is not None:
                    if abs(point[0]-start[0])+abs(point[1]-start[1])<8:
                        self.android.android(['tap',str(point[0]),str(point[1])])
                    else:
                        self.android.android(['swipe',str(start[0]),str(start[1]),str(point[0]),str(point[1]),'180'])
        elif code==273 and value and point is not None:
            self.android.android(['keyevent','4'])

    def scroll(self,amount):
        point=self.guest_position()
        if point is None or not amount:
            return
        amount=max(-5,min(5,amount))
        if self.active=='windows':
            for _ in range(abs(amount)):
                self.windows.pointer(*point,self.buttons|(8 if amount>0 else 16))
                self.windows.pointer(*point,self.buttons)
        else:
            width,height=self.sizes['android']
            x=max(0,min(width-1,point[0]))
            start=height*2//3 if amount<0 else height//3
            end=height//3 if amount<0 else height*2//3
            self.android.android(['swipe',str(x),str(start),str(x),str(end),'180'])
