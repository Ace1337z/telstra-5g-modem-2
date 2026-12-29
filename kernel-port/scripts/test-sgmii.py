"""Run with python3 after prepare.sh. Exercise the generated driver with mock MDIO."""
from pathlib import Path
import subprocess
import sys
import tempfile

net = Path(sys.argv[1] if len(sys.argv) > 1 else '/k/linux') / 'drivers/net'
soc = (net / 'ethernet/mediatek/mtk_eth_soc.c').read_text()
call = soc.split('err = mtk_sgmii_init(eth);', 1)[1]
assert call.split()[:4] == ['if', '(err)', 'goto', 'err_destroy_sgmii;']
assert 'err_destroy_sgmii:\n\tmtk_sgmii_destroy(eth);' in soc
dsa = (net / 'dsa/mt7530.c').read_text()
assert 'if (!ret && of_machine_is_compatible("telstra,meteor2"))\n\t\tdebugfs_' in dsa
assert 'if (!priv)' in dsa.split('static int m2_mt7531_show(', 1)[1].split('mt7530_read(', 1)[0]

# Inject either of the two MDIO failures on port 5 or 6. Use the actual
# generated code from the first SSC write through the driver's unwind.
mdio = (net / 'dsa/mt7530-mdio.c').read_text()
start = mdio.index('/* Meteor2: SGMII PLL spread spectrum off')
end = mdio.index('\n}', start) + 2
test = r'''
#include <assert.h>
#include <errno.h>
#define BIT(n) (1U << (n))
#define of_machine_is_compatible(name) meteor
static int meteor, fail, writes, allocated;
static int regmap_clear_bits(int regmap, int reg, unsigned mask)
{
    assert(regmap == 1);
    assert((writes & 1) ? (reg == 0x110 && mask == BIT(30)) :
                          (reg == 0x100 && mask == BIT(21)));
    return ++writes == fail ? -EIO : 0;
}
static void mtk_pcs_lynxi_destroy(int pcs)
{
    assert((allocated & pcs) == pcs);
    allocated &= ~pcs;
}
static int setup(int first)
{
    struct port { int sgmii_pcs; };
    struct device { struct port ports[7]; } dev = {0}, *priv = &dev;
    int i, ret = 0, regmap = 1;
    for (i = first; i < 2; i++) {
        int pcs = 1 << i;
        allocated |= pcs;
''' + mdio[start:end] + r'''
int main(void)
{
    for (int first = 0; first < 2; first++)
        for (meteor = 0; meteor <= 1; meteor++)
            for (fail = 0; fail <= (2 - first) * 2; fail++) {
                allocated = writes = 0;
                int ret = setup(first);
                int error = meteor && fail;
                assert(ret == (error ? -EIO : 0));
                assert(allocated == (error ? 0 : (first ? 2 : 3)));
                assert(writes == (error ? fail : meteor * (2 - first) * 2));
            }
}
'''
with tempfile.TemporaryDirectory() as d:
    exe = Path(d) / 'sgmii'
    subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=test, text=True, check=True)
    subprocess.run([exe], check=True)
print('PASS SGMII probe and 16 switch setup cases')
