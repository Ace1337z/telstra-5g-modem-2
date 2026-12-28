#!/bin/sh
# The generic service runs again on interface changes and resets RPS.
# Keep OpenWrt's global user choice. Reapply the board AP masks only
# in the default configuration, after the generic reset.
mode=$1
flows=$(uci -q get 'network.@globals[0].steering_flows')
case "$flows" in ''|*[!0-9]*|0) set -- ;; *) set -- -l "$flows" ;; esac
/usr/libexec/network/packet-steering.uc "$@" "$mode" || exit $?
[ "$mode" != 0 ] || /usr/sbin/telstra-tune aps
