#!/usr/bin/env python3
"""Ikona aplikace v Launchpadu a Docku (luxos_apps.own_icon) i se zastaralou icon-theme.cache.

2026-12-17: Freebuff z rucne nainstalovaneho .deb mel v Launchpadu obecnou ikonu. Ikona byla nejdriv
v ~/.local/share/icons/hicolor (gtk-update-icon-cache tam zapsal cache), pak se presunula do
/usr/local/share/icons. Cache v ~/.local zustala novejsi nez jeji slozka, GTK ji veri a vraci cestu
k souboru, ktery neexistuje. luxos_apps.icon_from_dirs ikonu najde primo v adresarich ikon.

    env -u DISPLAY python3 -m unittest packages/luxos-desktop/tests/test_luxos_apps_icon_cache.py -v
(vlastni Xvfb, nikdy skutecna obrazovka)
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lsl_app  # noqa: E402

PROBE = '''load env
load luxos_gtk, gtk as gtk
load cairo
load luxos_apps as apps
call gtk.init()
for name in env.get("PROBE_APPS", "").split(","):
    info = apps.find(name + ".desktop")
    if info == 0:
        print name + " missing"
        continue
    end
    s = apps.own_icon(info, 64, 1)
    if s == 0:
        print name + " none"
    else:
        print name + " " + String(cairo.image_surface_get_width(s))
        call cairo.surface_destroy(s)
    end
end
'''


def png(path, rgb=(200, 40, 40), size=64):
    raw = b"".join(b"\0" + bytes(rgb) * size for _ in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def desktop(path, name, icon):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec=true\nIcon={icon}\n")


@unittest.skipUnless(shutil.which("gtk-update-icon-cache"), "gtk-update-icon-cache (gtk3)")
class StaleIconCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="luxos-iconcache-")
        src = os.path.join(cls.tmp, "probe.lsl")
        with open(src, "w") as f:
            f.write(PROBE)
        lslc = os.environ.get("LUXOS_LSLC") or shutil.which("lslc")
        if not lslc:
            raise unittest.SkipTest("lslc (lsl) is not installed")
        cls.bin = os.path.join(cls.tmp, "probe")
        r = subprocess.run([lslc, "--target", "linux-x86_64-gnu", "--system-bindings", lsl_app.LSL_DIR, src, cls.bin],
                           capture_output=True, text=True, timeout=900)
        if r.returncode:
            raise AssertionError("lslc failed: " + (r.stdout + r.stderr)[-3000:])
        cls.x = lsl_app.Xvfb()

    @classmethod
    def tearDownClass(cls):
        cls.x.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="case-", dir=self.tmp)
        self.home = os.path.join(self.root, "home")
        self.data_home = os.path.join(self.home, ".local/share")
        self.local = os.path.join(self.root, "usr-local-share")
        os.makedirs(os.path.join(self.data_home, "icons/hicolor"))

    def stale_user_cache(self, icon, size="512x512"):
        """Jako 2026-12-17: ikona v ~/.local, cache, pak presun ikony jinam; cache zustane novejsi nez slozka."""
        user_icon = os.path.join(self.data_home, "icons/hicolor", size, "apps", icon + ".png")
        png(user_icon)
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", "-q", os.path.join(self.data_home, "icons/hicolor")],
                       check=True)
        png(os.path.join(self.local, "icons/hicolor", size, "apps", icon + ".png"))
        os.unlink(user_icon)
        cache = os.path.join(self.data_home, "icons/hicolor/icon-theme.cache")
        os.utime(cache)

    def probe(self, *names):
        env = {"PATH": "/usr/bin:/bin", "HOME": self.home, "DISPLAY": self.x.display, "GDK_BACKEND": "x11",
               "XDG_DATA_HOME": self.data_home, "XDG_DATA_DIRS": self.local + ":/usr/share",
               "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
               "XDG_RUNTIME_DIR": self.root, "LANG": "C.UTF-8", "PROBE_APPS": ",".join(names)}
        r = subprocess.run([self.bin], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return dict(line.split(" ", 1) for line in r.stdout.splitlines())

    def test_icon_found_despite_stale_user_cache(self):
        self.stale_user_cache("freebuff")
        desktop(os.path.join(self.local, "applications/freebuff.desktop"), "Freebuff", "freebuff")
        self.assertEqual(self.probe("freebuff"), {"freebuff": "64"})

    def test_pixmaps_and_scalable_fallback(self):
        # pixmaps (bez motivu) i bez cache funguji dal
        png(os.path.join(self.local, "pixmaps/oldapp.png"))
        desktop(os.path.join(self.local, "applications/oldapp.desktop"), "Old", "oldapp")
        self.assertEqual(self.probe("oldapp"), {"oldapp": "64"})

    def test_missing_icon_stays_none(self):
        # negativni pripad: ikona nikde neni - own_icon 0 (volajici da nahradni ikonu), zadna chyba
        desktop(os.path.join(self.local, "applications/noicon.desktop"), "No icon", "does-not-exist-anywhere")
        desktop(os.path.join(self.local, "applications/pathicon.desktop"), "Path", "/nonexistent/icon.png")
        self.assertEqual(self.probe("noicon", "pathicon"), {"noicon": "none", "pathicon": "none"})


if __name__ == "__main__":
    unittest.main()
