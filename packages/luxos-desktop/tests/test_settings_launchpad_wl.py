#!/usr/bin/env python3
"""LuxOS - Nastaveni > Launchpad (jen Wayland): vlastni kategorie v ~/.config/luxos/launchpad-categories.json.
Prikazy testu stranky (bez dialogu): "save N|nazev|id1,id2" (N = -1 nova), "up N", "delete N".

    packages/luxwm/tests/build-host.sh
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      python3 -m unittest packages/luxos-desktop/tests/test_settings_launchpad_wl.py -v

LUXOS_WL_SHOTS=adresar ulozi snimek stranky.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-settings")


@unittest.skipUnless((h.LUXWM_BUILD / "luxwm").exists(), "luxwm (packages/luxwm/tests/build-host.sh)")
class LaunchpadPage(unittest.TestCase):
    def test_custom_categories(self):
        tmp = Path(tempfile.mkdtemp(prefix="settings-lp-", dir=h.private_dir()))
        env = h.base_env(tmp)
        path = tmp / "config/luxos/launchpad-categories.json"
        app = h.WaylandApp([str(h.build("luxos-settings")), "launchpad"], env, [
            "wait 500", "dump",
            "save -1|School|firefox.desktop,org.gnome.Calculator.desktop",
            "save -1|Games|steam.desktop",
            "save -1| school |x.desktop",            # stejny nazev (bez ohledu na velikost) se neulozi
            "save -1|   |x.desktop",                 # prazdny nazev taky ne
            "wait 300", "dump",
            "up 1", "save 1|Homework|firefox.desktop", "wait 300", "dump", "wait 2000",
            "delete 0", "wait 300", "dump", "quit"], tmp=tmp)
        self.addCleanup(app.close)
        first = app.wait_dump(1)
        self.assertIn("GtkLabel\tNo custom categories yet", first)
        second = app.wait_dump(2)
        self.assertIn("GtkLabel\tSchool", second)
        self.assertIn("GtkLabel\tApps: 2", second)
        self.assertIn("GtkLabel\tGames", second)
        third = app.wait_dump(3)
        shots = os.environ.get("LUXOS_WL_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            app.shot(Path(shots) / "settings-launchpad.png")
        self.assertLess(third.index("GtkLabel\tGames"), third.index("GtkLabel\tHomework"))
        app.wait_dump(4)
        app.wait_exit()
        data = json.loads(path.read_text())
        self.assertEqual(data, {"version": 1, "categories": [{"name": "Homework", "apps": ["firefox.desktop"]}]})


if __name__ == "__main__":
    unittest.main()
