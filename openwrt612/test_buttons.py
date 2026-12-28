"""Test the OpenWrt LIGHT action and the reader used by older kernels."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent / "legacy-buttons/telstra-buttons"


def ev(us, value, code=408, kind=1):
    return struct.pack("<qqHHi", *divmod(us, 1000000), kind, code, value)


class NativeButtons(unittest.TestCase):
    def test_light_changes_on_release_only(self):
        source = (Path(__file__).parent / 'files/etc/rc.button/lights_toggle').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            action = source.replace('/tmp/telstra', tmp)
            for event, off in [('pressed', False), ('released', True),
                               ('pressed', True), ('released', False)]:
                subprocess.run(['sh', '-c', action], check=True,
                               env={'BUTTON': 'lights_toggle', 'ACTION': event})
                self.assertEqual((Path(tmp) / 'leds_off').exists(), off)


class Buttons(unittest.TestCase):
    def releases(self, events):
        decoder = SCRIPT.read_text().split('exec 3< "$ev"\n', 1)[1]
        decoder = decoder.split('logger -t telstra-buttons "input device closed"', 1)[0]
        self.assertNotIn("/etc/rc.button", decoder)
        script = 'logger() { :; }\nrun() { echo "$*"; }\nexec 3<&0\n' + decoder
        result = subprocess.run(["sh", "-c", script], input=events,
                                stdout=subprocess.PIPE, check=True, timeout=15)
        return [s for s in result.stdout.decode().splitlines() if s.startswith("released ")]

    def test_floor_elapsed_interval(self):
        for dt in (1, 999999, 1000000, 4100000, 4999999, 5000000, 5000001, 6099999):
            with self.subTest(dt=dt):
                t = 10950000
                self.assertEqual(self.releases(ev(t, 1) + ev(t + dt, 0)),
                                 ["released reset %d" % (dt // 1000000)])

    def test_unmatched_and_repeat(self):
        t = 10950000
        self.assertEqual(self.releases(ev(t, 0)), [])
        self.assertEqual(self.releases(ev(t, 1) + ev(t - 1, 0)), [])
        self.assertEqual(self.releases(ev(t, 1) + ev(t+100, 0) + ev(t+200, 0)),
                         ["released reset 0"])
        self.assertEqual(self.releases(ev(t, 1) + ev(t+100, 2) + ev(t+5000000, 0)),
                         ["released reset 5"])

    def test_overrun(self):
        events = (ev(0, 1) + ev(1, 0, 3, 0) + ev(2, 1) + ev(3, 0, 0, 0)
                  + ev(7000000, 0) + ev(8000000, 1) + ev(8999999, 0))
        self.assertEqual(self.releases(events), ["released reset 0"])

    def test_concurrent_buttons(self):
        events = (ev(0, 1) + ev(800000, 1, 529) + ev(1200000, 1, 542)
                  + ev(1900000, 0, 529) + ev(2000000, 0, 542) + ev(4900000, 0))
        self.assertEqual(self.releases(events),
                         ["released wps 1", "released lights 0", "released reset 4"])
