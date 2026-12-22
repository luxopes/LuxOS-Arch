"""Pero (stylus) v luxwm/luxcomp pres harness scripts/wl-test (headless pixman, nikdy skutecna obrazovka).

Pero posila privilegovany prikaz IPC test_tablet (luxcomp_test_tablet: falesny tablet wlr_tablet, udalosti jdou
stejnou cestou pres wlr_cursor jako z libinput). wlt-client --tablet ma tablet-v2 a vypisuje "pen in/down/motion/
pressure/up/button/out", bez --tablet pero neumi a dostava ho jako mys ("button 272 down/up").

Spusteni:
  scripts/wl-test/fetch-sysroot.sh && packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    systemd-run --user --scope -p TasksMax=300 -- timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm_tablet.py
"""
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_luxwm_ipc as ipc  # noqa: E402
import test_luxwm_touch as touch  # noqa: E402

BTN_STYLUS = 331
TITLE = touch.TITLE
INSET = touch.INSET


class Session(touch.Session):
    def __init__(self, name):
        super().__init__(name)
        # falesny tablet a pero vzniknou s prvnim prikazem, klienti s tablet-v2 je dostanou pri spusteni
        self.pen("out 0 0", wait=0.2)

    def pen(self, *steps, wait=0.15):
        for step in steps:
            self.msg("--raw", json.dumps({"cmd": "test_tablet", "pen": step}), exe=self.msg_priv)
        time.sleep(wait)

    def client(self, title, app="test", size="400x300", wait=0.6, touch=False, tablet=False):
        args = [ipc.WLT, "run", self.dir, "--bg", "wlt-client", "--events", "--title", title, "--app-id", app,
                "--size", size]
        if touch:
            args.append("--touch")
        if tablet:
            args.append("--tablet")
        subprocess.run(args, check=True, capture_output=True, timeout=30)
        time.sleep(wait)

    def stroke(self, x0, y0, x1, y1, steps=8, pressure=500):
        moves = [f"move {x0 + (x1 - x0) * i // steps} {y0 + (y1 - y0) * i // steps} {pressure}"
                 for i in range(1, steps + 1)]
        self.pen(f"in {x0} {y0}", "down", *moves, "up", "out")


@unittest.skipUnless(os.path.exists(os.path.join(ipc.BUILD, "luxwm")) and os.path.exists(ipc.MSG),
                     "build first: packages/luxwm/tests/build-host.sh")
class LuxwmTablet(unittest.TestCase):
    def setUp(self):
        self.s = Session(f"p{os.getpid() % 10000}{self._testMethodName[5:13]}")

    def tearDown(self):
        self.s.stop()

    def log_since(self, mark):
        return self.s.clients_log()[mark:]

    def test_lock_cancels_active_stylus(self):
        s = self.s
        s.client("Canvas", tablet=True)
        view = s.view("Canvas")
        x, y = view["x"] + 40, view["y"] + TITLE + 40
        s.pen(f"in {x} {y}", "down")
        self.assertIn("pen down", s.clients_log())
        s.msg("--raw", '{"cmd":"lock_begin"}', exe=s.msg_priv)
        s.pen(f"move {x + 30} {y} 500", "up", "out")
        log = s.clients_log()
        self.assertIn("pen out", log)
        self.assertNotIn("pen pressure 32767", log)

    def test_tablet_client_gets_pen_with_pressure_and_focus(self):
        s = self.s
        s.client("Back", tablet=True)
        s.client("Front", tablet=True)
        back = s.view("Back")
        x, y = back["x"] + 20, back["y"] + 20
        mark = len(s.clients_log())
        s.stroke(x, y, x, y + 80)
        log = self.log_since(mark)
        self.assertIn("pen in", log)
        self.assertIn("pen motion 20 20", log)
        self.assertIn("pen down", log)
        self.assertIn("pen motion 20 100", log)
        self.assertIn("pen pressure 32767", log, "tlak 0.5 = polovina rozsahu 65535")
        self.assertIn("pen up", log)
        self.assertIn("pen out", log)
        self.assertNotIn("button 272", log, "aplikace s tablet-v2 nedostava emulovanou mys")
        self.assertEqual(s.focused(), ["Back"], "hrot okno zameri jako klik")
        self.assertIn("input kind 4", s.log(), "politika vi, ze se pouziva pero")

    def test_stroke_leaving_window_stays_with_it(self):
        """tah zacaty v okne zustava oknu az do zvednuti hrotu (jako drzene tlacitko mysi)"""
        s = self.s
        s.client("Canvas", tablet=True)
        v = s.view("Canvas")
        x, y = v["x"] + 380, v["y"] + 100
        mark = len(s.clients_log())
        s.stroke(x, y, x + 100, y)
        log = self.log_since(mark)
        self.assertIn("pen motion 480 100", log, "souradnice mimo okno vuci nemu")
        self.assertEqual(log.count("pen in"), 1)

    def test_client_without_tablet_gets_mouse(self):
        s = self.s
        s.client("Plain")
        v = s.view("Plain")
        x, y = v["x"] + 50, v["y"] + 60
        mark = len(s.clients_log())
        s.pen(f"in {x} {y}", "down", "up")
        log = self.log_since(mark)
        self.assertIn("button 272 down", log, "hrot = leve tlacitko")
        self.assertIn("button 272 up", log)
        # tlacitko pera pri vznaseni = prave tlacitko (kontextova nabidka)
        mark = len(s.clients_log())
        s.pen(f"press {BTN_STYLUS}", f"release {BTN_STYLUS}", "out")
        log = self.log_since(mark)
        self.assertIn("button 273 down", log)
        self.assertIn("button 273 up", log)
        self.assertNotIn("pen in", log)

    def test_close_button_by_pen(self):
        s = self.s
        s.client("Victim", tablet=True)
        v = s.view("Victim")
        x, y = v["x"] + INSET, v["y"] - TITLE // 2
        s.pen(f"in {x} {y}", "down", "up", "out", wait=0.6)
        self.assertNotIn("Victim", s.state()["views"], "klepnuti perem na cerveny semafor okno zavrelo")

    def test_drag_title_bar_by_pen(self):
        s = self.s
        s.client("Mover", tablet=True)
        v = s.view("Mover")
        x, y = v["x"] + 200, v["y"] - TITLE // 2
        s.stroke(x, y, x + 150, y + 100, pressure=0)
        moved = s.view("Mover")
        self.assertEqual((moved["x"] - v["x"], moved["y"] - v["y"]), (150, 100), "okno jede za perem")

    def test_palm_ignored_while_pen_near(self):
        s = self.s
        s.client("Paper", touch=True, tablet=True)
        v = s.view("Paper")
        x, y = v["x"] + 100, v["y"] + 100
        mark = len(s.clients_log())
        s.pen(f"in {x} {y}")
        s.touch(f"down 0 {x + 50} {y + 50}", f"move 0 {x + 60} {y + 60}", "up 0")
        s.pen("down", f"move {x + 30} {y} 400", "up", "out")
        log = self.log_since(mark)
        self.assertNotIn("touch down", log, "dlan pri psani perem neklika")
        self.assertIn("pen down", log)
        # pero pryc: dotyk zase funguje
        mark = len(s.clients_log())
        s.touch(f"down 0 {x + 50} {y + 50}", "up 0")
        self.assertIn("touch down 0 150 150", self.log_since(mark))

    # ---- skutecne GTK 3 (tablet-v2, headerbar sam posila xdg_toplevel.move se serialem pera) ----

    def gtk(self, title, *extra):
        p = subprocess.Popen([sys.executable, "-u", touch.GTK, "--title", title, *extra], env=self.s.env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.s.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "mapped")
        time.sleep(0.8)
        return p

    def test_gtk_pen_click_and_headerbar_drag(self):
        s = self.s
        p = self.gtk("Toggle", "--plain", "--toggle")
        t = s.view("Toggle")
        s.pen(f"in {t['x'] + 100} {t['y'] + 100}", "down", "up", "out", wait=0.5)
        self.assertEqual(p.stdout.readline().strip(), "click", "klepnuti perem = klik v GTK")
        self.gtk("Header", "--headerbar")
        v = s.view("Header")
        x, y = v["x"] + 120, v["y"] + 15
        s.stroke(x, y, x + 200, y + 120, steps=16, pressure=0)
        moved = s.view("Header")
        dx, dy = moved["x"] - v["x"], moved["y"] - v["y"]
        print(f"\n  GTK headerbar perem: posun {dx},{dy} (pero 200,120)")
        self.assertGreater(dx, 120)  # GTK starts to drag later on a busy computer
        self.assertGreater(dy, 80)

    def test_pen_tap_in_text_field_shows_keyboard(self):
        s = self.s
        p = self.gtk("Form", "--plain", "--entry")
        v = s.view("Form")
        ex, ey = v["x"] + 100, v["y"] + 20
        mark = len(s.log())
        s.pen(f"in {ex} {ey}", "down", "up", wait=0.8)
        self.assertEqual(p.stdout.readline().strip(), "entry focus")
        log = s.log()[mark:]
        self.assertIn("text input on", log)
        self.assertIn("osk auto-show", log, "klepnuti perem do pole ukaze klavesnici")
        s.pen("down", "up", wait=0.8)
        self.assertEqual(s.log()[mark:].count("osk auto-show"), 2, "tap into a field that is active already")
        s.pen("out")


if __name__ == "__main__":
    unittest.main()
