#!/bin/bash
# Called on a clean Linux tree for PROFILE=openwrt. Use the same driver
# and kobject exports as OpenWrt v25.12.7. Cache downloads outside Linux.
set -euo pipefail
cache=${1:?cache directory}
base=https://raw.githubusercontent.com/openwrt/openwrt/9b2171e9c4934faed2e074f9075c26686b55b505
mkdir -p "$cache"
fetch() {
    local file="$cache/${1##*/}"
    if [ ! -f "$file" ]; then
        curl --fail --silent --show-error --location --retry 3 "$base/$1" -o "$file.part"
        echo "$2  $file.part" | sha256sum -c -
        mv "$file.part" "$file"
    fi
    echo "$2  $file" | sha256sum -c -
}
src=package/kernel/gpio-button-hotplug/src
patches=target/linux/generic/hack-6.12
fetch "$src/gpio-button-hotplug.c" ed79ecbe4e62d5a25605c51bf44c3892c385b0b0c072a4c08e2a3c0c0db944e6
fetch "$src/Makefile" 75604ed491f12ab9eaef43d764db98ea40341777b0adf0fb726db48beeef3c28
fetch "$patches/910-kobject_uevent.patch" d67145c105bc43ca66c723b04ca46014c5f9862e992317a021b4faa0b1659043
fetch "$patches/911-kobject_add_broadcast_uevent.patch" 0e4d840d4ba5255abdde3df7516e84421f6bfdc626897d69f88597a93e20ded4
patch --batch --forward --fuzz=0 -p1 < "$cache/910-kobject_uevent.patch"
patch --batch --forward --fuzz=0 -p1 < "$cache/911-kobject_add_broadcast_uevent.patch"
mkdir -p gpio-button-hotplug
cp "$cache"/{Makefile,gpio-button-hotplug.c} gpio-button-hotplug/
