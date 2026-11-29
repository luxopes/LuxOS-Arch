#!/usr/bin/env python3
"""LuxOS - Nastaveni > Herni rezim (jen Wayland): volby hrace v ~/.config/luxos/game-mode.conf (sluzba
luxos-game-mode je cte sama), stav ze /run/luxos/game-mode.json, Spustit kdyz sluzba nebezi.
Prikazy testu stranky: "add CESTA", "remove NAZEV", "set KLIC 0|1", "page-state".

    packages/luxwm/tests/build-host.sh
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      python3 -m unittest packages/luxos-desktop/tests/test_settings_game_mode_wl.py -v

LUXOS_WL_SHOTS=adresar ulozi snimek stranky.
"""
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402

# systemctl: is-active podle souboru, start ho prepne (zapise volani do FAKE_LOG)
SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >>"$FAKE_LOG"
case "$1" in
  is-active) cat "$FAKE_STATE_DIR/service" ;;
  start) echo active >"$FAKE_STATE_DIR/service" ;;
esac
"""


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-settings")


@unittest.skipUnless((h.LUXWM_BUILD / "luxwm").exists(), "luxwm (packages/luxwm/tests/build-host.sh)")
class GameModePage(unittest.TestCase):
    def states(self, app):
        return [json.loads(m) for m in re.findall(r"^page-state (\{.*\})$", app.stderr(), re.M)]

    def wait_states(self, app, n, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            s = self.states(app)
            if len(s) >= n:
                return s
            time.sleep(0.1)
        self.fail("page-state %d: %s" % (n, app.stderr()))

    def test_settings_status_and_games(self):
        tmp = Path(tempfile.mkdtemp(prefix="settings-gm-", dir=h.private_dir()))
        env = h.base_env(tmp)
        fake = h.fake_bin(tmp / "bin", ["systemctl"], {"systemctl": SYSTEMCTL})
        (tmp / "service").write_text("inactive\n")
        state = tmp / "game-mode.json"
        state.write_text(json.dumps({"active": True, "games": [{"pid": 5, "name": "cs2"}, {"pid": 6, "name": "cs2"}]}))
        env.update(PATH=f"{fake}:{env['PATH']}", FAKE_STATE_DIR=str(tmp), LUXOS_GAME_MODE_STATE=str(state))
        conf = tmp / "config/luxos/game-mode.conf"
        app = h.WaylandApp([str(h.build("luxos-settings")), "game-mode"], env, [
            "wait 800", "page-state", "dump",
            "click Start", "wait 2600", "page-state",
            "add /home/u/games/build/Hanakage.x86_64", "add /opt/x/supertuxkart", "add /opt/y/Hanakage.x86_64",
            "remove supertuxkart", "set QUIET 0", "wait 300", "page-state", "dump",
            "set ENABLED 0", "wait 2600", "page-state", "quit"], tmp=tmp)
        self.addCleanup(app.close)
        first = self.wait_states(app, 1)[0]
        self.assertEqual(first["service"], "inactive")
        self.assertEqual(first["status"], "Game Mode is not running.")
        self.assertTrue(first["start"], "tlacitko Spustit, kdyz sluzba nebezi")
        dump = app.wait_dump(1)
        for text in ("Game Mode", "Performance power mode", "Do Not Disturb", "Free memory for the game",
                     "No other games", "Add Game…"):
            self.assertIn("GtkLabel\t" + text, "\n".join(dump) + "\nGtkLabel\tAdd Game…")
        second = self.wait_states(app, 2)[1]
        self.assertEqual(second["service"], "active")
        self.assertEqual(second["status"], "On for cs2")
        self.assertFalse(second["start"])
        self.assertIn("systemctl start luxos-game-mode.service", (tmp / "fake.log").read_text())
        third = self.wait_states(app, 3)[2]
        self.assertEqual(third["games"], ["Hanakage.x86_64"])
        dump = app.wait_dump(2)
        self.assertIn("GtkLabel\tHanakage.x86_64", dump)
        shots = os.environ.get("LUXOS_WL_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            app.shot(Path(shots) / "settings-game-mode.png")
        fourth = self.wait_states(app, 4)[3]
        self.assertEqual(fourth["status"], "Off - games run like other apps.")
        app.wait_exit()
        kv = dict(line.split("=", 1) for line in conf.read_text().splitlines() if "=" in line)
        self.assertEqual(kv, {"GAMES": "Hanakage.x86_64", "QUIET": "no", "ENABLED": "no"})


if __name__ == "__main__":
    unittest.main()
