"""Test independent boot checks without mounts, drivers or vendor data."""
from pathlib import Path
import subprocess
import tempfile
import unittest

FILES = Path(__file__).parent / 'files'


class Readiness(unittest.TestCase):
    def exercise(self, fault):
        # Supply the result of the block lock pass and run the actual decision
        # and copy loop. Mount, unmount and the modem-only checks are fixtures.
        data = (FILES/'usr/sbin/telstra-data').read_text()
        decision = data[data.index('[ $u = 0 ]'):data.index('find1() {')]
        signature = data[data.index('sig() {'):].splitlines()[0]
        loop = data[data.index('if [ $ok = 1 ]; then\n\tfor m in'):data.index('\n\tfor p in nvram:')]
        data = r"""
set -u
T=state; D=devices; ROOT=root; n=1; u=0; ok=1
mkdir -p state/src vendor
[ "$1" != lock ] || u=1
fault=$1
bad() { ok=0; }
partname() {
    case "$fault" in wrong-root) echo boot_a;; mcf-b) echo rootfs_b;; *) echo rootfs_a;; esac
}
find1() { echo "$1"; }
mount() {
    case "$fault:$p" in mcf:mcf1_a|mcf-b:mcf2_b|nvdata:nvdata|no-copy:nvcfg) return 1;; esac
    echo "$p" > state/src/file
}
mcf_mount() { mount; }
umount() { [ "$fault:$p" != unmount:nvcfg ]; }
cp() {
    command cp "$@" || return 1
    if [ "$fault:$p" = mismatch:nvcfg ]; then echo bad > vendor/nvcfg/file; fi
}
""" + decision + signature + '\n' + loop.replace('/mnt/vendor/', 'vendor/') + """
fi
[ "$ok" != 1 ] || touch state/OK
"""
        # A partial nvcfg copy must never be enough to authorize Wi-Fi.
        lines = (FILES/'usr/sbin/telstra-wifi').read_text().splitlines(keepends=True)
        end = next(i for i, line in enumerate(lines) if 'Wi-Fi not started: no checked calibration copies' in line)
        wifi = ''.join(lines[:end + 1])
        self.assertNotIn('/sys/', wifi)
        self.assertNotIn('modprobe', wifi)
        wifi = wifi.replace('/tmp/telstra/', 'state/').replace('/mnt/vendor/', 'vendor/')
        with tempfile.TemporaryDirectory() as work:
            d = Path(work)
            subprocess.run(['sh', '-c', data, 'test', fault], cwd=d, check=True, timeout=10)
            nv = d/'vendor/nvcfg'
            nv.mkdir(parents=True, exist_ok=True)
            for name in ('e2p-5g', 'e2p-2g'):
                (nv/name).write_bytes(b'\x15\x79' + bytes(3582))
            if fault == 'short':
                (nv/'e2p-5g').write_bytes(b'\x15\x79')
            if fault == 'link':
                (nv/'e2p-5g').unlink()
                (nv/'e2p-5g').symlink_to('e2p-2g')
            if fault == 'wrong-chip':
                (nv/'e2p-2g').write_bytes(bytes(3584))
            subprocess.run(['sh', '-c', 'logger() { :; }\n' + wifi + '\ntouch wifi'],
                           cwd=d, check=True, timeout=10)
            return tuple((d/name).exists() for name in ('state/storage-ok', 'wifi', 'state/OK'))

    def test_service_gates(self):
        for fault, expected in {
            'none': (True, True, True),
            'mcf': (True, True, False),
            'mcf-b': (True, True, False),
            'wrong-root': (False, False, False),
            'nvdata': (True, True, False),
            'no-copy': (True, False, False),
            'unmount': (True, False, False),
            'mismatch': (True, False, False),
            'link': (True, False, True),
            'short': (True, False, True),
            'wrong-chip': (True, False, True),
            'lock': (False, False, False),
        }.items():
            with self.subTest(fault=fault):
                self.assertEqual(self.exercise(fault), expected)
