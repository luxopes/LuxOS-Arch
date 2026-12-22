"""Dotykova obrazovka v luxwm/luxcomp pres harness scripts/wl-test (headless pixman, nikdy skutecna obrazovka).

Prsty posila privilegovany prikaz IPC test_touch (luxcomp_test_touch: stejna cesta jako zarizeni libinput, jen bez
prevodu souradnic zarizeni). wlt-client --touch ma wl_touch a vypisuje "touch down/motion/up/cancel", bez --touch
dotyk neumi a dostava ho jako leve tlacitko mysi ("button 272 down/up").

Spusteni:
  scripts/wl-test/fetch-sysroot.sh && packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    systemd-run --user --scope -p TasksMax=300 -- timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm_touch.py
"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_luxwm  # noqa: E402
import test_luxwm_ipc as ipc  # noqa: E402

GTK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clients", "gtk-window.py")
TITLE = 30          # zahlavi cizi aplikace (TITLEBAR height_compact)
INSET = 14          # stred prvniho semaforu (zavrit) od leveho okraje (inset_compact)


class Session(ipc.Session):
    def __init__(self, name):
        # klavesnice na obrazovce i bez dotykove obrazovky (dotyk jen z test_touch)
        super().__init__(name, env="LUXWM_TOUCH_OSK=1")
        with open(os.path.join(self.dir, "compositor.pid")) as f:
            top = int(f.read())
        kids = test_luxwm.children(top)
        self.pid = kids[0] if kids else top
        self.msg_priv = os.path.join(self.dir, "luxwm-msg-priv")
        shutil.copy(ipc.MSG, self.msg_priv)
        self.allow(self.msg_priv)
        # dotyk bez zarizeni: seat hlasi dotyk az od prvniho prikazu, klienti si wl_touch vezmou az pak
        self.touch("cancel 99", wait=0.2)

    def state(self):
        return test_luxwm.Session.state(self)

    def touch(self, *steps, wait=0.15):
        """luxwm-msg konci 1, kdyz luxwm prikaz odmitne (msg pak vyhodi chybu)"""
        for step in steps:
            self.msg("--raw", json.dumps({"cmd": "test_touch", "touch": step}), exe=self.msg_priv)
        time.sleep(wait)

    def focused(self):
        return test_luxwm.Session.focused(self)

    def client(self, title, app="test", size="400x300", wait=0.6, touch=False):
        args = [ipc.WLT, "run", self.dir, "--bg", "wlt-client", "--events", "--title", title, "--app-id", app,
                "--size", size]
        if touch:
            args.append("--touch")
        subprocess.run(args, check=True, capture_output=True, timeout=30)
        time.sleep(wait)

    def view(self, title):
        return self.state()["views"][title]

    def drag(self, x0, y0, x1, y1, steps=8, fid=0):
        moves = [f"move {fid} {x0 + (x1 - x0) * i // steps} {y0 + (y1 - y0) * i // steps}" for i in range(1, steps + 1)]
        self.touch(f"down {fid} {x0} {y0}", *moves, f"up {fid}")


@unittest.skipUnless(os.path.exists(os.path.join(ipc.BUILD, "luxwm")) and os.path.exists(ipc.MSG),
                     "build first: packages/luxwm/tests/build-host.sh")
class LuxwmTouch(unittest.TestCase):
    def setUp(self):
        self.s = Session(f"t{os.getpid() % 10000}{self._testMethodName[5:13]}")

    def tearDown(self):
        self.s.stop()

    def test_lock_cancels_active_touch(self):
        s = self.s
        s.client("Touch", touch=True)
        view = s.view("Touch")
        x, y = view["x"] + 50, view["y"] + TITLE + 60
        s.touch(f"down 0 {x} {y}")
        self.assertIn("touch down", s.clients_log())
        s.msg("--raw", '{"cmd":"lock_begin"}', exe=s.msg_priv)
        s.touch(f"move 0 {x + 30} {y}", "up 0")
        log = s.clients_log()
        self.assertIn("touch cancel", log)
        self.assertNotIn("touch motion", log)

    def log_since(self, mark):
        return self.s.clients_log()[mark:]

    def test_touch_client_gets_real_touch_and_focus(self):
        s = self.s
        s.client("Back", touch=True)
        s.client("Front", touch=True)
        back, front = s.view("Back"), s.view("Front")
        # mista, kde je jen zadni okno (kaskada: predni je vpravo dole)
        x, y = back["x"] + 20, back["y"] + 20
        self.assertFalse(front["x"] <= x < front["x"] + front["w"] and front["y"] <= y < front["y"] + front["h"])
        mark = len(s.clients_log())
        s.touch(f"down 0 {x} {y}", f"move 0 {x} {y + 40}", f"move 0 {x} {y + 80}", "up 0")
        log = self.log_since(mark)
        self.assertIn("touch down 0 20 20", log)
        self.assertIn("touch motion 0 20 100", log)
        self.assertIn("touch up 0", log)
        self.assertNotIn("button 272", log, "klient s wl_touch nedostava emulovanou mys")
        self.assertEqual(s.focused(), ["Back"], "dotyk okno zameri jako klik")
        self.assertIn("input kind 1", s.log(), "politika vi, ze se pouziva dotyk")

    def test_client_without_touch_gets_mouse_button(self):
        s = self.s
        s.client("Plain")
        v = s.view("Plain")
        mark = len(s.clients_log())
        s.touch(f"down 0 {v['x'] + 50} {v['y'] + 60}", "up 0")
        log = self.log_since(mark)
        self.assertIn("button 272 down", log)
        self.assertIn("button 272 up", log)
        self.assertNotIn("touch down", log)

    def test_close_button_by_finger(self):
        s = self.s
        s.client("Victim", touch=True)
        v = s.view("Victim")
        x, y = v["x"] + INSET, v["y"] - TITLE // 2
        s.touch(f"down 0 {x} {y}", "up 0", wait=0.6)
        self.assertNotIn("Victim", s.state()["views"], "klepnuti na cerveny semafor okno zavrelo")

    def test_drag_title_bar_moves_window(self):
        s = self.s
        s.client("Mover", touch=True)
        v = s.view("Mover")
        x, y = v["x"] + 200, v["y"] - TITLE // 2
        s.drag(x, y, x + 150, y + 100)
        moved = s.view("Mover")
        self.assertEqual((moved["x"] - v["x"], moved["y"] - v["y"]), (150, 100), "okno jede za prstem")

    def test_three_finger_swipe_switches_workspace_and_cancels_client(self):
        s = self.s
        s.client("App", touch=True)
        v = s.view("App")
        self.assertEqual(s.state()["workspace"], 1)
        cx, cy = v["x"] + 200, v["y"] + 150
        mark = len(s.clients_log())
        s.touch(*[f"down {i} {cx + i * 40} {cy}" for i in range(3)])
        for step in range(1, 6):
            s.touch(*[f"move {i} {cx + i * 40 - step * 40} {cy}" for i in range(3)], wait=0)
        s.touch(*[f"up {i}" for i in range(3)], wait=0.8)
        self.assertIn("touch cancel", self.log_since(mark), "aplikace prsty gesta nedostane")
        self.assertIn("gesture 1 3 3", s.log())
        self.assertEqual(s.state()["workspace"], 2, "3 prsty doleva = plocha vpravo")
        # zpet 4 prsty doprava
        s.touch(*[f"down {i} {300 + i * 40} 400" for i in range(4)])
        for step in range(1, 6):
            s.touch(*[f"move {i} {300 + i * 40 + step * 40} 400" for i in range(4)], wait=0)
        s.touch(*[f"up {i}" for i in range(4)], wait=0.8)
        self.assertEqual(s.state()["workspace"], 1)

    def test_three_finger_pinch_closes_window(self):
        s = self.s
        s.client("Pinched", touch=True)
        v = s.view("Pinched")
        cx, cy = v["x"] + 200, v["y"] + 150
        pts = [(cx - 120, cy - 80), (cx + 120, cy - 80), (cx, cy + 120)]
        s.touch(*[f"down {i} {x} {y}" for i, (x, y) in enumerate(pts)])
        for step in range(1, 6):
            f = 1 - step * 0.15
            s.touch(*[f"move {i} {int(cx + (x - cx) * f)} {int(cy + (y - cy) * f)}" for i, (x, y) in enumerate(pts)],
                    wait=0)
        s.touch(*[f"up {i}" for i in range(3)], wait=0.8)
        self.assertIn("gesture 2 3 5", s.log())
        self.assertNotIn("Pinched", s.state()["views"])

    def test_two_finger_tap_is_right_click(self):
        s = self.s
        s.client("Menu")
        v = s.view("Menu")
        x, y = v["x"] + 100, v["y"] + 100
        mark = len(s.clients_log())
        s.touch(f"down 0 {x} {y}", f"down 1 {x + 40} {y}", "up 0", "up 1")
        log = self.log_since(mark)
        self.assertIn("button 273 down", log, "klepnuti dvema prsty = prave tlacitko")
        self.assertIn("button 273 up", log)

    def test_two_finger_scroll_is_not_a_tap(self):
        s = self.s
        s.client("Scroll", touch=True)
        v = s.view("Scroll")
        x, y = v["x"] + 100, v["y"] + 100
        mark = len(s.clients_log())
        s.touch(f"down 0 {x} {y}", f"down 1 {x + 40} {y}", f"move 0 {x} {y + 60}", f"move 1 {x + 40} {y + 60}",
                "up 0", "up 1")
        log = self.log_since(mark)
        self.assertNotIn("button 273", log)
        self.assertEqual(log.count("touch down"), 2, "oba prsty jdou aplikaci (posouvani, priblizeni)")

    # ---- skutecne GTK 3 (wl_touch, headerbar sam posila xdg_toplevel.move s dotykovym serialem) ----

    def gtk(self, title, *extra):
        p = subprocess.Popen([sys.executable, "-u", GTK, "--title", title, *extra], env=self.s.env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.s.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "mapped")
        time.sleep(0.8)
        return p

    def test_gtk_headerbar_dragged_by_finger(self):
        s = self.s
        self.gtk("Header", "--headerbar")
        v = s.view("Header")
        x, y = v["x"] + 120, v["y"] + 15
        s.drag(x, y, x + 200, y + 120, steps=16)
        moved = s.view("Header")
        dx, dy = moved["x"] - v["x"], moved["y"] - v["y"]
        print(f"\n  GTK headerbar prstem: posun {dx},{dy} (prst 200,120)")
        # GTK zacne tahnout az po prahu, okno pak jede s prstem
        self.assertGreater(dx, 150)
        self.assertGreater(dy, 80)
        # po zvednuti prstu dalsi dotyk zase jde aplikaci
        p = self.gtk("Toggle", "--plain", "--toggle")
        t = s.view("Toggle")
        s.touch(f"down 0 {t['x'] + 100} {t['y'] + 100}", "up 0", wait=0.5)
        self.assertEqual(p.stdout.readline().strip(), "click", "klepnuti = klik v GTK")

    def test_text_field_tapped_shows_keyboard_mouse_does_not(self):
        s = self.s
        p = self.gtk("Form", "--plain", "--entry")
        v = s.view("Form")
        ex, ey = v["x"] + 100, v["y"] + 20      # textove pole nahore
        # mysi: pole se zameri, klavesnice ne
        subprocess.run([ipc.WLT, "input", s.dir, f"move {ex} {ey}", "click left"], check=True, capture_output=True)
        time.sleep(0.6)
        self.assertEqual(p.stdout.readline().strip(), "entry focus")
        log = s.log()
        self.assertIn("text input on", log, "GTK ohlasil aktivni pole (text-input-v3)")
        self.assertNotIn("osk auto-show", log, "klik mysi klavesnici neukaze")
        # druhe okno vezme fokus, pole se deaktivuje
        s.client("Elsewhere", touch=True)
        self.assertIn("text input off", s.log()[len(log):])
        # prstem: klepnuti do pole ukaze klavesnici
        mark = len(s.log())
        s.touch(f"down 0 {ex} {ey}", "up 0", wait=0.8)
        log = s.log()[mark:]
        self.assertIn("text input on", log)
        self.assertIn("osk auto-show", log, "klepnuti do pole ukaze klavesnici")
        # odchod z pole (jine okno prstem) ji zase schova
        e = s.view("Elsewhere")
        mark = len(s.log())
        s.touch(f"down 0 {e['x'] + 50} {e['y'] + 50}", "up 0", wait=0.8)
        self.assertIn("osk auto-hide", s.log()[mark:])

    def test_tap_into_field_that_is_active_already_shows_keyboard(self):
        """A text editor opens with the cursor in the text, so a tap does not change the active field."""
        s = self.s
        self.gtk("Form", "--plain", "--entry")
        v = s.view("Form")
        x, y = v["x"] + 100, v["y"] + 20
        subprocess.run([ipc.WLT, "input", s.dir, f"move {x} {y}", "click left"], check=True, capture_output=True)
        time.sleep(0.8)
        self.assertIn("text input on", s.log())
        self.assertNotIn("osk auto-show", s.log())
        s.touch(f"down 0 {x} {y}", "up 0", wait=0.8)
        self.assertEqual(s.log().count("osk auto-show"), 1)
        # the keyboard was closed by hand, the next tap opens it again
        s.touch(f"down 0 {x} {y}", "up 0", wait=0.8)
        self.assertEqual(s.log().count("osk auto-show"), 2)
        # selecting text by a drag is not a tap, a tap outside the field hides the keyboard
        s.drag(x, y, x + 60, y, steps=8)
        time.sleep(0.8)
        self.assertEqual(s.log().count("osk auto-show"), 2)
        s.touch(f"down 0 {x} {v['y'] + v['h'] - 20}", "up 0", wait=0.8)
        self.assertEqual(s.log().count("osk auto-show"), 2)
        self.assertIn("osk auto-hide", s.log())


if __name__ == "__main__":
    unittest.main()
