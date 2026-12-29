"""Run the real radio selection and module argument construction offline."""
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
WIFI = (HERE / 'files/usr/sbin/telstra-wifi').read_text()
# Emulate the UCI helpers, including nested config_foreach callbacks.
FUNCTIONS = r"""
config_load() { [ "$1" = wireless ]; }
config_get() { eval "$1=\${${2}_${3}:-${4:-}}"; }
config_get_bool() { config_get "$@"; }
config_foreach() {
    local fn=$1 kind=$2 sec
    shift 2
    case "$kind" in
        wifi-device) for sec in r2 r5; do "$fn" "$sec" "$@"; done ;;
        wifi-iface) for sec in child uplink guest; do "$fn" "$sec" "$@"; done ;;
    esac
}
"""


class StationWidth(unittest.TestCase):
    def test_driver_options(self):
        start = WIFI.index('use_sta_he80()')
        end = WIFI.index('\nwed=0', start)
        loop = WIFI[WIFI.index('for m in mt76 '):WIFI.index('log "radios:')]
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder/'functions.sh').write_text(FUNCTIONS)
            driver = folder/'mt7915e.ko'
            script = """
K=.
log() { :; }
insmod() { echo "$*"; }
wed=1
r5_band=5g r5_htmode=HE80 r2_band=2g r2_htmode=HE80 r2_sta_he80=1
child_mode=ap child_device=r5 uplink_mode=sta uplink_device=r5
guest_mode=ap guest_device=r2
for setting in "$@"; do export "$setting"; done
""" + WIFI[start:end].replace('/lib/functions.sh', './functions.sh') + '\n' + loop.replace('/proc/modules', '/dev/null')

            def check(want, *options):
                with self.subTest(options=options):
                    result = subprocess.check_output(['sh', '-ec', script, 'test', *options],
                                                     cwd=work, text=True)
                    self.assertEqual(result.splitlines(), [
                        './mt76.ko', './mt76-connac-lib.ko',
                        './mt7915e.ko wed_enable=1' + (' sta_he80=1' if want else '')])

            driver.write_bytes(b'ELF\0parmtype=wed_enable:bool\0')
            enable = 'r5_sta_he80=1'
            check(False, enable)
            driver.write_bytes(b'ELF\0parmtype=sta_he80:bool\0')
            check(False)
            check(True, enable)
            check(True, enable, 'r5_htmode=VHT80')
            for setting in ('r5_htmode=HE160', 'r5_htmode=VHT160', 'r5_htmode=HE40',
                            'child_disabled=1', 'uplink_disabled=1', 'r5_disabled=1',
                            'child_mode=mesh', 'child_device=r2', 'uplink_device=r2'):
                check(False, enable, setting)
