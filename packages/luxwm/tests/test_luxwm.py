"""Testy luxwm pres harness scripts/wl-test (headless pixman a vnoreny Xvfb, nikdy skutecna obrazovka).

Spusteni (stavba libluxcomp + luxwm proti sysrootu harnessu, pak testy):
  scripts/wl-test/fetch-sysroot.sh && packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    systemd-run --user --scope -p TasksMax=300 -- timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm.py
Stav luxwm se cte z vypisu na SIGUSR2 v compositor.log, snimky a mereni jdou do out/luxwm-test/results.
"""
import os
import re
import signal
import statistics
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
WLT = os.path.join(ROOT, "scripts", "wl-test", "wlt")
BUILD = os.environ.get("LUXWM_BUILD", os.path.join(ROOT, "out", "luxwm-test", "build"))
WLT_OUT = os.environ.get("WLT_OUT") or os.path.join(ROOT, "out", "wl-test")
SYSROOT = os.path.join(WLT_OUT, "sysroot")
RESULTS = os.path.join(ROOT, "out", "luxwm-test", "results")
CONF = os.path.join(ROOT, "packages", "luxwm", "luxwm.conf")


def test_conf(name, head=""):
    """luxwm.conf pro test bez displays_command: luxos-displays hostitele (X11 cesta se starsim balikem)
    by pres xrandr spustil XWayland a menil monitory relace"""
    os.makedirs(RESULTS, exist_ok=True)
    path = os.path.join(RESULTS, name)
    with open(CONF) as f:
        lines = [line for line in f.read().splitlines() if not line.startswith("displays_command")]
    with open(path, "w") as f:
        f.write(head + "\n".join(lines) + "\n")
    return path

BAR = 30
TITLE = 30          # tokens.TITLEBAR height_compact: wlt-client (app "test") is a foreign app
TITLE_LUXOS = 38    # TITLEBAR height: apps with app_id luxos-*
MARGIN = 8          # luxwm PLACE_MARGIN around the area for new windows
W, H = 1280, 800


def wlt(*args, check=True):
    return subprocess.run([WLT, *args], check=check, capture_output=True, text=True, timeout=120).stdout.strip()


def children(pid):
    out = []
    for task in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{task}/children") as f:
            out += [int(p) for p in f.read().split()]
    return out


def pss_kb(pid):
    with open(f"/proc/{pid}/smaps_rollup") as f:
        return int(re.search(r"^Pss:\s+(\d+)", f.read(), re.M).group(1))


class Session:
    def __init__(self, program="luxwm", mode="headless", env="", size=f"{W}x{H}", args=()):
        envs = (f"LUXCOMP_VIRTUAL_INPUT=1 LUXWM_TRACE=1 LUXWM_SYSTEM_CONFIG={test_conf('luxwm-test.conf')} "
                f"LD_LIBRARY_PATH={BUILD}:{SYSROOT}/usr/lib {env}")
        out = subprocess.run([WLT, "start", "--mode", mode, "--size", size, "--", os.path.join(BUILD, program), *args],
                             check=True, capture_output=True, text=True, timeout=120,
                             env={**os.environ, "WLT_COMPOSITOR_ENV": envs}).stdout
        self.dir = out.strip().splitlines()[-1]
        with open(os.path.join(self.dir, "compositor.pid")) as f:
            top = int(f.read())
        # systemd-run a env se nahradi, timeout spusti kompozitor jako potomka
        kids = children(top)
        self.pid = kids[0] if kids else top
        self.log_path = os.path.join(self.dir, "compositor.log")

    def stop(self):
        wlt("stop", self.dir, check=False)

    def log(self):
        with open(self.log_path, errors="replace") as f:
            return f.read()

    def client(self, title, app="test", size="400x300", color=None, wait=0.6, extra=()):
        args = ["run", self.dir, "--bg", "wlt-client", "--events", "--title", title, "--app-id", app, "--size", size]
        if color:
            args += ["--color", color]
        args += list(extra)
        wlt(*args)
        time.sleep(wait)

    def bar(self, height=BAR):
        wlt("run", self.dir, "--bg", "wlt-bar", "--height", str(height))
        time.sleep(0.6)

    def input(self, *commands, wait=0.4):
        wlt("input", self.dir, *commands)
        time.sleep(wait)

    def state(self):
        """Posledni vypis stavu (SIGUSR2): {"workspace": n, "views": {titulek: {...}}, "mru": [...]}"""
        before = self.log().count("luxwm: end")
        os.kill(self.pid, signal.SIGUSR2)
        for _ in range(50):
            text = self.log()
            if text.count("luxwm: end") > before:
                break
            time.sleep(0.05)
        block = text[text.rfind("luxwm: workspace "):]
        state = {"views": {}, "ids": {}}
        for line in block.splitlines():
            if line.startswith("luxwm: workspace "):
                state["workspace"] = int(line.split()[2].split("/")[0])
            elif line.startswith("luxwm: output "):
                m = re.search(r"usable=(-?\d+),(-?\d+),(\d+)x(\d+)", line)
                state["usable"] = tuple(int(v) for v in m.groups())
            elif line.startswith("luxwm: view "):
                fields = dict(f.split("=", 1) for f in line.split()[3:])
                view = {k: (int(v) if re.fullmatch(r"-?\d+", v) else v) for k, v in fields.items()}
                view["id"] = int(line.split()[2])
                state["views"][view["title"]] = view
                state["ids"][view["id"]] = view["title"]
            elif line.startswith("luxwm: mru"):
                state["mru"] = [state["ids"].get(int(v), v) for v in line.split()[2:]]
        return state

    def focused(self):
        return [t for t, v in self.state()["views"].items() if v["focused"] == 1]

    def shot(self, name):
        os.makedirs(RESULTS, exist_ok=True)
        path = os.path.join(RESULTS, name)
        wlt("shot", self.dir, path)
        return path

    def pixel(self, x, y):
        path = self.shot("probe.ppm")
        with open(path, "rb") as f:
            data = f.read()
        # P6 W H MAX\n data
        parts = data.split(maxsplit=4)
        width = int(parts[1])
        off = len(data) - int(parts[1]) * int(parts[2]) * 3
        i = off + (y * width + x) * 3
        return tuple(data[i:i + 3])


def frame(view):
    return (view["x"], view["y"] - view["top"], view["w"], view["h"] + view["top"])


def overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")), "build first: packages/luxwm/tests/build-host.sh")
class LuxwmHeadless(unittest.TestCase):
    def setUp(self):
        self.s = Session()

    def tearDown(self):
        self.s.stop()
        self.assertNotIn("error in", self.s.log())
        self.assertNotIn("LSL callback error", self.s.log())

    def test_auto_tile_new_windows_is_opt_in(self):
        s = self.s
        s.bar()
        s.client("Original")
        original = frame(s.state()["views"]["Original"])
        self.assertEqual(original[2], 400)
        config = os.path.join(s.dir, "config", "luxwm")
        os.makedirs(config, exist_ok=True)
        with open(os.path.join(config, "luxwm.conf"), "w") as f:
            f.write("auto_tile_windows = yes\n")
        os.kill(s.pid, signal.SIGHUP)
        time.sleep(0.3)
        for title in ("Left", "Right", "Overflow"):
            s.client(title)
        views = s.state()["views"]
        self.assertEqual(frame(views["Left"]), (0, BAR, W // 2, H - BAR))
        self.assertEqual(frame(views["Right"]), (W // 2, BAR, W // 2, H - BAR))
        self.assertEqual(views["Overflow"]["w"], 400)
        self.assertEqual(frame(views["Original"]), original)
        s.input("key ctrl+super+Right")
        s.client("Next workspace")
        self.assertEqual(frame(s.state()["views"]["Next_workspace"]), (0, BAR, W // 2, H - BAR))
        s.input("key super+Left")
        self.assertEqual(s.state()["views"]["Next_workspace"]["w"], 400)

    def test_placement_below_bar_and_cascade(self):
        s = self.s
        s.bar()
        self.assertEqual(s.state()["usable"], (0, BAR, W, H - BAR))
        s.client("A")
        a = s.state()["views"]["A"]
        # 1. stred pouzitelne plochy (pod listou)
        # vodorovne uprostred, svisle v horni tretine plochy bez listy s okrajem 8 px
        self.assertEqual(frame(a), ((W - 400) // 2, BAR + MARGIN + (H - BAR - 2 * MARGIN - 300 - TITLE) // 3, 400, 300 + TITLE))
        # 2. volne misto bez prekryti
        s.client("B")
        views = s.state()["views"]
        self.assertFalse(overlap(frame(views["A"]), frame(views["B"])))
        self.assertGreaterEqual(frame(views["B"])[1], BAR)
        # 3. kaskada: velka okna stejne aplikace o 28 px vpravo dolu, nikdy na sebe
        for title in ("C1", "C2", "C3"):
            s.client(title, app="cascade", size="900x560")
        views = s.state()["views"]
        c = [frame(views[t]) for t in ("C1", "C2", "C3")]
        self.assertEqual((c[1][0] - c[0][0], c[1][1] - c[0][1]), (28, 28))
        self.assertEqual((c[2][0] - c[1][0], c[2][1] - c[1][1]), (28, 28))
        for f in c:
            self.assertGreaterEqual(f[1], BAR)
        s.shot("placement-bar-cascade.png")

    def test_bar_appearing_pushes_windows_down(self):
        s = self.s
        s.client("Big", size="600x760")
        s.bar()
        big = s.state()["views"]["Big"]
        self.assertGreaterEqual(frame(big)[1], BAR)

    def test_fullscreen_covers_bar(self):
        s = self.s
        s.bar()
        s.client("V", color="10a010")
        before = s.state()["views"]["V"]
        s.input("key F11", wait=0.6)
        v = s.state()["views"]["V"]
        self.assertEqual((v["x"], v["y"], v["w"], v["h"], v["fullscreen"], v["layer"]), (0, 0, W, H, 1, 2))
        # lista (f4f4f8) je pod oknem: nahore obsah okna
        r, g, b = s.pixel(10, 10)
        self.assertTrue(g > 120 and r < 60, (r, g, b))
        s.shot("fullscreen-above-bar.png")
        # Nove okno zustane nad fullscreenem, i kdyz klient nepozada o aktivaci.
        # Stejne to plati pro druhe okno spustene z fullscreen aplikace.
        s.client("Other", app="second-app")
        st = s.state()["views"]
        self.assertEqual(st["Other"]["focused"], 1)
        self.assertEqual(st["V"]["layer"], 0)
        s.input("key alt+Tab")
        self.assertEqual(s.state()["views"]["V"]["layer"], 2)
        s.client("New window", app="test")
        st = s.state()["views"]
        self.assertEqual(st["New_window"]["focused"], 1)
        self.assertEqual(st["V"]["layer"], 0)
        s.input("key alt+Tab")
        s.input("key F11", wait=0.6)
        v = s.state()["views"]["V"]
        self.assertEqual((v["x"], v["y"], v["w"], v["h"], v["layer"]), (before["x"], before["y"], before["w"], before["h"], 0))
        # maximalizovane okno po cele obrazovce zase maximalizovane pod listou (zahlavi se vrati)
        s.input("key super+Up", wait=0.5)
        s.input("key F11", wait=0.5)
        s.input("key F11", wait=0.6)
        v = s.state()["views"]["V"]
        self.assertEqual(frame(v), (0, BAR, W, H - BAR))

    def test_maximized_by_the_client_right_after_fullscreen(self):
        s = self.s
        s.bar()
        s.client("V", extra=("--full-key",))
        s.input("key super+Up", wait=0.5)
        for _ in range(2):
            s.input("key F12", wait=0.6)
            self.assertEqual(s.state()["views"]["V"]["fullscreen"], 1)
            s.input("key F12", wait=0.6)
            v = s.state()["views"]["V"]
            self.assertGreater(v["top"], 0)
            self.assertEqual(frame(v), (0, BAR, W, H - BAR))

    def test_maximize_minimize(self):
        s = self.s
        s.bar()
        s.client("A")
        s.client("B")
        s.input("key super+Up", wait=0.6)
        b = s.state()["views"]["B"]
        self.assertEqual(frame(b), (0, BAR, W, H - BAR))
        s.input("key super+Up", wait=0.6)
        self.assertEqual(s.state()["views"]["B"]["w"], 400)
        s.input("key super+m")
        st = s.state()
        self.assertEqual(st["views"]["B"]["visible"], 0)
        self.assertEqual(st["views"]["A"]["focused"], 1)
        # minimalizovane okno se vrati pres Alt+Tab
        s.input("key alt+Tab")
        st = s.state()["views"]
        self.assertEqual((st["B"]["visible"], st["B"]["focused"]), (1, 1))

    def test_focus_after_close(self):
        s = self.s
        for t in ("A", "B", "C"):
            s.client(t)
        s.input("move 5 790", "click")      # klik na plochu nic nezmeni
        self.assertEqual(s.focused(), ["C"])
        s.input("key alt+F4")
        self.assertEqual(s.focused(), ["B"], "focus goes to the most recent window")
        views = s.state()["views"]
        a, b = views["A"], views["B"]
        s.input(f"move {a['x'] + a['w'] // 2 + 100} {a['y'] - TITLE // 2}", "click")
        self.assertEqual(s.focused(), ["A"], "click on the title bar focuses")
        # cerveny semafor neaktivniho okna zavre bez prevzeti zamereni
        s.input(f"move {b['x'] + 14} {b['y'] - TITLE // 2}", "click")
        st = s.state()
        self.assertNotIn("B", st["views"])
        self.assertEqual(s.focused(), ["A"])
        s.client("D")
        s.input("key super+q")
        self.assertEqual(s.focused(), ["A"])
        s.input("key super+q")
        self.assertEqual(s.focused(), [])

    def test_alt_tab_order(self):
        s = self.s
        for t in ("A", "B", "C"):
            s.client(t)
        self.assertEqual(s.state()["mru"], ["C", "B", "A"])
        s.input("key alt+Tab")
        self.assertEqual(s.state()["mru"], ["B", "C", "A"])
        s.input("keydown alt", "key Tab", "key Tab", "keyup alt")
        self.assertEqual(s.state()["mru"], ["A", "B", "C"])
        s.input("key alt+shift+Tab")
        self.assertEqual(s.state()["mru"], ["C", "A", "B"])
        # Esc zrusi vyber a vrati puvodni okno
        s.input("keydown alt", "key Tab", "key Escape", "keyup alt")
        self.assertEqual(s.focused(), ["C"])
        self.assertEqual(s.state()["mru"], ["C", "A", "B"])

    def test_alt_tab_held_repeats(self):
        """Drzeny Alt+Tab prepina dal (opakovani jako u ploch), po pusteni Tab vyber stoji, Alt ho potvrdi."""
        s = self.s
        for t in ("A", "B", "C", "D", "E", "F"):
            s.client(t)
        self.assertEqual(s.state()["mru"], ["F", "E", "D", "C", "B", "A"])
        s.input("keydown alt", "keydown Tab", "sleep 1.6", "keyup Tab", "sleep 0.8", "keyup alt", wait=0.6)
        mru = s.state()["mru"]
        steps = ["F", "E", "D", "C", "B", "A"].index(mru[0])
        self.assertGreaterEqual(steps, 2, f"held Tab must step more than once: {mru}")
        # bez drzeni dal jeden krok (zpet na F)
        s.input("key alt+Tab")
        self.assertEqual(s.focused(), ["F"])

    def test_alt_grave_within_app(self):
        s = self.s
        s.client("T1", app="term")
        s.client("Web", app="web")
        s.client("T2", app="term")
        s.input("key alt+grave")
        self.assertEqual(s.focused(), ["T1"], "Alt+` skips other apps")
        s.input("key alt+grave")
        self.assertEqual(s.focused(), ["T2"])
        s.input("key alt+Tab")
        self.assertEqual(s.focused(), ["T1"])

    def test_alt_tab_apps_mode(self):
        """alt_tab = apps (Nastaveni > Okna a plochy): Alt+Tab po aplikacich jako v macOS, Alt+` po oknech aplikace"""
        s = self.s
        config = os.path.join(s.dir, "config", "luxwm")
        os.makedirs(config, exist_ok=True)
        with open(os.path.join(config, "luxwm.conf"), "w") as f:
            f.write("alt_tab = apps\n")
        os.kill(s.pid, signal.SIGHUP)
        time.sleep(0.3)
        s.client("T1", app="term")
        s.client("Web", app="web")
        s.client("T2", app="term")
        self.assertEqual(s.state()["mru"], ["T2", "Web", "T1"])
        # jedna polozka za aplikaci: z Terminalu na Web, dalsi Tab preskoci druhe okno Terminalu
        s.input("key alt+Tab")
        self.assertEqual(s.focused(), ["Web"])
        s.input("keydown alt", "key Tab", "key Tab", "keyup alt")
        self.assertEqual(s.focused(), ["Web"], "two apps: second Tab wraps to the first app, not to T1")
        s.input("key alt+Tab")
        self.assertEqual(s.focused(), ["T2"], "app = its most recently used window")
        # okna aplikace dal Alt+`
        s.input("key alt+grave")
        self.assertEqual(s.focused(), ["T1"])
        # zpet na vychozi rezim: Alt+Tab zase po oknech
        with open(os.path.join(config, "luxwm.conf"), "w") as f:
            f.write("alt_tab = windows\n")
        os.kill(s.pid, signal.SIGHUP)
        time.sleep(0.3)
        s.input("keydown alt", "key Tab", "key Tab", "keyup alt")
        self.assertEqual(s.focused(), ["Web"], "windows mode: T1 -> T2 -> Web")

    def test_workspaces(self):
        s = self.s
        s.bar()
        s.client("A")
        s.client("B")
        s.input("key ctrl+super+Right", wait=0.8)
        st = s.state()
        self.assertEqual(st["workspace"], 2)
        self.assertEqual(s.focused(), [])
        s.client("C")
        st = s.state()["views"]
        self.assertEqual((st["C"]["ws"], st["C"]["focused"]), (2, 1))
        s.shot("workspace-2.png")
        s.input("key ctrl+super+Left", wait=0.8)
        self.assertEqual(s.state()["workspace"], 1)
        self.assertEqual(s.focused(), ["B"])
        # okno na jinou plochu: odejde, zamereni prevezme dalsi
        s.input("key ctrl+super+shift+3", wait=0.6)
        st = s.state()["views"]
        self.assertEqual((st["B"]["ws"], st["A"]["focused"]), (3, 1))
        s.input("key ctrl+super+3", wait=0.8)
        st = s.state()
        self.assertEqual(st["workspace"], 3)
        self.assertEqual(s.focused(), ["B"])
        # z krajni plochy dokola (wrap_workspaces = yes jako xfwm4 na X11)
        s.input("key ctrl+super+4", wait=0.8)
        s.input("key ctrl+super+Right", wait=0.8)
        self.assertEqual(s.state()["workspace"], 1)

    def red_left_edge(self, path, y):
        """Levy okraj obsahu okna (cervene pruhy d03030 / 681818) v radku y, None kdyz neni videt"""
        with open(path, "rb") as f:
            data = f.read()
        parts = data.split(maxsplit=4)
        width, height = int(parts[1]), int(parts[2])
        off = len(data) - width * height * 3 + y * width * 3
        for x in range(width):
            r, g, b = data[off + 3 * x:off + 3 * x + 3]
            if r > 90 and g < 70 and b < 70:
                return x
        return None

    def test_workspace_slide(self):
        s = self.s
        s.bar()
        s.client("A", color="d03030", size="300x200")
        a = s.state()["views"]["A"]
        frames = os.path.join(RESULTS, "slide-frames")
        subprocess.run(["rm", "-rf", frames])
        cap = subprocess.Popen([WLT, "capture", s.dir, frames, "30", "3"])
        time.sleep(0.5)
        s.input("key ctrl+super+Right", wait=1.0)
        s.input("key ctrl+super+Left", wait=1.0)
        cap.wait(timeout=60)
        names = sorted(os.listdir(frames))
        edges = [self.red_left_edge(os.path.join(frames, n), a["y"] + 100) for n in names]
        # okno stoji, odjede doleva az zmizi, pak se vrati zleva doprava; nikdy necukne zpet
        out = edges
        moves = [(p, q) for p, q in zip(out, out[1:]) if p != q]
        self.assertTrue(moves, "the window never moved")
        leaving = True
        for p, q in moves:
            if leaving and p is None:
                leaving = False
            if leaving:
                self.assertTrue(q is None or (p is not None and q < p), (p, q, out))
            else:
                self.assertTrue(p is None or (q is not None and q > p), (p, q, out))
        self.assertIn(None, out, "the window must leave the screen during the slide")
        self.assertEqual(out[-1], a["x"])
        r = subprocess.run([WLT, "check", "--max-run", "0", frames], capture_output=True, text=True)
        with open(os.path.join(RESULTS, "slide-check.txt"), "w") as f:
            f.write(" ".join(str(e) for e in out) + "\n" + r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_interrupted_slide_keeps_speed(self):
        """Druhy prejezd behem prvniho (Ctrl+Super+Right dvakrat rychle za sebou) navaze polohou i rychlosti: okno
        prostredni plochy jede plynule dal doleva, v miste preruseni nezpomali a pak znovu nezrychli."""
        s = self.s
        s.input("key ctrl+super+Right", wait=1.0)
        s.client("B", color="d03030", size="300x200")
        b = s.state()["views"]["B"]
        s.input("key ctrl+super+Left", wait=1.0)
        frames = os.path.join(RESULTS, "slide-interrupt-frames")
        subprocess.run(["rm", "-rf", frames])
        cap = subprocess.Popen([WLT, "capture", s.dir, frames, "60", "2"])
        time.sleep(0.4)
        s.input("key ctrl+super+Right", wait=0.15)
        s.input("key ctrl+super+Right", wait=1.2)
        cap.wait(timeout=60)
        names = sorted(os.listdir(frames))
        edges = [self.red_left_edge(os.path.join(frames, n), b["y"] + 100) for n in names]
        # snimky grim nejdou presne po sobe: rychlost z casu zapisu snimku (px/ms), jen kdyz je okraj okna videt
        # (vlevo za okrajem obrazovky je 0)
        seen = [(e, os.stat(os.path.join(frames, n)).st_mtime_ns / 1e6) for e, n in zip(edges, names)
                if e is not None and e > 0]
        speeds = [round((p[0] - q[0]) / (q[1] - p[1]), 2) for p, q in zip(seen, seen[1:]) if q[1] > p[1]]
        with open(os.path.join(RESULTS, "slide-interrupt.txt"), "w") as f:
            f.write(" ".join(str(e) for e in edges) + "\n" + " ".join(str(v) for v in speeds) + "\n")
        self.assertTrue(all(v >= 0 for v in speeds), f"window moved back: {edges}")
        self.assertGreaterEqual(len(speeds), 4, edges)
        # Jeden interval s nepresnym casem snimku (nizsi nez oba sousede) se vynecha.
        for i in range(1, len(speeds) - 1):
            if speeds[i] < 0.75 * min(speeds[i - 1], speeds[i + 1]):
                speeds = speeds[:i] + speeds[i + 1:]
                break
        # Od prvniho zpomaleni uz nezrychli: prejezd z klidu by v miste preruseni spadl na 0,4 prumerne rychlosti
        # a pak znovu zrychlil nad puvodni rychlost.
        first = next((i + 1 for i in range(len(speeds) - 1) if speeds[i + 1] < speeds[i]), None)
        self.assertIsNotNone(first, speeds)
        for v in speeds[first + 1:]:
            self.assertLessEqual(v, speeds[first] * 1.15 + 0.3, f"speed rose again after the interruption: {speeds}")

    def test_workspace_switch_instant_no_flicker(self):
        s = self.s
        cfg = os.path.join(s.dir, "config", "luxwm")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "luxwm.conf"), "w") as f:
            f.write("slide_ms = 0\n")
        os.kill(s.pid, signal.SIGHUP)
        s.bar()
        s.client("A", color="d03030")
        frames = os.path.join(RESULTS, "switch-frames")
        subprocess.run(["rm", "-rf", frames])
        cap = subprocess.Popen([WLT, "capture", s.dir, frames, "30", "3"])
        time.sleep(0.5)
        s.input("key ctrl+super+Right", wait=1.0)
        s.input("key ctrl+super+Left", wait=1.0)
        cap.wait(timeout=60)
        r = subprocess.run([WLT, "check", frames], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_theme_light_dark(self):
        s = self.s
        s.client("Theme")
        v = s.state()["views"]["Theme"]
        probe = (v["x"] + v["w"] // 2 + 120, v["y"] - 4)
        s.shot("theme-light.png")
        self.assertEqual(s.pixel(*probe), (242, 242, 247))
        cfg = os.path.join(s.dir, "config", "luxos")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "appearance"), "w") as f:
            f.write("dark\n")
        os.kill(s.pid, signal.SIGUSR1)
        time.sleep(0.5)
        s.shot("theme-dark.png")
        self.assertEqual(s.pixel(*probe), (33, 36, 43))

    def test_user_config_and_reload(self):
        s = self.s
        cfg = os.path.join(s.dir, "config", "luxwm")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "luxwm.conf"), "w") as f:
            f.write("[keys]\n<Alt>Tab =\n<Super>F12 = cycle_windows_key\n<Super>Tab = bogus_action\n")
        os.kill(s.pid, signal.SIGHUP)
        time.sleep(0.3)
        s.client("A")
        s.client("B")
        s.input("key alt+Tab")
        self.assertEqual(s.focused(), ["B"], "<Alt>Tab disabled by the user file")
        s.input("key super+F12")
        self.assertEqual(s.focused(), ["A"])
        self.assertIn("configuration reloaded", s.log())

    def test_clean_shutdown(self):
        s = self.s
        s.client("A")
        os.kill(s.pid, signal.SIGTERM)
        for _ in range(50):
            if not os.path.exists(f"/proc/{s.pid}") or "luxwm: stopped" in s.log():
                break
            time.sleep(0.1)
        self.assertIn("luxwm: stopped", s.log())


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")), "build first")
class LuxwmNested(unittest.TestCase):
    """Vnoreny backend x11 v soukromem Xvfb: stejne chovani jako headless."""

    def test_nested_placement_and_alt_tab(self):
        s = Session(mode="nested")
        try:
            s.bar()
            s.client("A")
            s.client("B")
            views = s.state()["views"]
            self.assertFalse(overlap(frame(views["A"]), frame(views["B"])))
            self.assertGreaterEqual(frame(views["A"])[1], BAR)
            s.input("key alt+Tab")
            self.assertEqual(s.focused(), ["A"])
            s.shot("nested.png")
        finally:
            s.stop()
        self.assertNotIn("error in", s.log())

    def test_nested_end_keeps_the_real_session(self):
        self.assertNotIn("systemctl", self.systemctl_calls("nested", ["--intro"]))

    def test_headless_end_keeps_the_real_session(self):
        self.assertNotIn("systemctl", self.systemctl_calls("headless", []))

    def test_session_end_stops_apps_and_shell(self):
        calls = self.systemctl_calls("headless", ["--intro"])
        self.assertIn("app-luxos-*.scope", calls)
        self.assertIn("luxos-session.target", calls)

    def systemctl_calls(self, mode, args):
        """Calls of a fake systemctl while luxwm ends in a LuxOS session"""
        with tempfile.TemporaryDirectory() as tmp:
            calls = os.path.join(tmp, "calls")
            fake = os.path.join(tmp, "systemctl")
            with open(fake, "w") as f:
                f.write(f'#!/bin/sh\necho "systemctl $*" >>{calls}\n')
            os.chmod(fake, 0o755)
            s = Session(mode=mode, env=f"XDG_SESSION_DESKTOP=luxos PATH={tmp}:/usr/bin:/bin", args=args)
            try:
                os.kill(s.pid, signal.SIGTERM)
                for _ in range(100):
                    if "luxwm: stopped" in s.log():
                        break
                    time.sleep(0.05)
                self.assertIn("luxwm: stopped", s.log())
            finally:
                s.stop()
            if not os.path.exists(calls):
                return ""
            with open(calls) as f:
                return f.read()


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")), "build first")
class Options(unittest.TestCase):
    """Options that must never start a compositor"""

    def run_luxwm(self, option):
        env = {"LD_LIBRARY_PATH": f"{BUILD}:{SYSROOT}/usr/lib", "WLR_BACKENDS": "headless"}
        return subprocess.run([os.path.join(BUILD, "luxwm"), option], env=env, capture_output=True, text=True, timeout=10)

    def test_help(self):
        for option in ("-h", "--help"):
            result = self.run_luxwm(option)
            self.assertEqual(result.returncode, 0)
            self.assertIn("usage: luxwm", result.stdout)
            self.assertNotIn("running on", result.stderr)

    def test_unknown_option(self):
        result = self.run_luxwm("--helpp")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown option --helpp", result.stderr)
        self.assertNotIn("running on", result.stderr)


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")), "build first")
class Measurements(unittest.TestCase):
    """PSS luxwm proti C demu (stejne 2 okna, 5 s v klidu) a prodleva zkratka -> zamereni."""

    def idle_pss(self, program):
        s = Session(program=program)
        try:
            s.client("A")
            s.client("B")
            time.sleep(5)
            return pss_kb(s.pid)
        finally:
            s.stop()

    def test_memory_and_latency(self):
        demo = statistics.median(self.idle_pss("luxcomp-demo") for _ in range(3))
        luxwm = statistics.median(self.idle_pss("luxwm") for _ in range(3))
        s = Session()
        try:
            s.client("A")
            s.client("B")
            for _ in range(20):
                s.input("key alt+Tab", wait=0.15)
            time.sleep(0.5)
            log = s.log()
            with open(os.path.join(s.dir, "clients.log")) as f:
                focus = [int(m) for m in re.findall(r"^focus (\d+)$", f.read(), re.M)]
        finally:
            s.stop()
        keys = [(int(t), int(d)) for t, d in re.findall(r"key cycle_windows_key t=(\d+) took_us=(\d+)", log)]
        policy = [d for _, d in keys]
        # zamereni klienta po kazde zkratce: prvni udalost "focus" po case zkratky
        e2e = []
        for t, _ in keys:
            after = [f - t for f in focus if f >= t]
            if after:
                e2e.append(min(after))
        report = (f"idle PSS, 2 windows, median of 3 (kB): luxcomp-demo {demo:.0f}, luxwm {luxwm:.0f}, "
                  f"difference {luxwm - demo:.0f}\n"
                  f"Alt+Tab policy in LSL (us): median {statistics.median(policy):.0f}, max {max(policy)}\n"
                  f"KEYBIND -> client keyboard focus (us): median {statistics.median(e2e):.0f}, max {max(e2e)}, n={len(e2e)}\n")
        os.makedirs(RESULTS, exist_ok=True)
        with open(os.path.join(RESULTS, "measurements.txt"), "w") as f:
            f.write(report)
        print("\n" + report)
        self.assertLessEqual(luxwm - demo, 15 * 1024)
        self.assertEqual(len(keys), 20)


if __name__ == "__main__":
    unittest.main()
