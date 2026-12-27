#!/bin/bash
# Build the wireless stack against the exact kernel that will load it.
set -euo pipefail
export ARCH=${ARCH:-arm64} CROSS_COMPILE=${CROSS_COMPILE-}
target=$(realpath "${1:?Linux build directory}")
cd "${2:?Wi-Fi work directory}"
bp=$PWD/bp
mt=$PWD/mt76
jobs=${JOBS:-$(nproc)}
test -s "$target/.config" && test -s "$target/Module.symvers"
if grep -Eq '^CONFIG_(MAC80211|CFG80211|MT7915E|MT76_CORE)=' "$target/.config"; then
    echo 'Disable in-tree mac80211 and cfg80211 in the base kernel first.' >&2
    exit 1
fi
for cfg in CFG80211_HEADERS RELAY WIRELESS CRYPTO_LIB_ARC4 NET_MEDIATEK_SOC_WED; do
    grep -qx "CONFIG_$cfg=y" "$target/.config"
done

backport() {
    make -C "$bp" -j"$jobs" KLIB_BUILD="$target" KLIB="$PWD/target" KERNEL_SUBLEVEL=122 \
        MODPROBE=true KBUILD_LDFLAGS_MODULE_PREREQ= EXTRA_CFLAGS="-I$bp/include" "$@"
}
{
    printf 'CPTCFG_%s=m\n' CFG80211 MAC80211
    printf 'CPTCFG_%s=y\n' WLAN CFG80211_CERTIFICATION_ONUS CFG80211_REQUIRE_SIGNED_REGDB \
        CFG80211_USE_KERNEL_REGDB_KEYS MAC80211_RC_MINSTREL MAC80211_RC_MINSTREL_HT \
        MAC80211_RC_MINSTREL_VHT MAC80211_RC_DEFAULT_MINSTREL MAC80211_MESH MAC80211_LEDS \
        WLAN_VENDOR_MEDIATEK WL_MEDIATEK
} > "$bp/.config"
backport allnoconfig
for cfg in CFG80211_REQUIRE_SIGNED_REGDB CFG80211_USE_KERNEL_REGDB_KEYS MAC80211_MESH; do
    grep -x "CPTCFG_$cfg=y" "$bp/.config"
done
for cfg in CFG80211 MAC80211; do
    grep -x "CPTCFG_$cfg=m" "$bp/.config"
done
backport modules CPTCFG_CFG80211_EXTRA_REGDB_KEYDIR=
test -s "$bp/Module.symvers"

# Mirror the staging headers in mac80211 Build/InstallDev.
st=$PWD/headers
mkdir -p "$st"/{mac80211,backport}
cp -a "$bp"/include/. "$st/mac80211/"
cp -a "$bp"/net/mac80211/*.h "$st/mac80211/"
cp -a "$bp"/backport-include/. "$st/backport/"
rm -f "$st/backport/linux/module.h"
inc="-I$mt -I$st/backport/uapi -I$st/backport -I$st/mac80211/uapi -I$st/mac80211"
inc="$inc -include backport/autoconf.h -include backport/backport.h -DCONFIG_MAC80211_MESH"
make -C "$target" -j"$jobs" M="$mt" KBUILD_EXTRA_SYMBOLS="$bp/Module.symvers" \
    CONFIG_MT76_CONNAC_LIB=m CONFIG_MT7915E=m NOSTDINC_FLAGS="$inc" modules
