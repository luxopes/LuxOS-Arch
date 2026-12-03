#!/bin/bash
# LuxOS installer - anglictina mimo USA dostane britske formaty (datum, papir A4, jednotky):
# region_formats v setup-chroot.sh a luxos-oem (stejna funkce) a zapis /etc/locale.conf v setup-chroot.sh.
#
#   packages/luxos-installer/tests/test-region-formats.sh
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
FILES=$HERE/../files
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
NPASS=0 NFAIL=0
ok()  { NPASS=$((NPASS + 1)); printf 'ok    %s\n' "$1"; }
bad() { NFAIL=$((NFAIL + 1)); printf 'FAIL  %s\n' "$1"; [[ -n ${2-} ]] && printf '      %s\n' "$2"; return 0; }
eq()  { [[ $2 == "$3" ]] && ok "$1" || bad "$1" "cekano '$3', je '$2'"; }

fn() { sed -n "/^US_FORMAT_COUNTRIES=/p; /^region_formats() {/,/^}/p" "$1"; }
eq "setup-chroot.sh a luxos-oem maji stejnou funkci" "$(fn "$FILES/setup-chroot.sh")" "$(fn "$FILES/luxos-oem")"
eval "$(fn "$FILES/setup-chroot.sh")"

printf '# kod\tsouradnice\tpasmo\nCZ\t+5005+01426\tEurope/Prague\nDE\t+5230+01322\tEurope/Berlin\n' >"$OUT/zone.tab"
printf 'US\t+404251-0740023\tAmerica/New_York\nCA\t+4339-07923\tAmerica/Toronto\nPR\t+182806-0660622\tAmerica/Puerto_Rico\n' >>"$OUT/zone.tab"
printf 'GB\t+513030-0000731\tEurope/London\nIN\t+2232+08822\tAsia/Kolkata\n' >>"$OUT/zone.tab"
GB='LC_TIME=en_GB.UTF-8 LC_PAPER=en_GB.UTF-8 LC_MEASUREMENT=en_GB.UTF-8'
eq "en_US v Cesku" "$(region_formats en_US.UTF-8 Europe/Prague "$OUT/zone.tab")" "$GB"
eq "en_US v Nemecku" "$(region_formats en_US.UTF-8 Europe/Berlin "$OUT/zone.tab")" "$GB"
eq "en_US v Indii" "$(region_formats en_US.UTF-8 Asia/Kolkata "$OUT/zone.tab")" "$GB"
eq "en_US v USA" "$(region_formats en_US.UTF-8 America/New_York "$OUT/zone.tab")" ""
eq "en_US v Kanade" "$(region_formats en_US.UTF-8 America/Toronto "$OUT/zone.tab")" ""
eq "en_US v Portoriku" "$(region_formats en_US.UTF-8 America/Puerto_Rico "$OUT/zone.tab")" ""
eq "en_US, nezname pasmo (UTC)" "$(region_formats en_US.UTF-8 UTC "$OUT/zone.tab")" ""
eq "en_US, chybi zone.tab" "$(region_formats en_US.UTF-8 Europe/Prague "$OUT/nic")" ""
eq "cestina v Cesku: nic" "$(region_formats cs_CZ.UTF-8 Europe/Prague "$OUT/zone.tab")" ""
eq "en_GB: nic" "$(region_formats en_GB.UTF-8 Europe/London "$OUT/zone.tab")" ""
eq "skutecny zone.tab: Europe/Prague" "$(region_formats en_US.UTF-8 Europe/Prague)" "$GB"
eq "skutecny zone.tab: America/Chicago" "$(region_formats en_US.UTF-8 America/Chicago)" ""

# Blok "Locale" ze setup-chroot.sh nad napodobenym /etc (set -e jako ve skutecnem skriptu)
block() {  # block LOCALE TIMEZONE -> obsah locale.conf; locale.gen v $OUT/etc
    rm -rf "$OUT/etc"; mkdir -p "$OUT/etc"
    printf '#cs_CZ.UTF-8 UTF-8\n#en_GB.UTF-8 UTF-8\n#en_US.UTF-8 UTF-8\n' >"$OUT/etc/locale.gen"
    sed -n '/^US_FORMAT_COUNTRIES=/,/> \/etc\/locale.conf$/p' "$FILES/setup-chroot.sh" |
        sed "s#/etc/#$OUT/etc/#g" >"$OUT/block.sh"
    (set -Eeuo pipefail; LOCALE=$1 TIMEZONE=$2 OEM_LOCALES=""; locale-gen() { :; }
     . "$OUT/block.sh") >/dev/null || { echo "EXIT $?"; return; }
    cat "$OUT/etc/locale.conf"
}
eq "setup-chroot: en_US v Cesku" "$(block en_US.UTF-8 Europe/Prague)" "LANG=en_US.UTF-8
LC_TIME=en_GB.UTF-8
LC_PAPER=en_GB.UTF-8
LC_MEASUREMENT=en_GB.UTF-8"
eq "  ... en_GB v locale.gen" "$(grep -c '^en_GB.UTF-8' "$OUT/etc/locale.gen")" 1
eq "setup-chroot: en_US v USA (set -e neskonci)" "$(block en_US.UTF-8 America/New_York)" "LANG=en_US.UTF-8"
eq "  ... en_GB se negeneruje" "$(grep -c '^en_GB.UTF-8' "$OUT/etc/locale.gen")" 0
eq "setup-chroot: cestina" "$(block cs_CZ.UTF-8 Europe/Prague)" "LANG=cs_CZ.UTF-8"

echo "passed $NPASS, failed $NFAIL"
((NFAIL == 0))
