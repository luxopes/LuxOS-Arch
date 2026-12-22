#!/bin/bash
# luxos-wifi-resume: the driver starts again only for a Wi-Fi card that failed in the last wake-up.
set -euo pipefail
tool=$(realpath "$(dirname "$0")/../files/wifi/luxos-wifi-resume")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

sys=$tmp/sys
address=0000:04:00.0
mkdir -p "$tmp/bin" "$sys/devices/$address" "$sys/drivers/mt7921e" "$sys/class/net/wlp4s0/phy80211" "$sys/class/net/lo"
ln -s "$sys/drivers/mt7921e" "$sys/devices/$address/driver"
ln -s "$sys/devices/$address" "$sys/class/net/wlp4s0/device"
printf '#!/bin/sh\ncat "%s/messages"\n' "$tmp" >"$tmp/bin/dmesg"
chmod +x "$tmp/bin/dmesg"

asleep="[1.0] PM: suspend entry (deep)"
failed="[2.0] mt7921e $address: PM: failed to resume async: error -110"
awake="[3.0] PM: suspend exit"

check() {  # check NAME yes|no pre|post MESSAGE...
    local name=$1 expected=$2 phase=$3 result=no
    shift 3
    printf '%s\n' "$@" >"$tmp/messages"
    rm -f "$sys/drivers/mt7921e/"{unbind,bind}
    PATH="$tmp/bin:$PATH" LUXOS_SYSFS=$sys "$tool" "$phase" suspend >/dev/null
    if [[ $(cat "$sys/drivers/mt7921e/"{unbind,bind} 2>/dev/null) == "$address"$'\n'"$address" ]]; then
        result=yes
    fi
    [[ $result == "$expected" ]] || { echo "FAIL $name"; exit 1; }
    echo "ok   $name"
}

check "failed wake-up" yes post "$asleep" "$failed" "$awake"
check "failed wake-up from hibernation" yes post "[1.0] PM: hibernation: hibernation entry" "$failed"
check "good wake-up" no post "$asleep" "$awake"
check "good wake-up after an older failed one" no post "$asleep" "$failed" "$awake" "$asleep" "$awake"
check "another device failed" no post "$asleep" "[2.0] nvme 0000:01:00.0: PM: failed to resume async: error -110"
check "going to sleep" no pre "$asleep" "$failed"
