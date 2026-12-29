"""Run the final GNSS build steps with stand-ins for the Wi-Fi build and export."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class GNSSWireless(unittest.TestCase):
    def test_build_before_export(self):
        src = Path(__file__).resolve().parents[1] / 'kernel-port/gnss/build.sh'
        body = src.read_text().split('cp "$A"/{gps/gps_drv,conninfra/conninfra}.ko "$OUTPUT/"\n', 1)[1]
        body = body.split('(cd "$OUTPUT"', 1)[0]
        for external, fail in ((False, False), (True, False), (True, True)):
            with self.subTest(external=external, fail=fail), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'gnss').mkdir()
                scripts = root / 'scripts'
                (scripts / 'wifi').mkdir(parents=True)
                (root / '.config').write_text('CONFIG_CFG80211_HEADERS=y\n' if external
                                             else 'CONFIG_CFG80211=y\n')
                (scripts / 'wifi/build.sh').write_text('echo build\nexit ' + str(int(fail)))
                (scripts / 'export-openwrt.sh').write_text('echo export\n')
                proc = subprocess.run(['bash', '-euc', 'W=$PWD/gnss; OUTPUT=$PWD/out\n' + body],
                                      cwd=root, text=True, capture_output=True)
                self.assertEqual(proc.stdout.splitlines(), (['build'] if external else []) +
                                 ([] if fail else ['export']))
                self.assertEqual(proc.returncode, int(fail), proc.stderr)
