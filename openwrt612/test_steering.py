"""Radio identity, interface events and the OpenWrt packet steering hook."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

FILES = Path(__file__).parent / 'files'


class Steering(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = {}
        for dev, slot in [('guest', 0), ('other', 1), ('sta', 0), ('unknown', 2), ('ccmni1', None)]:
            if slot is not None:
                phy = self.root/dev/'phy80211'
                phy.mkdir(parents=True)
                (phy/'device').symlink_to(f'{slot:04d}:01:00.0')
                (phy/f'{slot:04d}:01:00.0').mkdir()
            mask = self.root/dev/'queues/rx-0/rps_cpus'
            mask.parent.mkdir(parents=True)
            mask.write_text('0')
            self.files[dev] = mask
        for cmd, body in {
            'iw': 'if [ "$2" = sta ]; then echo " type managed"; else echo " type AP"; fi',
            'uci': 'case "$*" in *flows*) echo 512;; *) echo "$mode";; esac',
            'tc': 'echo "$*" >> tc.log; echo "qdisc $queue root"',
            'generic': 'echo "$*" >> generic.log; exit "$rc"',
        }.items():
            (self.root/cmd).write_text('#!/bin/sh\n' + body + '\n')
            (self.root/cmd).chmod(0o755)
        self.stage('usr/sbin/telstra-tune', 'tune')
        self.stage('usr/libexec/platform/packet-steering.sh', 'steering')

    def stage(self, source, dest):
        data = (FILES/source).read_text().replace('/sys/class/net/', './')
        data = data.replace('/usr/libexec/network/packet-steering.uc', './generic')
        (self.root/dest).write_text(data.replace('/usr/sbin/telstra-tune', './tune'))
        (self.root/dest).chmod(0o755)

    def invoke(self, *args, mode='0', queue='fq_codel 12:', rc='0'):
        env = dict(os.environ, PATH=str(self.root) + ':' + os.environ['PATH'], mode=mode, queue=queue, rc=rc)
        return subprocess.run(['sh', *args], cwd=self.root, env=env, timeout=5, check=(rc == '0'))

    def masks(self):
        return [f.read_text().strip() for f in self.files.values()]

    def test_platform(self):
        self.invoke('steering', '2', mode='2')
        self.assertEqual(self.invoke('steering', '0', rc='1').returncode, 1)
        self.assertEqual(self.masks(), ['0'] * 5)
        self.invoke('steering', '0')
        self.assertEqual(self.masks(), ['4', '8', '0', '0', '0'])
        log = (self.root/'generic.log').read_text().splitlines()
        self.assertEqual(log, ['-l 512 2', '-l 512 0', '-l 512 0'])

    def test_events(self):
        self.invoke('tune', 'net', 'guest', mode='1')
        self.invoke('tune', 'net', 'other')
        self.assertEqual(self.masks(), ['0', '8', '0', '0', '0'])
        log = self.root/'tc.log'
        self.assertFalse(log.exists())
        for scheduler in ('cake 8001:', 'fq_codel 0:', 'htb 1:'):
            self.invoke('tune', 'net', 'ccmni1', queue=scheduler)
        self.assertNotIn('replace', log.read_text())
        self.invoke('tune', 'net', 'ccmni1', queue='pfifo_fast 0:')
        self.assertIn('qdisc replace dev ccmni1 root fq_codel', log.read_text())
        self.assertEqual(self.masks()[-1], '4')
