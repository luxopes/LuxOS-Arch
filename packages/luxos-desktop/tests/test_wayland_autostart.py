#!/usr/bin/env python3
"""XDG autostart relace na Waylandu (luxos-wayland-session, funkce autostart) nad soubory balicku.

    python3 -m unittest -v packages/luxos-desktop/tests/test_wayland_autostart.py

Lista na Waylandu ma vlastni polozku site, Dock a Bluetooth: nm-applet, blueman a Plank se v relaci LuxOS
spoustet nesmi (druha ikona site v liste), v relaci X11 (XFCE) ano. /etc/xdg/luxos ma prednost pred /etc/xdg,
takze polozka LuxOS zakryje puvodni nm-applet.desktop z network-manager-applet (ten LuxOS nevylucuje).
Misto systemd-run zapise falesny program jmena jednotek; nic se nespousti.
"""
import os
import configparser
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
FILES = HERE.parent / "files"
SESSION = FILES / "bin/luxos-wayland-session"
UPSTREAM_NM = "[Desktop Entry]\nName=Network\nExec=nm-applet\nNotShowIn=KDE;GNOME;\n"


class Autostart(unittest.TestCase):
    def started(self, desktop):
        """Jednotky app-luxos-autostart-*, ktere by relace spustila pro XDG_CURRENT_DESKTOP=desktop."""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            luxos = t / "etc/xdg/luxos"
            luxos.mkdir(parents=True)
            subprocess.run(["cp", "-r", str(FILES / "xdg/autostart"), str(luxos)], check=True)
            (t / "etc/xdg/autostart").mkdir(parents=True)
            (t / "etc/xdg/autostart/nm-applet.desktop").write_text(UPSTREAM_NM)
            (t / "etc/xdg/autostart/xdg-user-dirs.desktop").write_text(
                "[Desktop Entry]\nExec=xdg-user-dirs-update\n")
            (t / "etc/xdg/autostart/other-app.desktop").write_text("[Desktop Entry]\nExec=other-app %U\n")
            (t / "bin").mkdir()
            log = t / "units"
            (t / "bin/systemd-run").write_text(f'#!/bin/sh\nfor a; do case $a in --unit=*) echo "${{a#--unit=}}" >>{log};; esac; done\n')
            (t / "bin/systemd-run").chmod(0o755)
            script = SESSION.read_text()
            func = script[script.index("autostart() {"):script.index("\n}\n", script.index("autostart() {")) + 3]
            env = {"PATH": f"{t}/bin:/usr/bin", "HOME": str(t / "home"), "XDG_CONFIG_HOME": str(t / "home/.config"),
                   "XDG_CONFIG_DIRS": f"{luxos}:{t}/etc/xdg"}
            # OnlyShowIn/NotShowIn se v relaci porovnava s LuxOS; pro X11 stejna pravidla proti XFCE
            func = func.replace("LuxOS", desktop)
            subprocess.run(["bash", "-c", func + "\nautostart"], env=env, check=True, timeout=30)
            return sorted(log.read_text().split()) if log.exists() else []

    def test_wayland_session_skips_x11_tray_applets(self):
        units = self.started("LuxOS")
        self.assertEqual(units, ["app-luxos-autostart-org.fcitx.Fcitx5",
                                 "app-luxos-autostart-other-app"], units)

    def test_session_ends_with_the_user_manager(self):
        """Without systemd --user only a grey screen would stay, so the compositor has to end too."""
        script = SESSION.read_text()
        start = script.index("watch_user_manager() {")
        func = script[start:script.index("\n}\n", start) + 3]
        manager = subprocess.Popen(["sleep", "60"])
        compositor = subprocess.Popen(["sleep", "60"])
        fake = f"systemctl() {{ echo {manager.pid}; }}\n"
        watcher = subprocess.Popen(["bash", "-c", f"{fake}{func}\nwatch_user_manager {compositor.pid}"])
        try:
            time.sleep(1)
            self.assertIsNone(compositor.poll())
            manager.kill()
            manager.wait()
            self.assertEqual(compositor.wait(timeout=10), -signal.SIGTERM)
        finally:
            for process in (manager, compositor, watcher):
                process.kill()
                process.wait()

    def test_x11_session_keeps_nm_applet(self):
        # X11 spousti Xfce autostart, nikoli funkci autostart() z Wayland relace.
        nm = configparser.ConfigParser(interpolation=None)
        nm.read(FILES / "xdg/autostart/nm-applet.desktop")
        self.assertIn("LuxOS", nm["Desktop Entry"]["NotShowIn"].split(";"))
        self.assertNotIn("XFCE", nm["Desktop Entry"]["NotShowIn"].split(";"))
        dock = configparser.ConfigParser(interpolation=None)
        dock.read(FILES / "xdg/autostart/plank.desktop")
        self.assertIn("XFCE", dock["Desktop Entry"]["OnlyShowIn"].split(";"))


class Start(unittest.TestCase):
    """A wrong option or a second start must end before the script touches the running desktop"""

    def run_session(self, *options, **env):
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp, "calls")
            for name in ("systemctl", "dbus-update-activation-environment", "luxwm"):
                program = Path(tmp, name)
                program.write_text(f'#!/bin/sh\necho "{name} $*" >>{calls}\n')
                program.chmod(0o755)
            env = {"PATH": f"{tmp}:/usr/bin", "HOME": tmp, **env}
            result = subprocess.run(["bash", str(SESSION), *options], env=env, capture_output=True, text=True, timeout=30)
            self.assertFalse(calls.exists())
            return result

    def test_wrong_option(self):
        for option in ("--help", "-h", "--startedd", "anything"):
            result = self.run_session(option)
            self.assertEqual(result.returncode, 2)
            self.assertIn("usage: luxos-wayland-session", result.stderr)

    def test_second_start(self):
        for name in ("WAYLAND_DISPLAY", "DISPLAY"):
            result = self.run_session(**{name: "test"})
            self.assertEqual(result.returncode, 1)
            self.assertIn("already running", result.stderr)


if __name__ == "__main__":
    unittest.main()
