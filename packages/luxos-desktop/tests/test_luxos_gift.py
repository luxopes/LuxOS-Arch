#!/usr/bin/env python3
"""The Christmas gift (luxos-gift): when it appears, opening it, and that the presents stay secret until then."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest

import lsl_app_harness as h

BEFORE = "1798120799"       # 24 December 2026 14:59:59 CET
OPENS = "1798120800"
LAST_CHRISTMAS_DAY = "1798325999"   # 26 December 23:59:59 CET
AFTER_CHRISTMAS = "1799276400"
WALLPAPERS = h.REPO / "packages/luxos-branding/files/wallpapers"
FILES = h.REPO / "packages/luxos-desktop/files"


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc is not installed")
    h.build("luxos-gift")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gift-", dir=h.private_dir()))
        sounds = self.tmp / "sounds"
        sounds.mkdir()
        for name in ("jingle-bells.oga", "snow-waltz.oga", "SOURCES.md"):
            (sounds / name).touch()
        self.env = h.base_env(self.tmp)
        fake = h.fake_bin(self.tmp / "bin", ["luxos-appearance", "paplay", "luxos-clock-app"])
        self.env.update(PATH=f"{fake}:{os.environ['PATH']}", LUXOS_GIFT_NOW=OPENS,
                        LUXOS_GIFT_WALLPAPERS=str(WALLPAPERS), LUXOS_GIFT_SOUNDS=str(sounds))
        self.opened = self.tmp / "config/luxos/gift-2026-opened"

    def calls(self):
        log = self.tmp / "fake.log"
        return log.read_text().splitlines() if log.exists() else []


class When(Base):
    def shows_window(self):
        """Without a display the program fails as soon as it wants to show the window."""
        result = subprocess.run([h.build("luxos-gift"), "--auto"], env=dict(self.env, DISPLAY=":nonexistent"),
                                capture_output=True, timeout=20)
        return result.returncode != 0

    def test_not_before_the_time(self):
        self.env["LUXOS_GIFT_NOW"] = BEFORE
        self.assertFalse(self.shows_window())

    def test_from_the_time_until_the_end_of_christmas(self):
        self.assertTrue(self.shows_window())
        # also on a computer where LuxOS was installed during Christmas
        self.env["LUXOS_GIFT_NOW"] = LAST_CHRISTMAS_DAY
        self.assertTrue(self.shows_window())
        self.env["LUXOS_GIFT_NOW"] = AFTER_CHRISTMAS
        self.assertFalse(self.shows_window())

    def test_only_until_it_is_opened(self):
        self.opened.parent.mkdir(parents=True, exist_ok=True)
        self.opened.touch()
        self.assertFalse(self.shows_window())

    def test_timer_has_the_same_time(self):
        line = next(x for x in (FILES / "systemd-user/luxos-gift.timer").read_text().splitlines() if x.startswith("OnCalendar="))
        out = subprocess.run(["date", "+%s", "-d", 'TZ="Europe/Prague" ' + line.split("=")[1].replace(" Europe/Prague", "")],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), OPENS)


class Server(BaseHTTPRequestHandler):
    """Plays the LuxAI account: only the session "good" gets the credits."""
    def do_POST(self):
        self.server.requests.append((self.path, self.headers["Cookie"], self.headers["X-Lux-Client"]))
        ok = self.headers["Cookie"] == "lux_account_session=good"
        body = json.dumps({"credits": 20000} if ok else {"error": self.server.error[1]}).encode()
        self.send_response(200 if ok else self.server.error[0])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


class Credits(Base):
    def setUp(self):
        super().setUp()
        self.server = HTTPServer(("127.0.0.1", 0), Server)
        self.server.requests, self.server.error = [], (401, "auth")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env["LUXAI_ORIGIN"] = f"http://127.0.0.1:{self.server.server_port}"

    def sign_in(self, token):
        account = self.tmp / "config/luxai/account.json"
        account.parent.mkdir(parents=True, exist_ok=True)
        account.write_text(json.dumps({"sessionToken": token}))

    def claim(self):
        return subprocess.run([h.build("luxos-gift"), "--claim"], env=self.env, timeout=30).returncode

    def test_signed_in(self):
        self.sign_in("good")
        self.assertEqual(self.claim(), 0)
        self.assertEqual(self.server.requests, [("/api/gift/christmas-2026", "lux_account_session=good", "luxos")])

    def test_not_signed_in(self):
        self.assertEqual(self.claim(), 2)
        self.assertEqual(self.server.requests, [])

    def test_expired_session_asks_to_sign_in(self):
        self.sign_in("old")
        self.assertEqual(self.claim(), 2)

    def test_refused_or_offline(self):
        self.sign_in("old")
        self.server.error = (403, "gift_closed")
        self.assertEqual(self.claim(), 1)
        self.env["LUXAI_ORIGIN"] = "http://127.0.0.1:1"
        self.assertEqual(self.claim(), 1)

    @unittest.skipUnless(h.HAVE_WAYLAND, "luxwm (LUXWM_BUILD) or wl-test sysroot missing")
    def test_button_signs_in_first(self):
        good = self.tmp / "config/luxai/account.json"
        login = self.tmp / "bin/luxos-account"
        login.unlink(missing_ok=True)
        login.write_text(f"#!/bin/sh\nmkdir -p {good.parent}\necho '{{\"sessionToken\": \"good\"}}' >{good}\n")
        login.chmod(0o755)
        app = h.WaylandApp([str(h.build("luxos-gift"))], self.env, ["click Open the Gift", "wait 2500", "click Get the Credits",
                           "wait 3000", "dump", "wait 9000"], tmp=self.tmp)
        self.addCleanup(app.close)
        self.assertTrue(any("The credits are in your LuxAI account." in line for line in app.wait_dump()))
        out = h.REPO / "out/gift-test"
        out.mkdir(parents=True, exist_ok=True)
        app.shot(out / "credits.png")
        self.assertEqual(len(self.server.requests), 1)


@unittest.skipUnless(h.HAVE_WAYLAND, "luxwm (LUXWM_BUILD) or wl-test sysroot missing")
class Window(Base):
    def run_app(self, name, script, *arguments):
        app = h.WaylandApp([str(h.build(name)), *arguments], self.env, script, tmp=self.tmp)
        self.addCleanup(app.close)
        return app

    def test_open_and_use_the_presents(self):
        app = self.run_app("luxos-gift", ["dump", "wait 2000", "click Open the Gift", "wait 3000", "click Christmas Lantern",
                                          "click Snow Waltz", "wait 300", "click Open Clock", "dump", "click Done"], "--auto")
        first = app.wait_dump(1)
        self.assertIn("GtkButton\tOpen the Gift", first)
        self.assertFalse(self.opened.exists(), "closing the box without opening shows it again next time")
        second = app.wait_dump(2)
        self.assertIn("GtkButton\tChristmas Lantern [current]", second)
        self.assertFalse(any("SOURCES" in line for line in second))
        app.wait_exit()
        self.assertTrue(self.opened.exists())
        calls = self.calls()
        self.assertIn(f"luxos-appearance wallpaper {WALLPAPERS}/luxos-christmas-lantern.jpg", calls)
        self.assertIn(f"paplay {self.tmp}/sounds/jingle-bells.oga", calls)
        self.assertIn(f"paplay {self.tmp}/sounds/snow-waltz.oga", calls)
        self.assertTrue(any(c.startswith(("luxos-clock-app", "systemd-run")) for c in calls), calls)

    def test_opens_with_the_mouse(self):
        """A real click: the confetti lie over the button and must let it through."""
        app = self.run_app("luxos-gift", ["wait 1000", "dump", "wait 15000"])
        app.wait_dump()
        subprocess.run([h.WLT, "input", app.session, "move 683 604", "click"], check=True, timeout=20)
        for _ in range(50):
            if self.opened.exists():
                return
            time.sleep(0.1)
        app.shot(h.REPO / "out/gift-test/click.png")
        self.fail("the click did not open the box")

    def test_without_ringtones(self):
        self.env["LUXOS_GIFT_SOUNDS"] = str(self.tmp / "missing")
        app = self.run_app("luxos-gift", ["click Open the Gift", "wait 2500", "dump", "click Done"])
        dump = app.wait_dump()
        self.assertNotIn("GtkButton\tOpen Clock", dump)
        self.assertIn("GtkButton\tChristmas Tram", dump)
        app.wait_exit()

    def test_czech_fits(self):
        self.env["LANG"] = "cs_CZ.UTF-8"
        app = self.run_app("luxos-gift", ["click Otevřít dárek", "wait 2500", "dump", "wait 9000"])
        self.assertIn("GtkButton\tHotovo", app.wait_dump())
        time.sleep(0.5)
        out = h.REPO / "out/gift-test"
        out.mkdir(parents=True, exist_ok=True)
        app.shot(out / "gift-cs.png")


class Icon(unittest.TestCase):
    def test_gift_has_its_own_icon(self):
        files = h.REPO / "packages/luxos-desktop/files"
        launcher = (files / "applications/luxos-gift.desktop").read_text()
        self.assertIn("\nIcon=luxos-gift\n", launcher)
        self.assertTrue((files / "icons/luxos-gift.svg").exists())


class Secret(Base):
    def test_screen_saver_shows_the_wallpapers_only_from_an_opened_gift(self):
        saver = h.build("luxos-screensaver")
        self.env["LUXOS_SCREENSAVER_WALLS"] = str(WALLPAPERS)
        self.opened.parent.mkdir(parents=True, exist_ok=True)
        for moment, opened, count in ((BEFORE, False, 0), (OPENS, False, 0), (AFTER_CHRISTMAS, False, 4), (OPENS, True, 4)):
            self.env["LUXOS_GIFT_NOW"] = moment
            if opened:
                self.opened.touch()
            out = subprocess.run([saver, "--walls"], env=self.env, capture_output=True, text=True, timeout=20).stdout
            names = ("silent-night", "christmas-tram", "northern-lights", "christmas-lantern")
            self.assertEqual(sum(name in out for name in names), count, (moment, opened))


if __name__ == "__main__":
    unittest.main()
