#!/bin/bash
# LuxOS installer - jine systemy v nabidce systemd-boot (setup-chroot.sh other_systems_entries) a LuxOS
# na prvnim miste BootOrder (luxos-install uefi_luxos_first). Bez roota, bez EFI promennych.
#
#   packages/luxos-installer/tests/test-boot-entries.sh   (vypis ok/FAIL, navratovy kod = pocet chyb)
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
FILES=$(cd "$HERE/../files" && pwd)
OUT=$(mktemp -d "${TMPDIR:-/tmp}/luxos-boot-test.XXXXXX")
trap 'rm -rf "$OUT"' EXIT
NPASS=0 NFAIL=0
ok()  { NPASS=$((NPASS + 1)); printf 'ok    %s\n' "$1"; }
bad() { NFAIL=$((NFAIL + 1)); printf 'FAIL  %s\n' "$1"; [[ -n ${2-} ]] && printf '      %s\n' "$2"; return 0; }
expect() { local d=$1; shift; if "$@"; then ok "$d"; else bad "$d"; fi; }

sed -n '/^other_systems_entries() {/,/^}/p' "$FILES/setup-chroot.sh" >"$OUT/entries.sh"
sed -n '/^uefi_luxos_first() {/,/^}/p' "$FILES/luxos-install" >"$OUT/order.sh"
sed -n '/^loader_conf() {/,/^}/p' "$FILES/setup-chroot.sh" >"$OUT/loader.sh"
[[ -s $OUT/entries.sh && -s $OUT/order.sh && -s $OUT/loader.sh ]] || { echo "extrakce selhala"; exit 1; }

echo "## Jine systemy na sdilenem ESP"
E=$OUT/esp
mkdir -p "$E"/EFI/{debian,ubuntu,BOOT,Microsoft/Boot,systemd,LuxOS/abc,Kali,empty,fedora} "$E/loader/entries"
touch "$E"/EFI/debian/{shimx64.efi,grubx64.efi} "$E/EFI/ubuntu/grubx64.efi" "$E/EFI/BOOT/grubx64.efi" \
      "$E/EFI/Microsoft/Boot/bootmgfw.efi" "$E/EFI/systemd/systemd-bootx64.efi" "$E/EFI/Kali/GRUBX64.EFI" \
      "$E/EFI/fedora/shimx64.efi"
printf 'title   LuxOS\nlinux   /EFI/LuxOS/abc/vmlinuz-linux-luxos\n' >"$E/loader/entries/luxos-abc.conf"
# Fedora uz v nabidce (rucne psana polozka): nesmi vzniknout druha
printf 'title Moje Fedora\nefi /EFI/fedora/shimx64.efi\n' >"$E/loader/entries/fedora.conf"
n=$(bash -c ". '$OUT/entries.sh'; other_systems_entries '$E'")
expect "pocet systemu v nabidce (Debian, Ubuntu, Kali, Fedora)" test "$n" = 4
expect "Debian se shim (prednost pred grubx64)" grep -qx 'efi     /EFI/debian/shimx64.efi' "$E/loader/entries/other-debian.conf"
expect "Debian: nazev" grep -qx 'title   Debian' "$E/loader/entries/other-debian.conf"
expect "Ubuntu jen s grubx64" grep -qx 'efi     /EFI/ubuntu/grubx64.efi' "$E/loader/entries/other-ubuntu.conf"
expect "Kali: velka pismena souboru, nazev" bash -c "grep -qx 'efi     /EFI/Kali/GRUBX64.EFI' '$E/loader/entries/other-kali.conf' && grep -qx 'title   Kali Linux' '$E/loader/entries/other-kali.conf'"
expect "Fedora: rucni polozka zustala jedina" bash -c "[[ ! -e '$E/loader/entries/other-fedora.conf' ]] && grep -q 'Moje Fedora' '$E/loader/entries/fedora.conf'"
expect "BOOT, Microsoft, systemd, LuxOS ani prazdny adresar bez polozky" \
    bash -c "! ls '$E/loader/entries' | grep -qiE 'other-(boot|microsoft|systemd|luxos|empty)'"
expect "LuxOS polozka beze zmeny" grep -qx 'title   LuxOS' "$E/loader/entries/luxos-abc.conf"
expect "bez sort-key (LuxOS zustava v nabidce prvni)" bash -c "! grep -q sort-key '$E'/loader/entries/other-*.conf"
printf 'title   Debian vlastni\nefi     /EFI/debian/shimx64.efi\n' >"$E/loader/entries/other-debian.conf"
n=$(bash -c ". '$OUT/entries.sh'; other_systems_entries '$E'")
expect "druhe spusteni: nic se neprepise ani nezdvoji" bash -c "[[ $n == 4 ]] && grep -q 'Debian vlastni' '$E/loader/entries/other-debian.conf' && [[ \$(ls '$E/loader/entries' | wc -l) == 5 ]]"
E2=$OUT/esp2; mkdir -p "$E2/EFI/BOOT" "$E2/EFI/Microsoft/Boot"
n=$(bash -c ". '$OUT/entries.sh'; other_systems_entries '$E2'")
expect "jen Windows: zadna polozka (systemd-boot ho najde sam)" bash -c "[[ $n == 0 ]] && [[ -z \$(ls '$E2/loader/entries') ]]"

echo "## loader.conf: novy, cizi a po drivejsi instalaci LuxOS"
lc() { bash -c ". '$OUT/loader.sh'; loader_conf '$1' '$2' 3"; }
mkdir -p "$OUT/lc1/loader" "$OUT/lc2/loader" "$OUT/lc3/loader"
lc "$OUT/lc1" luxos-new.conf
expect "bez loader.conf: novy s polozkou LuxOS" bash -c "grep -qx 'default luxos-new.conf' '$OUT/lc1/loader/loader.conf' && grep -qx 'timeout 3' '$OUT/lc1/loader/loader.conf'"
printf 'default luxos-old.conf\ntimeout 5\n' >"$OUT/lc2/loader/loader.conf"
lc "$OUT/lc2" luxos-new.conf
expect "preinstalace: default na novou instalaci, zbytek beze zmeny" bash -c "[[ \$(cat '$OUT/lc2/loader/loader.conf') == \$'default luxos-new.conf\ntimeout 5' ]]"
printf 'default arch.conf\ntimeout 0\n' >"$OUT/lc3/loader/loader.conf"
lc "$OUT/lc3" luxos-new.conf
expect "cizi systemd-boot: loader.conf beze zmeny" bash -c "[[ \$(cat '$OUT/lc3/loader/loader.conf') == \$'default arch.conf\ntimeout 0' ]]"

echo "## DISK_MODE=manual: root= z rucne pripojeneho korene"
sed -n '/^manual_cmdline_luks() {/,/^}/p; /^manual_rootspec() {/,/^}/p' "$FILES/luxos-install" >"$OUT/manual.sh"
mr() {  # mr "VOLBY findmnt" [MANUAL_LUKS] -> rootspec (stejne volby shellu jako instalator)
    bash -c "set -Eeuo pipefail; . '$OUT/manual.sh'; findmnt() { echo '$1'; }; TARGET=/mnt MANUAL_LUKS='${2-}'
             r=\$(manual_rootspec abcd-1234); echo \"\$r\""
}
expect "ext4 bez subvolume: instalace pokracuje, bez rootflags" test "$(mr rw,relatime)" = "root=UUID=abcd-1234"
expect "btrfs se subvolume" test "$(mr rw,noatime,compress=zstd:1,subvolid=256,subvol=/@)" = "root=UUID=abcd-1234 rootflags=subvol=/@"
expect "s LUKS" test "$(mr rw,relatime 'uuid1=cr')" = "rd.luks.name=uuid1=cr root=UUID=abcd-1234"

echo "## LuxOS na prvni misto BootOrder"
order_case() {  # order_case NAZEV PARTUUID < vystup efibootmgr -v ; zapise prikazy do $OUT/NAZEV
    local name=$1 pu=$2
    cat >"$OUT/$name.in"
    (
        . "$OUT/order.sh"
        efibootmgr() { if [[ $1 == -v ]]; then cat "$OUT/$name.in"; else echo "efibootmgr $*" >>"$OUT/$name.cmds"; fi; }
        lsblk() { echo "$pu"; }
        run() { "$@"; }
        info() { echo "info $*" >>"$OUT/$name.cmds"; }
        T() { printf -- "$@"; }
        uefi_luxos_first /dev/nvme0n1p1
    )
    touch "$OUT/$name.cmds"
}
GAB='BootCurrent: 0000
Timeout: 0 seconds
BootOrder: 0000,0002,2001,0003,2002,2003
Boot0000* Linpus lite	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x1e8000)/File(\EFI\Boot\grubx64.efi)RC
Boot0002* debian	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x1e8000)/File(\EFI\debian\shimx64.efi)
Boot0003* LuxOS	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x1e8000)/File(\EFI\systemd\systemd-bootx64.efi)
Boot2001* EFI USB Device	RC
Boot2002* EFI DVD/CDROM	RC
Boot2003* EFI Network	RC'
order_case gab aa636640-a04e-4c1d-b408-c25880321fe8 <<<"$GAB"
expect "Acer jako u uzivatele: LuxOS dopredu, zbytek ve stejnem poradi" grep -qx 'efibootmgr -q -o 0003,0000,0002,2001,2002,2003' "$OUT/gab.cmds"
order_case first aa636640-a04e-4c1d-b408-c25880321fe8 <<<"${GAB/BootOrder: 0000,0002,2001,0003,2002,2003/BootOrder: 0003,0000,0002}"
expect "uz prvni: poradi beze zmeny, jen BootNext" bash -c "! grep -q -- ' -o ' '$OUT/first.cmds' && grep -qx 'efibootmgr -q -n 0003' '$OUT/first.cmds'"
expect "Acer: BootNext na LuxOS (prvni start urcite LuxOS, i kdyz firmware poradi zmeni)" grep -qx 'efibootmgr -q -n 0003' "$OUT/gab.cmds"
order_case none aa636640-a04e-4c1d-b408-c25880321fe8 <<<"$(grep -v '^Boot0003' <<<"$GAB")"
expect "bez polozky LuxOS: beze zmeny" test ! -s "$OUT/none.cmds"
order_case otherdisk 11111111-2222-3333-4444-555555555555 <<<"$GAB"
expect "systemd-boot na jinem ESP se nebere" test ! -s "$OUT/otherdisk.cmds"
order_case nolabel aa636640-a04e-4c1d-b408-c25880321fe8 <<<"${GAB/Boot0003\* LuxOS/Boot0003* Linux Boot Manager}"
expect "systemd-boot na nasem ESP i bez nazvu LuxOS" grep -qx 'efibootmgr -q -o 0003,0000,0002,2001,2002,2003' "$OUT/nolabel.cmds"
order_case shim aa636640-a04e-4c1d-b408-c25880321fe8 <<<"${GAB/File(\\EFI\\systemd\\systemd-bootx64.efi)/File(\\EFI\\LuxOS\\shimx64.efi)}"
expect "Secure Boot: polozka LuxOS -> shim (EFI/LuxOS/shimx64.efi) taky dopredu" grep -qx 'efibootmgr -q -o 0003,0000,0002,2001,2002,2003' "$OUT/shim.cmds"
order_case othershim aa636640-a04e-4c1d-b408-c25880321fe8 <<<"$(grep -v '^Boot0003' <<<"$GAB")"
expect "shim jine distribuce (debian) se za LuxOS nepovazuje" test ! -s "$OUT/othershim.cmds"
# Sdileny ESP po LuxOS 1.0.x (Acer majitele): stara prima polozka LuxOS 0000 je ve vypisu pred polozkou
# shim 0003 - s LUXOS_LOADER = shim se musi vybrat shim (jinak se MokManager pri prvnim startu neukaze)
ACER='BootCurrent: 0000
Timeout: 0 seconds
BootOrder: 0002,0000,2001,0003,2002,2003
Boot0000* LuxOS	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x200000)/\EFI\systemd\systemd-bootx64.efi
Boot0002* Linpus lite	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x200000)/\EFI\Boot\grubx64.efi RC
Boot0003* LuxOS	HD(1,GPT,aa636640-a04e-4c1d-b408-c25880321fe8,0x800,0x200000)/\EFI\LuxOS\shimx64.efi
Boot0004* Windows Boot Manager	HD(1,GPT,cccc-3333,0x800,0x32000)/\EFI\Microsoft\Boot\bootmgfw.efi
Boot2001* EFI USB Device	RC
Boot2002* EFI DVD/CDROM	RC
Boot2003* EFI Network	RC'
LUXOS_LOADER='\EFI\LuxOS\shimx64.efi' order_case acershim aa636640-a04e-4c1d-b408-c25880321fe8 <<<"$ACER"
expect "Secure Boot na sdilenem ESP (Acer): shim 0003 prvni a BootNext, ne stara prima polozka 0000" \
    bash -c "grep -qx 'efibootmgr -q -o 0003,0002,0000,2001,2002,2003' '$OUT/acershim.cmds' && grep -qx 'efibootmgr -q -n 0003' '$OUT/acershim.cmds'"
LUXOS_LOADER='\EFI\systemd\systemd-bootx64.efi' order_case acerdirect aa636640-a04e-4c1d-b408-c25880321fe8 <<<"$ACER"
expect "bez Secure Boot (LUXOS_LOADER = systemd-boot): prima polozka 0000" grep -qx 'efibootmgr -q -o 0000,0002,2001,0003,2002,2003' "$OUT/acerdirect.cmds"
order_case noefi "" <<<""
expect "bez EFI promennych: nic" test ! -s "$OUT/noefi.cmds"

echo "## Secure Boot: zapis klice pripraveny instalatorem (secureboot_stage)"
sed -n '/^secureboot_stage() {/,/^}/p' "$FILES/luxos-install" >"$OUT/sbstage.sh"
stage_case() {  # stage_case NAZEV SECUREBOOT_ENROLL SECUREBOOT SETUPMODE [bez-shim] -> $OUT/NAZEV.cmds, .out
    local name=$1 mode=$2 sbv=$3 setup=$4 noshim=${5-}
    local tg=$OUT/$name.target vars=$OUT/$name.vars g=8be4df61-93ca-11d2-aa0d-00e098032b8c
    mkdir -p "$tg/usr/bin" "$tg/boot/EFI/LuxOS" "$tg/var/lib/luxos-secureboot" "$vars"
    printf '#!/bin/sh\n' >"$tg/usr/bin/luxos-secureboot"; chmod +x "$tg/usr/bin/luxos-secureboot"
    [[ -n $noshim ]] || touch "$tg/boot/EFI/LuxOS/shimx64.efi"
    printf "\x07\x00\x00\x00\x$sbv" >"$vars/SecureBoot-$g"
    printf "\x07\x00\x00\x00\x$setup" >"$vars/SetupMode-$g"
    : >"$OUT/$name.cmds"
    (
        . "$OUT/sbstage.sh"
        TARGET=$tg BOOTMODE=uefi BOOTLOADER=auto SECUREBOOT_ENROLL=$mode LOG=/dev/null LUXOS_EFIVARS=$vars esp_mount=/boot
        arch-chroot() { echo "arch-chroot $*" >>"$OUT/$name.cmds"; echo 12345678 >"$tg/var/lib/luxos-secureboot/enroll-pin"; }
        info() { echo "info $*" >>"$OUT/$name.cmds"; }
        progress() { echo "progress $*" >>"$OUT/$name.cmds"; }
        T() { local f=$1; shift; printf -- "$f" "$@"; }
        secureboot_stage
    )
}
stage_case off auto 00 00
expect "auto + Secure Boot vypnuty: luxos-secureboot enroll v nainstalovanem systemu" grep -qx "arch-chroot $OUT/off.target luxos-secureboot enroll" "$OUT/off.cmds"
expect "... heslo v upozorneni na konci instalace (@@NOTICE)" grep -q '^progress NOTICE Secure Boot: .*password 12345678' "$OUT/off.cmds"
stage_case on auto 01 00
expect "auto + Secure Boot zapnuty (klic uz zapsany): nic" test ! -s "$OUT/on.cmds"
stage_case setup auto 00 01
expect "auto + Setup Mode (firmware bez klicu): nic" test ! -s "$OUT/setup.cmds"
stage_case no no 00 00
expect "SECUREBOOT_ENROLL=no: nic" test ! -s "$OUT/no.cmds"
stage_case yes yes 01 00
expect "SECUREBOOT_ENROLL=yes: vzdy" grep -q 'luxos-secureboot enroll' "$OUT/yes.cmds"
stage_case noshim auto 00 00 noshim
expect "bez shim na ESP (nepodepsany systemd-boot): nic" test ! -s "$OUT/noshim.cmds"
# EFI bez promennych Secure Boot (MacBook Pro 5,5 s EFI 1.1, 2026-12-03): instalator bezi se set -Eeuo pipefail
# a "sb=$(od ... | tr)" na chybejicim souboru ho ukoncil kodem 1 - instalace skoncila bez zavadece a bez zbytku
noefi_stage() {  # noefi_stage NAZEV SECUREBOOT_ENROLL -> $OUT/NAZEV.cmds, navratovy kod
    local name=$1 mode=$2 tg=$OUT/$1.target vars=$OUT/$1.vars
    mkdir -p "$tg/usr/bin" "$tg/boot/EFI/LuxOS" "$tg/var/lib/luxos-secureboot" "$vars"
    printf '#!/bin/sh\n' >"$tg/usr/bin/luxos-secureboot"; chmod +x "$tg/usr/bin/luxos-secureboot"
    touch "$tg/boot/EFI/LuxOS/shimx64.efi"
    : >"$OUT/$name.cmds"
    SB_SCRIPT=$OUT/sbstage.sh SB_TG=$tg SB_MODE=$mode SB_VARS=$vars SB_CMDS=$OUT/$name.cmds bash -c '
        set -Eeuo pipefail
        . "$SB_SCRIPT"
        TARGET=$SB_TG BOOTMODE=uefi BOOTLOADER=auto SECUREBOOT_ENROLL=$SB_MODE LOG=/dev/null LUXOS_EFIVARS=$SB_VARS
        esp_mount=/boot
        arch-chroot() { echo "arch-chroot $*" >>"$SB_CMDS"; echo 12345678 >"$SB_TG/var/lib/luxos-secureboot/enroll-pin"; }
        info() { echo "info $*" >>"$SB_CMDS"; }
        progress() { echo "progress $*" >>"$SB_CMDS"; }
        T() { local f=$1; shift; printf -- "$f" "$@"; }
        secureboot_stage
        echo "after secureboot_stage" >>"$SB_CMDS"
    '
}
noefi_stage noefivars auto
expect "EFI bez promennych SecureBoot/SetupMode (Mac EFI 1.1): instalace pokracuje" grep -qx "after secureboot_stage" "$OUT/noefivars.cmds"
expect "... a nic se nezapisuje (firmware Secure Boot neumi)" test "$(grep -vc '^after' "$OUT/noefivars.cmds")" = 0
noefi_stage noefivarsyes yes
expect "SECUREBOOT_ENROLL=yes bez promennych: zapis pripraven a instalace pokracuje" \
    grep -qx "after secureboot_stage" "$OUT/noefivarsyes.cmds"
expect "... luxos-secureboot enroll zavolany" grep -q 'luxos-secureboot enroll' "$OUT/noefivarsyes.cmds"

# --- remove_uefi_luxos: smaze vsechny stare polozky LuxOS (efibootmgr oddeluje cestu tabulatorem) ---
sed -n '/^    remove_uefi_luxos() {/,/^    }/p' "$FILES/luxos-install" >"$OUT/remove.sh"
printf 'BootCurrent: 0003\nBoot0003* LuxOS\tHD(1,GPT,abc)/File(\\EFI\\LuxOS\\shimx64.efi)\nBoot0004* LuxOS\nBoot0005* LuxOSX\tHD(1)\nBoot0006* Windows Boot Manager\tHD(2)\n' >"$OUT/remove.in"
(
    efibootmgr() { if [[ $# -eq 0 ]]; then cat "$OUT/remove.in"; else echo "efibootmgr $*" >>"$OUT/remove.cmds"; fi; }
    # shellcheck disable=SC1091
    source "$OUT/remove.sh"
    remove_uefi_luxos
)
expect "remove_uefi_luxos: funkce nalezena" test -s "$OUT/remove.sh"
expect "stara polozka LuxOS s cestou za tabulatorem smazana" grep -qx 'efibootmgr -q -b 0003 -B' "$OUT/remove.cmds"
expect "polozka LuxOS bez cesty smazana" grep -qx 'efibootmgr -q -b 0004 -B' "$OUT/remove.cmds"
expect "LuxOSX ani Windows nesmazany" bash -c "! grep -qE -- '-b 000[56]' '$OUT/remove.cmds'"

echo
echo "Vysledek: $NPASS ok, $NFAIL FAIL"
exit "$NFAIL"
