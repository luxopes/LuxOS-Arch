"""luxos-input (agent LuxAI na Waylandu): okna pres IPC luxwm, virtualni mys a klavesnice z libluxos-wl,
snimek bez oken procesu (hide_windows). Harness scripts/wl-test (headless pixman), jako test_luxwm_ipc.py.

Spusteni:
  scripts/wl-test/fetch-sysroot.sh && packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    systemd-run --user --scope -p TasksMax=300 -- timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm_agent_input.py

Relace bezi s LUXCOMP_VIRTUAL_INPUT=0: virtualni vstup a IPC oken ma jen luxos-input z allowlistu (jako
/usr/lib/luxos/luxos-input v privileged.conf), kopie programu jinde nedostane nic.
"""
import json
import os
import struct
import zlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from test_luxwm_ipc import BUILD, ROOT, Raw, Session, W, H  # noqa: E402

DESKTOP_LSL = os.path.join(ROOT, "packages", "luxos-desktop", "files", "lsl")
LWL_SRC = os.path.join(ROOT, "packages", "luxos-desktop", "files", "src", "luxos-wl")
CLIENT = os.path.join(os.environ.get("WLT_OUT") or os.path.join(ROOT, "out", "wl-test"), "bin", "wlt-client")
RED = (255, 0, 0)


def read_png(path):
    """PNG z grim (8 bitu, RGB/RGBA, bez prokladani) -> sirka, vyska, radky [(r, g, b)]."""
    data = open(path, "rb").read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width = 8, b"", 0
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and color in (2, 6), (depth, color)
            bpp = 3 if color == 2 else 4
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * bpp
    rows, prev = [], bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[x * bpp:x * bpp + 3]) for x in range(width)])
        prev = line
    return width, height, rows


def build(tmp):
    subprocess.run(["make", "-s", "-C", LWL_SRC, f"OUT={tmp}"], check=True, timeout=300)
    exe = os.path.join(tmp, "luxos-input")
    subprocess.run(["lslc", "--target", "linux-x86_64-gnu", "--system-bindings", DESKTOP_LSL,
                    os.path.join(DESKTOP_LSL, "luxos-input.lsl"), exe], check=True, timeout=600)
    return exe, os.path.join(tmp, "libluxos-wl.so.0")


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")) and shutil.which("lslc"),
                     "needs packages/luxwm/tests/build-host.sh and lslc")
class AgentInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="luxos-input-")
        cls.exe, cls.lib = build(cls.tmp)
        subprocess.run([os.path.join(ROOT, "scripts", "wl-test", "wlt"), "build"], check=True,
                       capture_output=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self.s = Session("agent-input", env="LUXCOMP_VIRTUAL_INPUT=0")
        self.addCleanup(self.s.stop)
        self.s.allow(self.exe, "input ipc-windows")
        self.logs = []

    def run_input(self, *args, exe=None, check=True):
        env = {**self.s.env, "LUXOS_WL_LIB": self.lib}
        r = subprocess.run([exe or self.exe, *args], env=env, capture_output=True, text=True, timeout=60)
        if check and r.returncode != 0:
            raise AssertionError(f"luxos-input {args}: rc={r.returncode} {r.stderr}")
        return r

    def window(self, title, color="00ff00", size="400x300"):
        log = os.path.join(self.tmp, f"{self.id()}-{title}.log")
        out = open(log, "w")
        self.addCleanup(out.close)
        p = self.s.spawn(CLIENT, "--events", "--solid", "--color", color, "--title", title, "--app-id",
                         "agent." + title.lower(), "--size", size, out=out)
        for _ in range(100):
            if any(w["title"] == title for w in self.windows()):
                break
            time.sleep(0.05)
        time.sleep(0.4)
        return p, log

    def windows(self):
        return json.loads(self.run_input("windows").stdout)["windows"]

    def find(self, title):
        return next(w for w in self.windows() if w["title"] == title)

    def events(self, log):
        return open(log).read().splitlines()

    def wait_event(self, log, text, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if text in self.events(log):
                return True
            time.sleep(0.05)
        return False

    def center(self, w):
        # do obsahu, ne do zahlavi
        return w["x"] + w["width"] // 2, w["y"] + w["height"] * 2 // 3

    # ---- okna ----

    def test_windows_focus_close(self):
        self.window("One")
        _, log2 = self.window("Two")
        items = self.windows()
        titles = [w["title"] for w in items]
        self.assertIn("One", titles)
        self.assertIn("Two", titles)
        two = self.find("Two")
        for key in ("id", "app_id", "x", "y", "width", "height", "focused", "minimized", "workspace"):
            self.assertIn(key, two)
        self.assertEqual(two["app_id"], "agent.two")
        self.assertTrue(two["focused"])
        one = self.find("One")
        self.run_input("focus", str(one["id"]))
        time.sleep(0.3)
        self.assertTrue(self.find("One")["focused"])
        self.run_input("close", str(two["id"]))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and any(w["title"] == "Two" for w in self.windows()):
            time.sleep(0.05)
        self.assertNotIn("Two", [w["title"] for w in self.windows()])
        # neexistujici okno: chyba, ne pad
        r = self.run_input("focus", "999999", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no such window", r.stderr)
        r = self.run_input("close", "abc", check=False)
        self.assertEqual(r.returncode, 2)

    # ---- mys ----

    def test_click_double_right_and_scroll(self):
        _, log = self.window("Target")
        x, y = self.center(self.find("Target"))
        self.run_input("click", str(x), str(y))
        self.assertTrue(self.wait_event(log, "button 272 up"), self.events(log))
        enters = [e for e in self.events(log) if e.startswith("enter ")]
        self.assertTrue(enters, self.events(log))
        before = len([e for e in self.events(log) if e == "button 272 down"])
        self.run_input("click", str(x), str(y), "1", "2")
        time.sleep(0.3)
        self.assertEqual(len([e for e in self.events(log) if e == "button 272 down"]), before + 2)
        self.run_input("click", str(x), str(y), "3")
        self.assertTrue(self.wait_event(log, "button 273 up"), self.events(log))
        self.run_input("scroll", "3")
        time.sleep(0.3)
        self.assertEqual(self.events(log).count("axis 0 1"), 3, self.events(log))
        self.run_input("scroll", "-2")
        time.sleep(0.3)
        self.assertEqual(self.events(log).count("axis 0 -1"), 2, self.events(log))
        self.run_input("scroll", "1", "h")
        self.assertTrue(self.wait_event(log, "axis 1 1"), self.events(log))
        # mimo obrazovku: ukazatel se zastavi na okraji, nic nespadne
        self.run_input("move", "-50", str(H + 500))
        r = self.run_input("click", "1", "1", "4", check=False)
        self.assertEqual(r.returncode, 2)

    # ---- klavesnice ----

    def test_type_and_keys(self):
        _, log = self.window("Editor")
        x, y = self.center(self.find("Editor"))
        self.run_input("click", str(x), str(y))
        self.run_input("type", "ahoj Ř")
        for name in ("a", "h", "o", "j", "space", "Rcaron"):
            self.assertTrue(self.wait_event(log, f"key {name} down"), (name, self.events(log)))
        self.run_input("key", "ctrl+a")
        self.assertTrue(self.wait_event(log, "mods ctrl"), self.events(log))
        self.assertTrue(self.wait_event(log, "key a down"))
        self.run_input("key", "ctrl+shift+t", "Return", "esc")
        self.assertTrue(self.wait_event(log, "mods shift ctrl"), self.events(log))
        self.assertTrue(self.wait_event(log, "key Return down"), self.events(log))
        self.assertTrue(self.wait_event(log, "key Escape down"), self.events(log))
        # dlouhy text po kouscich, vic nez 240 ruznych znaku celkem
        text = "".join(chr(0x100 + i) for i in range(300))
        self.run_input("type", text)
        # posledni znak U+022B dorazil (xkb ho jmenuje U022B)
        self.assertTrue(self.wait_event(log, "key U022B down"), self.events(log)[-5:])
        r = self.run_input("key", "ctrl+nosuchkey", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown key", r.stderr)

    # ---- snimek bez okna procesu ----

    def red_count(self, path):
        width, height, rows = read_png(path)
        return width, height, sum(1 for yy in range(0, height, 8) for xx in range(0, width, 8) if rows[yy][xx] == RED)

    def test_screenshot_hides_own_windows(self):
        red, _ = self.window("Red", color="ff0000")
        path = os.path.join(self.tmp, "with.png")
        out = json.loads(self.run_input("screenshot", path).stdout)
        self.assertEqual(out["hidden_windows"], 0)
        w, h, with_red = self.red_count(path)
        self.assertEqual((w, h), (W, H))
        self.assertGreater(with_red, 100)
        path = os.path.join(self.tmp, "without.png")
        out = json.loads(self.run_input("screenshot", path, str(red.pid)).stdout)
        self.assertEqual(out["hidden_windows"], 1)
        self.assertEqual(self.red_count(path)[2], 0)
        # okno je hned zpatky, viditelne a ne minimalizovane
        self.assertFalse(self.find("Red")["minimized"])
        path = os.path.join(self.tmp, "after.png")
        self.run_input("screenshot", path)
        self.assertGreater(self.red_count(path)[2], 100)
        # proces bez oken: snimek normalne
        out = json.loads(self.run_input("screenshot", path, "999999").stdout)
        self.assertEqual(out["hidden_windows"], 0)

    def test_hidden_windows_come_back_on_disconnect_and_timeout(self):
        red, _ = self.window("Red", color="ff0000")
        self.s.allow(sys.executable, "ipc-windows")
        raw = Raw(self.s.sock)
        raw.send(json.dumps({"id": 1, "cmd": "hide_windows", "pid": red.pid, "hidden": True}))
        self.assertEqual(raw.line()["windows"], 1)
        self.assertFalse(self.find("Red")["minimized"])
        raw.close()
        time.sleep(0.4)
        path = os.path.join(self.tmp, "back.png")
        self.run_input("screenshot", path)
        self.assertGreater(self.red_count(path)[2], 100)
        raw = Raw(self.s.sock)
        raw.send(json.dumps({"id": 1, "cmd": "hide_windows", "pid": red.pid, "hidden": True}))
        self.assertEqual(raw.line()["windows"], 1)
        time.sleep(0.4)
        self.run_input("screenshot", path)
        self.assertEqual(self.red_count(path)[2], 0)
        time.sleep(5.5)
        self.run_input("screenshot", path)
        self.assertGreater(self.red_count(path)[2], 100)
        raw.close()
        # spatne pozadavky
        raw = Raw(self.s.sock)
        raw.send(json.dumps({"id": 2, "cmd": "hide_windows", "pid": 1, "hidden": True}))
        self.assertEqual(raw.line()["error"], "bad request")
        raw.close()

    # ---- opravneni ----

    def test_copy_outside_allowlist_gets_nothing(self):
        self.window("Secret")
        copy = os.path.join(self.tmp, "copy", "luxos-input")
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        shutil.copy(self.exe, copy)
        r = self.run_input("windows", exe=copy, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("permission denied", r.stderr)
        r = self.run_input("type", "x", exe=copy, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not allow", r.stderr)
        r = self.run_input("move", "10", "10", exe=copy, check=False)
        self.assertEqual(r.returncode, 1)
        # neprivilegovany klient IPC nesmi skryvat ani zavirat okna
        raw = Raw(self.s.sock)
        raw.send(json.dumps({"id": 1, "cmd": "hide_windows", "pid": os.getpid(), "hidden": True}))
        self.assertEqual(raw.line()["error"], "permission denied")
        raw.send(json.dumps({"id": 2, "cmd": "close_window", "window": 1}))
        self.assertEqual(raw.line()["error"], "permission denied")
        raw.close()


if __name__ == "__main__":
    unittest.main()
