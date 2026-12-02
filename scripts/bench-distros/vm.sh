#!/bin/bash
# LuxOS - srovnani distribuci: stejny virtualni pocitac pro vsechny (UEFI, 4 vCPU, 4 GB RAM, virtio disk 40 GB,
# standardni VGA, sit NAT, guest agent na sockety ve slozce stroje). Bez okna (VNC jen na localhost).
#   scripts/bench-distros/vm.sh DIR install ISO [QEMU_ARGS...]   boot z ISO (prazdny disk se vytvori)
#   scripts/bench-distros/vm.sh DIR disk [QEMU_ARGS...]          boot z nainstalovaneho disku
# DIR obsahuje disk.qcow2, vars.fd, qga.sock, qmp.sock, serial.log. VNC_DISPLAY (vychozi 9) = 127.0.0.1:59xx.
set -euo pipefail
DIR=$1 MODE=$2
shift 2
mkdir -p "$DIR"
[[ -f $DIR/disk.qcow2 ]] || qemu-img create -q -f qcow2 "$DIR/disk.qcow2" 40G
[[ -f $DIR/vars.fd ]] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$DIR/vars.fd"
rm -f "$DIR/qga.sock" "$DIR/qmp.sock"
args=(-name "bench-$(basename "$DIR")" -enable-kvm -machine q35 -cpu host -smp 4 -m 4096
      -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd
      -drive if=pflash,format=raw,file="$DIR/vars.fd"
      -drive file="$DIR/disk.qcow2",if=none,id=hd0,discard=unmap -device virtio-blk-pci,drive=hd0,bootindex=1
      -vga std -display none -vnc "127.0.0.1:${VNC_DISPLAY:-9}"
      -netdev user,id=n0 -device virtio-net-pci,netdev=n0,romfile=
      -device qemu-xhci -device usb-tablet
      -chardev socket,path="$DIR/qga.sock",server=on,wait=off,id=qga0
      -device virtio-serial -device virtserialport,chardev=qga0,name=org.qemu.guest_agent.0
      -qmp unix:"$DIR/qmp.sock",server=on,wait=off
      -serial file:"$DIR/serial.log")
if [[ $MODE == install ]]; then
    ISO=$1
    shift
    # s -kernel (instalator s vlastnimi parametry jadra) si bootindex 0 bere primy start jadra
    cd_boot=,bootindex=0
    [[ " $* " == *" -kernel "* ]] && cd_boot=
    args+=(-drive file="$ISO",format=raw,if=none,id=cd0,readonly=on -device ide-cd,drive=cd0$cd_boot)
fi
exec qemu-system-x86_64 "${args[@]}" "$@"
