#!/bin/bash
# luxos-wifi-resume: the driver starts again only for a Wi-Fi card that failed in the last wake-up, and such a card
# sleeps without its driver from then on.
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
    rm -f "$sys/drivers/mt7921e/"{unbind,bind} "$tmp/luxos-wifi-restarted"
    touch "$sys/drivers/mt7921e/$address"
    PATH="$tmp/bin:$PATH" LUXOS_SYSFS=$sys LUXOS_RUN=$tmp "$tool" "$phase" suspend >/dev/null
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

# The next sleep after a failed wake-up. The kernel removes and adds the card in the driver's directory, here the test does.
run() {  # run pre|post
    rm -f "$sys/drivers/mt7921e/"{unbind,bind}
    PATH="$tmp/bin:$PATH" LUXOS_SYSFS=$sys LUXOS_RUN=$tmp "$tool" "$1" suspend >/dev/null
}

expect() {  # expect NAME FILE yes|no
    local result=no
    [[ -s $sys/drivers/mt7921e/$2 ]] && result=yes
    [[ $result == "$3" ]] || { echo "FAIL $1"; exit 1; }
    echo "ok   $1"
}

rm -f "$tmp/luxos-wifi-restarted"
printf '%s\n' "$asleep" "$failed" "$awake" >"$tmp/messages"
run post
printf '%s\n' "$asleep" "$awake" >"$tmp/messages"
for round in 2 3; do
    run pre
    expect "sleep $round: driver stopped before it" unbind yes
    expect "sleep $round: driver not started before it" bind no
    rm "$sys/drivers/mt7921e/$address"
    mv "$sys/class/net/wlp4s0" "$tmp/wlp4s0"
    run post
    expect "sleep $round: driver started after it" bind yes
    expect "sleep $round: driver not stopped after it" unbind no
    touch "$sys/drivers/mt7921e/$address"
    mv "$tmp/wlp4s0" "$sys/class/net/wlp4s0"
done
