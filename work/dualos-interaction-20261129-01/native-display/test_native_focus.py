import importlib.util
from pathlib import Path
import socket,struct,json,threading,unittest
p=Path(__file__).with_name('native_focus.py');s=importlib.util.spec_from_file_location('focus',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Focus(unittest.TestCase):
    def test_only_focus_of_guest_workspaces_is_routed(self):
        self.assertEqual(m.focus_target({'change':'focus','current':{'num':2}}),'android')
        self.assertEqual(m.focus_target({'change':'focus','current':{'num':1}}),'windows')
        self.assertIsNone(m.focus_target({'change':'init','current':{'num':2}}))
        self.assertIsNone(m.focus_target({'change':'focus','current':{'num':8}}))
    def test_sway_framing_reads_complete_payload(self):
        a,b=socket.socketpair()
        try:
            data=b'{"change":"focus"}'
            a.sendall(b'i3-ipc'+struct.pack('<II',len(data),0x80000000)+data)
            self.assertEqual(m.read_packet(b),(0x80000000,{'change':'focus'}))
        finally:a.close();b.close()
    def test_wake_checks_guest_identity_before_input(self):
        for name,expected_count in [('OSYX-Android-ARM64',3),('Other',2)]:
            listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(2)
            port=listener.getsockname()[1];seen=[]
            def server():
                try:
                    with listener.accept()[0] as sock:
                        f=sock.makefile('rwb',buffering=0);f.write(b'{"QMP":{}}\n')
                        for index in range(3):
                            line=f.readline()
                            if not line:break
                            req=json.loads(line);seen.append(req)
                            value={'name':name} if index==1 else {}
                            f.write(json.dumps({'return':value}).encode()+b'\n')
                except (OSError,ValueError):pass
            thread=threading.Thread(target=server,daemon=True);thread.start()
            try:
                m.wake_guest(port,'OSYX-Android-ARM64','wake')
            except ValueError:
                self.assertEqual(name,'Other')
            finally:thread.join(3);listener.close()
            self.assertEqual(len(seen),expected_count)
            if expected_count==3:self.assertEqual(seen[-1]['arguments']['keys'],[{'type':'qcode','data':'wake'}])
if __name__=='__main__':unittest.main()
