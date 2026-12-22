#!/usr/bin/env python3
"""LuxOS - aplikace Herni rezim (luxos-games) ve virtualnim X: seznam her, Automaticky / Jen tlacitkem Hrat
(GAMES= v ~/.config/luxos/game-mode.conf, ktery cte sluzba luxos-game-mode), Hrat s LUXOS_GAME=1 a volby
behem hry. Aplikace z falesnych .desktop v XDG_DATA_DIRS (hra, hra z Flatpaku, jina aplikace).

    xvfb-run -a python3 -m unittest packages/luxos-desktop/tests/test_luxos_games.py -v
"""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402

SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >>"$FAKE_LOG"
[ "$1" = is-active ] && echo active
exit 0
"""

DESKTOP = {
    "kart.desktop": "[Desktop Entry]\nType=Application\nName=Kart Racer\nExec=supertuxkart %U\n"
                    "Icon=applications-games\nCategories=Game;ArcadeGame;\n",
    "org.foo.Blocks.desktop": "[Desktop Entry]\nType=Application\nName=Blocks\nExec=flatpak run org.foo.Blocks\n"
                              "X-Flatpak=org.foo.Blocks\nCategories=Game;\n",
    "notes.desktop": "[Desktop Entry]\nType=Application\nName=Notes\nExec=notes\nCategories=Utility;\n",
    # Steam pozna Herni rezim sam (SteamAppId); jako "hra" by ho zapnul na celou dobu: do vyberu nepatri
    "steam.desktop": "[Desktop Entry]\nType=Application\nName=Steam\nExec=steam\nCategories=Game;\n",
}


@unittest.skipUnless(h.HAVE_X11 and h.lslc_ok(), "Xvfb, xdotool, dbus-run-session and lslc 0.11")
class Games(unittest.TestCase):
    def lines(self, app, tag):
        return [json.loads(m) for m in re.findall(r"^" + tag + r" (.*)$", app.stderr(), re.M)]

    def wait(self, app, tag, n, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = self.lines(app, tag)
            if len(found) >= n:
                return found
            time.sleep(0.1)
        self.fail(f"{tag} {n}: {app.stderr()[-3000:]}")

    def test_games_auto_manual_play_and_options(self):
        tmp = Path(tempfile.mkdtemp(prefix="games-", dir=h.private_dir()))
        env = h.base_env(tmp)
        share = tmp / "share" / "applications"
        share.mkdir(parents=True)
        for name, text in DESKTOP.items():
            (share / name).write_text(text)
        # jen testovaci aplikace, ale ikony a typy souboru ze systemu (GTK bez nich spadne)
        for d in ("icons", "mime", "themes"):
            (tmp / "share" / d).symlink_to("/usr/share/" + d)
        # programy aplikaci musi existovat (GLib jinak aplikaci neukaze)
        fake = h.fake_bin(tmp / "bin", ["systemctl", "supertuxkart", "notes", "steam", "flatpak"],
                          {"systemctl": SYSTEMCTL})
        conf = tmp / "config/luxos/game-mode.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("GAMES=Hanakage.x86_64\nQUIET=yes\n")     # z Nastaveni: aplikace ho nesmi smazat
        state = tmp / "game-mode.json"
        state.write_text(json.dumps({"active": True, "games": [{"pid": 5, "name": "supertuxkart"}],
                                     "reclaimed": 900 << 20}))
        env.update(PATH=f"{fake}:{env['PATH']}", XDG_DATA_DIRS=str(tmp / "share"), LUXOS_GAME_MODE_STATE=str(state),
                   LUXOS_GAMES_LAUNCH=str(tmp / "launch"))
        app = h.X11App([str(h.build("luxos-games"))], env, [
            "wait 800", "state", "dump", "picker",
            "pick kart.desktop", "pick org.foo.Blocks.desktop", "pick kart.desktop", "wait 200", "state", "dump",
            "combo Blocks manual", "wait 300", "state",
            "play supertuxkart", "wait 200",
            "switch As much memory as possible on", "switch Do Not Disturb off", "wait 300", "state",
            "program /home/u/games/Hanakage.x86_64", "wait 200", "state", "quit"], tmp=tmp)
        self.addCleanup(app.close)

        first = self.wait(app, "state", 1)[0]
        self.assertEqual(first["games"], [])
        self.assertEqual(first["status"], "On for supertuxkart · 900 MB of memory freed for the game")
        dump = "\n".join(app.wait_dump(1))
        for text in ("Game Mode", "My Games", "Add Game…", "Choose Program…", "While Playing", "Maximum performance",
                     "As much memory as possible", "Do Not Disturb"):
            self.assertIn("\t" + text, dump)
        picker = self.wait(app, "picker", 1)[0]
        self.assertEqual(picker[:2], ["Game: Blocks", "Game: Kart Racer"], "hry nahore, podle abecedy")
        self.assertIn("Other Apps: Notes", picker)
        self.assertFalse(any("Steam" in x for x in picker), "Steam neni hra (pozna se sam): " + str(picker))

        second = self.wait(app, "state", 2)[1]
        self.assertEqual([(g["name"], g["match"], g["auto"]) for g in second["games"]],
                         [("Kart Racer", "supertuxkart", True), ("Blocks", "org.foo.blocks", True)],
                         "program z Exec, u Flatpaku id; stejna hra jen jednou")
        self.assertEqual(second["conf"]["GAMES"], "Hanakage.x86_64 supertuxkart org.foo.blocks")
        dump = "\n".join(app.wait_dump(2))
        self.assertIn("\tKart Racer", dump)
        self.assertIn("\tPlay", dump)

        third = self.wait(app, "state", 3)[2]
        self.assertEqual([g["auto"] for g in third["games"]], [True, False])
        self.assertEqual(third["conf"]["GAMES"], "Hanakage.x86_64 supertuxkart",
                         "Jen tlacitkem Hrat: Blocks pryc z GAMES, cizi polozka zustava")
        launch = (tmp / "launch").read_text().split()
        self.assertEqual(launch[:4], ["env", "LUXOS_GAME=1", "gio", "launch"])
        self.assertTrue(launch[4].endswith("kart.desktop"), launch)

        fourth = self.wait(app, "state", 4)[3]
        self.assertEqual(fourth["conf"]["RECLAIM_TARGET"], "70")
        self.assertEqual(fourth["conf"]["QUIET"], "no")
        fifth = self.wait(app, "state", 5)[4]
        self.assertEqual(fifth["games"][-1]["exec"], "/home/u/games/Hanakage.x86_64")
        self.assertEqual(fifth["conf"]["GAMES"].split().count("hanakage.x86_64"), 1)
        app.wait_exit()


if __name__ == "__main__":
    unittest.main()
