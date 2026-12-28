"""CCMNI bridge helpers and proc files in the source consumed by apply.py."""
from pathlib import Path
import unittest

SOURCE = (Path(__file__).resolve().parents[1] /
          'kernel-port/backport/drivers/misc/mediatek/ccmni/ccmni.c').read_text()


def body(name):
    return SOURCE.split(' ' + name + '(', 1)[1].split('\n}', 1)[0]


class CCMNI(unittest.TestCase):
    def test_proxy_frames(self):
        for name, skb in (('ccmni_handle_arp_request', 'reply_skb'),
                          ('ccmni_arp_reply', 'new_skb')):
            code = body(name)
            reserve = 'reply = skb_put(' + skb + ', arp_hdr_len(dev));'
            self.assertLess(code.index(reserve), code.index('reply->ar_hrd'))
            self.assertNotIn(skb + '->len =', code)

    def test_bridge_lookup(self):
        self.assertIn('__in_dev_get_rcu(master)', body('ccmni_is_arp_proxy_addr'))
        for name, use in (('ccmni_handle_arp_request', 'master->dev_addr'),
                          ('ccmni_is_odu_v6_addr', '__in6_dev_get(master)')):
            code = body(name)
            lookup = code.index('netdev_master_upper_dev_get_rcu(dev)')
            self.assertLess(code.index('rcu_read_lock()'), lookup)
            self.assertLess(lookup, code.index(use))
            self.assertLess(code.index(use), code.rindex('rcu_read_unlock()'))
            self.assertNotIn('rtnl_trylock', code)

    def test_single_open_pairs(self):
        for name in ('ccmni_fops', 'ccmni_idu_fops'):
            table = SOURCE.split(' ' + name + ' = {', 1)[1].split('};', 1)[0]
            self.assertRegex(table, r'\.llseek\s*=\s*seq_lseek,')
            self.assertRegex(table, r'\.release\s*=\s*single_release,')
