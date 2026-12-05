#!/usr/bin/env python3
"""LuxOS - po aktualizaci z 1.0.x (files/lsl/luxos-upgrade-setup.lsl) v Xvfb: volba nove horni listy a ochrany
systemu. Nic se nezmeni bez Pokracovat, Ponechat lista nezmeni ani bajt, nova lista nahradi jen radky BAR_*
(zaloha appearance.conf.before-1.1), ochrana pres pkexec jen pri zmene, chyba/zruseni hesla nechava okno.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      systemd-run --user --scope -p TasksMax=300 -p MemoryMax=2G -p MemorySwapMax=0 -- timeout 900 \\
      python3 -m unittest packages/luxos-desktop/tests/test_luxos_upgrade_setup.py -v

Falesne programy: id (skupiny z FAKE_OUT_id), pkexec (zapise argumenty, kod FAKE_RC_pkexec).
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import lsl_app_harness as h

SKEL = "BAR_CLOCK=center\nBAR_TEXT=white\nBAR_COVER=clear\nBAR_SHADE=37\nBAR_SECONDS=yes\n"
# uzivatel 1.0.5 se svou listou a dalsimi volbami v tomtez souboru
MINE = "BAR_OPACITY=80\nWALLPAPER=/home/x/kocka.jpg\nBAR_CLOCK=right\nBAR_SHOW_CPU=1\nDOCK_OPACITY=50\nBAR_ORDER=sound,battery\n"
PROTECT_ROW = "Protect system files (read-only system)"


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-upgrade-setup")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="upgrade-", dir=h.private_dir()))
        self.env = h.base_env(self.tmp)
        self.env["PATH"] = str(h.fake_bin(self.tmp / "bin", ["id", "pkexec"])) + ":" + os.environ["PATH"]
        self.env["FAKE_OUT_id"] = "anna wheel audio"
        self.cfg = self.tmp / "config/luxos"
        self.cfg.mkdir(parents=True, exist_ok=True)
        (self.tmp / "skel.conf").write_text(SKEL)
        (self.tmp / "care.conf").write_text("MODE=carefree\nKERNEL=linux-luxos\n")
        self.env.update(LUXOS_SKEL_APPEARANCE=str(self.tmp / "skel.conf"), LUXOS_CARE_CONF=str(self.tmp / "care.conf"),
                        LUXOS_CARE_HELPER="/usr/lib/luxos/care/luxos-care-helper")
        self.appearance = self.cfg / "appearance.conf"
        self.appearance.write_text(MINE)
        (self.cfg / "whats-new-seen").write_text("1.0.5\n")

    def binary(self):
        return str(h.build("luxos-upgrade-setup"))

    def run_app(self, script, args=("--auto",)):
        app = h.X11App([self.binary(), *args], self.env, script, tmp=self.tmp)
        self.addCleanup(app.close)
        return app

    def state(self):
        p = self.cfg / "upgrade-1.1"
        return p.read_text().strip() if p.exists() else ""

    def calls(self):
        log = self.tmp / "fake.log"
        return [c for c in log.read_text().splitlines() if c.startswith("pkexec")] if log.exists() else []

    def quick(self):
        """--auto bez okna: musi hned skoncit (bez displeje)."""
        r = subprocess.run([self.binary(), "--auto"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


class NotNeeded(Base):
    def test_new_user_and_current_version(self):
        for seen in ("", "1.1.0", "1.1.1"):
            with self.subTest(seen=seen):
                (self.cfg / "whats-new-seen").write_text(seen)
                self.quick()
                self.assertEqual(self.state(), "")
                self.assertEqual(self.appearance.read_text(), MINE)

    def test_done(self):
        (self.cfg / "upgrade-1.1").write_text("done\n")
        self.quick()
        self.assertEqual(self.appearance.read_text(), MINE)


@unittest.skipUnless(h.HAVE_X11, "Xvfb, xdotool or dbus-run-session missing")
class Window(Base):
    def test_new_bar_by_default(self):
        app = self.run_app(["dump", "click Continue"])
        dump = app.wait_dump()
        self.assertIn("GtkLabel\tWelcome to LuxOS 1.1", dump)
        self.assertEqual(app.wait_exit(), 0)
        self.assertEqual(self.state(), "done")
        # jen radky BAR_* nahrazene vychozimi, ostatni volby beze zmeny
        self.assertEqual(self.appearance.read_text(), "WALLPAPER=/home/x/kocka.jpg\nDOCK_OPACITY=50\n" + SKEL)
        self.assertEqual((self.cfg / "appearance.conf.before-1.1").read_text(), MINE)
        # ochrana beze zmeny = zadne heslo
        self.assertEqual(self.calls(), [])

    def test_keep_my_bar(self):
        app = self.run_app(["switch New menu bar off", "click Continue"])
        self.assertEqual(app.wait_exit(), 0)
        self.assertEqual(self.appearance.read_text(), MINE)
        self.assertFalse((self.cfg / "appearance.conf.before-1.1").exists())
        self.assertEqual(self.state(), "done")

    def test_close_without_continue_changes_nothing_and_asks_again(self):
        app = self.run_app(["dump", "quit"])
        app.wait_dump()
        app.wait_exit()
        self.assertEqual(self.appearance.read_text(), MINE)
        self.assertEqual(self.state(), "pending")
        # Co je noveho mezitim oznaci 1.1 jako videnou: okno se ukaze i tak
        (self.cfg / "whats-new-seen").write_text("1.1.0\n")
        app = self.run_app(["dump", "click Continue"], args=("--auto",))
        self.assertIn("GtkLabel\tWelcome to LuxOS 1.1", app.wait_dump())
        app.wait_exit()
        self.assertEqual(self.state(), "done")

    def test_missing_skel_keeps_bar(self):
        os.unlink(self.tmp / "skel.conf")
        app = self.run_app(["click Continue"])
        app.wait_exit()
        self.assertEqual(self.appearance.read_text(), MINE)

    def test_protection_on(self):
        app = self.run_app(["dump", f"switch {PROTECT_ROW} on", "click Continue"])
        self.assertIn(f"GtkLabel\t{PROTECT_ROW}", app.wait_dump())
        self.assertEqual(app.wait_exit(), 0)
        self.assertEqual(self.calls(), ["pkexec /usr/lib/luxos/care/luxos-care-helper set-protect on"])
        self.assertEqual(self.state(), "done")

    def test_protection_off_when_on(self):
        (self.tmp / "care.conf").write_text("MODE=carefree\nPROTECT=yes\n")
        app = self.run_app([f"switch {PROTECT_ROW} off", "click Continue"])
        app.wait_exit()
        self.assertEqual(self.calls(), ["pkexec /usr/lib/luxos/care/luxos-care-helper set-protect off"])

    def test_protection_unchanged_no_password(self):
        (self.tmp / "care.conf").write_text("PROTECT=yes\n")
        app = self.run_app(["click Continue"])
        app.wait_exit()
        self.assertEqual(self.calls(), [])

    def test_cancelled_password_keeps_window(self):
        self.env["FAKE_RC_pkexec"] = "126"
        app = self.run_app([f"switch {PROTECT_ROW} on", "click Continue", "wait 800", "dump", "quit"])
        dump = app.wait_dump()
        self.assertIn("GtkLabel\tSystem protection was not changed.", dump)
        app.wait_exit()
        self.assertEqual(self.state(), "pending")
        self.assertEqual(len(self.calls()), 1)

    def test_not_admin_no_protection(self):
        self.env["FAKE_OUT_id"] = "anna audio"
        app = self.run_app(["dump", "click Continue"])
        dump = app.wait_dump()
        self.assertNotIn(f"GtkLabel\t{PROTECT_ROW}", dump)
        app.wait_exit()
        self.assertEqual(self.calls(), [])

    def test_czech(self):
        self.env["LANG"] = "cs_CZ.UTF-8"
        app = self.run_app(["dump", "wait 3000", "quit"])
        dump = app.wait_dump()
        self.assertIn("GtkLabel\tVítejte v LuxOS 1.1", dump)
        self.assertIn("GtkLabel\tNová horní lišta", dump)
        out = h.REPO / "out/upgrade-setup-test"
        out.mkdir(parents=True, exist_ok=True)
        app.shot(out / "upgrade-setup-cs-x11.png")
        app.wait_exit()


if __name__ == "__main__":
    unittest.main()
