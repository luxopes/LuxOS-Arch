#!/bin/bash
# LuxOS - mereni uvnitr nainstalovaneho systemu (spousti se pres guest agenta jako root, po 2 min klidu).
# Vypise JSON: pamet (MemTotal - MemAvailable, jako "used" v free bez cache), swap/zram, disk, procesy,
# vytizeni CPU za 60 s klidu, systemd-analyze. Stejny skript pro vsechny distribuce.
set -u
export LC_ALL=C
mem() { awk -v k="$1:" '$1 == k {print $2 * 1024}' /proc/meminfo; }
total=$(mem MemTotal) avail=$(mem MemAvailable)
swap_used=$(( $(mem SwapTotal) - $(mem SwapFree) ))
read -r _ u1 n1 s1 i1 w1 q1 sq1 st1 _ < /proc/stat
sleep 60
read -r _ u2 n2 s2 i2 w2 q2 sq2 st2 _ < /proc/stat
busy=$(( (u2+n2+s2+q2+sq2+st2) - (u1+n1+s1+q1+sq1+st1) ))
all=$(( busy + (i2+w2) - (i1+w1) ))
root_used=$(df -B1 --output=used / | tail -1 | tr -d ' ')
boot_used=0
for b in /boot /boot/efi /efi; do
    if mountpoint -q "$b"; then boot_used=$(( boot_used + $(df -B1 --output=used "$b" | tail -1 | tr -d ' ') )); fi
done
fs=$(findmnt -no FSTYPE /)
# swap jako soubor na / (Mint/Ubuntu /swapfile) - do velikosti systemu se nepocita, vypise se zvlast
swapfile=$(awk 'NR > 1 && $2 == "file" {s += $3 * 1024} END {print s + 0}' /proc/swaps)
procs=$(ps -e --no-headers | wc -l)
analyze=$(systemd-analyze time 2>/dev/null | head -1 | sed 's/"/\\"/g')
. /etc/os-release
printf '{"os": "%s", "kernel": "%s", "mem_used": %s, "mem_total": %s, "swap_used": %s, "cpu_idle_busy_pct": %s, ' \
    "${PRETTY_NAME:-$NAME}" "$(uname -r)" "$((total - avail))" "$total" "$swap_used" "$(awk -v b=$busy -v a=$all 'BEGIN{printf "%.2f", 100*b/a}')"
printf '"root_used": %s, "swapfile": %s, "boot_used": %s, "fs": "%s", "processes": %s, "systemd_analyze": "%s"}\n' \
    "$root_used" "$swapfile" "$boot_used" "$fs" "$procs" "$analyze"
