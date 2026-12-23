import os
from pathlib import Path
import subprocess
import tempfile
import unittest
SCRIPT=Path(__file__).with_name('double-scrolllock.sh')
class DoubleScroll(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.env={**os.environ,'XDG_RUNTIME_DIR':str(self.root)}
        self.marker=self.root/'called marker'
    def tearDown(self):self.tmp.cleanup()
    def press(self):subprocess.run(['sh',str(SCRIPT),'/usr/bin/touch',str(self.marker)],env=self.env,check=True)
    def test_second_press_triggers_and_third_starts_new_pair(self):
        self.press();self.assertFalse(self.marker.exists())
        self.press();self.assertTrue(self.marker.exists())
        self.marker.unlink();self.press();self.assertFalse(self.marker.exists())
    def test_stale_press_does_not_trigger(self):
        (self.root/'osyx-scrolllock.state').write_text('1\n')
        self.press();self.assertFalse(self.marker.exists())
        self.press();self.assertTrue(self.marker.exists())
    def test_malformed_state_is_not_executed(self):
        (self.root/'osyx-scrolllock.state').write_text('not-a-time\n')
        self.press();self.assertFalse(self.marker.exists())
        self.press();self.assertTrue(self.marker.exists())
if __name__=='__main__':unittest.main()
