"""Check MED offload eligibility across CCMNI raw-IP and Ethernet transitions."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'kernel-port/scripts'
CCMNI = 'drivers/misc/mediatek/ccmni/ccmni.c'
PPE = 'drivers/net/ethernet/mediatek/mtk_ppe_offload.c'


def function(text, signature):
    i = text.index(signature)
    return text[i:text.index('\n}', i) + 2] + '\n'


def apply(tree, hunks):
    subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1'],
                   cwd=tree, input=hunks, text=True, check=True, stdout=subprocess.PIPE)


def run_c(source):
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'test'
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-x', 'c',
                        '-', '-o', binary], input=source, text=True, check=True)
        subprocess.run([binary], check=True)


class MedMode(unittest.TestCase):
    def test_channel_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / CCMNI
            src.parent.mkdir(parents=True)
            src.write_bytes((SCRIPTS.parent / 'backport' / CCMNI).read_bytes())
            for name in ('mt6890-med.patch', 'mt6890-med-flows.patch'):
                patch = (SCRIPTS / name).read_text()
                apply(tmp, next(h for h in re.split(r'(?m)(?=^--- )', patch)
                                if h.startswith('--- a/' + CCMNI + '\n')))
            c = src.read_text()
        self.assertIn('med_channel_update(dev, true);', function(c, 'static int ccmni_open(struct net_device *dev)\n{'))
        self.assertIn('med_channel_update(dev, false);', function(c, 'static int ccmni_close(struct net_device *dev)\n{'))
        code = ''.join(function(c, sig) for sig in (
            'int med_channel(const struct net_device *dev)', 'bool med_channel_active(int channel)',
            'static void med_channel_update(', 'static ssize_t ccmni_proc_write('))
        run_c(r"""
#include <sys/types.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include <assert.h>
/* Kernel procfs offset type, not provided by musl's sys/types.h. */
#define loff_t int64_t
#define __user
#define MD_SYS1 0
#define MAX_MD_NUM 1
#define ARPHRD_RAWIP 519
#define ARPHRD_ETHER 1
#define IFF_NOARP 128
#define IFF_MULTICAST 4096
#define IFF_BROADCAST 2
#define BIT(n) (1ul<<(n))
#define BITS_PER_LONG 64
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,x) ((v)=(x))
#define is_power_of_2(x) ((x)&&!((x)&((x)-1)))
#define netdev_priv(d) ((d)->priv)
#define dev_net(d) (&init_net)
#define net_eq(a,b) ((a)==(b))
#define min(a,b) ((a)<(b)?(a):(b))
#define copy_from_user(d,s,n) (memcpy((d),(s),(n)),0)
#define kstrtobool(v,p) ((*(p)=(*(v)=='1')),0)
#define CCMNI_INF_MSG(...)
struct ccmni_instance { struct net_device *dev; int md_id,index; };
struct net_device { int type,flags,needed_headroom; int *netdev_ops,*header_ops; struct ccmni_instance *priv; };
struct ccci_header { int words[4]; };
struct file;
struct ops {int ccmni_num;};
struct ccmni_ctl_block { struct ops *ccci_ops;struct ccmni_instance *ccmni_inst[2];};
static struct ccmni_ctl_block *ccmni_ctl_blk[1];
static int ccmni_netdev_ops,eth_header_ops,init_net,flushes;
static bool br_mode;
static int lock_depth;
static int live[3] = {0, 1, 0};
#define rtnl_lock() do { assert(!lock_depth); lock_depth++; } while (0)
#define rtnl_unlock() do { assert(lock_depth == 1); lock_depth--; } while (0)
#define netif_running(d) (live[(d)->priv->index])
static unsigned long med_channels;
static void med_flush_flows(void) { flushes++; }
""" + code + r"""
int main(void)
{
    struct ops ops = {2};
    struct ccmni_ctl_block ctl = {.ccci_ops = &ops};
    struct net_device d[2] = {0};
    struct ccmni_instance inst[2] = {0};
    ccmni_ctl_blk[0] = &ctl;
    for (int i = 0; i < 2; i++) {
        inst[i].dev = &d[i];
        inst[i].index = i + 1;
        ctl.ccmni_inst[i] = &inst[i];
        d[i].priv = &inst[i];
        d[i].type = ARPHRD_RAWIP;
        d[i].netdev_ops = &ccmni_netdev_ops;
    }
    med_channel_update(&d[0], true);
    assert(med_channel_active(1));
    assert(ccmni_proc_write(NULL, "1", 1, NULL) == 1);
    assert(!med_channels && flushes == 1 && d[0].type == ARPHRD_ETHER);
    live[1] = 0;
    med_channel_update(&d[0], false);
    assert(ccmni_proc_write(NULL, "0", 1, NULL) == 1);
    live[2] = 1;
    med_channel_update(&d[1], true);
    assert(med_channel_active(2));
    assert(ccmni_proc_write(NULL, "1", 1, NULL) == 1);
    live[1] = 1;
    assert(ccmni_proc_write(NULL, "0", 1, NULL) == 1);
    assert(med_channels == (BIT(1) | BIT(2)));
    assert(!med_channel_active(1) && !med_channel_active(2));
    live[1] = 0;
    med_channel_update(&d[0], false);
    int prior = flushes;
    assert(ccmni_proc_write(NULL, "0", 1, NULL) == 1);
    assert(!lock_depth && med_channel_active(2) && flushes == prior);
}
""")

    def test_unbind_after_mode_change(self):
        base = (SCRIPTS / 'mt6890-med.patch').read_text()
        added = '\n'.join(line[1:] for line in base.splitlines() if line.startswith('+'))
        delta = (SCRIPTS / 'mt6890-med-flows.patch').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / PPE
            src.parent.mkdir(parents=True)
            src.write_text(function(added, 'int med_setup_tc('))
            apply(tmp, next(h for h in re.split(r'(?m)(?=^--- )', delta)
                            if h.startswith('--- a/' + PPE + '\n') and 'FLOW_BLOCK_UNBIND' in h))
            setup = src.read_text()
        run_c(r"""
#include <errno.h>
#include <assert.h>
#include <stddef.h>
struct net_device { int channel; };
struct mtk_eth { struct net_device *netdev[1]; };
struct flow_block_offload { int command; };
enum tc_setup_type {TC_SETUP_FT,TC_OTHER};
enum {FLOW_BLOCK_BIND, FLOW_BLOCK_UNBIND};
static int depth;
static struct mtk_eth *med_eth;
#define mutex_lock(p) (++depth)
#define mutex_unlock(p) (--depth)
#define rcu_dereference_protected(a,b) (a)
#define mtk_eth_setup_tc(d,t,data) (depth == 1 ? 0 : -1)
#define med_channel(dev) ((dev)->channel)
""" + setup + r"""
int main(void) {
    struct net_device d={1};
    struct mtk_eth eth={{&d}};
    struct flow_block_offload flow={FLOW_BLOCK_BIND};
    med_eth=&eth;
    assert(med_setup_tc(&d, TC_SETUP_FT, &flow)==0);
    assert(med_setup_tc(&d, TC_SETUP_FT, NULL)==-EOPNOTSUPP);
    d.channel=-1;
    assert(med_setup_tc(&d, TC_SETUP_FT,&flow)==-EOPNOTSUPP);
    flow.command=FLOW_BLOCK_UNBIND;
    assert(med_setup_tc(&d, TC_SETUP_FT, &flow)==0);
    assert(med_setup_tc(&d, TC_OTHER, &flow)==-EOPNOTSUPP);
    med_eth=NULL;
    assert(med_setup_tc(&d, TC_SETUP_FT, &flow)==-EOPNOTSUPP);
    assert(!depth);
}
""")
