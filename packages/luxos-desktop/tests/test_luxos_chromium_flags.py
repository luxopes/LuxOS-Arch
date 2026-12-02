"""LuxOS - volby Chromia pro WebGPU podle relace (files/session/luxos-chromium-flags).

Skutecny pripad: na Waylandu se v Chromiu prezentace (zvetsovani celeho slidu pres transform: scale)
obcas pri prvni animaci rozpadla na ctverecky. Chromium tam s --enable-features=Vulkan kresli pres
Vulkan, ktery na Waylandu nepodporuje ("'--ozone-platform=wayland' is not compatible with Vulkan").
Na X11 Vulkan funguje a WebGPU bez nej neni.

Test pracuje jen v docasnem XDG_CONFIG_HOME; skutecny ~/.config se nikdy nepouzije.

Spusteni:  env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY \\
               python3 -m unittest packages/luxos-desktop/tests/test_luxos_chromium_flags.py -v
"""
# LuxOS: testy nikdy ve skutecne relaci uzivatele (scripts/luxos_testguard.py)
import os as _tg_os, sys as _tg_sys  # noqa: E401
_tg_d = _tg_os.path.dirname(_tg_os.path.abspath(__file__))
while _tg_d != "/" and not _tg_os.path.exists(_tg_os.path.join(_tg_d, "scripts", "luxos_testguard.py")):
    _tg_d = _tg_os.path.dirname(_tg_d)
if _tg_d != "/":
    _tg_sys.path.insert(0, _tg_os.path.join(_tg_d, "scripts"))
    import luxos_testguard  # noqa: E402,F401
else:
    _tg_os.environ.pop("DISPLAY", None)
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.normpath(os.path.join(HERE, "..", "files", "session", "luxos-chromium-flags"))
REAL_HOME = os.path.realpath(os.path.expanduser("~"))
MARK = "# LuxOS: na Waylandu vypnuto, Chromium tam Vulkan nepodporuje: "
LUXOS_DEFAULT = "# LuxOS: WebGPU (Vulkan) - smazanim radku ho vypnete\n--enable-features=Vulkan\n--enable-unsafe-webgpu\n"


def active(text):
    """Volby, ktere launcher Chromia skutecne pouzije (radky bez # na zacatku)."""
    return [l.strip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]


class ChromiumFlags(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="luxos-chromium-flags-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conf = os.path.join(self.tmp, "config")
        self.assertFalse(os.path.realpath(self.conf).startswith(REAL_HOME + "/"))
        os.makedirs(self.conf)
        self.flags = os.path.join(self.conf, "chromium-flags.conf")
        self.stamp = os.path.join(self.conf, "luxos", "chromium-webgpu")

    def run_tool(self, *args, rc=0):
        env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(self.tmp, "home"), "XDG_CONFIG_HOME": self.conf}
        p = subprocess.run([TOOL, *args], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, rc, p.stderr)
        return p

    def read(self):
        with open(self.flags) as f:
            return f.read()

    def write(self, text):
        with open(self.flags, "w") as f:
            f.write(text)

    def test_first_login_x11_enables_webgpu(self):
        self.run_tool("x11")
        self.assertEqual(self.read(), LUXOS_DEFAULT)
        self.assertTrue(os.path.exists(self.stamp))

    def test_first_login_wayland_has_no_vulkan(self):
        self.run_tool("wayland")
        self.assertEqual(active(self.read()), [])
        self.assertIn(MARK + "--enable-features=Vulkan", self.read())

    def test_wayland_then_x11_round_trip(self):
        user = ("# vlastni\n--use-webgpu-power-preference=force-low-power\n--enable-features=Vulkan\n"
                "  --enable-unsafe-webgpu  \n--force-dark-mode\n")
        self.write(user)
        os.makedirs(os.path.dirname(self.stamp)); open(self.stamp, "w").close()
        self.run_tool("wayland")
        self.assertEqual(active(self.read()), ["--use-webgpu-power-preference=force-low-power", "--force-dark-mode"])
        wl = self.read()
        self.run_tool("wayland")                     # opakovane prihlaseni nic nemeni
        self.assertEqual(self.read(), wl)
        self.run_tool("x11")
        self.assertEqual(active(self.read()), active(user))
        self.assertEqual(active(self.read()), ["--use-webgpu-power-preference=force-low-power",
                                                "--enable-features=Vulkan", "--enable-unsafe-webgpu",
                                                "--force-dark-mode"])
        x = self.read()
        self.run_tool("x11")
        self.assertEqual(self.read(), x)

    def test_other_feature_lists_untouched(self):
        # spolecny seznam funkci uzivatele se nerozdeluje; zakomentovany radek uzivatele se nezapina
        text = "--enable-features=Vulkan,VaapiVideoDecoder\n#--enable-features=Vulkan\n# --enable-unsafe-webgpu\n"
        self.write(text)
        self.run_tool("wayland")
        self.assertEqual(self.read(), text)
        self.run_tool("x11")
        self.assertEqual(self.read(), text)

    def test_unknown_marked_line_not_enabled(self):
        text = MARK + "--no-sandbox\n"
        self.write(text)
        self.run_tool("x11")
        self.assertEqual(self.read(), text)

    def test_user_file_not_created_after_first_login(self):
        os.makedirs(os.path.dirname(self.stamp)); open(self.stamp, "w").close()
        self.run_tool("x11")
        self.run_tool("wayland")
        self.assertFalse(os.path.exists(self.flags))

    def test_symlink_left_alone(self):
        target = os.path.join(self.tmp, "dotfiles-flags")
        with open(target, "w") as f:
            f.write("--enable-features=Vulkan\n")
        os.symlink(target, self.flags)
        self.run_tool("wayland")
        self.assertTrue(os.path.islink(self.flags))
        with open(target) as f:
            self.assertEqual(f.read(), "--enable-features=Vulkan\n")

    def test_mode_and_missing_newline_kept(self):
        self.write("--enable-unsafe-webgpu")
        os.chmod(self.flags, 0o600)
        self.run_tool("wayland")
        self.assertEqual(self.read(), MARK + "--enable-unsafe-webgpu\n")
        self.assertEqual(os.stat(self.flags).st_mode & 0o777, 0o600)
        self.assertEqual([n for n in os.listdir(self.conf) if n.startswith("chromium-flags.conf.")], [])

    def test_bad_argument(self):
        self.write("--enable-features=Vulkan\n")
        self.run_tool(rc=2)
        self.run_tool("xorg", rc=2)
        self.assertEqual(self.read(), "--enable-features=Vulkan\n")


if __name__ == "__main__":
    unittest.main()
