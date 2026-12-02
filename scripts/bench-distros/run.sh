#!/bin/bash
# LuxOS - jedno mereni nainstalovaneho systemu: studeny start VM, cas do plochy (prvni proces desktopu
# uzivatele "bench" videny pres guest agenta, merano od spusteni QEMU), 120 s klidu, measure-guest.sh, vypnuti.
#   scripts/bench-distros/run.sh DIR   -> radek JSON na stdout (desktop_s doplneny)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=$1
export LUXOS_VM_DIR=$DIR
VMCTL="python3 $HERE/../vmctl.py"
DESKTOP='xfwm4|xfdesktop|xfce4-panel|cinnamon|gnome-shell|luxwm|plank|mate-panel|kwin_wayland|plasmashell|luxos-bar'
start=$(date +%s.%N)
"$HERE/vm.sh" "$DIR" disk >"$DIR/qemu.log" 2>&1 &
qpid=$!
trap 'kill $qpid 2>/dev/null || true' EXIT
desktop=""
for _ in $(seq 1 600); do
    if out=$($VMCTL exec "pgrep -u bench -x -l '$DESKTOP' | head -1" 2>/dev/null) && [[ -n $out ]]; then
        desktop=$(awk -v s="$start" -v e="$(date +%s.%N)" 'BEGIN{printf "%.1f", e - s}')
        break
    fi
    sleep 0.5
done
[[ -n $desktop ]] || { echo '{"error": "desktop not seen in 300 s"}'; exit 1; }
sleep 120
$VMCTL put "$HERE/measure-guest.sh" /root/measure-guest.sh >/dev/null
json=$($VMCTL exec "bash /root/measure-guest.sh")
echo "${json%\}}, \"desktop_s\": $desktop, \"desktop_proc\": \"$(echo "$out" | awk '{print $2}')\"}"
$VMCTL exec "systemctl poweroff" >/dev/null 2>&1 || true
for _ in $(seq 1 60); do kill -0 $qpid 2>/dev/null || break; sleep 1; done
kill $qpid 2>/dev/null || true
