#!/bin/bash
# LuxOS - spotreba notebooku v klidu: stejne mereni v relaci X11 (Xfce) i na Waylandu, vysledky se porovnaji.
#   bash power-compare.sh [SEKUND]     vychozi 60, na baterii, se stejnym jasem a stejnymi okny
# Jen cte /sys a /proc, nic nemeni a nic neodesila. Vystup i do ~/luxos-power-RELACE.txt
set -u
secs=${1:-60}
out=$HOME/luxos-power-${XDG_SESSION_TYPE:-x}.txt
r() { cat "$1" 2>/dev/null; }
bat=$(compgen -G '/sys/class/power_supply/BAT*' | head -n1)
microwatts() {
    [[ -n $bat ]] || { echo 0; return; }
    if [[ -r $bat/power_now ]]; then r "$bat/power_now"; else echo $(( $(r "$bat/current_now") * $(r "$bat/voltage_now") / 1000000 )); fi
}
rc6() { r /sys/class/drm/card*/gt/gt0/rc6_residency_ms | head -n1; }
cpu() { awk '/^cpu /{print $2+$3+$4+$7+$8, $5+$6}' /proc/stat; }
procs() { ps -eo pid=,cputimes=,comm= --sort=-cputimes | head -n 400; }
{
    echo "session: ${XDG_SESSION_TYPE:-?} ${XDG_CURRENT_DESKTOP:-?}  kernel $(uname -r)  $(. /etc/os-release; echo "$PRETTY_NAME")"
    echo "battery: $(r "$bat/status") $(r "$bat/capacity") %"
    echo "power profile: $(powerprofilesctl get 2>/dev/null)  saver switch: $(luxos-powersaver status 2>/dev/null)  saver really on: $([[ -e /run/luxos/powersaver ]] && echo yes || echo no)"
    echo "cpu: $(r /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)/$(r /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference)  no_turbo=$(r /sys/devices/system/cpu/intel_pstate/no_turbo) boost=$(r /sys/devices/system/cpu/cpufreq/boost)"
    for b in /sys/class/backlight/*; do echo "backlight: ${b##*/} $(r "$b/brightness")/$(r "$b/max_brightness") bl_power=$(r "$b/bl_power")"; done
    for c in /sys/class/drm/card[0-9]; do
        echo "gpu: ${c##*/} $(r "$c/device/vendor"):$(r "$c/device/device") runtime=$(r "$c/device/power/runtime_status") control=$(r "$c/device/power/control") dpm=$(r "$c/device/power_dpm_force_performance_level")"
    done
    if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then xrandr 2>/dev/null | grep '\*'; else luxwm-msg outputs 2>/dev/null | head -c 900; echo; fi
    for p in /sys/module/i915/parameters/enable_{psr,fbc,dc}; do echo "${p##*/}=$(r "$p")"; done
    read -r b0 i0 < <(cpu); g0=$(rc6); before=$(procs); sum=0; n=0
    while (( n < secs )); do sum=$((sum + $(microwatts))); n=$((n + 1)); sleep 1; done
    read -r b1 i1 < <(cpu); g1=$(rc6)
    awk -v s=$sum -v n=$n 'BEGIN{printf "AVERAGE POWER: %.2f W (%d samples)\n", s/n/1e6, n}'
    awk -v b=$((b1-b0)) -v i=$((i1-i0)) 'BEGIN{printf "cpu busy: %.1f %%\n", 100*b/(b+i)}'
    [[ -n $g0 && -n $g1 ]] && echo "intel gpu asleep (rc6): $(( (g1 - g0) / (secs * 10) )) %"
    echo "busiest programs (cpu seconds):"
    awk 'NR==FNR{a[$1]=$2; next} ($1 in a) && $2>a[$1] {print $2-a[$1], $3}' <(echo "$before") <(procs) | sort -rn | head -8
} | tee "$out"
echo "saved: $out"
