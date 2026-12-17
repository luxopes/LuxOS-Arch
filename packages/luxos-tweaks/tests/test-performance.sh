#!/bin/bash
# LuxOS - Vykon bez platform_profile (luxos-performance-helper, #5) bez roota: falesny koren se sysfs
# procesoru a pravidlo polkitu pro jeho jednotku.
#   bash packages/luxos-tweaks/tests/test-performance.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
H=$HERE/../files/power/luxos-performance-helper
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
FAIL=0
ok() { if "$@"; then echo "ok    $DESC"; else echo "FAIL  $DESC"; FAIL=$((FAIL + 1)); fi; }
run() { LUXOS_SYSROOT=$T/root bash "$H" "$1"; }
cpu=$T/root/sys/devices/system/cpu/cpufreq
gov() { cat "$cpu/policy$1/scaling_governor"; }

fresh() {  # fresh NABIDKA REGULATOR [EPP]: dve skupiny jader jako N4020 (acpi-cpufreq nebo intel_pstate)
    rm -rf "$T/root"; mkdir -p "$T/root/run"
    local n
    for n in 0 1; do
        mkdir -p "$cpu/policy$n"
        printf '%s\n' "$1" >"$cpu/policy$n/scaling_available_governors"
        printf '%s\n' "$2" >"$cpu/policy$n/scaling_governor"
        if [[ -n ${3:-} ]]; then
            printf 'default performance balance_performance balance_power power\n' \
                >"$cpu/policy$n/energy_performance_available_preferences"
            printf '%s\n' "$3" >"$cpu/policy$n/energy_performance_preference"
        fi
    done
}

echo "## acpi-cpufreq se schedutil"
fresh "conservative ondemand userspace powersave performance schedutil" schedutil
run on
DESC="zapnuti: regulator performance na vsech jadrech"; ok test "$(gov 0) $(gov 1)" = "performance performance"
DESC="zapnuti: priznak pro Nastaveni"; ok test -f "$T/root/run/luxos/performance"
run on
DESC="druhe zapnuti neprepise ulozeny puvodni stav"; ok test "$(grep -c . "$T/root/run/luxos/performance.saved")" = 2
run off
DESC="vypnuti: puvodni schedutil zpet"; ok test "$(gov 0) $(gov 1)" = "schedutil schedutil"
DESC="vypnuti: priznak a zaznam smazany"; ok test ! -e "$T/root/run/luxos/performance" -a ! -e "$T/root/run/luxos/performance.saved"
run off
DESC="vypnuti bez zapnuti nic nerozbije"; ok test "$(gov 0)" = schedutil

echo "## intel_pstate bez HWP (powersave/performance)"
fresh "performance powersave" powersave
run on
DESC="intel_pstate: performance"; ok test "$(gov 1)" = performance
run off
DESC="intel_pstate: zpet powersave"; ok test "$(gov 1)" = powersave

echo "## bez regulatoru performance, jen EPP"
fresh "powersave" powersave balance_power
run on
DESC="EPP performance"; ok test "$(cat "$cpu/policy0/energy_performance_preference")" = performance
run off
DESC="EPP zpet balance_power"; ok test "$(cat "$cpu/policy0/energy_performance_preference")" = balance_power

echo "## Sporic baterie ma prednost"
fresh "powersave performance schedutil" schedutil
mkdir -p "$T/root/run/luxos"; : >"$T/root/run/luxos/powersaver"
DESC="se Sporicem zapnuti selze"; ok bash -c "! LUXOS_SYSROOT='$T/root' bash '$H' on"
DESC="se Sporicem regulator beze zmeny"; ok test "$(gov 0)" = schedutil

echo "## pravidlo polkitu"
DESC="polkit: jen jednotky Sporice a Vykonu, jen start/stop, jen aktivni mistni relace"
ok node "$HERE/test-performance-rules.js"

DESC="jednotka se Sporicem koliduje"; ok grep -qx "Conflicts=luxos-powersaver.service" "$HERE/../files/power/luxos-performance.service"
((FAIL == 0)) && echo "ALL OK" || echo "$FAIL FAILED"
exit $((FAIL > 0))
