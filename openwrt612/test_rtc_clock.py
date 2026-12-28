"""Exercise the image builder's sysfixtime edit without touching the host clock."""
from pathlib import Path
import subprocess
import tempfile
import unittest

BUILD = (Path(__file__).parent / 'build-in-container.sh').read_text()
EDIT = BUILD[BUILD.index('# The optional MT6330'):BUILD.index('# The modem file service')]
SCRIPT = """hwclock_load() {
    echo load
}
hwclock_save(){
    echo save
}
"""


class Clock(unittest.TestCase):
    def test_calendar(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script = root / 'etc/init.d/sysfixtime'
            script.parent.mkdir(parents=True)
            for enabled in (False, True):
                script.write_text(SCRIPT)
                (root / 'kernel.config').write_text('CONFIG_RTC_CLASS=y\n' if enabled else '')
                subprocess.run(['bash', '-ec', EDIT], env={'S': d, 'R': d}, check=True)
                if not enabled:
                    self.assertEqual(script.read_text(), SCRIPT)
                for rtc in ('m2-mt6330-lp 0-04', 'm2-mt6330-lp', 'ds1307', ''):
                    with self.subTest(enabled=enabled, rtc=rtc):
                        run = ('cat() { echo "$RTC"; }\n' + script.read_text()
                               + '\nhwclock_load\nhwclock_save\n')
                        out = subprocess.check_output(['sh', '-ec', run], env={'RTC': rtc}, text=True)
                        skip = enabled and rtc.startswith('m2-mt6330-lp')
                        self.assertEqual(out, '' if skip else 'load\nsave\n')
