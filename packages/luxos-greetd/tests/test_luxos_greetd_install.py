#!/usr/bin/env python3
"""LuxOS - luxos-greetd.install: automaticke prihlaseni z LightDM (aktualizace z 1.0.x) se prenese do greetd.

    python3 packages/luxos-greetd/tests/test_luxos_greetd_install.py

Skript bezi v docasnem koreni (cesty /etc a /sys prepsane), falesne `id` zna jen uzivatele anna.
"""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "luxos-greetd.install")
TOML = os.path.join(HERE, "..", "files", "luxos.toml")
FAKE_ID = '#!/bin/sh\n[ "$1" = -u ] && [ "$2" = anna ] && { echo 1000; exit 0; }\nexit 1\n'


class AutologinFromLightdm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "etc/greetd"))
        os.makedirs(os.path.join(self.root, "etc/lightdm/lightdm.conf.d"))
        with open(TOML) as f:
            self.original = f.read()
        self.write("etc/greetd/luxos.toml", self.original)
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        self.write("bin/id", FAKE_ID)
        os.chmod(os.path.join(bin_dir, "id"), 0o755)
        with open(INSTALL) as f:
            script = f.read().replace("/etc/", self.root + "/etc/").replace("/sys/", self.root + "/sys/")
        self.write("install.sh", script)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def migrate(self):
        env = {"PATH": os.path.join(self.root, "bin") + ":/usr/bin:/bin"}
        r = subprocess.run(["bash", "-c", '. "$1"; _autologin_from_lightdm', "x", os.path.join(self.root, "install.sh")],
                           env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        with open(os.path.join(self.root, "etc/greetd/luxos.toml")) as f:
            return f.read()

    def test_autologin_user_moves_to_wayland_session(self):
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf",
                   "[Seat:*]\nautologin-user=anna\nautologin-session=luxos\n")
        toml = self.migrate()
        self.assertTrue(toml.startswith(self.original))
        self.assertEqual(toml[len(self.original):],
                         '\n[initial_session]\ncommand = "/usr/bin/luxos-wayland-session"\nuser = "anna"\n')

    def test_no_autologin_no_change(self):
        # vychozi lightdm.conf Archu ma volbu zakomentovanou
        self.write("etc/lightdm/lightdm.conf", "[Seat:*]\n#autologin-user=\n#autologin-session=\n")
        self.assertEqual(self.migrate(), self.original)

    def test_existing_initial_session_kept(self):
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", "[Seat:*]\nautologin-user=anna\n")
        mine = self.original + '\n[initial_session]\ncommand = "/usr/bin/luxos-wayland-session"\nuser = "petr"\n'
        self.write("etc/greetd/luxos.toml", mine)
        self.assertEqual(self.migrate(), mine)

    def test_unknown_or_bad_user_ignored(self):
        for user in ("karel", 'anna"\ncommand = "/bin/evil', "Anna", "1anna"):
            with self.subTest(user=user):
                self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", f"[Seat:*]\nautologin-user={user}\n")
                self.assertEqual(self.migrate(), self.original)

    def test_later_drop_in_wins(self):
        self.write("etc/lightdm/lightdm.conf", "[Seat:*]\nautologin-user=karel\n")
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", "[Seat:*]\nautologin-user = anna\n")
        self.assertIn('user = "anna"', self.migrate())

    def test_legacy_nvidia_gets_x11_session(self):
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", "[Seat:*]\nautologin-user=anna\n")
        self.write("sys/module/nvidia/version", "470.256.02\n")
        self.write("sys/module/nvidia_drm/parameters/modeset", "Y\n")
        self.assertIn('command = "env XDG_SESSION_DESKTOP=luxos XDG_CURRENT_DESKTOP=XFCE '
                      '/usr/lib/luxos/luxos-x11-session startxfce4"', self.migrate())

    def test_nvidia_without_modeset_gets_x11_session(self):
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", "[Seat:*]\nautologin-user=anna\n")
        self.write("sys/module/nvidia/version", "580.95.05\n")
        self.write("sys/module/nvidia_drm/parameters/modeset", "N\n")
        self.assertIn("luxos-x11-session", self.migrate())

    def test_current_nvidia_gets_wayland(self):
        self.write("etc/lightdm/lightdm.conf.d/60-autologin.conf", "[Seat:*]\nautologin-user=anna\n")
        self.write("sys/module/nvidia/version", "580.95.05\n")
        self.write("sys/module/nvidia_drm/parameters/modeset", "Y\n")
        self.assertIn('command = "/usr/bin/luxos-wayland-session"', self.migrate())


if __name__ == "__main__":
    unittest.main()
