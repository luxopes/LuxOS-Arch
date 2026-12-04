#!/usr/bin/env python3
"""luxos-memory (komprese neaktivnich aplikaci): napodobeny luxwm (soket s udalosti "window" s pid), falesne
/proc/PID/cgroup, /proc/meminfo a cgroup aplikaci v app.slice (memory.current, memory.reclaim jsou soubory).

    python3 -m unittest packages/luxos-desktop/tests/test_luxos_memory.py -v

Overuje: bez nedostatku pameti nic; pri nedostatku nejdriv nejdeleji nepouzita aplikace, nikdy aplikace
v popředí ani nedávno použitá, maximálně 64 MiB a čtvrtina paměti jedné aplikace za kolo.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lsl_app_harness as h  # noqa: E402

USER = "/user.slice/user-1000.slice/user@1000.service"
MB = 1048576


class FakeLuxwm:
    """Soket luxwm: na subscribe odpovi a posle udalosti window, ktere test zada pres send()."""

    def __init__(self, path):
        self.path = path
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)
        self.conn = None
        self.subscribed = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        self.conn, _ = self.server.accept()
        buf = b""
        while True:
            data = self.conn.recv(4096)
            if not data:
                return
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                msg = json.loads(line)
                self.conn.sendall(json.dumps({"id": msg.get("id"), "ok": True}).encode() + b"\n")
                if msg.get("cmd") == "subscribe" and "window" in msg.get("events", []):
                    self.subscribed.set()

    def focus(self, pid):
        self.conn.sendall(json.dumps({"event": "window", "id": pid, "app_id": "x", "title": "x", "frame": [],
                                      "pid": pid}).encode() + b"\n")

    def close(self):
        self.server.close()


@unittest.skipUnless(h.lslc_ok(), "lslc 0.11+")
class Memory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = h.build("luxos-memory")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="luxmem-", dir=h.private_dir())
        self.cg = os.path.join(self.tmp, "cg")
        self.proc = os.path.join(self.tmp, "proc")
        self.apps = self.cg + USER + "/app.slice"
        os.makedirs(self.apps)
        self.pids = {}
        self.cgroup_file("self", USER + "/session.slice/luxos-memory.service")
        self.meminfo(total=8000, avail=4000)
        self.wm = FakeLuxwm(os.path.join(self.tmp, "wm.sock"))
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.kill()
            self.p.wait(5)
        self.wm.close()
        shutil.rmtree(self.tmp, True)

    def cgroup_file(self, pid, path):
        os.makedirs(os.path.join(self.proc, str(pid)), exist_ok=True)
        with open(os.path.join(self.proc, str(pid), "cgroup"), "w") as f:
            f.write("0::" + path + "\n")

    def meminfo(self, total, avail, swap_free=3500):
        with open(os.path.join(self.tmp, "meminfo"), "w") as f:
            f.write(f"MemTotal:       {total * 1024} kB\nMemFree:  100 kB\nMemAvailable:   {avail * 1024} kB\n")
            f.write(f"SwapTotal:      4194304 kB\nSwapFree:      {swap_free * 1024} kB\n")

    def app(self, name, pid, mb):
        d = os.path.join(self.apps, name)
        os.makedirs(os.path.join(d, "sub"), exist_ok=True)
        with open(os.path.join(d, "memory.current"), "w") as f:
            f.write(str(mb * MB))
        open(os.path.join(d, "memory.reclaim"), "w").close()
        # okno muze byt ve vnorene cgroup aplikace
        self.cgroup_file(pid, USER + "/app.slice/" + name + "/sub")
        self.pids[name] = pid

    def reclaimed(self, name):
        with open(os.path.join(self.apps, name, "memory.reclaim")) as f:
            text = f.read().strip()
        return int(text) // MB if text else 0

    def start(self, idle_s=2):
        env = {"PATH": "/usr/bin:/bin", "LUXWM_SOCK": self.wm.path, "LUXOS_MEMORY_PROC": self.proc,
               "LUXOS_MEMORY_MEMINFO": os.path.join(self.tmp, "meminfo"), "LUXOS_MEMORY_CGROUP": self.cg,
               "LUXOS_MEMORY_TICK_S": "1", "LUXOS_MEMORY_IDLE_S": str(idle_s), "LUXOS_MEMORY_TRACE": "1"}
        self.p = subprocess.Popen([self.exe], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertTrue(self.wm.subscribed.wait(5), "luxos-memory se nepripojil k luxwm a neodebira window")

    def test_enough_memory_nothing(self):
        self.app("app-luxos-firefox-1.scope", 101, 900)
        self.app("app-luxos-thunar-2.scope", 102, 300)
        self.start(idle_s=0)
        time.sleep(2.5)
        self.assertEqual((self.reclaimed("app-luxos-firefox-1.scope"), self.reclaimed("app-luxos-thunar-2.scope")),
                         (0, 0), "bez nedostatku pameti se nic nekomprimuje")

    def test_low_memory_idle_app_first_never_active(self):
        self.app("app-luxos-firefox-1.scope", 101, 900)     # dlouho nepouzita
        self.app("app-luxos-thunar-2.scope", 102, 300)      # pouzita pred chvili
        self.app("app-luxos-code-3.scope", 103, 2000)       # v popredi
        self.app("app-luxos-tiny-4.scope", 104, 30)         # mala: nevyplati se
        self.start(idle_s=4)
        self.wm.focus(101)
        time.sleep(0.2)
        self.wm.focus(102)                                  # Firefox nepouzity od ted
        time.sleep(4.5)
        self.wm.focus(103)                                  # Thunar nepouzity od ted (< 4 s)
        self.meminfo(total=8000, avail=1500)
        time.sleep(1.6)
        self.assertEqual(self.reclaimed("app-luxos-firefox-1.scope"), 64, "nejvýš 64 MiB za kolo")
        self.assertEqual(self.reclaimed("app-luxos-code-3.scope"), 0, "aplikace v popredi nikdy")
        self.assertEqual(self.reclaimed("app-luxos-tiny-4.scope"), 0, "mene nez 64 MiB se nekomprimuje")
        self.assertEqual(self.reclaimed("app-luxos-thunar-2.scope"), 0, "pouzita pred mene nez IDLE_S")
        # Nad hranicí 20 % dostupné RAM se další kolo zastaví.
        open(os.path.join(self.apps, "app-luxos-firefox-1.scope", "memory.reclaim"), "w").close()
        self.meminfo(total=8000, avail=3600)
        time.sleep(1.6)
        self.assertEqual(self.reclaimed("app-luxos-firefox-1.scope"), 0, "volno 45 %: konec komprese")

    def test_quarter_of_small_app(self):
        self.app("app-luxos-notes-1.scope", 101, 200)
        self.app("app-luxos-term-2.scope", 102, 100)
        self.start(idle_s=0)
        self.wm.focus(102)
        self.meminfo(total=8000, avail=1000)
        time.sleep(2.2)
        self.assertEqual(self.reclaimed("app-luxos-notes-1.scope"), 50, "ctvrtina z 200 MiB")
        out = ""
        self.p.kill()
        out = self.p.communicate(timeout=5)[0]
        self.p = None
        self.assertIn("active app-luxos-term-2.scope", out, out)
        self.assertIn("reclaim app-luxos-notes-1.scope", out, out)

    def test_full_swap_or_unknown_focus_skips_reclaim(self):
        self.app("app-luxos-notes-1.scope", 101, 1000)
        self.meminfo(total=8000, avail=500)
        self.start(idle_s=0)
        time.sleep(1.6)
        self.assertEqual(self.reclaimed("app-luxos-notes-1.scope"), 0)
        self.meminfo(total=8000, avail=500, swap_free=100)
        self.wm.focus(0)
        time.sleep(1.6)
        self.assertEqual(self.reclaimed("app-luxos-notes-1.scope"), 0)


if __name__ == "__main__":
    unittest.main()
