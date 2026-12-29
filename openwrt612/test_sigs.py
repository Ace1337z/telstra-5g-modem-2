#!/usr/bin/env python3
"""Test the protected-data checksum helper used by the modem path."""
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / 'full/hw/usr/sbin/telstra-sigs'
OPENWRT = ROOT / 'openwrt612/files/usr/sbin/telstra-sigs'
class Sigs(unittest.TestCase):
    def test_6_12_build_uses_same_helper(self):
        self.assertEqual(FULL.read_bytes(), OPENWRT.read_bytes())
        self.assertEqual(OPENWRT.stat().st_mode & 0o111, 0o111)
    def test_only_ml0d_000_is_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            nvram = root/'nvdata/md/NVRAM'
            for name in ('CALIBRAT/ML0D_000', 'CALIBRAT/other', 'NVD_IMEI/cid'):
                p = nvram/name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(name)
            for name in ('nvcfg/e2p-5g', 'fibonv/data'):
                p = root/name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(name)
            block = root/'block'
            block.mkdir()
            (block/'proinfo').write_text('proinfo')
            script = OPENWRT.read_text().replace('/mnt/vendor', str(root)).replace('/tmp/telstra/block', str(block))
            p = subprocess.run(['sh', '-c', script], text=True, capture_output=True, check=True)
            lines = p.stdout.splitlines()
            names = [line.split(maxsplit=1)[1] if len(line.split(maxsplit=1)) > 1 else '' for line in lines]
            self.assertTrue(any(n.endswith('CALIBRAT/other') for n in names), lines)
            self.assertTrue(any(n.endswith('NVD_IMEI/cid') for n in names), lines)
            self.assertTrue(any(n.endswith('nvcfg/e2p-5g') for n in names), lines)
            self.assertTrue(any(n.endswith('fibonv/data') for n in names), lines)
            self.assertTrue(any(n.endswith('block/proinfo') for n in names), lines)
            self.assertFalse(any('ML0D_000' in n for n in names), lines)
if __name__ == '__main__':
    unittest.main()
