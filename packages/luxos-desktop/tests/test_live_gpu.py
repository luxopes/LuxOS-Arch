#!/usr/bin/env python3
"""LuxOS - /etc/X11/xinit/xinitrc.d/56-luxos-live-gpu.sh: na zivem ISO s NVIDIA Turing a novejsi (RTX 20xx+) na
ovladaci nouveau kresli aplikace procesorem (nouveau tam zamrzne, 2026-12-03 RTX 3050). Falesny koren s /sys a
/run/archiso (LUXOS_LIVE_GPU_ROOT); skript se nacita v sh jako v /etc/lightdm/Xsession.

    python3 -m unittest packages/luxos-desktop/tests/test_live_gpu.py -v
"""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "files", "xinit", "56-luxos-live-gpu.sh")
XORG = os.path.join(HERE, "..", "files", "gpu", "luxos-live-xorg")
XORG_CONF = "etc/X11/xorg.conf.d/20-luxos-live-nouveau.conf"
VARS = ("LIBGL_ALWAYS_SOFTWARE", "VK_LOADER_DRIVERS_DISABLE", "LUXOS_SOFTWARE_GL")


class LiveGpu(unittest.TestCase):
    def root(self, live, devices):
        root = tempfile.mkdtemp(prefix="live-gpu-")
        if live:
            os.makedirs(os.path.join(root, "run/archiso"))
        drivers = os.path.join(root, "sys/bus/pci/drivers")
        for i, (vendor, cls, device, driver) in enumerate(devices):
            d = os.path.join(root, "sys/bus/pci/devices", f"0000:0{i}:00.0")
            os.makedirs(d)
            for name, value in (("vendor", vendor), ("class", cls), ("device", device)):
                with open(os.path.join(d, name), "w") as f:
                    f.write(value + "\n")
            if driver:
                os.makedirs(os.path.join(drivers, driver), exist_ok=True)
                os.symlink(os.path.join(drivers, driver), os.path.join(d, "driver"))
        return root

    def env_after(self, root):
        # dbus-update-activation-environment v testu nic nedela (neni v PATH testovaciho adresare)
        bindir = tempfile.mkdtemp(prefix="live-gpu-bin-")
        with open(os.path.join(bindir, "dbus-update-activation-environment"), "w") as f:
            f.write("#!/bin/sh\necho \"$*\" >> \"$LOG\"\n")
        os.chmod(os.path.join(bindir, "dbus-update-activation-environment"), 0o755)
        log = os.path.join(bindir, "log")
        env = {"PATH": bindir + ":/usr/bin:/bin", "LUXOS_LIVE_GPU_ROOT": root, "LOG": log}
        out = subprocess.run(["sh", "-c", '. "$1"; echo "rc=$?"; env', "sh", SCRIPT], env=env, capture_output=True,
                             text=True, timeout=10, check=True).stdout
        self.assertIn("rc=0", out, "skript nesmi relaci zastavit")
        got = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        self.assertNotIn("luxos_gpu_root", got, "pomocne promenne po sobe uklidi")
        imported = open(log).read() if os.path.exists(log) else ""
        return {k: got[k] for k in VARS if k in got}, imported

    def test_rtx_3050_on_nouveau_live_renders_on_cpu(self):
        env, imported = self.env_after(self.root(True, [
            ("0x10de", "0x030000", "0x2584", "nouveau"),          # RTX 3050 (Ampere)
            ("0x10de", "0x040300", "0x228e", "snd_hda_intel")]))  # zvuk na karte
        self.assertEqual(env, {"LIBGL_ALWAYS_SOFTWARE": "1", "VK_LOADER_DRIVERS_DISABLE": "*nouveau*",
                               "LUXOS_SOFTWARE_GL": "1"})
        self.assertIn("LIBGL_ALWAYS_SOFTWARE", imported, "i pro aplikace spoustene pres D-Bus a systemd")

    def test_everything_else_unchanged(self):
        cases = {
            "nainstalovany system": (False, [("0x10de", "0x030000", "0x2584", "nouveau")]),
            "ovladac NVIDIA": (True, [("0x10de", "0x030000", "0x2584", "nvidia")]),
            "GTX 1050 (Pascal) na nouveau": (True, [("0x10de", "0x030000", "0x1c81", "nouveau")]),
            "Turing jako 3D controller bez ovladace": (True, [("0x10de", "0x030200", "0x1f9d", "")]),
            "AMD": (True, [("0x1002", "0x030000", "0x164c", "amdgpu")]),
        }
        for name, (live, devices) in cases.items():
            with self.subTest(name):
                env, imported = self.env_after(self.root(live, devices))
                self.assertEqual(env, {})
                self.assertEqual(imported, "")

    def test_turing_3d_controller_counts(self):
        # notebook: NVIDIA jako 3D controller (0x0302) vedle integrovane grafiky
        env, _ = self.env_after(self.root(True, [("0x1002", "0x030000", "0x164c", "amdgpu"),
                                                 ("0x10de", "0x030200", "0x1f9d", "nouveau")]))
        self.assertEqual(env.get("LIBGL_ALWAYS_SOFTWARE"), "1")


class LiveXorg(unittest.TestCase):
    """luxos-live-xorg (pred LightDM): X server bez glamor na RTX 20xx+ (2026-12-04 RTX 3050: relace spadla po
    probuzeni ze setrice a nova visela na prechodu po prihlaseni). nouveau tam jeste nemusi byt nacteny."""

    root = LiveGpu.root

    def run_xorg(self, root):
        r = subprocess.run(["sh", XORG], env={"PATH": "/usr/bin:/bin", "LUXOS_LIVE_GPU_ROOT": root},
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        p = os.path.join(root, XORG_CONF)
        return open(p).read() if os.path.exists(p) else None

    def test_rtx_3050_x_server_without_glamor(self):
        for driver in ("nouveau", ""):   # i kdyz nouveau jeste neni navazany (nacita se ze squashfs)
            with self.subTest(driver=driver):
                conf = self.run_xorg(self.root(True, [("0x10de", "0x030000", "0x2584", driver)]))
                self.assertIsNotNone(conf)
                self.assertIn('MatchDriver "nouveau"', conf)
                self.assertIn('Driver "modesetting"', conf)
                self.assertIn('Option "AccelMethod" "none"', conf)
                self.assertIn('Section "OutputClass"', conf)

    def test_other_hardware_no_config(self):
        cases = {
            "nainstalovany system": (False, [("0x10de", "0x030000", "0x2584", "nouveau")]),
            "GTX 1050 (Pascal)": (True, [("0x10de", "0x030000", "0x1c81", "nouveau")]),
            "AMD": (True, [("0x1002", "0x030000", "0x164c", "amdgpu")]),
            "zvuk NVIDIA": (True, [("0x10de", "0x040300", "0x228e", "snd_hda_intel")]),
        }
        for name, (live, devices) in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.run_xorg(self.root(live, devices)))

    def test_stale_config_removed(self):
        root = self.root(True, [("0x1002", "0x030000", "0x164c", "amdgpu")])
        os.makedirs(os.path.dirname(os.path.join(root, XORG_CONF)))
        open(os.path.join(root, XORG_CONF), "w").write("x")
        self.assertIsNone(self.run_xorg(root))


if __name__ == "__main__":
    unittest.main()
