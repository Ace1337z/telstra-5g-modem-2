"""Exercise the image builder's edit of the packaged SSH service script."""
from pathlib import Path
import subprocess
import tempfile
import unittest

BUILD = (Path(__file__).parent / 'build-in-container.sh').read_text()
EDIT = BUILD[BUILD.index('# A network restart recreates br-lan'):BUILD.index('echo "$V" > "$R/etc/telstra-image"')]
# The matching part of dropbear_instance() in OpenWrt 25.12.7.
SCRIPT = """\
	procd_open_instance
	procd_set_param command "$PROG" -F -P "$pid_file"
	if [ -n "${iface}" ] ; then
		# if ${iface} is non-empty then ${ndev} is non-empty too
		procd_append_param command -l "${ndev}" -p "${Port}"
	else
		procd_append_param command -p "${Port}"
	fi
	procd_close_instance
"""
STUBS = """
procd_open_instance() { :; }
procd_close_instance() { :; }
procd_append_param() { echo "$*"; }
procd_set_param() { echo "$*"; }
PROG=dropbear pid_file=pid Port=22
"""


class Ssh(unittest.TestCase):
    def edit(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        script = Path(tmp.name) / 'etc/init.d/dropbear'
        script.parent.mkdir(parents=True)
        script.write_text(text)
        run = subprocess.run(['bash', '-ec', EDIT], env={'R': tmp.name}, capture_output=True, text=True)
        return run, script.read_text()

    def test_watches_the_bound_device(self):
        run, script = self.edit(SCRIPT)
        self.assertEqual(run.returncode, 0, run.stderr)
        for iface, ndev in (('lan', 'br-lan'), ('', '')):
            with self.subTest(iface=iface):
                out = subprocess.check_output(['sh', '-ec', STUBS + script], text=True,
                                              env={'iface': iface, 'ndev': ndev})
                self.assertEqual('netdev br-lan' in out.splitlines(), bool(iface))
                self.assertEqual('netdev' in out, bool(iface))

    def test_changed_package_stops_the_build(self):
        unrelated = SCRIPT.replace('-l "${ndev}"', '-l "${dev}"') + 'procd_set_param netdev "${other}"\n'
        for text in (unrelated, SCRIPT.replace('-l "${ndev}"', '-l "${dev}"'),
                     SCRIPT.replace('\tprocd_close', '\tprocd_set_param netdev "${ndev}"\n\tprocd_close')):
            run, _ = self.edit(text)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('unexpected dropbear init script', run.stderr)
