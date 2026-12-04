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


if __name__ == "__main__":
    unittest.main()
