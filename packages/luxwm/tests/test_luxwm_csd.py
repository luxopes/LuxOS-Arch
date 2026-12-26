"""Okna GTK 3 v luxwm: s headerbarem (CSD) dostanou od kompozitoru stin kolem geometrie okna a zaoblene dolni
rohy, bez headerbaru (jako Thunar) si pres org_kde_kwin_server_decoration reknou o zahlavi LuxOS.

  packages/luxwm/tests/build-host.sh
  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    systemd-run --user --scope -p TasksMax=300 -- timeout 900 python3 -m unittest -v packages/luxwm/tests/test_luxwm_csd.py
"""
import os
import shutil
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from test_luxwm import BUILD, SYSROOT, Session, wlt  # noqa: E402

CLIENT = os.path.join(os.path.dirname(__file__), "clients", "gtk-window.py")
GREEN = (0x20, 0xa0, 0x40)
BLUE = (0x20, 0x40, 0xa0)


def have_gtk():
    return subprocess.run([sys.executable, "-c", "import gi; gi.require_version('Gtk', '3.0')"],
                          capture_output=True).returncode == 0


def dark(p):
    return sum(p)


@unittest.skipUnless(os.path.exists(os.path.join(BUILD, "luxwm")) and have_gtk(), "build first, python3-gobject")
class CsdWindows(unittest.TestCase):
    def setUp(self):
        self.s = Session()
        self.env = {}
        for line in wlt("env", self.s.dir).splitlines():
            key, _, value = line.removeprefix("export ").partition("=")
            self.env[key] = value
        self.env.pop("LD_LIBRARY_PATH", None)
        self.env.update(GDK_BACKEND="wayland", NO_AT_BRIDGE="1", GTK_A11Y="none")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.terminate()
            p.wait(5)
        self.s.stop()

    def window(self, kind, title, size="400x300", *extra):
        p = subprocess.Popen([sys.executable, "-u", CLIENT, kind, "--title", title, "--size", size, *extra], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "mapped")
        time.sleep(0.8)
        return self.s.state()["views"][title]

    def test_cropped_maximized_window_keeps_the_title_bar(self):
        s = self.s
        s.client("A", extra=("--maximized", "--crop", "4"))
        self.assertGreater(s.state()["views"]["A"]["top"], 0)

    def test_headerbar_window_gets_shadow_and_rounded_corners(self):
        v = self.window("--headerbar", "Header")
        self.assertEqual(v["top"], 0, "headerbar: zahlavi kresli klient")
        # geometrie bez okraju pro stin klienta: obsah 400x300 + headerbar
        self.assertEqual(v["w"], 400)
        self.assertGreater(v["h"], 300)
        x, y, w, h = v["x"], v["y"], v["w"], v["h"]
        bg = self.s.pixel(20, 780)
        # uvnitr okna barva klienta
        self.assertEqual(self.s.pixel(x + w // 2, y + h // 2), GREEN)
        # Pod oknem a vedle nej mekky stin kompozitoru, bez dalsi pevne linky u hrany.
        below = self.s.pixel(x + w // 2, y + h + 4)
        side = self.s.pixel(x - 3, y + h // 2)
        edge = self.s.pixel(x - 1, y + h // 2)
        print(f"\n  pozadi {bg}, pod oknem {below}, vlevo {side}")
        self.assertLess(dark(below), dark(bg) - 6, "stin pod oknem")
        self.assertLess(dark(side), dark(bg), "stin vedle okna")
        self.assertLess(dark(side) - dark(edge), 12, f"tmava linka kolem CSD: {edge} vs. {side}")
        # daleko od okna stin neni
        self.assertEqual(self.s.pixel(x + w // 2, y + h + 80), bg)
        # dolni roh zaobleny: krajni pixel uz neni barva okna, kousek dovnitr ano
        self.assertNotEqual(self.s.pixel(x, y + h - 1), GREEN)
        self.assertEqual(self.s.pixel(x + 20, y + h - 20), GREEN)

    def test_plain_window_gets_server_side_title_bar(self):
        v = self.window("--plain", "Plain")
        # cizi aplikace: nizke zahlavi (TITLEBAR height_compact)
        self.assertEqual(v["top"], 30, "okno bez headerbaru chce zahlavi LuxOS (org_kde_kwin_server_decoration)")
        # zahlavi nad obsahem: semafor vlevo nahore (cervena)
        r, g, b = self.s.pixel(v["x"] + 18, v["y"] - 16)
        self.assertGreater(r, 180)
        self.assertLess(g, 140)

    @unittest.skipUnless(shutil.which("celluloid"), "Celluloid is not installed")
    def test_celluloid_keeps_only_its_client_side_title_bar(self):
        self.check_celluloid(maximized=False)

    @unittest.skipUnless(shutil.which("celluloid"), "Celluloid is not installed")
    def test_celluloid_opened_maximized_has_one_title_bar(self):
        self.check_celluloid(maximized=True)

    def check_celluloid(self, maximized):
        config = os.path.join(self.s.dir, "config")
        settings = os.path.join(config, "glib-2.0", "settings")
        os.makedirs(settings)
        with open(os.path.join(settings, "keyfile"), "w") as f:
            f.write(f"[io/github/celluloid-player/celluloid/window-state]\nmaximized={str(maximized).lower()}\n")
        self.env.update(XDG_CONFIG_HOME=config, GSETTINGS_BACKEND="keyfile")
        app = subprocess.Popen(["celluloid"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(app)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            window = self.s.state()["views"].get("Celluloid")
            if window is not None:
                self.assertEqual(window["maximized"], int(maximized))
                self.assertEqual(window["top"], 0, "Celluloid already draws its own header bar")
                return
            self.assertIsNone(app.poll(), "Celluloid exited before mapping a window")
            time.sleep(0.2)
        self.fail("Celluloid did not map a window")

    def test_shadow_follows_focus_and_maximize(self):
        a = self.window("--headerbar", "A", "300x200")
        b = self.window("--headerbar", "B", "300x200")
        bg = self.s.pixel(20, 780)
        # neaktivni okno ma slabsi stin nez aktivni
        def shade(v):
            return dark(bg) - dark(self.s.pixel(v["x"] + v["w"] // 2, v["y"] + v["h"] + 4))
        st = self.s.state()["views"]
        active, inactive = shade(st["B"]), shade(st["A"])
        print(f"\n  stin aktivni {active}, neaktivni {inactive}")
        self.assertGreater(active, inactive)
        # maximalizovane okno bez stinu a s ostrymi rohy
        self.s.input("keydown super", "key Up", "keyup super", wait=0.8)
        v = self.s.state()["views"]["B"]
        self.assertEqual(v["maximized"], 1)
        self.assertEqual(self.s.pixel(v["x"], v["y"] + v["h"] - 1), GREEN, "maximalizovane: ostry roh")

    def cursor_pixels(self, x, y):
        """Pixely kurzoru (jine nez zelene okno) ve ctverci pod hotspotem na x, y; snimek s kurzorem (grim -c)."""
        path = os.path.join(self.s.dir, "cursor.ppm")
        wlt("run", self.s.dir, os.path.join(SYSROOT, "usr/bin/grim"), "-c", "-t", "ppm", "-g", f"{x},{y} 24x24", path)
        with open(path, "rb") as f:
            _, size, _, pixels = f.read().split(b"\n", 3)
        return sum(tuple(pixels[i:i + 3]) != GREEN for i in range(0, len(pixels), 3))

    def test_cursor_comes_back_after_an_app_hides_it(self):
        # Kurzor zmizel po posouvani a uz se neukazal: aplikace ho skryla (wl_pointer.set_cursor bez obrazku)
        # a GTK pak nastavuje kurzor jen pres cursor-shape-v1, ktery luxcomp ignoroval
        self.window("--headerbar", "Hides", "300x200", "--hide-cursor")
        hides = self.procs[-1]
        self.window("--headerbar", "Shows", "300x200")
        st = self.s.state()["views"]
        pa = (st["Hides"]["x"] + 150, st["Hides"]["y"] + 120)
        pb = (st["Shows"]["x"] + 150, st["Shows"]["y"] + 120)
        self.s.input(f"move {pb[0]} {pb[1]}", f"move {pb[0] + 5} {pb[1]}", wait=0.5)
        self.assertGreater(self.cursor_pixels(pb[0] + 5, pb[1]), 20, "no cursor over a GTK window")
        self.s.input(f"move {pa[0]} {pa[1]}", f"move {pa[0] + 5} {pa[1]}", "scroll 3", wait=0.5)
        self.assertEqual(hides.stdout.readline().strip(), "hidden")
        self.assertEqual(self.cursor_pixels(pa[0] + 5, pa[1]), 0, "app could not hide the cursor")
        self.s.input(f"move {pb[0]} {pb[1]}", f"move {pb[0] + 5} {pb[1]}", wait=0.5)
        self.assertGreater(self.cursor_pixels(pb[0] + 5, pb[1]), 20, "cursor did not come back over another window")

    def test_redraws_when_maximized_and_fullscreen(self):
        # Regrese: pruh mezi zaoblenymi rohy je druha kopie povrchu ve scene; kdyz zmizel (maximalizace, cela
        # obrazovka), wlroots prestal posilat frame callbacky a GTK okno se uz neprekreslilo (zamrzly greeter).
        self.window("--headerbar", "Toggle", "400x300", "--toggle")
        p = self.procs[-1]

        def click_changes(what):
            v = self.s.state()["views"]["Toggle"]
            cx, cy = v["x"] + v["w"] // 2, v["y"] + v["h"] // 2
            before = self.s.pixel(cx, cy)
            self.assertIn(before, (GREEN, BLUE))
            self.s.input(f"move {cx} {cy}", "click", wait=0.3)
            self.assertEqual(p.stdout.readline().strip(), "click")
            end = time.monotonic() + 3
            while self.s.pixel(cx, cy) == before and time.monotonic() < end:
                time.sleep(0.1)
            self.assertNotEqual(self.s.pixel(cx, cy), before, f"{what}: window not redrawn after a click")

        click_changes("normal")
        self.s.input("keydown super", "key Up", "keyup super", wait=0.8)
        self.assertEqual(self.s.state()["views"]["Toggle"]["maximized"], 1)
        click_changes("maximized")
        click_changes("maximized again")
        self.s.input("key F11", wait=0.8)
        self.assertEqual(self.s.state()["views"]["Toggle"]["fullscreen"], 1)
        click_changes("fullscreen")
        click_changes("fullscreen again")


if __name__ == "__main__":
    unittest.main()
