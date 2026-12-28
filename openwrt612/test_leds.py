"""Run one LED loop against fake sysfs, hostapd and a connected mobile WAN."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = (Path(__file__).parent / 'files/usr/sbin/telstra-leds').read_text()
MOCK = """
ubus() {
    echo "$*" >>calls
    case "$*" in
        *network.interface.wan*) echo true ;;
        *list*) echo "$objects" ;;
        *hostapd.ap1*) echo ENABLED ;;
        *) echo DISABLED ;;
    esac
}
jsonfilter() { cat; }
sleep() { exit 0; }
"""


class StatusLEDs(unittest.TestCase):
    def run_loop(self, objects, dark=False):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ('internet:single', 'wifi:green', 'status:green', 'signal:red'):
                led = folder / 'leds' / name
                led.mkdir(parents=True)
                (led / 'brightness').write_text('255')
            if dark:
                (folder / 'dark').touch()
            script = SCRIPT.replace('/sys/class/leds', 'leds').replace(
                '/tmp/telstra/leds_off', 'dark').replace('/usr/sbin/telstra-at', './no-at')
            run = subprocess.run(['sh', '-xc', MOCK + 'objects=$1\n' + script, 'test', objects],
                                 cwd=work, capture_output=True, text=True, timeout=5, check=True)
            if dark:
                self.assertNotIn('echo 255', run.stderr)
                self.assertFalse((folder / 'calls').exists())
                for led in folder.glob('leds/*/brightness'):
                    self.assertEqual(int(led.read_text()), 0)
            return int((folder / 'leds/wifi:green/brightness').read_text())

    def test_dark(self):
        self.run_loop('hostapd.ap1', dark=True)

    def test_ap_state(self):
        self.assertEqual(self.run_loop(''), 0)
        self.assertEqual(self.run_loop('hostapd.ap0'), 0)
        self.assertEqual(self.run_loop('hostapd.ap0 hostapd.ap1'), 255)

    def test_owner_and_signal(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            script = SCRIPT.replace('/sys/class/leds', './leds').replace('/tmp/telstra', './state')
            script = script.replace('/usr/sbin/telstra-at', './at')
            for name in ('internet:single', 'wifi:green', 'signal:red', 'signal:green', '5g:signal'):
                led = folder / 'leds' / name
                led.mkdir(parents=True)
                (led / 'brightness').write_text('0')
            at = folder / 'at'
            at.write_text('#!/bin/sh\ncat sample\n')
            at.chmod(0o755)
            owned = """uci() { echo "system.custom.sysfs='wifi:green'"; }\n"""

            def run(mode, sample=''):
                (folder / 'sample').write_text(sample)
                subprocess.run(['sh', '-c', MOCK + owned + 'objects=hostapd.ap1\n' + script, 'test', mode],
                               cwd=work, timeout=5, check=True)

            run('links')
            self.assertEqual((folder / 'leds/wifi:green/brightness').read_text(), '0')
            self.assertEqual((folder / 'leds/internet:single/brightness').read_text().strip(), '255')
            run('signal', '+ECSQ:0,0,0,0,0,0,-340,32768\n')
            state = folder / 'state/led-signal'
            self.assertEqual(state.read_text().strip(), 'green 0 1')
            run('signal', '+ECSQ:0,0,0,0,0,0,-364,4096\n')
            self.assertEqual(state.read_text().strip(), 'green 0 0')
            run('signal')
            self.assertEqual(state.read_text().strip(), 'green 1 0')
            run('signal')
            self.assertEqual(state.read_text().strip(), 'red 1 0')
