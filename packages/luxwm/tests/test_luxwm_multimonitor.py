"""Vice monitoru v luxwm/luxcomp pres harness scripts/wl-test (headless pixman, nikdy skutecna obrazovka).

Druhy monitor pripoji privilegovany prikaz IPC test_output (jen headless backend), vpravo od prvniho.

Spusteni:
  scripts/wl-test/fetch-sysroot.sh && packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm_multimonitor.py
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
from test_luxwm_csd import have_gtk  # noqa: E402

W = ipc.W
TITLE = touch.TITLE


@unittest.skipUnless(os.path.exists(os.path.join(ipc.BUILD, "luxwm")) and os.path.exists(ipc.MSG),
                     "build first: packages/luxwm/tests/build-host.sh")
class MultiMonitor(unittest.TestCase):
    def setUp(self):
        self.s = touch.Session(f"m{os.getpid() % 10000}{self._testMethodName[5:13]}")
        self.addCleanup(self.s.stop)
        reply = json.loads(self.s.msg("--raw", json.dumps({"cmd": "test_output", "add": f"{W}x800"}),
                                      exe=self.s.msg_priv).stdout)
        self.assertEqual(reply.get("output"), "HEADLESS-2", reply)
        # wlt input prevadi absolutni souradnice pres velikost celeho rozvrzeni
        with open(os.path.join(self.s.dir, "layout"), "w") as f:
            f.write(f"{2 * W}x800")
        time.sleep(0.5)

    def client(self, title, *extra, size="600x300"):
        subprocess.run([ipc.WLT, "run", self.s.dir, "--bg", "wlt-client", "--events", "--title", title,
                        "--size", size, *extra], check=True, capture_output=True, timeout=30)
        time.sleep(0.6)

    def open_dialog_owner(self):
        self.s.input("move 100 100")
        self.s.spawn(sys.executable, touch.GTK, "--title", "Editor", "--dialog-chain")
        return self.wait_for_focus("Editor")

    def wait_for_focus(self, title):
        deadline = time.monotonic() + 8
        while True:
            views = self.s.state()["views"]
            if title in views and views[title]["focused"] == 1:
                return views[title]
            if time.monotonic() >= deadline:
                self.fail(f"{title} did not get focus: {views}")
            time.sleep(0.05)

    @unittest.skipUnless(have_gtk(), "GTK 3 with Python GObject bindings")
    def test_modal_opens_on_parent_output_with_pointer_on_other_monitor(self):
        owner = self.open_dialog_owner()
        self.assertLess(owner["x"], W)
        self.s.input(f"move {W + 300} 300", "key F8")
        dialog = self.wait_for_focus("Dialog_1")
        self.assertLess(dialog["x"], W, dialog)
        self.assertLessEqual(dialog["x"] + dialog["w"], W, dialog)

    @unittest.skipUnless(have_gtk(), "GTK 3 with Python GObject bindings")
    def test_reactivating_owner_keeps_nested_modal_on_top(self):
        owner = self.open_dialog_owner()
        self.s.input("key F8")
        self.wait_for_focus("Dialog_1")
        self.s.input("key F8")
        self.wait_for_focus("Dialog_2")
        self.s.msg("focus-window", str(owner["id"]), exe=self.s.msg_priv)
        views = self.s.state()["views"]
        self.assertEqual(next(iter(views)), "Dialog_2", views)
        self.assertEqual(views["Dialog_2"]["focused"], 1, views)
    @unittest.skipUnless(have_gtk(), "GTK 3 with Python GObject bindings")
    def test_fullscreen_respects_client_output_on_map_and_switch(self):
        s = self.s

        def wait_for_view(title, condition):
            deadline = time.monotonic() + 8
            while True:
                v = s.state()["views"].get(title)
                if v and condition(v):
                    return
                if time.monotonic() >= deadline:
                    self.fail(f"{title} did not reach expected state: {v}")
                time.sleep(0.05)

        def fullscreen_at(x):
            return lambda v: v["fullscreen"] == 1 and (v["x"], v["y"], v["w"], v["h"]) == (x, 0, W, 800)

        s.input("move 100 100")
        for title, monitor, x in [("Slides", "1", W), ("Console", "0", 0)]:
            s.spawn(sys.executable, touch.GTK, "--title", title, "--fullscreen-monitor", monitor)
            wait_for_view(title, fullscreen_at(x))

        slides = s.view("Slides")
        s.msg("focus-window", str(slides["id"]), exe=s.msg_priv)
        s.input("key F8")
        wait_for_view("Slides", fullscreen_at(0))
        s.input("key F8")
        wait_for_view("Slides", fullscreen_at(W))
        s.input("key F9")
        wait_for_view("Slides", lambda v: v["fullscreen"] == 0 and v["w"] < W and v["x"] >= W)

    def test_drag_crosses_shared_edge_and_wraps_at_outer_edge(self):
        s = self.s
        self.client("Move")
        before = s.state()
        v = before["views"]["Move"]
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        s.input(f"move {x} {y}", "down", *[f"move {W - 1} {y}"] * 12,
                f"move {W + 240} {y}", "up", wait=0.6)
        state = s.state()
        self.assertGreater(state["views"]["Move"]["x"], W)
        self.assertEqual(state["workspace"], before["workspace"])

        x = state["views"]["Move"]["x"] + 100
        s.input(f"move {x} {y}", "down", *[f"move {2 * W - 1} {y}"] * 10, "up")
        state = s.state()
        self.assertEqual(state["workspace"], before["workspace"] + 1)
        self.assertLess(state["views"]["Move"]["x"], W)

    def test_outer_edge_opposite_the_second_monitor_wraps(self):
        s = self.s
        s.msg("switch-workspace", "2")
        self.client("Move")
        v = s.view("Move")
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        s.input(f"move {x} {y}", "down", *[f"move 0 {y}"] * 10, "up")
        state = s.state()
        self.assertEqual(state["workspace"], 1)
        self.assertGreater(state["views"]["Move"]["x"], W)

    def test_staggered_displays_wrap_where_they_do_not_share_an_edge(self):
        s = self.s
        subprocess.run([ipc.WLT, "run", s.dir, "wlr-randr", "--output", "HEADLESS-2",
                        "--pos", f"{W},400"], check=True, capture_output=True, timeout=30)
        with open(os.path.join(s.dir, "layout"), "w") as f:
            f.write(f"{2 * W}x1200")
        self.client("Move")
        v = s.view("Move")
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        self.assertLess(y, 400)
        s.input(f"move {x} {y}", "down", *[f"move {W - 1} {y}"] * 10, "up")
        state = s.state()
        self.assertEqual(state["workspace"], 2)
        self.assertLess(state["views"]["Move"]["x"], W)

    def test_drag_wrap_returns_after_unplugging_second_output(self):
        s = self.s
        s.msg("--raw", '{"cmd":"test_output","remove":"HEADLESS-2"}', exe=s.msg_priv)
        with open(os.path.join(s.dir, "layout"), "w") as f:
            f.write(f"{W}x800")
        self.client("Move")
        before = s.state()
        v = before["views"]["Move"]
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        s.input(f"move {x} {y}", "down", *[f"move {W - 1} {y}"] * 12, "up")
        self.assertEqual(s.state()["workspace"], before["workspace"] + 1)

    def test_popup_on_the_monitor_where_it_opens(self):
        """Okno pres dva monitory: menu otevrene na pravem monitoru se omezuje na nej, ne na monitor s levym
        hornim rohem okna (tam by se zbytecne preklopilo nebo posunulo zpet doleva)."""
        s = self.s
        self.client("Wide", "--popup")
        v = s.view("Wide")
        # zahlavim pres hranici monitoru: okno od W - 300 do W + 300
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        dx = W - 300 - v["x"]
        s.input(f"drag {x} {y} {x + dx} {y} 400", wait=0.5)
        v = s.view("Wide")
        self.assertEqual(v["x"], W - 300, v)
        # klik 200 px za hranici: popup 200x150 vpravo dolu od mista kliknuti, cely na pravem monitoru
        mark = len(s.clients_log())
        s.input(f"move {W + 200} {v['y'] + 50}", "click", wait=0.6)
        log = s.clients_log()[mark:]
        self.assertIn("popup 501 51", log, log)
        self.assertEqual(ipc.pixel(s.shot("multimonitor-popup.ppm"), W + 300, v["y"] + 120), (0xff, 0x88, 0x00))

    def test_workspace_switch_keeps_windows_on_their_monitor(self):
        """One workspace spans both monitors: a slide would carry the windows of the first one across the second."""
        s = self.s
        s.input("move 100 100")
        s.msg("switch-workspace", "2")
        subprocess.run([ipc.WLT, "run", s.dir, "--bg", "wlt-client", "--title", "Red", "--size", "400x300",
                        "--color", "d03030"], check=True, capture_output=True, timeout=30)
        time.sleep(0.6)
        v = s.view("Red")
        self.assertLess(v["x"] + v["w"], W)
        s.msg("switch-workspace", "1")
        time.sleep(1.0)
        frames = os.path.join(ipc.RESULTS, "multimonitor-switch-frames")
        subprocess.run(["rm", "-rf", frames])
        cap = subprocess.Popen([ipc.WLT, "capture", s.dir, frames, "30", "2"])
        time.sleep(0.3)
        s.input("key ctrl+super+Right", wait=1.2)
        cap.wait(timeout=60)
        names = sorted(os.listdir(frames))
        row = v["y"] + 100
        for name in names:
            image = ipc.ppm(os.path.join(frames, name))
            for x in range(W, 2 * W, 8):
                r, g, b = ipc.pixel(image, x, row)
                self.assertFalse(r > 150 and g < 90 and b < 90, f"red window on the second monitor in {name} at x={x}")
        r, g, b = ipc.pixel(ipc.ppm(os.path.join(frames, names[-1])), v["x"] + 200, row)
        self.assertTrue(r > 90 and g < 70 and b < 70, "the window is shown on the first monitor after the switch")

    def test_window_stays_whole_when_its_monitor_moves(self):
        s = self.s
        self.client("Low", size="600x300")
        v = s.view("Low")
        x, y = v["x"] + 100, v["y"] - TITLE // 2
        s.input(f"drag {x} {y} {x + W + 560 - v['x']} {y + 300} 400", wait=0.5)
        before = s.view("Low")
        self.assertGreater(before["x"], W)
        subprocess.run(["wlr-randr", "--output", "HEADLESS-2", "--pos", f"{W},-100"], env=s.env, check=True, timeout=10)
        time.sleep(0.5)
        v = s.view("Low")
        self.assertGreaterEqual(v["x"], W)
        self.assertLessEqual(v["x"] + v["w"], 2 * W)
        self.assertLessEqual(v["y"] + v["h"], 700, "the window hangs below its monitor")


if __name__ == "__main__":
    unittest.main()
