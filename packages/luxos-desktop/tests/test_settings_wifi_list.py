#!/usr/bin/env python3
"""LuxOS - Nastaveni > Wi-Fi: seznam siti (prepinac, aktualni, zname a ostatni site v dosahu) nad sdilenim QR kodem.
Falesny nmcli (LUXOS_NMCLI) zapisuje volani do FAKE_LOG.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      python3 -m unittest packages/luxos-desktop/tests/test_settings_wifi_list.py -v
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
import unittest
from pathlib import Path

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402

FAKE_NMCLI = '''#!/bin/sh
printf '%s\\n' "nmcli $*" >>"$FAKE_LOG"
case "$*" in
  *"radio wifi on"*|*"radio wifi off"*) ;;
  *"radio wifi"*) echo enabled;;
  *"device wifi list"*) printf '*:Fara:82:WPA2\\n :Fara:40:WPA2\\n :eduroam:60:WPA2 802.1X\\n :Kavarna:71:\\n :Soused\\\\:5G:30:WPA3\\n ::50:WPA2\\n';;
  *"connection show"*) printf 'Fara:u1:802-11-wireless:1795900000:yes:wlp1s0\\neduroam:u3:802-11-wireless:1795000000:no:\\nStara:u5:802-11-wireless:1790000000:no:\\nWired:u2:802-3-ethernet:0:no:\\n';;
esac
exit 0
'''


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-settings")


@unittest.skipUnless(h.HAVE_X11, "Xvfb, xdotool or dbus-run-session missing")
class WifiList(unittest.TestCase):
    def test_sections_and_radio_switch(self):
        tmp = Path(tempfile.mkdtemp(prefix="settings-wifi-", dir=h.private_dir()))
        env = h.base_env(tmp, "en_US.UTF-8")
        fake = tmp / "nmcli"
        fake.write_text(FAKE_NMCLI)
        fake.chmod(0o755)
        env.update(LUXOS_NMCLI=str(fake))
        app = h.X11App([str(h.build("luxos-settings")), "wifi"], env,
                       ["wait 1200", "dump", "switch Wi-Fi off", "wait 600", "quit"], tmp=tmp)
        self.addCleanup(app.close)
        d = app.wait_dump(1)
        for text in ("Known Networks", "Other Networks", "Share This Network", "Fara", "eduroam", "Stara",
                     "Kavarna", "Soused:5G", "Open network", "In range"):
            self.assertIn("GtkLabel\t" + text, d)
        self.assertNotIn("GtkLabel\tWired", d, "Ethernet na strance Wi-Fi neni")
        # Fara (pripojena) jen jednou, ne i mezi ostatnimi; sit bez nazvu se neukazuje
        self.assertEqual(d.count("GtkLabel\tFara"), 1)
        app.wait_exit()
        log = (tmp / "fake.log").read_text()
        self.assertIn("nmcli radio wifi off", log)


if __name__ == "__main__":
    unittest.main()
