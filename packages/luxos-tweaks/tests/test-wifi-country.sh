#!/bin/bash
# Zeme pro Wi-Fi (files/wifi/luxos-wifi-country) v docasnem koreni s falesnym iw
set -u
S=$(dirname "$(readlink -f "$0")")/../files/wifi/luxos-wifi-country
R=$(mktemp -d); trap 'rm -rf "$R"' EXIT
mkdir -p "$R"/{etc/conf.d,usr/share/zoneinfo,bin,sys/module/cfg80211}
cp /usr/share/zoneinfo/{zone.tab,tzdata.zi} "$R/usr/share/zoneinfo/"
cat > "$R/bin/iw" <<'I'
#!/bin/bash
if [[ "$*" == "reg get" ]]; then printf 'global\ncountry %s: DFS-UNSET\n\nphy#0 (self-managed)\ncountry 00: DFS-UNSET\n' "$(cat "$FAKE/now")"; else echo "$*" >> "$FAKE/log"; echo "$3" > "$FAKE/now"; fi
I
chmod +x "$R/bin/iw"; export FAKE=$R LUXOS_WIFI_ROOT=$R PATH=$R/bin:$PATH
fail=0
check() { if [[ "$2" == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: '$2' != '$3'"; fail=1; fi; }
zone() { ln -sfn "$1" "$R/etc/localtime"; bash "$S" --print; }
check prague "$(zone /usr/share/zoneinfo/Europe/Prague)" CZ
check bratislava "$(zone ../usr/share/zoneinfo/Europe/Bratislava)" SK
check sao-paulo "$(zone /usr/share/zoneinfo/America/Sao_Paulo)" BR
check old-name "$(zone /usr/share/zoneinfo/US/Eastern)" US
check kiev "$(zone /usr/share/zoneinfo/Europe/Kiev)" UA
check utc "$(zone /usr/share/zoneinfo/UTC)" ""
echo 00 > "$R/now"; zone /usr/share/zoneinfo/UTC >/dev/null; bash "$S"; check utc-untouched "$(cat "$R/log" 2>/dev/null)" ""
zone /usr/share/zoneinfo/Europe/Prague >/dev/null; bash "$S"; check set "$(cat "$R/log")" "reg set CZ"
bash "$S"; check once "$(wc -l < "$R/log")" 1
echo 'WIRELESS_REGDOM="DE"' > "$R/etc/conf.d/wireless-regdom"; bash "$S"; check user-choice "$(tail -1 "$R/log")" "reg set DE"
rm -r "$R/sys/module/cfg80211"; echo 00 > "$R/now"; bash "$S"; check no-wifi "$(wc -l < "$R/log")" 2
rm "$R/etc/localtime" "$R/etc/conf.d/wireless-regdom"; check no-localtime "$(bash "$S" --print)" ""
exit $fail
