#!/bin/bash
# LuxOS - test pojistek pameti: brzda pro aplikace (app.slice) zabere drive nez pro celou relaci
# (user-.slice), kompozitor v session-N.scope je chraneny, MGLRU min_ttl proti zahlceni a PKGBUILD
# vse instaluje. Bez roota, nic nemeni.   bash packages/luxos-tweaks/tests/test-memory.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd); F=$HERE/../files; P=$HERE/../PKGBUILD
FAIL=0
ok() { if "$@"; then echo "ok    $DESC"; else echo "FAIL  $DESC"; FAIL=$((FAIL + 1)); fi; }
pct() { sed -n "s/^$1=\([0-9]*\)%$/\1/p" "$2"; }
APP=$(pct MemoryHigh "$F/memory-apps.conf"); USER=$(pct MemoryHigh "$F/memory-user.conf")
DESC="MemoryHigh aplikaci ($APP %) i relace ($USER %) jsou v procentech"; ok test -n "$APP" -a -n "$USER"
DESC="aplikace se brzdi drive nez cela relace (kompozitor)"; ok test "${APP:-100}" -lt "${USER:-0}"
DESC="app.slice je jednotka sluzby uzivatele ([Slice])"; ok grep -qx '\[Slice\]' "$F/memory-apps.conf"
DESC="session-N.scope ma MemoryLow"; ok grep -Eqx 'MemoryLow=[0-9]+M' "$F/memory-session.conf"
DESC="session scope drop-in je [Scope]"; ok grep -qx '\[Scope\]' "$F/memory-session.conf"
DESC="MGLRU min_ttl_ms 1000 (w- = bez chyby, kdyz soubor neexistuje)"
ok grep -qx 'w- /sys/kernel/mm/lru_gen/min_ttl_ms - - - - 1000' "$F/memory-thrash.conf"
low() { sed -n 's/^MemoryLow=\([0-9]*\)M$/\1/p' "$F/$1"; }
DESC="user.slice protects at least the compositor and the desktop services together"
ok test "$(low memory-protect.conf)" -ge $(( $(low memory-session.conf) + $(low memory-desktop.conf) ))
DESC="user@.service passes on the whole protection of session.slice"
ok test "$(low memory-manager.conf)" -ge "$(low memory-desktop.conf)"
DESC="kernel reserve is 32 MB"; ok grep -qx 'vm.min_free_kbytes = 32768' "$F/99-luxos.conf"
for pair in "memory-protect.conf usr/lib/systemd/system/user.slice.d/" "memory-protect.conf usr/lib/systemd/system/user-.slice.d/" \
            "memory-manager.conf usr/lib/systemd/system/user@.service.d/" "memory-desktop.conf usr/lib/systemd/user/session.slice.d/" \
            "memory-apps.conf usr/lib/systemd/user/app.slice.d/" "memory-session.conf usr/lib/systemd/system/session-.scope.d/" \
            "memory-thrash.conf usr/lib/tmpfiles.d/" "memory-user.conf usr/lib/systemd/system/user-.slice.d/"; do
    set -- $pair; DESC="PKGBUILD instaluje $1 do $2"
    ok grep -Eq "\\\$f/$1\" +\"\\\$pkgdir/$2" "$P"
done
if command -v systemd-tmpfiles >/dev/null; then
    DESC="systemd-tmpfiles pravidlo prijme"; ok bash -c "systemd-tmpfiles --dry-run --create '$F/memory-thrash.conf' >/dev/null 2>&1"
fi
echo "FAIL: $FAIL"; [ $FAIL = 0 ]
