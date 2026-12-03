#!/bin/bash
# LuxOS - instalator: hlasky sss_cache z shadow (useradd/chpasswd bez nastavene domeny) se neukazuji, ostatni vystup
# a navratove kody zustavaji; lsblk_field vraci 0 i pro chybejici pole (vola se jako x=$(...) pod set -e).
#   bash packages/luxos-installer/tests/test-shadow-noise.sh
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
FILES=$HERE/../files
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
NPASS=0 NFAIL=0
expect() {  # expect POPIS PRIKAZ...
    local what=$1; shift
    if "$@"; then echo "ok    $what"; NPASS=$((NPASS + 1)); else echo "FAIL  $what"; NFAIL=$((NFAIL + 1)); fi
}

NOISE="[sss_cache] [sss_tool_confdb_init] (0x0010): Can't access '/var/lib/sss/db/config.ldb', probably SSSD isn't configured
Can't find configuration db, was SSSD configured and run?"

for f in luxos-install luxos-oem; do
    sed -n '/^sss_quiet() {/,/^}/p' "$FILES/$f" >"$OUT/q-$f.sh"
    expect "$f: sss_quiet je definovana" test -s "$OUT/q-$f.sh"
    # shellcheck disable=SC1090
    out=$(bash -c ". '$OUT/q-$f.sh'; printf '%s\n' '--> User (jana)' \"\$1\" 'useradd: warning: home directory already exists.' '--> Done' | sss_quiet" _ "$NOISE")
    expect "$f: hlasky sss_cache pryc" test "$(grep -c -i 'sss' <<<"$out")" = 0
    expect "$f: ostatni radky v poradi" test "$out" = $'--> User (jana)\nuseradd: warning: home directory already exists.\n--> Done'
    # navratovy kod prikazu pred filtrem zustava (pipefail jako v instalatoru, 2> >(...) u chpasswd)
    bash -c "set -Eeuo pipefail; . '$OUT/q-$f.sh'; { printf '%s\n' \"\$1\" >&2; exit 3; } 2> >(sss_quiet >&2)" _ "$NOISE" 2>"$OUT/err-$f"
    rc=$?
    expect "$f: kod chyby zustava (3)" test "$rc" = 3
    expect "$f: chybovy vystup bez hlasek sss_cache" test ! -s "$OUT/err-$f"
    out=$(bash -c "set -Eeuo pipefail; . '$OUT/q-$f.sh'; { echo krok; printf '%s\n' \"\$1\"; false; } 2>&1 | sss_quiet" _ "$NOISE")
    rc=$?
    expect "$f: chyba v rouře pred sss_quiet se neztrati (pipefail)" test "$rc" != 0
    expect "$f: ... a vystup projde" test "$out" = krok
done

sed -n '/^lsblk_field() {/,/^}/p' "$FILES/luxos-install" >"$OUT/lf.sh"
line='NAME="/dev/sda" SIZE="698.6G" TYPE="disk" RO="0" RM="0" ROTA="1" MODEL="Hitachi HTS54"'
out=$(bash -c "set -Eeuo pipefail; . '$OUT/lf.sh'; x=\$(lsblk_field \"\$1\" TRAN); echo \"tran=[\$x]\"; y=\$(lsblk_field \"\$1\" MODEL); echo \"model=[\$y]\"" _ "$line")
rc=$?
expect "lsblk_field: chybejici pole (TRAN) instalator neukonci" test "$rc" = 0
expect "lsblk_field: chybejici pole = prazdne, ostatni hodnoty" test "$out" = $'tran=[]\nmodel=[Hitachi HTS54]'

echo
echo "Vysledek: $NPASS ok, $NFAIL FAIL"
exit "$NFAIL"
