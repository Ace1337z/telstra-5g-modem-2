"""Test early MCF mounts without root, a router or any vendor files."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

DATA = Path(__file__).parent / 'files/usr/sbin/telstra-data'
SIZE = 8 * 1024 * 1024


class MCF(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / 'original'
        self.src.touch()
        with self.src.open('r+b') as f:
            f.truncate(SIZE)
            f.seek(1080)
            f.write(b'\x53\xef')
            f.seek(1116)
            f.write(struct.pack('<II', 0x3c, 0x2c6))
            f.seek(1248)
            f.write(struct.pack('<II', 8, 0))
        (self.d / 'mounts').write_text('tmpfs /tmp tmpfs rw 0 0\n')
        code = DATA.read_text().split('mcf_mount() (', 1)[1].split('\n)', 1)[0]
        code = code.replace('[ -b ', '[ -f ').replace('/proc/mounts', 'mounts')
        code = code.replace('/tmp/telstra-mcf.', './tmp.').replace('/usr/sbin/e2fsck', 'fsck_copy')
        self.script = r"""
log() { echo "$*" >&2; }
blockdev() {
    [ "$2" = original ] || exit 91
    case "$1" in
        --getro) if [ "$TEST" = unlocked ]; then echo 0; else echo 1; fi ;;
        --getsize64) echo 8388608 ;;
        *) exit 92 ;;
    esac
}
fsck_copy() {
    for file in "$@"; do :; done
    case "$file" in ./tmp.*/mcf.img) ;; *) exit 93 ;; esac
    echo "$1" >>events
    if [ "$TEST" = real ]; then e2fsck "$@"; return $?; fi
    case "$*" in
        "-p -E journal_only $file")
            cmp -s original "$file" || exit 94
            [ "$TEST" != replay_error ] || return 4
            [ "$TEST" != still_dirty ] || return 0
            printf '\302' | dd of="$file" bs=1 seek=1120 conv=notrunc ;;
        "-fn $file") [ "$TEST" != check_error ] ;;
        *) exit 95 ;;
    esac
}
mount() {
    [ "$1 $2 $3 $6" = '-t ext4 -o target' ] || exit 96
    case "$4:$5" in
        ro,nodev,nosuid,noexec:original) echo direct >>events ;;
        loop,ro,nodev,nosuid,noexec:./tmp.*/mcf.img)
            [ -s "$5" ] || exit 97
            echo loop >>events ;;
        *) exit 98 ;;
    esac
    [ "$TEST" != mount_error ]
}
mcf_mount() (
""" + code + '\n)\nmcf_mount original target "$1"\n'

    def check(self, case, events, success=False, name='mcf1_a'):
        original = self.src.read_bytes()
        (self.d / 'events').write_text('')
        p = subprocess.run(['sh', '-c', self.script, 'test', name], cwd=self.d,
                           env=dict(os.environ, TEST=case), timeout=15, capture_output=True)
        self.assertEqual(p.returncode, 0 if success else 1, p.stderr)
        self.assertEqual((self.d / 'events').read_text().split(), events.split())
        self.assertEqual(original, self.src.read_bytes())
        self.assertFalse(list(self.d.glob('tmp.*')))

    def test_clean(self):
        with self.src.open('r+b') as f:
            f.seek(1120)
            f.write(b'\xc2')
        self.check('clean', 'direct', True)

    def test_replay(self):
        for name in ('mcf1_a', 'mcf2_a', 'mcf1_b', 'mcf2_b'):
            with self.subTest(name=name):
                self.check('dirty', '-p -fn loop', True, name)

    def test_refuse_unsafe_source_or_copy(self):
        self.check('wrong_partition', '', name='nvdata')
        self.check('unlocked', '')
        with self.src.open('r+b') as f:
            f.seek(1252)
            f.write(b'\x01')
            f.flush()
            self.check('external_journal', '')
            f.seek(1252)
            f.write(b'\x00')
            f.truncate(SIZE - 1)
        self.check('short_read', '')
        with self.src.open('r+b') as f:
            f.truncate(SIZE)
        (self.d / 'mounts').write_text('disk /tmp ext4 rw 0 0\n')
        self.check('disk', '')

    def test_failures(self):
        for case, events in [('replay_error', '-p'), ('still_dirty', '-p'),
                             ('check_error', '-p -fn'), ('mount_error', '-p -fn loop')]:
            with self.subTest(case=case):
                self.check(case, events)

    @unittest.skipUnless(all(shutil.which(x) for x in ('mkfs.ext4', 'debugfs', 'e2fsck')),
                         'optional e2fsprogs integration')
    def test_real_e2fsck(self):
        self.src.unlink()
        subprocess.run(['mkfs.ext4', '-q', '-F', '-O', 'has_journal', self.src, '8M'],
                       check=True, capture_output=True)
        subprocess.run(['debugfs', '-w', '-R', 'feature needs_recovery', self.src],
                       check=True, capture_output=True)
        self.assertTrue(self.src.read_bytes()[1120] & 4)
        self.check('real', '-p -fn loop', True)


if __name__ == '__main__':
    unittest.main()
