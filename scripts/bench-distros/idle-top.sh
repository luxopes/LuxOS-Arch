#!/bin/bash
# LuxOS - kdo v klidu bere procesor: CPU cas (utime+stime) kazdeho procesu a vlakna jadra za 60 s, nejvetsi nahore.
#   (spousti se v hostu pres guest agenta; vystup: ms CPU za minutu, PID, nazev)
export LC_ALL=C
snap() {
    for d in /proc/[0-9]*; do
        read -r line < "$d/stat" 2>/dev/null || continue
        rest=${line##*) }
        set -- $rest
        name=${line#*(}; name=${name%%)*}
        echo "${d#/proc/} $name $(( ${12} + ${13} ))"
    done
}
snap > /tmp/idle1
sleep 60
snap > /tmp/idle2
tick=$(getconf CLK_TCK)
awk -v t="$tick" 'NR == FNR {a[$1] = $3; n[$1] = $2; next}
    ($1 in a) {d = $3 - a[$1]; if (d > 0) printf "%6d ms  %6s  %s\n", d * 1000 / t, $1, $2}' /tmp/idle1 /tmp/idle2 | sort -rn | head -15
