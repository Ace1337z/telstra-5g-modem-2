"""Guard the shared parent interrupt model of the MT6890 PCIe hosts."""
from pathlib import Path
import unittest


SOURCE = (Path(__file__).resolve().parents[1] /
          'kernel-port/backport/drivers/pci/controller/pcie-mediatek-gen3.c').read_text()


def body(name):
    return SOURCE.split(' ' + name + '(', 1)[1].split('\n}', 1)[0]


class PCIeInterrupts(unittest.TestCase):
    def test_shared_parent(self):
        self.assertIn('MSI_FLAG_NO_AFFINITY', SOURCE)
        self.assertNotIn('.irq_set_affinity', SOURCE)
        self.assertNotIn('irq_set_affinity_hint(', SOURCE)
        self.assertIn('generic_handle_domain_irq(port->intx_domain', body('mtk_pcie_irq_handler'))

    def test_serialized_masks(self):
        for name in ('mtk_intx_mask', 'mtk_intx_unmask'):
            code = body(name)
            self.assertLess(code.index('raw_spin_lock_irqsave(&port->irq_lock'), code.index('readl('))
            self.assertLess(code.index('writel('), code.index('raw_spin_unlock_irqrestore(&port->irq_lock'))
        self.assertIn('~PCIE_INTX_MASK', body('mtk_pcie_enable_msi'))

    def test_irq_unwind(self):
        setup = body('mtk_pcie_setup_irq')
        self.assertLess(setup.index('platform_get_irq('), setup.index('mtk_pcie_init_irq_domains('))
        domain = body('mtk_pcie_init_irq_domains')
        self.assertLess(domain.index('irq_domain_add_linear(intc_node'), domain.index('of_node_put(intc_node)'))
        self.assertLess(domain.index('of_node_put(intc_node)'), domain.index('if (!port->intx_domain)'))
        unwind = body('mtk_pcie_probe').split('pci_host_probe(')[1]
        self.assertLess(unwind.index('mtk_pcie_irq_teardown('), unwind.index('mtk_pcie_power_down('))
