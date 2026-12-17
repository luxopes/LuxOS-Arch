#!/usr/bin/env python3
"""Okno pro vyber souboru (files/lsl/luxos-file-chooser.lsl) jako sluzba portalu proti beznemu labwc headless.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      scripts/wl-test/run-all packages/luxos-desktop/tests/test_luxos_file_chooser_wl.py

Vlastni sbernice a domovska slozka v docasnem adresari. Pozadavky posila gdbus jako xdg-desktop-portal, okno se
ovlada prikazy LUXOS_UI_TEST a klavesy pres `wlt input`.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_luxos_polkit_wl import BUS_CONF, HAVE_DBUS, HAVE_LABWC, LSLC, REPO, WLT, Lines  # noqa: E402

PKG = Path(__file__).resolve().parent.parent
NAME = "org.freedesktop.impl.portal.desktop.luxos"
PATH = "/org/freedesktop/portal/desktop"
IMAGES = "('Images', [(uint32 0, '*.png'), (uint32 1, 'image/jpeg')])"
ALL = "('All Files', [(uint32 0, '*')])"


@unittest.skipUnless(LSLC and HAVE_LABWC and HAVE_DBUS and WLT.exists(), "chybi lslc, labwc (WLT_SYSROOT) nebo dbus-daemon")
class FileChooser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(os.environ.get("WLT_OUT") or REPO / "out/wl-test")
        base.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="lfc-", dir=base))
        cls.bin = cls.tmp / "luxos-file-chooser"
        r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", str(PKG / "files/lsl"),
                            str(PKG / "files/lsl/luxos-file-chooser.lsl"), str(cls.bin)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("luxos-file-chooser: " + r.stdout + r.stderr)
        cls.session = Path(cls.wlt("start", "--mode", "headless", "--size", "1280x800", "--timeout", "600",
                                   "--name", f"fc{os.getpid() % 100000}").strip())
        env = {}
        for line in cls.wlt("env", str(cls.session)).splitlines():
            key, _, value = line.removeprefix("export ").partition("=")
            env[key] = value
        env.pop("LD_LIBRARY_PATH", None)
        conf = cls.session / "bus.conf"
        conf.write_text(BUS_CONF.format(path=cls.session / "bus"))
        cls.bus = subprocess.Popen(["dbus-daemon", "--nofork", "--nopidfile", f"--config-file={conf}", "--print-address=1"],
                                   stdout=subprocess.PIPE, env={"PATH": "/usr/bin:/bin"})
        address = cls.bus.stdout.readline().decode().strip()
        cls.env = dict(env, PATH="/usr/bin:/bin", GDK_BACKEND="wayland", NO_AT_BRIDGE="1", GTK_A11Y="none",
                       GIO_USE_VFS="local", GIO_USE_VOLUME_MONITOR="unix", DBUS_SESSION_BUS_ADDRESS=address,
                       DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent", LANG="C.UTF-8", LC_ALL="C.UTF-8", TZ="UTC")

    @classmethod
    def tearDownClass(cls):
        cls.bus.terminate()
        cls.bus.wait()
        cls.bus.stdout.close()
        subprocess.run([str(WLT), "stop", str(cls.session)], capture_output=True)
        shutil.rmtree(cls.session, True)
        shutil.rmtree(cls.tmp, True)

    @staticmethod
    def wlt(*args):
        r = subprocess.run([str(WLT), *args], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise AssertionError(f"wlt {args[0]}: " + r.stdout + r.stderr)
        return r.stdout

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="home-", dir=self.tmp))
        for d in ("Documents", "Pictures", ".config/luxos", ".secret/Downloads"):
            (self.home / d).mkdir(parents=True)
        for f in ("a10.txt", "a9.txt", "Žába.PNG", "foto.jpg", ".env"):
            (self.home / f).write_text("x")
        (self.home / ".config/user-dirs.dirs").write_text(
            'XDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_DOWNLOAD_DIR="$HOME/.secret/Downloads"\n'
        )
        self.script = self.home / "script"
        self.calls = []
        self.start()

    def tearDown(self):
        for p in self.calls + [self.proc]:
            if p.poll() is None:
                p.kill()
            p.wait()
            for stream in (p.stdout, p.stderr):
                if stream:
                    stream.close()

    def start(self, **extra):
        env = dict(self.env, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                   XDG_DATA_HOME=str(self.home / ".local/share"), LUXOS_UI_TEST=str(self.script), **extra)
        self.proc = subprocess.Popen([str(self.bin)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.lines = Lines(self.proc)
        subprocess.run(["gdbus", "wait", "--session", "--timeout", "10", NAME], env=self.env, check=True)

    def call(self, method, commands, options="", handle="/r/1", title="Upload"):
        self.script.write_text("\n".join(commands) + "\n")
        p = subprocess.Popen(["gdbus", "call", "--session", "--timeout", "40", "--dest", NAME, "--object-path", PATH, "--method",
                              "org.freedesktop.impl.portal.FileChooser." + method, handle, "app", "", title, "{" + options + "}"],
                             env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.calls.append(p)
        return p

    def result(self, p):
        out, err = p.communicate(timeout=45)
        self.assertEqual(p.returncode, 0, err + self.lines.text())
        self.assertNotIn("LSL callback error", self.lines.text())
        code = int(re.match(r"\(uint32 (\d+), ", out).group(1))
        uris = re.search(r"'uris': <(?:@as )?\[(.*?)\]>", out)
        return code, re.findall(r"'([^']*)'", uris.group(1)) if uris else [], out

    def listed(self, start=0):
        line = self.lines.wait(r"^list (.*)$", start=start).group(1)
        uri, _, names = line.partition(" ")
        return uri, names.split("|") if names else []

    def uri(self, name):
        return (self.home / name).as_uri()

    def folder(self, path=None):
        data = ", ".join(f"0x{b:02x}" for b in str(path or self.home).encode() + b"\0")
        return f"'current_folder': <[byte {data}]>"

    def test_open_hidden_files_only_with_the_switch(self):
        """Filtr All Files skryte soubory neukaze, prepinac ano a volba se pamatuje."""
        p = self.call("OpenFile", ["list", "hidden on", "list", "select .env", "click Open"],
                      f"{self.folder()}, 'filters': <[{ALL}]>")
        code, uris, _ = self.result(p)
        self.assertEqual((code, uris), (0, [self.uri(".env")]))
        names = [line.split(" ", 2)[2].split("|") for line in self.lines.text().splitlines() if line.startswith("list ")]
        # slozky napred, cislice podle velikosti, velikost pismen a hacky nerozhoduji
        self.assertEqual(names[0], ["Documents", "Pictures", "a9.txt", "a10.txt", "foto.jpg", "script", "Žába.PNG"])
        self.assertIn(".env", names[1])
        self.assertIn(".secret", names[1])
        self.assertIn("SHOW_HIDDEN=yes", (self.home / ".config/luxos/file-chooser.conf").read_text())

    def test_filters_multiple_and_choices(self):
        p = self.call("OpenFile", ["list", "select foto.jpg|Žába.PNG", "click Open"],
                      f"{self.folder()}, 'multiple': <true>, 'filters': <[{ALL}, {IMAGES}]>, 'current_filter': <{IMAGES}>, "
                      "'choices': <[('enc', 'Encoding', [('utf8', 'UTF-8'), ('l2', 'Latin 2')], 'l2'), "
                      "('ro', 'Read only', @a(ss) [], 'true')]>")
        code, uris, out = self.result(p)
        self.assertEqual(self.listed()[1], ["Documents", "Pictures", "foto.jpg", "Žába.PNG"])
        self.assertEqual((code, sorted(uris)), (0, sorted([self.uri("foto.jpg"), self.uri("Žába.PNG")])))
        self.assertIn("'choices': <[('enc', 'l2'), ('ro', 'true')]>", out)
        self.assertIn("'current_filter': <('Images'", out)

    def test_folders_search_and_typed_path(self):
        (self.home / "Documents/smlouva.pdf").write_text("x")
        p = self.call("OpenFile", ["select Documents", "click Open", "wait 400", "search sml", "wait 500", "list",
                                   f"search {self.home}/foto.jpg", "enter", "wait 400", "list", "click Open"], self.folder())
        code, uris, _ = self.result(p)
        self.assertEqual((code, uris), (0, [self.uri("foto.jpg")]))
        lines = [line for line in self.lines.text().splitlines() if line.startswith("list ")]
        self.assertEqual(lines[0], f"list {self.uri('Documents')} smlouva.pdf")
        self.assertIn("foto.jpg", lines[1])

    def test_sidebar_single_click_opens_downloads(self):
        downloads = self.home / ".secret/Downloads"
        (downloads / "attachment.txt").write_text("downloaded")
        p = self.call("OpenFile", ["list", "wait 2500", "list", "select attachment.txt", "click Open", "click Cancel"],
                      self.folder(self.home / "Documents"), title="Open Files")
        self.assertEqual(self.listed(), (self.uri("Documents"), []))
        # Labwc centers the 860x560 chooser on the test output. Downloads follows Recent, Home and Documents.
        self.wlt("input", str(self.session), "move 270 240", "sleep 0.15", "click left")
        self.assertEqual(self.result(p)[:2], (0, [(downloads / "attachment.txt").as_uri()]))
        self.assertIn(f"list {downloads.as_uri()} attachment.txt", self.lines.text())

    def test_save_asks_before_overwriting(self):
        p = self.call("SaveFile", ["name a9.txt", "click Save", "wait 300", "dump", "click Replace"],
                      f"{self.folder()}, 'current_name': <'new.txt'>")
        code, uris, _ = self.result(p)
        self.assertEqual((code, uris), (0, [self.uri("a9.txt")]))
        self.assertIn("“a9.txt” already exists.", Path(str(self.script) + ".out").read_text())
        self.assertEqual((self.home / "a9.txt").read_text(), "x")               # obsah prepisuje az aplikace
        p = self.call("SaveFile", ["name x/y", "click Save", "wait 200", "name ok.txt", "click Save"], self.folder())
        self.assertEqual(self.result(p)[:2], (0, [self.uri("ok.txt")]))

    def test_new_folder_and_choose_folder(self):
        p = self.call("OpenFile", ["click New Folder", "click Create", "wait 400", "list", "click Choose Folder"],
                      f"{self.folder()}, 'directory': <true>")
        code, uris, _ = self.result(p)
        self.assertEqual((code, uris), (0, [self.uri("New Folder")]))
        self.assertTrue((self.home / "New Folder").is_dir())

    def test_save_files_never_overwrites(self):
        name = ", ".join(f"0x{b:02x}" for b in b"foto.jpg\0")
        p = self.call("SaveFiles", ["click Choose Folder"], f"{self.folder()}, 'files': <[[byte {name}]]>")
        self.assertEqual(self.result(p)[:2], (0, [self.home.as_uri() + "/foto%20(1).jpg"]))

    def test_cancel_close_and_keyboard(self):
        p = self.call("OpenFile", [], self.folder())
        time.sleep(1.5)
        self.wlt("input", str(self.session), "key shift", "sleep 0.2", "key Escape")
        self.assertEqual(self.result(p)[:2], (1, []))
        # aplikace skoncila: portal zavre pozadavek, okno zmizi a sluzba bezi dal
        p = self.call("OpenFile", [], self.folder(), handle="/r/2")
        time.sleep(1.2)
        subprocess.run(["gdbus", "call", "--session", "--dest", NAME, "--object-path", "/r/2", "--method",
                        "org.freedesktop.impl.portal.Request.Close"], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.result(p)[:2], (2, []))
        p = self.call("OpenFile", [], self.folder())
        time.sleep(1.5)
        self.wlt("input", str(self.session), "key shift", "sleep 0.2", "type foto", "sleep 0.6", "key Return", "sleep 0.3",
                 "key Return")
        self.assertEqual(self.result(p)[:2], (0, [self.uri("foto.jpg")]))

    def test_strange_names_unreadable_folder_and_idle_exit(self):
        bad = os.fsencode(self.home) + b"/Documents/bad\xff.txt"
        with open(bad, "w") as f:
            f.write("x")
        p = self.call("OpenFile", ["list", "activate", "wait 100", "search bad", "wait 400", "enter", "click Open"],
                      self.folder(self.home / "Documents"))
        code, uris, _ = self.result(p)
        self.assertEqual((code, uris), (0, [self.uri("Documents") + "/bad%FF.txt"]))
        if os.getuid() != 0:
            (self.home / "Pictures").chmod(0)
            self.addCleanup((self.home / "Pictures").chmod, 0o755)
            p = self.call("OpenFile", ["dump", "click Cancel", "wait 200", "click Cancel"], self.folder(self.home / "Pictures"))
            self.assertEqual(self.result(p)[0], 1)
            self.assertIn("This folder can't be opened.", Path(str(self.script) + ".out").read_text())
        self.proc.terminate()
        self.proc.wait(5)
        self.start(LUXOS_FILE_CHOOSER_IDLE="1")
        self.assertEqual(self.proc.wait(5), 0)

    def test_sort_by_column_is_remembered(self):
        os.utime(self.home / "foto.jpg", (10 ** 9, 10 ** 9))
        os.utime(self.home / "a9.txt", (2 * 10 ** 9, 2 * 10 ** 9))
        (self.home / "a10.txt").write_text("x" * 5000)
        p = self.call("OpenFile", ["sort 3", "list", "sort 3", "list", "sort 2", "list", "click Cancel"], self.folder())
        self.assertEqual(self.result(p)[0], 1)
        names = [line.split(" ", 2)[2].split("|") for line in self.lines.text().splitlines() if line.startswith("list ")]
        self.assertEqual((names[0][2], names[0][-1]), ("a9.txt", "foto.jpg"))      # nejnovejsi nahore, slozky napred
        self.assertEqual((names[1][2], names[1][-1]), ("foto.jpg", "a9.txt"))
        self.assertEqual(names[2][2], "a10.txt")
        self.assertEqual(set(names[0][:2]), {"Documents", "Pictures"})
        self.assertIn("SORT=2 down", (self.home / ".config/luxos/file-chooser.conf").read_text())

    def test_starts_with_portals_forced_for_gtk(self):
        """GTK_USE_PORTAL=1 v relaci: GTK by se pri startu ptalo portalu, ktery ceka na tuto sluzbu."""
        self.proc.terminate()
        self.proc.wait(5)
        self.start(GTK_USE_PORTAL="1")

    def test_luxos_programs_use_it_directly(self):
        """luxos_choose: program LuxOS dostane cestu, okno je pripojene k jeho oknu; bez sluzby None (okno GTK)."""
        source = self.tmp / "choose-test.lsl"
        source.write_text("""load luxos_choose as choose
load luxos_gtk, gtk as gtk
call gtk.init()
w = gtk.window_new("Parent")
call gtk.window_set_default_size(w, 500, 300)
call gtk.widget_show_all(w)
function run():
    call print("picked " + String(choose.open(w, "Choose Photo", "Images", [[1, "image/*"]], "%s")))
    call gtk.main_quit()
    return False
end
call gtk.timeout_add(400, run)
call gtk.main()
""" % self.home)
        program = self.tmp / "choose-test"
        r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", str(PKG / "files/lsl"), str(source),
                            str(program)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        env = dict(self.env, HOME=str(self.home))
        run = lambda: subprocess.run([str(program)], env=env, capture_output=True, text=True, timeout=20)  # noqa: E731
        self.script.write_text("list\nselect Žába.PNG\nclick Open\n")
        r = run()
        self.assertEqual((r.stdout, r.stderr), (f"picked {self.home}/Žába.PNG\n", ""))
        self.assertNotIn("a9.txt", self.listed()[1])
        self.script.write_text("click Cancel\n")
        self.assertEqual(run().stdout, "picked \n")
        self.proc.terminate()
        self.proc.wait(5)
        self.assertEqual(run().stdout, "picked None\n")

    def test_large_folder(self):
        big = self.home / "big"
        big.mkdir()
        for i in range(5000):
            (big / f"f{i}.txt").touch()
        p = self.call("OpenFile", ["wait 1500", "list", "select f4999.txt", "click Open"], self.folder(big))
        self.assertEqual(self.result(p)[:2], (0, [self.uri("big/f4999.txt")]))
        self.assertEqual(self.listed()[1][:3], ["f0.txt", "f1.txt", "f2.txt"])

    def test_search_in_large_folder_and_loading(self):
        # hledani ve velke slozce: tocici kolecko, vysledek az po prekresleni; pomale nacitani: "Nacitam..."
        big = self.home / "big"
        big.mkdir()
        for i in range(15000):
            (big / f"f{i}.txt").touch()
        p = self.call("OpenFile", ["wait 2500", "search f14999", "wait 1000", "list", "enter", "click Open"], self.folder(big))
        self.assertEqual(self.result(p)[:2], (0, [self.uri("big/f14999.txt")]))
        self.assertEqual(self.listed()[1], ["f14999.txt"])
        self.assertRegex(self.lines.text(), r"(?m)^loading file://" + re.escape(str(big)))


if __name__ == "__main__":
    unittest.main()
