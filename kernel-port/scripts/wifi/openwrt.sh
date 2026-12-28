# Use only the tagged files, even if the user's OpenWrt checkout has local edits.
repo=${OPENWRT_TREE:-/owrt}
rev=9b2171e9c4934faed2e074f9075c26686b55b505
owrt_git() { git -c safe.directory="$repo" -C "$repo" "$@"; }
test "$(owrt_git rev-parse 'v25.12.7^{commit}')" = "$rev" || {
    echo 'Expected OpenWrt v25.12.7 in OPENWRT_TREE' >&2
    exit 1
}
