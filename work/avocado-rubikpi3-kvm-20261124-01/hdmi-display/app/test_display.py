import io
import os
from pathlib import Path
import selectors
import struct
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
core = None
if Path(__file__).with_name('display_core.py').exists():
    import display_core as core


def layout_data(width=4, height=2, virtual_width=6, virtual_height=4, x=1, y=1, stride=28, memory=112):
    var = bytearray(160)
    fixed = bytearray(80)
    struct.pack_into('<8I', var, 0, width, height, virtual_width, virtual_height, x, y, 32, 0)
    struct.pack_into('<3I', var, 32, 16, 8, 0)
    struct.pack_into('<3I', var, 44, 8, 8, 0)
    struct.pack_into('<3I', var, 56, 0, 8, 0)
    struct.pack_into('<I', fixed, 24, memory)
    struct.pack_into('<I', fixed, 48, stride)
    return var, fixed


class Sink:
    def __init__(self):
        self.events = []
    def key(self, key, down):
        self.events.append(('key', key, down))
    def pointer(self, x, y, buttons):
        self.events.append(('pointer', x, y, buttons))
    def android(self, args):
        self.events.append(('android', args))
    def deactivate(self):
        self.events.append(('deactivate',))
    def activate(self):
        self.events.append(('activate',))


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(core, 'display_core is not implemented')

    def test_portrait_fit_and_black_border_pointer(self):
        rect = core.fit_rect((720, 1280), (1920, 1080))
        self.assertEqual(rect, (656, 0, 607, 1080))
        self.assertIsNone(core.map_pointer((20, 500), (720, 1280), (1920, 1080)))
        self.assertEqual(core.map_pointer((656, 0), (720, 1280), (1920, 1080)), (0, 0))
        self.assertEqual(core.map_pointer((1262, 1079), (720, 1280), (1920, 1080)), (718, 1278))

    def test_framebuffer_bgrx_stride_and_offsets(self):
        layout = core.FrameLayout.parse(*layout_data())
        buffer = bytearray([17] * 112)
        image = Image.new('RGB', (4, 2), (255, 128, 32))
        core.write_canvas(buffer, layout, image)
        self.assertEqual(buffer[32:48], bytes([32, 128, 255, 0]) * 4)
        self.assertEqual(buffer[60:76], bytes([32, 128, 255, 0]) * 4)
        self.assertEqual(buffer[:32], bytes([17])*32)
        self.assertEqual(buffer[48:60], bytes([17])*12)
        self.assertEqual(buffer[76:], bytes([17])*36)

    def test_bad_framebuffer_bounds_rejected(self):
        for kw in ({'memory': 75}, {'stride': 12}, {'x': 4}, {'y': 4}):
            with self.assertRaises(ValueError):
                core.FrameLayout.parse(*layout_data(**kw))

    def test_wrong_pixel_layout_rejected(self):
        var, fixed = layout_data()
        struct.pack_into('<I', var, 32, 0)
        with self.assertRaises(ValueError):
            core.FrameLayout.parse(var, fixed)

    def test_canvas_must_match_visible_geometry(self):
        layout = core.FrameLayout.parse(*layout_data())
        with self.assertRaises(ValueError):
            core.write_canvas(bytearray(112), layout, Image.new('RGB', (1, 1)))

    def test_double_scroll_ignores_repeats_and_consumes_hotkey(self):
        hotkey = core.DoubleScroll()
        self.assertFalse(hotkey.event(70, 1, 1.0))
        self.assertFalse(hotkey.event(70, 2, 1.1))
        self.assertFalse(hotkey.event(70, 1, 1.2))
        self.assertFalse(hotkey.event(70, 0, 1.3))
        self.assertTrue(hotkey.event(70, 1, 1.5))
        self.assertFalse(hotkey.event(70, 0, 1.6))
        self.assertFalse(hotkey.event(70, 1, 1.7))

    def test_slow_scroll_does_not_switch(self):
        hotkey = core.DoubleScroll()
        hotkey.event(70, 1, 1)
        hotkey.event(70, 0, 1.1)
        self.assertFalse(hotkey.event(70, 1, 1.7))
        hotkey.event(70, 0, 1.8)
        self.assertTrue(hotkey.event(70, 1, 2))

    def test_device_filter_excludes_board_buttons(self):
        self.assertEqual(core.input_roles({1}, {116}, set()), set())
        self.assertEqual(core.input_roles({1}, {30, 28}, set()), {'keyboard'})
        self.assertEqual(core.input_roles({1, 2}, {272}, {0, 1}), {'mouse'})
        self.assertEqual(core.input_roles({1, 2}, {30, 28, 272}, {0, 1}), {'keyboard', 'mouse'})

    def test_switch_releases_windows_input(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (1920,1080))
        router.set_size('windows', (800, 600))
        router.key_event(29, 1, 1)
        router.mouse_button(272, 1)
        router.switch('android')
        self.assertIn(('key', 0xffe3, False), windows.events)
        self.assertTrue(any(e[0]=='pointer' and e[-1]==0 for e in windows.events))
        self.assertFalse(router.pressed)
        self.assertEqual(router.buttons, 0)
        self.assertEqual(router.active, 'android')

    def test_hotkey_never_reaches_guest(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (1920,1080))
        for down, now in [(1,1), (0,1.1),(1,1.3),(0,1.4)]:
            router.key_event(70, down, now)
        self.assertEqual(router.active, 'android')
        self.assertFalse(any(e[0]=='key' and e[1]==0xff14 for e in windows.events))

    def test_mouse_black_border_does_not_click_guest(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (1920,1080))
        router.set_size('windows', (800,600))
        router.position = (0,0)
        router.mouse_button(272,1)
        self.assertFalse(any(e[0]=='pointer' and e[-1] for e in windows.events))

    def test_rfb_left_right_and_wheel_masks(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (800,600))
        router.set_size('windows', (800,600))
        router.mouse_button(272,1)
        self.assertEqual(windows.events[-1][-1],1)
        router.mouse_button(273,1)
        self.assertEqual(windows.events[-1][-1],5)
        router.scroll(1)
        self.assertEqual([e[-1] for e in windows.events[-2:]],[13,5])
        router.scroll(-1)
        self.assertEqual([e[-1] for e in windows.events[-2:]],[21,5])
        router.mouse_button(273,0)
        router.mouse_button(272,0)
        self.assertEqual(windows.events[-1][-1],0)

    def test_initial_selection_activates_only_selected_backend(self):
        for initial in ('windows','android'):
            with self.subTest(initial=initial):
                windows, android = Sink(), Sink()
                core.InputRouter(windows,android,(800,600),initial)
                selected, other = (windows,android) if initial=='windows' else (android,windows)
                self.assertEqual(selected.events,[('activate',)])
                self.assertEqual(other.events,[])

    def test_middle_down_toggles_once_and_both_edges_are_consumed(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows,android,(800,600))
        router.set_size('windows',(800,600))
        router.mouse_button(274,1)
        self.assertEqual(router.active,'android')
        before=(list(windows.events),list(android.events))
        for value in (1,2,1,2,0,0):
            router.mouse_button(274,value)
        self.assertEqual((windows.events,android.events),before)
        router.mouse_button(274,1)
        self.assertEqual(router.active,'windows')
        self.assertEqual(router.generation,2)
        self.assertIn(('deactivate',),windows.events)
        self.assertIn(('deactivate',),android.events)
        self.assertFalse(any(e[0]=='pointer' and e[-1]&2 for e in windows.events))

    def test_middle_switch_cancels_android_drag(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows,android,(800,600),'android')
        router.set_size('android',(800,600))
        router.mouse_button(272,1)
        router.motion(50,10)
        router.mouse_button(274,1)
        self.assertEqual(router.active,'windows')
        router.mouse_button(274,0)
        router.mouse_button(274,1)
        self.assertEqual(router.active,'android')
        router.mouse_button(272,0)
        self.assertIsNone(router.android_press)
        self.assertFalse(any(e[0]=='android' for e in android.events))

    def test_android_left_right_and_wheel_still_route(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows,android,(800,600),'android')
        router.set_size('android',(800,600))
        router.mouse_button(272,1)
        router.mouse_button(272,0)
        router.mouse_button(273,1)
        router.mouse_button(273,0)
        router.scroll(-1)
        self.assertEqual([e for e in android.events if e[0]=='android'],[
            ('android',['tap','400','300']),
            ('android',['keyevent','4']),
            ('android',['swipe','400','400','400','200','180']),
        ])

    def test_android_shift_text_and_no_control_shortcut_fabrication(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (800,600))
        router.switch('android')
        router.key_event(42,1,1)
        router.key_event(30,1,1.1)
        self.assertIn(('android',['text','A']),android.events)
        router.key_event(29,1,1.2)
        before=len(android.events)
        router.key_event(30,1,1.3)
        self.assertEqual(len(android.events),before)


    def test_android_black_border_ignores_right_click(self):
        windows, android = Sink(), Sink()
        router = core.InputRouter(windows, android, (1920,1080))
        router.switch('android')
        router.set_size('android',(720,1280))
        router.position=(0,0)
        before=len(android.events)
        router.mouse_button(273,1)
        self.assertEqual(len(android.events),before)


class EvdevHarness:
    """Real selector/read/dispatch with pipes standing in for evdev fds."""
    def __init__(self,case,router):
        from board_display import Inputs
        self.selector=selectors.DefaultSelector()
        self.inputs=Inputs(self.selector,router,grab=False)
        case.addCleanup(self.selector.close)
        case.addCleanup(self.inputs.close)
        self.case=case

    def add(self,name='mouse',roles=frozenset({'mouse'})):
        path=Path('/test-input')/name
        reader,writer=os.pipe()
        self.case.addCleanup(os.close,writer)
        self.inputs.devices[path]=(reader,roles,bytearray())
        self.selector.register(reader,selectors.EVENT_READ,('input',path))
        return path,writer

    def send(self,device,*events):
        path,writer=device
        os.write(writer,b''.join(self.inputs.event.pack(1,0,*event) for event in events))
        self.inputs.read(path)


class InputDeviceTests(unittest.TestCase):
    def test_removing_held_mouse_allows_next_middle_press(self):
        router=core.InputRouter(Sink(),Sink(),(800,600))
        devices=EvdevHarness(self,router)
        mouse=devices.add()
        devices.send(mouse,(1,274,1))
        self.assertEqual(router.active,'android')
        devices.inputs.remove(mouse[0])
        mouse=devices.add()
        devices.send(mouse,(1,274,1))
        self.assertEqual(router.active,'windows')

    def test_removing_other_device_does_not_rearm_held_middle(self):
        router=core.InputRouter(Sink(),Sink(),(800,600))
        devices=EvdevHarness(self,router)
        mouse=devices.add()
        other=devices.add('other')
        devices.send(mouse,(1,274,1))
        self.assertEqual(router.active,'android')
        devices.inputs.remove(other[0])
        devices.send(mouse,(1,274,1),(1,274,2))
        self.assertEqual(router.active,'android')
        devices.send(mouse,(1,274,0),(1,274,1))
        self.assertEqual(router.active,'windows')


class FakeSocket:
    def __init__(self,data):
        self.data=bytearray(data)
        self.sent=[]
        self.closed=False
    def settimeout(self,value):
        pass
    def recv(self,size):
        result=bytes(self.data[:min(size,7)])
        del self.data[:len(result)]
        return result
    def sendall(self,data):
        self.sent.append(data)
    def close(self):
        self.closed=True
    def keys(self):
        return [(key,bool(down)) for packet in self.sent if packet[:1]==b'\x04'
                for _,down,_,key in struct.iter_unpack('!BBHI',packet)]
    def pointers(self):
        return [struct.unpack('!BBHH',packet)[1:] for packet in self.sent if packet[:1]==b'\x05']


class FakeADB:
    """Only the subprocess boundary is replaced; frames and wake state are real."""
    def __init__(self):
        output=io.BytesIO()
        Image.new('RGB',(800,600),'green').save(output,format='PNG')
        self.png=output.getvalue()
        self.commands=[]
        self.wake_hook=None

    def run(self,command,**kwargs):
        self.commands.append(command)
        if command[-1]=='input keyevent 224' and self.wake_hook:
            self.wake_hook()
        output=self.png if command[-3:]==['exec-out','screencap','-p'] else b''
        return subprocess.CompletedProcess(command,0,output)

    def wakes(self):
        return [command for command in self.commands if command[-1]=='input keyevent 224']


class BackendTests(unittest.TestCase):
    def fixture(self,x=0,frames=1):
        hello=b'RFB 003.008\n'+b'\x01\x01'+b'\0'*4+struct.pack('!HH',2,1)+b'\0'*16+struct.pack('!I',4)+b'demo'
        frame=b'\0\0'+struct.pack('!H',1)+struct.pack('!HHHHi',x,0,2,1,0)+bytes([255,0,0,0,0,255,0,0])
        return FakeSocket(hello+frame*frames)

    def android_backend(self):
        from display_backends import AndroidADB
        backend=AndroidADB('/fake/adb')
        self.addCleanup(backend.close)
        hardware=FakeADB()
        patcher=patch('display_backends.subprocess.run',side_effect=hardware.run)
        patcher.start()
        self.addCleanup(patcher.stop)
        return backend,hardware

    def test_evdev_middle_releases_real_vnc_and_wakes_selected_source(self):
        from display_backends import WindowsVNC
        windows=WindowsVNC()
        self.addCleanup(windows.close)
        android,hardware=self.android_backend()
        sock=self.fixture(frames=2)
        with patch('display_backends.socket.create_connection',return_value=sock):
            router=core.InputRouter(windows,android,(800,600))
            self.assertEqual(sock.sent,[])
            windows.frame()
            self.assertEqual(sock.keys(),[(0xffe2,True),(0xffe2,False)])
            router.set_size('windows',(2,1))
            devices=EvdevHarness(self,router)
            mouse=devices.add(roles={'keyboard','mouse'})
            devices.send(mouse,(1,29,1),(1,272,1),(1,274,1))
            self.assertEqual(router.active,'android')
            self.assertEqual(sock.keys()[-2:],[(0xffe3,True),(0xffe3,False)])
            self.assertEqual([p[0] for p in sock.pointers()], [1,0])
            self.assertFalse(router.pressed)
            self.assertEqual(router.buttons,0)
            self.assertEqual(hardware.commands,[],'selection must not run ADB in the event loop')
            android.frame()
            self.assertEqual(hardware.wakes(),[
                ['/fake/adb','-P','5056','-s','127.0.0.1:6555','shell','input keyevent 224']])
            devices.send(mouse,(1,274,2),(1,274,1),(1,274,0))
            self.assertEqual(router.active,'android')
            android.frame()
            self.assertEqual(len(hardware.wakes()),1)
            devices.send(mouse,(1,274,1),(1,274,0))
            self.assertEqual(router.active,'windows')
            windows.frame()
            self.assertEqual(sock.keys()[-2:],[(0xffe2,True),(0xffe2,False)])
            self.assertFalse(any(buttons&2 for buttons,_,_ in sock.pointers()))

    def test_vnc_pending_wake_is_cancelled_then_rearmed_on_reselection(self):
        from display_backends import WindowsVNC
        vnc=WindowsVNC()
        self.addCleanup(vnc.close)
        sock=self.fixture(frames=3)
        router=core.InputRouter(vnc,Sink(),(800,600))
        router.switch('android')
        with patch('display_backends.socket.create_connection',return_value=sock):
            vnc.frame()
            self.assertEqual(sock.keys(),[])
            router.switch('windows')
            vnc.frame()
            self.assertEqual(sock.keys(),[(0xffe2,True),(0xffe2,False)])
            vnc.frame()
            self.assertEqual(len(sock.keys()),2)

    def test_vnc_pending_wake_precedes_user_modifier_press(self):
        from display_backends import WindowsVNC
        vnc=WindowsVNC()
        self.addCleanup(vnc.close)
        sock=self.fixture(frames=2)
        with patch('display_backends.socket.create_connection',return_value=sock):
            vnc.frame()
            router=core.InputRouter(vnc,Sink(),(800,600))
            router.key_event(54,1,1)
            vnc.frame()
            self.assertEqual(sock.keys(),[(0xffe2,True),(0xffe2,False),(0xffe2,True)],
                             'wake must not release a modifier the user just pressed')
            router.key_event(54,0,2)
            self.assertEqual(sock.keys()[-1],(0xffe2,False))

    def test_vnc_failed_wake_is_retried_after_reconnect(self):
        from display_backends import WindowsVNC
        vnc=WindowsVNC()
        self.addCleanup(vnc.close)
        core.InputRouter(vnc,Sink(),(800,600))
        broken,working=self.fixture(),self.fixture()
        original_send=broken.sendall
        def send(data):
            if data[:1]==b'\x04':
                raise OSError('connection lost during wake')
            original_send(data)
        broken.sendall=send
        with patch('display_backends.socket.create_connection',side_effect=[broken,working]):
            with self.assertRaises(OSError):
                vnc.frame()
            self.assertFalse(vnc.ready)
            self.assertTrue(broken.closed)
            vnc.frame()
            self.assertEqual(working.keys(),[(0xffe2,True),(0xffe2,False)])

    def test_vnc_selected_source_wakes_again_after_connection_loss(self):
        from display_backends import WindowsVNC
        vnc=WindowsVNC()
        self.addCleanup(vnc.close)
        core.InputRouter(vnc,Sink(),(800,600))
        first,second=self.fixture(),self.fixture()
        with patch('display_backends.socket.create_connection',side_effect=[first,second]):
            vnc.frame()
            with self.assertRaises(ConnectionError):
                vnc.frame()
            vnc.frame()
        self.assertEqual(first.keys(),[(0xffe2,True),(0xffe2,False)])
        self.assertEqual(second.keys(),[(0xffe2,True),(0xffe2,False)])

    def test_android_initial_selection_wakes_before_capture_only_once(self):
        android,hardware=self.android_backend()
        core.InputRouter(Sink(),android,(800,600),'android')
        self.assertEqual(hardware.commands,[])
        image=android.frame()
        self.assertEqual(image.size,(800,600))
        self.assertEqual([command[3:] for command in hardware.commands],[
            ['connect','127.0.0.1:6555'],
            ['-s','127.0.0.1:6555','shell','input keyevent 224'],
            ['-s','127.0.0.1:6555','exec-out','screencap','-p']])
        android.frame()
        self.assertEqual(len(hardware.wakes()),1)

    def test_android_cancelled_pending_wake_rearms_on_reselection(self):
        android,hardware=self.android_backend()
        router=core.InputRouter(Sink(),android,(800,600))
        router.switch('android')
        router.switch('windows')
        android.frame()
        self.assertEqual(hardware.wakes(),[])
        router.switch('android')
        self.assertEqual(hardware.wakes(),[])
        android.frame()
        self.assertEqual(len(hardware.wakes()),1)

    def test_android_connect_failure_keeps_pending_wake(self):
        android,hardware=self.android_backend()
        core.InputRouter(Sink(),android,(800,600),'android')
        with patch('display_backends.subprocess.run',side_effect=subprocess.TimeoutExpired('adb',4)):
            with self.assertRaises(subprocess.TimeoutExpired):
                android.frame()
        self.assertFalse(android.connected)
        android.frame()
        self.assertEqual(len(hardware.wakes()),1)

    def test_android_failed_wake_reconnects_and_retries(self):
        android,hardware=self.android_backend()
        core.InputRouter(Sink(),android,(800,600),'android')
        def fail():
            raise subprocess.TimeoutExpired('adb wake',4)
        hardware.wake_hook=fail
        with self.assertRaises(subprocess.TimeoutExpired):
            android.frame()
        self.assertFalse(android.connected)
        hardware.wake_hook=None
        android.frame()
        self.assertEqual(len(hardware.wakes()),2)
        self.assertEqual(sum(command[3]=='connect' for command in hardware.commands),2)

    def test_android_inflight_wake_does_not_block_switch_or_clear_new_selection(self):
        android,hardware=self.android_backend()
        router=core.InputRouter(Sink(),android,(800,600),'android')
        entered,finish,switched=threading.Event(),threading.Event(),threading.Event()
        errors=[]
        def block_wake():
            entered.set()
            if not finish.wait(2):
                raise TimeoutError('test wake was not released')
        def capture():
            try:
                android.frame()
            except Exception as error:
                errors.append(error)
        def switch():
            router.switch('windows')
            router.switch('android')
            switched.set()
        hardware.wake_hook=block_wake
        worker=threading.Thread(target=capture)
        switcher=None
        worker.start()
        try:
            self.assertTrue(entered.wait(1),'selected Android never requested wake')
            switcher=threading.Thread(target=switch)
            switcher.start()
            self.assertTrue(switched.wait(1),'ADB wake blocked source switching')
        finally:
            finish.set()
            worker.join(2)
            if switcher:
                switcher.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors,[])
        hardware.wake_hook=None
        android.frame()
        self.assertEqual(len(hardware.wakes()),2,'old wake must not clear the new selection')

    def test_live_protocol_parser_uses_rgbx_pixels(self):
        from display_backends import WindowsVNC
        sock=self.fixture()
        with patch('display_backends.socket.create_connection',return_value=sock):
            vnc=WindowsVNC()
            image=vnc.frame()
            self.assertEqual(image.getpixel((0,0)),(255,0,0))
            self.assertEqual(image.getpixel((1,0)),(0,255,0))
            vnc.key(0xffe3,True)
            self.assertEqual(sock.sent[-1],struct.pack('!BBHI',4,1,0,0xffe3))
            self.assertEqual(sock.sent[0],b'RFB 003.008\n')
            vnc.close()

    def test_invalid_vnc_rectangle_is_not_written(self):
        from display_backends import WindowsVNC
        sock=self.fixture(x=1)
        with patch('display_backends.socket.create_connection',return_value=sock):
            vnc=WindowsVNC()
            with self.assertRaises(ValueError):
                vnc.frame()
            self.assertTrue(sock.closed)
            self.assertFalse(vnc.ready)

    def test_android_shell_metacharacters_remain_one_argument(self):
        from display_backends import android_shell_command
        import shlex
        value="a'; touch /tmp/unwanted; $(id)"
        self.assertEqual(shlex.split(android_shell_command(['text',value])),['input','text',value])


if __name__ == '__main__':
    unittest.main()
