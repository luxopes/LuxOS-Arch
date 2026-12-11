#!/usr/bin/env python3
"""LuxOS - Nastaveni > Ulozene site (misto nm-connection-editor): seznam pripojeni z nmcli, pripojeni k nove siti
(heslo jen v soukromem souboru passwd-file, nikdy v argumentech) a zapomenuti site. Falesny nmcli (LUXOS_NMCLI)
zapisuje volani do FAKE_LOG.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      python3 -m unittest packages/luxos-desktop/tests/test_settings_connections.py -v
"""
# LuxOS: testy GUI nikdy na skutecne obrazovce a v relaci uzivatele (scripts/luxos_testguard.py)
import os as _tg_os, sys as _tg_sys  # noqa: E401
_tg_d = _tg_os.path.dirname(_tg_os.path.abspath(__file__))
while _tg_d != "/" and not _tg_os.path.exists(_tg_os.path.join(_tg_d, "scripts", "luxos_testguard.py")):
    _tg_d = _tg_os.path.dirname(_tg_d)
if _tg_d != "/":
    _tg_sys.path.insert(0, _tg_os.path.join(_tg_d, "scripts"))
    import luxos_testguard  # noqa: E402,F401
else:
    _tg_os.environ.pop("DISPLAY", None)
import os
import tempfile
import time
import unittest
from pathlib import Path

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402

NOW = int(time.time())
FAKE_NMCLI = '''#!/bin/sh
printf '%s\\n' "nmcli $*" >>"$FAKE_LOG"
case "$*" in
  *"connection show uuid"*) printf 'connection.autoconnect:yes\\nconnection.metered:unknown\\nipv4.method:auto\\nipv4.addresses:\\nipv4.gateway:\\nipv4.dns:\\n';;
  *"connection show"*) printf 'Fara:u1:802-11-wireless:''' + str(NOW - 7200) + ''':yes:wlp1s0\\nWired connection 1:u2:802-3-ethernet:0:no:\\neduroam:u3:802-11-wireless:''' + str(NOW - 3 * 86400) + ''':no:\\nlo:u4:loopback:0:yes:lo\\n';;
  *"connection add"*) echo "Connection 'Nova' (u9) successfully added.";;
  *"connection up"*)
    for a in "$@"; do last="$a"; done
    [ -f "$last" ] && sed 's/^/secret-file: /' "$last" >>"$FAKE_LOG"
    echo "Connection successfully activated";;
esac
exit 0
'''


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-settings")


@unittest.skipUnless(h.HAVE_X11, "Xvfb, xdotool or dbus-run-session missing")
class SavedNetworks(unittest.TestCase):
    def test_list_join_forget(self):
        tmp = Path(tempfile.mkdtemp(prefix="settings-conn-", dir=h.private_dir()))
        env = h.base_env(tmp, "en_US.UTF-8")
        fake = tmp / "nmcli"
        fake.write_text(FAKE_NMCLI)
        fake.chmod(0o755)
        env.update(LUXOS_NMCLI=str(fake))
        app = h.X11App([str(h.build("luxos-settings")), "connections"], env, [
            "wait 800", "dump", "join Nova|psk|tajne-heslo-123", "wait 1200", "forget u3", "wait 800", "quit"], tmp=tmp)
        self.addCleanup(app.close)
        d = app.wait_dump(1)
        for text in ("Fara", "Wired connection 1", "eduroam", "Connected", "Last used: 3 days ago",
                     "Join Other Network…"):
            self.assertIn("GtkLabel\t" + text if not text.endswith("…") else "GtkButton\t" + text, d)
        self.assertNotIn("GtkLabel\tlo", d, "loopback se neukazuje")
        app.wait_exit()
        log = (tmp / "fake.log").read_text().splitlines()
        add = [ln for ln in log if " connection add " in ln]
        self.assertEqual(len(add), 1, log)
        self.assertIn("wifi-sec.key-mgmt wpa-psk", add[0])
        self.assertFalse(any("tajne-heslo-123" in ln for ln in log if ln.startswith("nmcli")),
                         "heslo nesmi byt v argumentech nmcli")
        up = [ln for ln in log if " connection up uuid u9 passwd-file " in ln]
        self.assertEqual(len(up), 1, log)
        self.assertIn("secret-file: 802-11-wireless-security.psk:tajne-heslo-123", log)
        self.assertFalse(Path(up[0].split("passwd-file ")[1]).exists(), "soubor s heslem po pripojeni smazany")
        self.assertIn("nmcli connection delete uuid u3", log)

    def test_details_data_saver_on_network(self):
        """Podrobnosti site: Zapnout Sporic dat -> luxos-datasaver network on UUID; zapnuty stav se pri dalsim
        otevreni ukaze a Ulozit beze zmeny nic nevola."""
        tmp = Path(tempfile.mkdtemp(prefix="settings-conn-", dir=h.private_dir()))
        env = h.base_env(tmp, "en_US.UTF-8")
        fake = tmp / "nmcli"
        fake.write_text(FAKE_NMCLI)
        fake.chmod(0o755)
        saver = tmp / "luxos-datasaver"
        saver.write_text('#!/bin/sh\nprintf \'%s\\n\' "luxos-datasaver $*" >>"$FAKE_LOG"\n'
                         'mkdir -p "$XDG_CONFIG_HOME/luxos"\n'
                         '[ "$2" = on ] && echo "$3" >>"$XDG_CONFIG_HOME/luxos/datasaver-networks"\nexit 0\n')
        saver.chmod(0o755)
        env.update(LUXOS_NMCLI=str(fake), LUXOS_DATASAVER=str(saver))
        app = h.X11App([str(h.build("luxos-settings")), "connections"], env, [
            "wait 800", "details u1", "wait 800", "details-saver on", "details-save", "wait 800",
            "details u1", "wait 800", "details-save", "wait 800",
            "details u3", "wait 800", "details-save", "wait 800", "quit"], tmp=tmp)
        self.addCleanup(app.close)
        app.wait_exit(40)
        log = (tmp / "fake.log").read_text().splitlines()
        saver_calls = [ln for ln in log if ln.startswith("luxos-datasaver")]
        self.assertEqual(saver_calls, ["luxos-datasaver network on u1"], log)
        modify = [ln for ln in log if " connection modify uuid " in ln]
        self.assertEqual([m.split()[4] for m in modify], ["u1", "u1", "u3"], log)
        self.assertEqual((tmp / "config/luxos/datasaver-networks").read_text().split(), ["u1"])


if __name__ == "__main__":
    unittest.main()
