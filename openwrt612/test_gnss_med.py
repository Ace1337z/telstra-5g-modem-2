"""Both optional drivers must coexist in the generated MediaTek Makefile."""
from pathlib import Path
import subprocess
import tempfile
import unittest

PORT = Path(__file__).resolve().parents[1] / 'kernel-port'
FILE = 'drivers/misc/mediatek/Makefile'


def hunk(patch):
    marker = '--- a/' + FILE + '\n'
    return marker + patch.read_text().split(marker, 1)[1].split('--- ', 1)[0]


class GNSSMakefile(unittest.TestCase):
    def test_with_and_without_med(self):
        for med in (False, True):
            with self.subTest(med=med), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / FILE
                target.parent.mkdir(parents=True)
                target.write_bytes((PORT / 'backport' / FILE).read_bytes())
                patches = [PORT / 'scripts/mt6890-med.patch'] if med else []
                for patch in patches + [PORT / 'gnss/kernel.patch']:
                    subprocess.run(['patch', '--batch', '--fuzz=0', '-p1'], cwd=tmp,
                                   input=hunk(patch), text=True, capture_output=True, check=True)
                lines = target.read_text().splitlines()
                self.assertEqual(lines.count('obj-y += fg360-gnss/'), 1)
                self.assertEqual(sum(line.endswith('medmcu/') for line in lines), int(med))
                for name in ('ccci_util/', 'ccmni/', 'eccci/'):
                    self.assertEqual(sum(line.endswith(name) for line in lines), 1)
