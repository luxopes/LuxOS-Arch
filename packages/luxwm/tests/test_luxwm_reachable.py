"""Zahlavi okna zustava dosazitelne (pripominka 28): okno zatazene pod listu uz neslo chytit ani zavrit.

Presun mysi (jadro, input.c keep_reachable), obnoveni z maximalizace a zmena pouzitelne plochy (luxwm keep_reachable)
a presun se Super kdekoli v okne.

  packages/luxwm/tests/build-host.sh
  scripts/wl-test/run-all packages/luxwm/tests/test_luxwm_reachable.py
"""
import os
import signal
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_luxwm import BAR, BUILD, TITLE, H, W, Session, frame  # noqa: E402

REACH_X = 100


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")), "build first: packages/luxwm/tests/build-host.sh")
class Reachable(unittest.TestCase):
    def setUp(self):
        self.s = Session()
        self.addCleanup(self.s.stop)

    def tearDown(self):
        self.assertNotIn("error in", self.s.log())
        self.assertNotIn("LSL callback error", self.s.log())

    def view(self, title):
        return self.s.state()["views"][title]

    def drag_title(self, title, to_x, to_y):
        v = self.view(title)
        x, y = v["x"] + v["w"] // 2, v["y"] - TITLE // 2
        self.s.input(f"drag {x} {y} {to_x} {to_y} 400", wait=0.5)
        return self.view(title)

    def drag_frame_to(self, title, left, top):
        w = self.view(title)["w"]
        return frame(self.drag_title(title, left + w // 2, top + TITLE // 2))

    def test_drag_snaps_to_screen_and_releases(self):
        s = self.s
        s.bar()
        s.client("A")
        x, y, w, h = frame(self.view("A"))
        start_x, start_y = x + w // 2, y + TITLE // 2
        # Kazdy wlt input pouziva vlastni virtualni mys, cely tah musi probehnout v jednom volani.
        s.input(f"move {start_x} {start_y}", "down", f"move {w // 2 + 6} {start_y}",
                f"move {w // 2 + 13} {start_y}", "up")
        self.assertEqual(frame(self.view("A")), (0, y, w, h))
        s.input(f"move {w // 2} {start_y}", "down", f"move {w // 2 + 6} {start_y}",
                f"move {w // 2 + 22} {start_y}", "up", wait=0.5)
        self.assertEqual(frame(self.view("A"))[0], 22)
        self.assertEqual(self.drag_frame_to("A", W - w - 6, H - h - 7), (W - w, H - h, w, h))
        self.assertEqual(self.drag_frame_to("A", 6, BAR + 7), (0, BAR, w, h))

    def test_window_shown_maximized_fills_the_usable_area(self):
        s = self.s
        s.bar()
        s.client("A", extra=("--maximized",))
        self.assertEqual(frame(self.view("A")), (0, BAR, W, H - BAR))
        s.input("key super+Up", wait=0.6)
        _, y, w, h = frame(self.view("A"))
        self.assertGreaterEqual(y, BAR)
        self.assertLess(w, W)
        self.assertLess(h, H - BAR)

    def test_drag_snaps_on_each_monitor_and_can_cross(self):
        self.s = Session(env="WLR_HEADLESS_OUTPUTS=2")
        self.addCleanup(self.s.stop)
        self.s.client("A")
        _, _, w, h = frame(self.view("A"))
        self.assertEqual(self.drag_frame_to("A", W - w - 6, 200), (W - w, 200, w, h))
        self.assertEqual(self.drag_frame_to("A", W - 100, 200), (W - 100, 200, w, h))
        self.assertEqual(self.drag_frame_to("A", W + 6, 200), (W, 200, w, h))

    def test_drag_can_snap_to_a_closer_edge_on_the_other_side(self):
        s = self.s
        s.client("Left", size="250x260")
        self.drag_frame_to("Left", 150, 200)
        s.client("Right", size="250x260")
        self.drag_frame_to("Right", 814, 200)
        s.client("A")
        self.drag_frame_to("A", 500, 300)
        x, y, w, h = frame(self.view("A"))
        start_y = y + TITLE // 2
        s.input(f"move {x + w // 2} {start_y}", "down", f"move {404 + w // 2} {start_y}",
                f"move {412 + w // 2} {start_y}", "up")
        self.assertEqual(frame(self.view("A")), (414, y, w, h))

    def test_drag_snaps_to_windows_on_current_workspace(self):
        s = self.s
        s.client("Target")
        self.drag_frame_to("Target", 650, 200)
        s.client("A")
        self.drag_frame_to("A", 100, 220)
        tx, ty, tw, th = frame(self.view("Target"))
        _, _, w, h = frame(self.view("A"))
        self.assertEqual(self.drag_frame_to("A", tx - w - 6, ty + 5), (tx - w, ty, w, h))
        self.assertEqual(self.drag_frame_to("A", tx + 5, ty + th + 6), (tx, ty + th, w, h))
        far_y = ty + th + 60
        self.assertEqual(self.drag_frame_to("A", tx - w - 6, far_y), (tx - w - 6, far_y, w, h))
        s.input(f"move {tx + tw // 2} {ty + th // 2}", "click", "key ctrl+super+shift+2")
        self.assertEqual(s.state()["workspace"], 1)
        self.assertEqual(self.drag_frame_to("A", tx - w - 6, ty + 5), (tx - w - 6, ty + 5, w, h))

    def test_drag_snap_settings_reload_independently(self):
        s = self.s
        s.client("Target")
        self.drag_frame_to("Target", 650, 200)
        s.client("A")
        self.drag_frame_to("A", 100, 220)
        _, _, w, h = frame(self.view("A"))
        cfg = Path(s.dir, "config", "luxwm", "luxwm.conf")
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text("snap_to_border = no\nsnap_to_windows = yes\n")
        os.kill(s.pid, signal.SIGHUP)
        self.assertEqual(self.drag_frame_to("A", 6, 100), (6, 100, w, h))
        self.assertEqual(self.drag_frame_to("A", 650 - w - 6, 205), (650 - w, 200, w, h))
        cfg.write_text("snap_to_border = yes\nsnap_to_windows = no\n")
        os.kill(s.pid, signal.SIGHUP)
        self.assertEqual(self.drag_frame_to("A", 6, 100), (0, 100, w, h))
        self.assertEqual(self.drag_frame_to("A", 650 - w - 6, 205), (650 - w - 6, 205, w, h))

    def test_drag_window_frame(self):
        s = self.s
        s.client("A")
        a = self.view("A")
        x, y = a["x"] + a["w"] - 2, a["y"] + a["h"] - 2
        s.input(f"drag {x} {y} {x + 80} {y + 60} 350")
        b = self.view("A")
        self.assertEqual(frame(b), (a["x"], a["y"] - TITLE, a["w"] + 80, a["h"] + 60 + TITLE))
        x, y = b["x"] + 2, b["y"] - TITLE + 2
        s.input(f"drag {x} {y} {x + 70} {y + 40} 350")
        c = self.view("A")
        self.assertEqual((c["x"], c["y"], c["w"], c["h"]),
                         (b["x"] + 70, b["y"] + 40, b["w"] - 70, b["h"] - 40))

    def test_drag_client_decorated_window_edge_shrinks_window(self):
        self.s.client("ClientFrame", size="600x420", extra=("--client-decorated",))
        view = self.view("ClientFrame")
        self.assertEqual(view["top"], 0)
        x, y, w, h = frame(view)
        right, middle = x + w - 2, y + h // 2
        self.s.input(f"drag {right} {middle} {right - 120} {middle} 350")
        self.assertEqual(frame(self.view("ClientFrame")), (x, y, w - 120, h))

    def test_client_knows_about_the_resize(self):
        s = self.s
        s.client("A", size="600x420")
        x, y, w, h = frame(self.view("A"))
        right, middle = x + w - 2, y + h // 2
        s.input(f"drag {right} {middle} {right - 120} {middle} 350")
        self.drag_title("A", 640, 300)
        with open(os.path.join(s.dir, "clients.log")) as f:
            states = [line.strip() for line in f if line.startswith("resizing")]
        self.assertEqual(states, ["resizing 1", "resizing 0"])

    def test_drag_under_bar_and_off_screen(self):
        s = self.s
        s.bar()
        s.client("A")
        # nahoru pres listu az za horni okraj: ram konci pod listou
        a = self.drag_title("A", 640, -300)
        self.assertEqual(frame(a)[1], BAR, frame(a))
        # zavrit jde: semafor je na obrazovce (cervene kolecko)
        r, g, b = s.pixel(a["x"] + 18, a["y"] - TITLE // 2)
        self.assertTrue(r > 180 and g < 140, (r, g, b))
        # dolu za spodni okraj: zahlavi zustava cele nad spodkem
        a = self.drag_title("A", 640, H + 300)
        self.assertEqual(frame(a)[1], H - TITLE, frame(a))
        # vpravo a vlevo za okraj (chyceno u kraje okna, kurzor zustava na obrazovce): kus okna zustava
        a = self.view("A")
        s.input("keydown super", f"drag {a['x'] + 5} {a['y'] + 150} {W + 900} 400 400", "keyup super", wait=0.5)
        a = self.view("A")
        self.assertEqual(a["x"], W - REACH_X)
        s.input(f"drag {a["x"] + 80} {a["y"] - TITLE // 2} 900 400 400", wait=0.5)
        a = self.view("A")
        s.input(f"drag {a['x'] + a['w'] - 10} {a['y'] - TITLE // 2} -900 400 400", wait=0.5)
        a = self.view("A")
        self.assertEqual(a["x"] + a["w"], REACH_X)
        s.shot("reachable-left.png")
        # zpet doprostred jde (za kus zahlavi u okraje)
        s.input(f"drag {REACH_X // 2} {a['y'] - TITLE // 2} 640 300 400", wait=0.5)
        a = self.view("A")
        self.assertGreater(a["x"], 200)

    def test_super_drag_anywhere(self):
        s = self.s
        s.client("A", size="400x300")
        a = self.view("A")
        cx, cy = a["x"] + 200, a["y"] + 150
        log = os.path.join(s.dir, "clients.log")
        before = open(log).read().count("button")
        s.input("keydown super", f"drag {cx} {cy} {cx + 120} {cy + 60} 400", "keyup super", wait=0.5)
        b = self.view("A")
        self.assertEqual((b["x"] - a["x"], b["y"] - a["y"]), (120, 60))
        self.assertEqual(open(log).read().count("button"), before, "the client must not get the Super+click")
        self.assertNotIn("super alone", s.log(), "Super+drag must not open the Launchpad on release")
        # pod listu ani se Super
        s.bar()
        b = self.view("A")
        s.input("keydown super", f"drag {b['x'] + 200} {b['y'] + 150} {b['x'] + 200} -400 400", "keyup super", wait=0.5)
        self.assertEqual(frame(self.view("A"))[1], BAR)
        # bez Super klik do okna dostane klient a okno stoji
        b = self.view("A")
        s.input(f"drag {b['x'] + 200} {b['y'] + 150} {b['x'] + 300} {b['y'] + 200} 300", wait=0.5)
        self.assertEqual(self.view("A")["x"], b["x"])
        self.assertGreater(open(log).read().count("button"), before)

    def test_restore_and_taller_bar(self):
        s = self.s
        s.bar()
        s.client("A")
        a = self.drag_title("A", 640, 0)
        self.assertEqual(frame(a)[1], BAR)
        s.input("key super+Up", wait=0.6)
        self.assertEqual(self.view("A")["maximized"], 1)
        # druha lista: pouzitelna plocha zacina niz, obnovene okno nesmi skoncit pod ni
        s.bar(40)
        top = s.state()["usable"][1]
        self.assertEqual(top, BAR + 40)
        s.input("key super+Up", wait=0.6)
        a = self.view("A")
        self.assertEqual((a["maximized"], frame(a)[1]), (0, top), frame(a))

    def test_client_move_only_during_held_press(self):
        """xdg_toplevel.move plati jen se serialem stisku, ktery uzivatel v okne prave drzi (jako zahlavi CSD).
        Zadost se starym serialem po uvolneni tlacitka okno nesmi prilepit k ukazateli."""
        s = self.s
        s.client("Drag", size="300x200", extra=("--drag",))
        s.client("Late", size="300x200", extra=("--late-move",))
        d, late = self.view("Drag"), self.view("Late")
        self.assertNotEqual((d["x"], d["y"]), (late["x"], late["y"]))
        # opozdena zadost: klik a pak pohyb bez tlacitka, okno stoji
        x, y = late["x"] + 150, late["y"] + 100
        s.input(f"move {x} {y}", "click", f"move {x + 120} {y + 80}", f"move {x + 160} {y + 90}", wait=0.5)
        log = open(os.path.join(s.dir, "clients.log")).read()
        self.assertIn("request move", log)
        moved = self.view("Late")
        self.assertEqual((moved["x"], moved["y"]), (late["x"], late["y"]), "late move refused")
        # dalsi klik do jineho okna funguje normalne (zadny visici grab)
        s.client("Other", size="200x150", wait=0.6)
        o = self.view("Other")
        s.input(f"move {o['x'] + 50} {o['y'] + 50}", "click", wait=0.4)
        self.assertEqual(s.state()["views"]["Other"]["focused"], 1)
        # platna zadost behem stisku: okno jede za ukazatelem
        d = self.view("Drag")
        x, y = d["x"] + 150, d["y"] + 100
        s.input(f"drag {x} {y} {x + 100} {y + 60} 300", wait=0.5)
        moved = self.view("Drag")
        self.assertEqual((moved["x"] - d["x"], moved["y"] - d["y"]), (100, 60))

    def test_maximized_window_dragged_by_its_title_bar(self):
        """A click keeps the window maximized, a drag gives it its size back and keeps it under the pointer."""
        s = self.s
        s.client("Plain", size="400x300")
        s.client("Own", size="400x300", extra=("--drag",))
        for title, offset in (("Plain", -TITLE // 2), ("Own", 10)):
            old = self.view(title)
            s.input(f"move {old['x'] + 200} {old['y'] + 150}", "click", "key super+Up", wait=0.6)
            big = self.view(title)
            self.assertEqual(big["maximized"], 1)
            x, y = big["x"] + big["w"] * 3 // 4, big["y"] + offset
            s.input(f"move {x} {y}", "click", wait=0.6)
            self.assertEqual(self.view(title)["maximized"], 1, "a click must not restore it")
            s.input(f"drag {x} {y} {x - 200} {y + 200} 400", wait=0.6)
            v = self.view(title)
            self.assertEqual((title, v["maximized"], v["w"], v["h"]), (title, 0, old["w"], old["h"]))
            self.assertAlmostEqual(v["x"] + v["w"] * 3 // 4, x - 200, delta=8)
            self.assertAlmostEqual(v["y"] + offset, y + 200, delta=2)

    def test_super_tap_opens_launchpad_only_alone(self):
        s = self.s
        s.client("A", size="400x300")
        a = self.view("A")
        # Super + kolecko ani Super + klik nejsou samotny Super
        s.input(f"move {a['x'] + 100} {a['y'] + 100}", "keydown super", "scroll 1", "keyup super", wait=0.4)
        s.input("keydown super", "click", "keyup super", wait=0.4)
        self.assertNotIn("super alone", s.log())
        s.input("key super", wait=0.4)
        self.assertEqual(s.log().count("super alone"), 1)


if __name__ == "__main__":
    unittest.main()
