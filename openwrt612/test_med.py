"""Compile the MED ABI helpers and exercise the WO command gate on the host."""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / 'kernel-port/scripts'
PATCH = (SCRIPTS / 'mt6890-med.patch').read_text()


def additions(name):
    hunk = PATCH.split('/' + name + '\n@@', 1)[1].split('\n--- ', 1)[0]
    return '\n'.join(line[1:] for line in hunk.splitlines() if line.startswith('+'))


class Med(unittest.TestCase):
    def run_c(self, source):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'test'
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-x', 'c',
                            '-', '-o', binary], input=source, text=True, check=True)
            subprocess.run([binary], check=True)

    def test_med_flush_keeps_unrelated_flows(self):
        delta = (SCRIPTS / 'mt6890-med-flows.patch').read_text()
        offload = '\n'.join(line[1:] for line in delta.splitlines()
                            if line.startswith((' ', '+')))
        start = 'void med_flush_flows(void)'
        flush = start + offload.split(start, 1)[1].split('\n}', 1)[0] + '\n}'
        tag = next(line for line in offload.splitlines() if 'entry->uses_med =' in line)
        self.run_c(r"""
#include <assert.h>
#include <stdbool.h>
struct mtk_flow_entry { unsigned cookie; bool uses_med; };
struct mtk_eth { struct mtk_flow_entry ppe_rules[4]; };
struct flow_cls_offload { unsigned cookie; };
static struct mtk_eth *med_eth;
static int locks, destroyed;
#define mutex_lock(p) (++locks)
#define mutex_unlock(p) (--locks)
#define rcu_dereference_protected(ptr, ...) (ptr)
#define list_for_each_entry_safe(pos, next, head, field) \
    for (pos = *(head), next = pos + 1; pos < *(head) + 4; pos = next, next = pos < *(head) + 4 ? pos + 1 : pos)
static void mtk_flow_offload_destroy(struct mtk_eth *eth, struct flow_cls_offload *f)
{
    assert(locks == 2 && eth == med_eth);
    destroyed |= 1 << f->cookie;
}
""" + flush + """
int main(void)
{
    struct mtk_eth eth = {0};
    med_flush_flows();
    assert(!destroyed && !locks);
    med_eth = &eth;
    for (int i = 0; i < 4; ++i) {
        struct mtk_flow_entry *entry = &eth.ppe_rules[i];
        bool from_med = i & 1, to_med = i & 2;
        entry->cookie = i;
""" + tag + """
    }
    med_flush_flows();
    assert(destroyed == 0xe && !locks);
}
""")

    def test_mobile_channel_handover(self):
        src = additions('ccmni/ccmni.c')
        helper = src[src.index('static unsigned long med_channels;'):].split('#endif', 1)[0]
        ident = 'int med_channel(' + src.split('int med_channel(', 1)[1].split('\n}', 1)[0] + '\n}'
        ppe = additions('mtk_ppe_offload.c')
        word, = [l.strip().split(' = ', 1)[1] for l in ppe.splitlines()
                 if 'foe.ipv4.l2.minfo =' in l]
        self.assertIn('med_channel_active(channel)', additions('medmcu/transport.c'))
        self.assertIn('med_channel_active(med_channel(idev))', ppe)
        self.assertIn('med_channel_active(out_channel)', ppe)
        self.assertIn('med_channel(dev) < 0', ppe)
        self.assertIn('med_channel_update(dev, true)', src)
        self.assertIn('med_channel_update(dev, false)', src)
        self.run_c(r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#define BITS_PER_LONG (sizeof(unsigned long) * 8)
#define BIT(x) (1ul << (x))
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,x) ((v)=(x))
#define GENMASK(h,l) ((BIT((h)+1)-1)&~(BIT(l)-1))
#define FIELD_PREP(m,x) (((x)<<__builtin_ctzl(m))&(m))
#define MD_SYS1 0
#define ARPHRD_RAWIP 519
#define net_eq(a,b) ((a)==(b))
#define dev_net(d) ((d)->net)
#define netdev_priv(d) ((struct ccmni_instance *)&(d)->c)
static int init_net, other, ccmni_netdev_ops;
struct ccmni_instance {int index, md_id;};
struct net_device {
    const int *netdev_ops, *net;
    int type;
    struct ccmni_instance c;
};
static int flushes;
static void med_flush_flows(void) { flushes++; }
static bool is_power_of_2(unsigned long n) { return n && !(n & (n-1)); }
""" + ident + helper + """
int main(void)
{
    struct net_device d = {&ccmni_netdev_ops, &init_net, ARPHRD_RAWIP, {0, 0}};
    assert(med_channel(NULL) == -1);
    assert(!med_channel_active(-1) && !med_channel_active(255));
    for (int i=0; i<=20; i++) {
        struct net_device b = d;
        d.c.index = i;
        b.c.index = (i+1)%21;
        int out_channel = med_channel(&d);
        assert(out_channel == i);
        unsigned info = """ + word + """
        assert(info == (0x8000u | ((unsigned)i << 4)));
        med_channel_update(&d, true);
        assert(med_channel_active(i) && !med_channel_active(b.c.index));
        med_channel_update(&b, true);
        assert(!med_channel_active(i) && !med_channel_active(b.c.index));
        med_channel_update(&d, false);
        assert(med_channel_active(b.c.index));
        med_channel_update(&b, false);
        assert(!med_channels && flushes == 2*(i+1));
    }
    d.c.index = -1; assert(med_channel(&d) == -1);
    d.c.index = 255; assert(med_channel(&d) == -1);
    d.c.index = 2; d.c.md_id = 1; assert(med_channel(&d) == -1);
    d.c.md_id = 0; d.net = &other; assert(med_channel(&d) == -1);
    d.net = &init_net; d.type = 1; assert(med_channel(&d) == -1);
    d.type = ARPHRD_RAWIP; d.netdev_ops = NULL; assert(med_channel(&d) == -1);
}
""")

    def test_ring_layout(self):
        source = """
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <errno.h>
#include <endian.h>
#include <string.h>
typedef uint32_t u32, __le32;
typedef uint64_t u64;
typedef uint16_t u16;
typedef uint8_t u8;
#define cpu_to_le32 htole32
#define le32_to_cpu le32toh
"""
        self.run_c(source + additions('med_layout.h') + '\n' +
                   additions('med_desc.h') + """
int main(void)
{
    struct med_init out;
    const u32 expected[] = {
        0, 0x6f180000, 0x5eec0, 0x6f1deec0, 0x20d00,
        0x6f2208c0, 0x38720, 0x6f258fe0, 0xb4a0, 0x6f264480, 0x2a940,
        0x6f28edc0, 0x80f80, 0x6f30fd40, 0x189c0, 0x6f1ffbc0, 0x20d00, 0
    };
    assert(sizeof(out) == sizeof(expected));
    assert(!med_build_init(0x6f000000, 0x328700, &out));
    for (int i = 0; i < 18; i++) {
        u32 v;
        memcpy(&v, (char *)&out + 4*i, 4);
        assert(le32toh(v) == expected[i]);
    }
    assert(med_build_init(0x6f000001, 0x328700, &out) == -EINVAL);
    assert(med_build_init(UINT64_MAX, 0x328700, &out) == -EINVAL);
    assert(med_build_init(0x70000000, 0x328700, &out) == -EINVAL);
    assert(med_build_init(0x60000000, 0x328701, &out) == -EINVAL);
    u32 info[MED_INFO_WORDS] = {0x60001000, 92, [16] = 0x30};
    assert(med_loader_valid(info, 0x60001000, 0x6000105b));
    assert(!med_loader_valid(info, 0x60001000, 0x6000105a));
    struct med_host v = med_decode(htole32(0xa6b58abc), htole32(0x98760027));
    assert(v.entry == 0xabc && v.host && v.reason == 21 && v.last);
    assert(v.pit_count == 26 && v.pit_low == 20 && v.host_count == 39 && v.bid == 0x9876);
}
""")

    def test_wo_gate(self):
        code = additions('mt7915/mcu.c').split('\n}', 1)[0] + '\n}'
        self.run_c("""
#include <assert.h>
#define CONFIG_NET_MEDIATEK_SOC_WED 1
struct mtk_wed_device { int flags; };
struct mt7915_dev { struct { struct { struct mtk_wed_device wed; } mmio; } mt76; };
#define mtk_wed_device_active(w) ((w)->flags & 1)
#define mtk_wed_sw_reorder(w) ((w)->flags & 2)
#define mtk_wed_get_rx_capa(w) ((w)->flags & 4)
#define mtk_wed_device_update_msg(w, cmd, data, len) (-42)
""" + code + """
int main(void)
{
    struct mt7915_dev dev = {0};
    for (int n = 0; n < 8; n++) {
        dev.mt76.mmio.wed.flags = n;
        assert(mt7915_mcu_wo_update(&dev, 4, &dev, sizeof(dev)) == (n == 7 ? -42 : 0));
    }
}
""")

    def test_probe_preserves_early_fault(self):
        func = 'static bool med_boot_initial'
        code = func + additions('medmcu/transport.c').split(func, 1)[1].split('\n}', 1)[0] + '\n}'
        self.run_c("""
#include <stdbool.h>
#include <stdint.h>
#include <assert.h>
typedef uint32_t u32;
struct med_ipi { void *core; };
enum { OFF, BOOTING, READY, FAILED };
static int phase, writes;
static int atomic_cmpxchg(int *p, int old, int new)
{
    int prev = *p;
    if (prev == old)
        *p = new;
    return prev;
}
static void writel(u32 value, void *reg)
{
    writes++;
    *(u32 *)reg = value;
}
""" + code + """
int main(void)
{
    u32 core[32] = {0};
    struct med_ipi ip = {core};
    phase = FAILED;
    assert(!med_boot_initial(&ip, 1, 2));
    assert(!writes && phase == FAILED);
    phase = OFF;
    assert(med_boot_initial(&ip, 0x6f000000, 0x328700));
    assert(phase == BOOTING && writes == 3 && core[0] == 1);
    assert(core[17] == 0x6f000000 && core[18] == 0x328700);
    phase = READY;
    assert(!med_boot_initial(&ip, 1, 2) && phase == READY && writes == 3);
}
""")

    def test_modem_restart_rearms_rings(self):
        delta = (SCRIPTS / 'mt6890-med-restart.patch').read_text()
        delta = '--- a/drivers/misc/mediatek/medmcu/' + delta.split('--- a/drivers/misc/mediatek/medmcu/', 1)[1]
        delta = delta.split('\n--- a/drivers/net/', 1)[0] + '\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'drivers/misc/mediatek/medmcu/transport.c'
            path.parent.mkdir(parents=True)
            path.write_text(additions('medmcu/transport.c') + '\n')
            subprocess.run(['patch', '--batch', '--fuzz=0', '-p1'], cwd=tmp, input=delta,
                           text=True, check=True, stdout=subprocess.PIPE)
            src = path.read_text()
        self.assertEqual(src.count('med_program_rings(ip);'), 2)  # first start and reload
        code = src[src.index('#define MED_RX_BUFS'):].split('int med_stop(void)', 1)[0]
        self.run_c(r"""
#include <assert.h>
#include <endian.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
typedef uint32_t __le32; typedef u64 dma_addr_t;
#define __iomem
#define cpu_to_le32 htole32
#define le32_to_cpu le32toh
#define lower_32_bits(x) ((u32)(x))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof(*(a)))
#define BIT(n) (1u << (n))
#define wmb()
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
#define memset_io memset
#define memcpy_toio memcpy
""" + additions('med_layout.h') + r"""
struct med_ipi {
    void *sram, *core1, *loader; u32 info[MED_INFO_WORDS];
    void *core, *ram, *fe; dma_addr_t *buffers; struct med_init msg; u64 base;
};
enum { OFF, BOOTING, READY, RUNNING, STOPPING, HALTED, FAILED };
static int phase, ready, stuck, starts;
static u8 fe[0x5000], core[0x100], core1[0x100], sram[0x20000];
static u32 reg(u8 *b, u32 off) { u32 v; memcpy(&v, b + off, 4); return v; }
static bool in_fe(void *p) { return (u8 *)p >= fe && (u8 *)p < fe + sizeof(fe); }
static u32 readl(void *p)
{
    u32 v;
    memcpy(&v, p, 4);
    /* DMA goes idle once disabled, unless the test keeps it busy. */
    return p == fe + 0x4204 && stuck ? v | 8 : v;
}
static void writel(u32 v, void *p)
{
    if (in_fe(p))
        assert(reg(core, 4) == 1 && reg(core1, 4) == 1); /* both cores in reset */
    /* The frame engine moves its own index back only on a reset request. */
    if (p == fe + 0x4208) {
        if (v & BIT(0)) memset(fe + 0x400c, 0, 4);
        if (v & BIT(16)) memset(fe + 0x410c, 0, 4);
    }
    if (p == fe + 0x4608 && (v & BIT(16))) memset(fe + 0x450c, 0, 4);
    if (p == core) starts++;
    memcpy(p, &v, 4);
}
static u8 readb(void *p) { return *(u8 *)p; }
static void writeb(u8 v, void *p) { *(u8 *)p = v; }
#define readl_poll_timeout(addr, v, ok, ...) ((v) = readl(addr), (ok) ? 0 : -ETIMEDOUT)
#define reinit_completion(p) (*(p) = 0)
static int atomic_cmpxchg(int *p, int old, int new) { int v = *p; if (v == old) *p = new; return v; }
static int med_wait_ready(void) { phase = READY; return 0; }
""" + code + r"""
int main(void)
{
    static u8 loader[64];
    struct med_ipi ip = { .sram = sram, .core = core, .core1 = core1, .loader = loader,
                          .fe = fe, .base = 0x6f000000 };
    u32 busy = 0x1d49, off = med_sizes[MED_LOG], rx = off + med_sizes[MED_TX];
    ip.ram = malloc(0x328700);
    ip.buffers = calloc(4200, sizeof(dma_addr_t));
    ip.info[1] = sizeof(loader);
    assert(!med_build_init(ip.base, 0x328700, &ip.msg));
    for (int i = 0; i < 4200; i++) ip.buffers[i] = 0x80000000u + 2048 * i;
    for (int halted = 0; halted < 2; halted++) { /* with and without a halt report */
        memset(ip.ram, 0xa5, 0x328700);
        memset(core, 0, sizeof(core)); memset(core1, 0, sizeof(core1));
        if (halted) core[0x70] = core1[0x70] = 2;
        for (int r = 0x4008; r <= 0x400c; r += 4) memcpy(fe + r, &busy, 4);
        memcpy(fe + 0x410c, &busy, 4); memcpy(fe + 0x450c, &busy, 4);
        phase = HALTED; starts = 0;
        assert(!med_reload(&ip) && phase == READY && starts == 1);
        assert(!reg(fe, 0x4008) && !reg(fe, 0x400c) && !reg(fe, 0x410c) && !reg(fe, 0x450c));
        assert(reg(fe, 0x4000) == ip.base + off && reg(fe, 0x4100) == ip.base + rx);
        assert(reg(fe, 0x4204) == 0x10404825 && reg(fe, 0x4604) == 0x40002004);
        for (int i = 0; i < 4200; i++) assert(reg(ip.ram, rx + 32 * i) == ip.buffers[i]);
        for (int i = 0; i < 12150; i++) assert(reg(ip.ram, off + 32 * i + 4) == 0xc0000000);
        /* DPMAIF owns these rings and the log is not a ring. */
        assert(reg(ip.ram, 0) == 0xa5a5a5a5 && reg(ip.ram, 0x328700 - 4) == 0xa5a5a5a5);
    }
    stuck = 1; phase = HALTED; starts = 0;
    assert(med_reload(&ip) == -EBUSY && !starts); /* never start MED on live rings */
}
""")

    def test_no_lost_receive_request(self):
        delta = (SCRIPTS / 'mt6890-med-restart.patch').read_text()
        hif = delta.split('/ccci_hif_dpmaif.c\n@@', 1)[1].split('\n--- ', 1)[0]
        now = [h.split('\n', 1)[1] for h in hif.split('\n@@')]
        now = ['\n'.join(l[1:] for l in h.splitlines() if l[:1] in ('+', ' ')) for h in now]
        request = now[0][now[0].index('\tif (atomic_xchg('):now[0].index('\t/*to-do, hold wake lock*/')]
        done = now[1][now[1].index('static void dpmaif_ipi_done('):now[1].index('\n}\n') + 3]
        start = now[4][now[4].index('\tatomic_set('):now[4].index('#endif\n\tdpmaif_ctrl->dpmaif_state')]
        self.run_c("""
#include <assert.h>
#define HIFDPMAIF_STATE_PWRON 1
#define smp_mb() tick()
#define atomic_read(p) (tick(), *(p))
#define atomic_set(p, v) (tick(), *(p) = (v))
#define tasklet_hi_schedule(p) (++*(p))
struct dpmaif_rx_queue { int ipi_processing, should_ipi_re_process, dpmaif_rxq0_task; };
static struct ctrl { int dpmaif_state; struct dpmaif_rx_queue rxq[1]; } c, *dpmaif_ctrl = &c;
static int step, at, packets, busy;
static void request(void);
/* A request can interrupt the consumer before any of its memory accesses. */
static void tick(void)
{
    if (!busy && step++ == at) { busy = 1; packets++; request(); busy = 0; }
}
static int atomic_xchg(int *p, int v) { int old; tick(); old = *p; *p = v; return old; }
static void request(void)
{
""" + request + """
    tasklet_hi_schedule(&dpmaif_ctrl->rxq[0].dpmaif_rxq0_task);
}
""" + done + """
static void consume(struct dpmaif_rx_queue *rxq)
{
    packets = 0;
    if (atomic_read(&rxq->should_ipi_re_process) != 0) {
        atomic_set(&rxq->should_ipi_re_process, 0);
        tasklet_hi_schedule(&rxq->dpmaif_rxq0_task);
    } else {
        dpmaif_ipi_done(rxq);
    }
}
int main(void)
{
    struct dpmaif_rx_queue *q = &c.rxq[0];
    c.dpmaif_state = HIFDPMAIF_STATE_PWRON;
    for (at = 0; at < 12; at++) {
        *q = (struct dpmaif_rx_queue){0};
        step = -1000; packets = 1; request(); step = 0;
        for (int i = 0; i < 8 && q->dpmaif_rxq0_task; i++) { q->dpmaif_rxq0_task--; consume(q); }
        assert(!packets && !q->dpmaif_rxq0_task && !q->ipi_processing);
    }
    /* A stop left the flags set. The next start has to accept requests. */
    step = -1000;
    q->ipi_processing = q->should_ipi_re_process = 1; q->dpmaif_rxq0_task = 0;
""" + start + """
    request();
    assert(q->dpmaif_rxq0_task == 1);
}
""")

    def test_wifi_receive_accepts_hardware_gaps(self):
        delta = (SCRIPTS / 'mt6890-med-restart.patch').read_text()
        body = delta.split('/agg-rx.c\n@@', 1)[1].split('\n--- ', 1)[0]
        body = '\n'.join(l[1:] for l in body.splitlines() if l.startswith('+'))
        self.run_c("""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef int32_t s32;
#define HZ 100
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof(*(a)))
#define IEEE80211_QOS_CTL_TID_MASK 15
#define IEEE80211_QOS_CTL_ACK_POLICY_MASK 0x60
#define IEEE80211_QOS_CTL_ACK_POLICY_NOACK 0x20
#define RX_FLAG_DUP_VALIDATED 1
#define time_after32(a, b) ((s32)((b) - (a)) < 0)
#define rcu_dereference(p) (p)
#define spin_lock_bh(p)
#define spin_unlock_bh(p)
#define wcid_to_sta(w) (w)
struct mt76_rx_tid { int lock; bool stopped; struct { u16 sn; u32 time; } seen[64]; };
struct mt76_wcid { struct mt76_rx_tid *aggr[16]; };
struct mt76_rx_status { struct mt76_wcid *wcid; u8 qos_ctl; bool aggr, retry; u32 flag; u16 seqno; };
struct sk_buff { _Alignas(8) char cb[64]; };
struct sk_buff_head { int n; };
static u32 jiffies = -50; /* wraps during the test, as after boot */
static int dropped;
#define dev_kfree_skb(s) (dropped++)
#define __skb_queue_tail(q, s) ((q)->n++)
""" + body + """
static struct mt76_rx_tid tid;
static struct mt76_wcid wcid = { .aggr = { &tid } };
static struct sk_buff_head q;
static bool frame(u16 sn, bool retry)
{
    struct sk_buff skb;
    int n = q.n;
    *(struct mt76_rx_status *)skb.cb =
        (struct mt76_rx_status){ .wcid = &wcid, .aggr = true, .retry = retry, .seqno = sn & 4095 };
    mt76_rx_aggr_dedup(&skb, &q);
    return q.n > n;
}
#define rx(sn) frame(sn, false)
#define again(sn) frame(sn, true)
int main(void)
{
    assert(rx(0) && !again(0));             /* the first number, then its retry */
    assert(rx(1) && rx(2) && !again(1));    /* a retry after a newer frame */
    assert(rx(2 + 4096));                   /* all numbers in between went past the host */
    assert(rx(90) && rx(3000) && rx(2100)); /* the hardware took the rest */
    jiffies += 6;
    for (u32 sn = 0; sn < 40000; sn += 37) { /* wraps, two frames a tick */
        jiffies += (sn / 37) & 1;
        assert(rx(sn));
        assert(!again(sn));
    }
    jiffies += 6;
    assert(again(39997));                   /* an old number is a new frame */
    jiffies += 5;
    assert(!again(39997));
    jiffies += 1;
    assert(again(39997));                   /* a dropped retry does not extend the time */
    tid.stopped = true;
    assert(rx(7) && again(7));              /* no session, no check */
}
""")

    def test_ports_closed_keep_engines(self):
        delta = (SCRIPTS / 'mt6890-med-restart.patch').read_text()
        claim, first = ['\n'.join(l[1:] for l in delta.split('/' + name + '\n@@', 1)[1].split('\n--- ', 1)[0]
                                  .splitlines() if l.startswith('+')) for name in
                        ('mtk_ppe_offload.c', 'mtk_eth_soc.c')]
        self.run_c("""
#include <stdbool.h>
#include <assert.h>
struct mtk_eth { bool med_owns_dma; int dma_refcnt; };
#define refcount_read(p) (*(p))
#define refcount_inc(p) (++*(p))
#define refcount_set(p, v) (*(p) = (v))
#define refcount_dec_and_test(p) (!--*(p))
static int engines;
static void claim(struct mtk_eth *eth)
{
    eth->med_owns_dma = true;
""" + claim + """
}
static void port_open(struct mtk_eth *eth)
{
    if (refcount_read(&eth->dma_refcnt)) {
        refcount_inc(&eth->dma_refcnt);
        return;
    }
    engines++;
""" + first + """
}
static void port_stop(struct mtk_eth *eth)
{
    if (refcount_dec_and_test(&eth->dma_refcnt))
        engines--;
}
int main(void)
{
    for (int before = 0; before <= 2; before++) { /* ports open when MED claims */
        struct mtk_eth eth = {0};
        engines = 0;
        for (int i = 0; i < before; i++) port_open(&eth);
        claim(&eth);
        for (int i = before; i < 2; i++) port_open(&eth);
        for (int round = 0; round < 3; round++) {
            port_stop(&eth); port_stop(&eth);
            assert(engines == 1 && eth.dma_refcnt == 1);
            port_open(&eth); port_open(&eth);
            assert(engines == 1 && eth.dma_refcnt == 3);
        }
    }
    struct mtk_eth plain = {0}; /* without MED the last port still stops them */
    engines = 0;
    port_open(&plain); port_open(&plain); port_stop(&plain); port_stop(&plain);
    assert(!engines && !plain.dma_refcnt);
}
""")

    def test_fe_handoff(self):
        func = 'static int med_prepare_fe'
        code = func + additions('mtk_ppe_offload.c').split(func, 1)[1].split('\n}', 1)[0] + '\n}'
        self.run_c("""
#include <stdbool.h>
#include <assert.h>
#include <errno.h>
typedef unsigned u32;
struct mtk_eth { bool med_owns_dma, pse_initialized; unsigned state, dma_refcnt; };
enum { MTK_RESETTING, RST_GL_PSE, MTK_RST_GL };
static unsigned polls, busy, writes;
#define test_bit(bit,p) (*(p) & (1u << (bit)))
#define refcount_read(p) (*(p))
#define readl_poll_timeout(addr,v,ok,...) ((v) = (++polls == busy) ? 8 : 0, !(ok))
static void mtk_w32(struct mtk_eth *eth, u32 v, u32 reg)
{
    assert(!eth->med_owns_dma && !eth->dma_refcnt);
    assert(reg == MTK_RST_GL && v == (writes ? 0 : RST_GL_PSE));
    writes++;
}
""" + code + """
int main(void)
{
    struct mtk_eth e = { .state = 1 };
    assert(med_prepare_fe(&e) == -EBUSY && !polls && !writes);
    e.state = 0;
    busy = 1;
    assert(med_prepare_fe(&e) == -EBUSY && !writes && !e.med_owns_dma);
    e.dma_refcnt = 1;
    assert(med_prepare_fe(&e) == -EBUSY && !writes && !e.med_owns_dma);
    e.dma_refcnt = 0;
    busy = polls + 2;
    assert(med_prepare_fe(&e) == -EBUSY && writes == 2 && !e.med_owns_dma);
    assert(!med_prepare_fe(&e) && writes == 2 && e.med_owns_dma);
    assert(med_prepare_fe(&e) == -EBUSY && writes == 2);
    e = (struct mtk_eth){ .dma_refcnt = 1, .pse_initialized = true };
    assert(!med_prepare_fe(&e) && writes == 2 && e.med_owns_dma);
    e = (struct mtk_eth){0};
    writes = 0;
    assert(!med_prepare_fe(&e) && writes == 2 && e.med_owns_dma);
}
""")

    def test_fe_publication_order(self):
        tr = additions('medmcu/transport.c')
        setup = tr.split('static int setup_dma(', 1)[1].split('\n}', 1)[0]
        self.assertNotIn('of_find_compatible_node', tr)
        self.assertIn('of_parse_phandle(dev->of_node, "memory-region", 0)', tr)
        before, after = setup.split('return PTR_ERR(fe);')
        self.assertLess(before.index('dmam_alloc_coherent'), before.index('med_claim_fe'))
        self.assertNotIn('writel(', before)
        self.assertNotIn('memset_io(', before)
        self.assertNotIn('return -', after)
        probe = tr.split('static int med_probe(', 1)[1]
        self.assertLess(probe.index('setup_dma('), probe.index('gMedmcuDrb0PhyBase ='))
        soc = additions('mtk_eth_soc.c')
        self.assertIn('soc->qdma_v2 && !eth->med_owns_dma', soc)
        self.assertIn('if (eth->med_owns_dma)', soc)
