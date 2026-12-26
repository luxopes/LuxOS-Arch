#!/usr/bin/env python3
"""LuxOS - testy tapety prihlasovaci obrazovky (luxos-appearance greeter-sync).

    python3 -m unittest packages/luxos-desktop/tests/test_luxos_appearance.py -v

Nic nemeni na skutecnem systemu: busctl (AccountsService), xfconf-query a xrandr jsou falesne
programy v PATH, domov a nastaveni v docasne slozce.
"""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APPEARANCE = os.path.normpath(os.path.join(HERE, "..", "files", "bin", "luxos-appearance"))
WALL = "/usr/share/backgrounds/luxos"
READABLE = "/etc/os-release"       # citelny pro vsechny (cela cesta), na kazdem systemu

FAKES = {
    # AccountsService: BackgroundFile v souboru $FAKE_BG, volani do $FAKE_LOG
    "busctl": r'''#!/bin/sh
printf "%s\n" "busctl $*" >>"$FAKE_LOG"
case "$*" in
  *FindUserById*) echo 'o "/org/freedesktop/Accounts/User1000"';;
  *get-property*) printf 's "%s"\n' "$(cat "$FAKE_BG" 2>/dev/null)";;
  *set-property*) for a; do last=$a; done; printf "%s" "$last" >"$FAKE_BG";;
esac
''',
    "xfconf-query": r'''#!/bin/sh
case "$*" in
  "-c xfce4-desktop -l -v") cat "$FAKE_DESKTOP" 2>/dev/null;;
  *) printf "%s\n" "xfconf-query $*" >>"$FAKE_LOG";;
esac
''',
    "xrandr": r'''#!/bin/sh
cat "$FAKE_MONITORS"
''',
}


class GreeterSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="luxos-appearance-")
        fake = os.path.join(self.tmp, "fake")
        os.makedirs(fake)
        for name, body in FAKES.items():
            p = os.path.join(fake, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.cfg = os.path.join(self.tmp, "config")
        self.state = os.path.join(self.cfg, "luxos")
        os.makedirs(self.state)
        self.bg = os.path.join(self.tmp, "bg")
        self.log = os.path.join(self.tmp, "calls.log")
        self.desktop = os.path.join(self.tmp, "desktop")
        self.monitors = os.path.join(self.tmp, "monitors")
        self.env = {"PATH": fake + ":/usr/bin:/bin", "HOME": self.tmp, "XDG_CONFIG_HOME": self.cfg,
                    "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "USER": "test", "LANG": "C",
                    "FAKE_BG": self.bg, "FAKE_LOG": self.log, "FAKE_DESKTOP": self.desktop,
                    "FAKE_MONITORS": self.monitors}
        self.screens(["0: +*eDP-1 1920/344x1080/194+0+0  eDP-1"])

    def screens(self, lines):
        with open(self.monitors, "w") as f:
            f.write("Monitors: %d\n" % len(lines) + "".join(" " + line + "\n" for line in lines))

    def wallpapers(self, props):
        with open(self.desktop, "w") as f:
            for prop, val in props.items():
                f.write(f"/backdrop/screen0/{prop}/last-image{' ' * 6}{val}\n")
                f.write(f"/backdrop/screen0/{prop}/image-style{' ' * 5}5\n")

    def set_bg(self, value):
        with open(self.bg, "w") as f:
            f.write(value)

    def bg_value(self):
        try:
            with open(self.bg) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def sets(self):
        try:
            with open(self.log) as f:
                return [line for line in f if "set-property" in line]
        except FileNotFoundError:
            return []

    def run_sync(self, *args):
        r = subprocess.run(["bash", APPEARANCE, *(args or ("greeter-sync",))], env=self.env,
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_wallpaper_name_is_never_run(self):
        """An apostrophe in the name broke the settings after it, and the rest of the name ran as a command."""
        name = os.path.join(self.tmp, "Mom's $(touch hacked)'; touch hacked; '.jpg")
        with open(name, "w") as f:
            f.write("x")
        self.env["WAYLAND_DISPLAY"] = "none"
        self.run_sync("wallpaper", name)
        r = subprocess.run(["bash", APPEARANCE, "bar-shade", "40"], env=self.env, cwd=self.tmp, capture_output=True,
                           text=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "hacked")))
        with open(os.path.join(self.state, "appearance.conf")) as f:
            self.assertEqual(f.read(), f"WALLPAPER='{name}'\nBAR_SHADE=40\n")

    def test_empty_background_gets_desktop_wallpaper(self):
        self.wallpapers({"monitoreDP-1/workspace0": READABLE, "monitoreDP-1/workspace1": "/x/other.jpg"})
        self.run_sync()
        self.assertEqual(self.bg_value(), READABLE)
        with open(os.path.join(self.state, "greeter-wallpaper")) as f:
            self.assertEqual(f.read().strip(), READABLE)

    def test_primary_monitor_wins(self):
        self.screens(["0: +HDMI-1 1920/510x1080/290+0+0  HDMI-1", "1: +*eDP-1 1920/344x1080/194+1920+0  eDP-1"])
        self.wallpapers({"monitorHDMI-1/workspace0": "/usr/share/backgrounds/luxos/luxos-dark.jpg",
                         "monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertEqual(self.bg_value(), READABLE)

    def test_unreadable_wallpaper_falls_back_to_mode_default(self):
        private = os.path.join(self.tmp, "private")
        os.makedirs(private)
        os.chmod(private, 0o700)
        pic = os.path.join(private, "photo.jpg")
        with open(pic, "w") as f:
            f.write("x")
        os.chmod(pic, 0o644)
        self.wallpapers({"monitoreDP-1/workspace0": pic})
        with open(os.path.join(self.state, "appearance"), "w") as f:
            f.write("dark\n")
        self.run_sync()
        self.assertEqual(self.bg_value(), WALL + "/luxos-dark.jpg")

    def test_no_wallpaper_uses_mode_default(self):
        self.wallpapers({})
        self.run_sync()
        self.assertEqual(self.bg_value(), WALL + "/luxos-light.jpg")   # vychozi rezim je svetly

    def test_old_luxos_default_is_replaced(self):
        # drivejsi stav: greeter mel vychozi tmavou tapetu, plocha je svetla
        self.set_bg(WALL + "/luxos-dark.jpg")
        self.wallpapers({"monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertEqual(self.bg_value(), READABLE)

    def test_explicit_background_is_kept(self):
        self.set_bg("/usr/share/backgrounds/my-login.png")
        self.wallpapers({"monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertEqual(self.bg_value(), "/usr/share/backgrounds/my-login.png")
        self.assertEqual(self.sets(), [])

    def test_follows_later_changes(self):
        self.wallpapers({"monitoreDP-1/workspace0": WALL + "/luxos-light.jpg"})
        self.run_sync()
        self.assertEqual(self.bg_value(), WALL + "/luxos-light.jpg")
        self.wallpapers({"monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertEqual(self.bg_value(), READABLE)
        # znovu stejna -> zadny dalsi zapis
        n = len(self.sets())
        self.run_sync()
        self.assertEqual(len(self.sets()), n)

    def test_opt_out(self):
        with open(os.path.join(self.state, "appearance.conf"), "w") as f:
            f.write("LOGIN_WALLPAPER=0\n")
        self.wallpapers({"monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertEqual(self.bg_value(), "")
        self.assertFalse(os.path.exists(self.log) and "busctl" in open(self.log).read())

    def test_without_accountsservice_nothing_fails(self):
        with open(os.path.join(self.tmp, "fake", "busctl"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        self.wallpapers({"monitoreDP-1/workspace0": READABLE})
        self.run_sync()
        self.assertFalse(os.path.exists(os.path.join(self.state, "greeter-wallpaper")))

    def wallpaper_sets(self, count):
        with open(os.path.join(self.tmp, "fake", "xfconf-query"), "a") as f:
            f.write('[ "$*" = "-c xfwm4 -p /general/workspace_count" ] && echo %s\n' % count)
        self.run_sync("wallpaper", READABLE)
        with open(self.log) as f:
            return sorted({line.split("/workspace")[1].split("/")[0] for line in f
                           if "last-image" in line and READABLE in line}, key=int)

    def test_wallpaper_on_every_workspace(self):
        # Vic nez 4 plochy: tapeta i na pate a dalsi (drive jen plochy 0-3)
        self.assertEqual(self.wallpaper_sets(6), ["0", "1", "2", "3", "4", "5"])

    def test_wallpaper_at_least_four_workspaces(self):
        self.assertEqual(self.wallpaper_sets(2), ["0", "1", "2", "3"])

    def test_world_readable_needs_whole_path(self):
        # soubor 644 ve slozce 711 (lze projit) je citelny, ve slozce 700 ne
        d = os.path.join(self.tmp, "pub")
        os.makedirs(d)
        pic = os.path.join(d, "a.jpg")
        with open(pic, "w") as f:
            f.write("x")
        os.chmod(pic, 0o600)
        script = f'source <(sed -n "/^world_readable()/,/^}}/p" "{APPEARANCE}"); world_readable "$1" && echo yes || echo no'
        r = subprocess.run(["bash", "-c", script, "x", pic], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "no")
        r = subprocess.run(["bash", "-c", script, "x", READABLE], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "yes")
        r = subprocess.run(["bash", "-c", script, "x", "/nonexistent/a.jpg"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "no")
        self.assertTrue(stat.S_IMODE(os.stat(pic).st_mode) == 0o600)


class BarOpacity(GreeterSync):
    """Prazdna pruhlednost listy (prikaz i soubor nastaveni) = vychozi 62 %, ne pruhledna lista."""

    def setUp(self):
        super().setUp()
        fake = os.path.join(self.tmp, "fake")
        for name in ("gsettings", "pgrep", "plank"):
            p = os.path.join(fake, name)
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 1\n" if name == "pgrep" else "#!/bin/sh\nexit 0\n")
            os.chmod(p, 0o755)
        self.env["XDG_RUNTIME_DIR"] = self.tmp

    def alpha(self):
        with open(self.log) as f:
            rows = [l for l in f if "background-rgba" in l]
        self.assertTrue(rows)
        return rows[-1].split()[-1]

    def test_empty_command_value_uses_default(self):
        r = subprocess.run(["bash", APPEARANCE, "bar-opacity", ""], env=self.env,
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alpha(), "0.62")
        with open(os.path.join(self.state, "appearance.conf")) as f:
            self.assertIn("BAR_OPACITY=62\n", f.read())

    def test_empty_saved_value_uses_default(self):
        with open(os.path.join(self.state, "appearance.conf"), "w") as f:
            f.write("BAR_OPACITY=\n")
        r = subprocess.run(["bash", APPEARANCE, "dark"], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alpha(), "0.62")

    def test_explicit_zero_kept(self):
        r = subprocess.run(["bash", APPEARANCE, "bar-opacity", "0"], env=self.env,
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.alpha(), "0.00")


XFCONF_GET = r'''#!/bin/sh
# xfce4-desktop z $FAKE_DESKTOP: -l -v, -l, cteni -p VLASTNOST; zapisy (-s) do $FAKE_LOG
case "$*" in
  "-c xfce4-desktop -l -v") cat "$FAKE_DESKTOP" 2>/dev/null;;
  "-c xfce4-desktop -l") awk '{print $1}' "$FAKE_DESKTOP" 2>/dev/null;;
  *" -s "*) printf "%s\n" "xfconf-query $*" >>"$FAKE_LOG";;
  "-c xfce4-desktop -p "*) awk -v p="$4" '$1 == p {print $2}' "$FAKE_DESKTOP" 2>/dev/null;;
esac
'''


class WallpaperPairs(unittest.TestCase):
    """Svetla/tmava dvojice tapet (luxos-dark/light, Silk, Flow) a zachovani Flow stavajicim uzivatelum (keep-flow).
    Tapety v docasne slozce (LUXOS_WALL_DIR), luxwm-msg, panel a ostatni programy relace falesne."""

    screens = GreeterSync.screens
    wallpapers = GreeterSync.wallpapers

    def setUp(self):
        GreeterSync.setUp(self)     # falesne programy a docasny domov, bez zdedenych testu
        self.env["XDG_RUNTIME_DIR"] = self.tmp
        self.walls = os.path.join(self.tmp, "walls")
        os.makedirs(self.walls)
        for name in ("silk-light", "silk-dark", "flow-light", "flow-dark", "silk-blue", "twilight"):
            with open(os.path.join(self.walls, f"luxos-{name}.jpg"), "w") as f:
                f.write("x")
        os.symlink("luxos-silk-light.jpg", os.path.join(self.walls, "luxos-light.jpg"))
        os.symlink("luxos-silk-dark.jpg", os.path.join(self.walls, "luxos-dark.jpg"))
        fake = os.path.join(self.tmp, "fake")
        for name in ("gsettings", "pgrep", "plank", "luxwm-msg", "xfce4-panel", "pkill", "killall", "systemctl",
                     "dbus-send", "notify-send"):
            with open(os.path.join(fake, name), "w") as f:
                f.write("#!/bin/sh\nexit 1\n" if name == "pgrep" else "#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(fake, name), 0o755)
        with open(os.path.join(fake, "xfconf-query"), "w") as f:
            f.write(XFCONF_GET)
        self.env["LUXOS_WALL_DIR"] = self.walls
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)

    def w(self, name):
        return os.path.join(self.walls, f"luxos-{name}.jpg")

    def prefs(self, text=None):
        path = os.path.join(self.state, "appearance.conf")
        if text is not None:
            with open(path, "w") as f:
                f.write(text)
        with open(path) as f:
            return f.read()

    def run_wl(self, *args):
        env = dict(self.env, WAYLAND_DISPLAY="wayland-test")
        r = subprocess.run(["bash", APPEARANCE, *args], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)

    def xfconf_sets(self):
        try:
            with open(self.log) as f:
                return [l.split() for l in f if "last-image" in l and " -s " in l]
        except FileNotFoundError:
            return []

    def test_wayland_mode_switch_follows_pairs(self):
        self.prefs(f"WALLPAPER='{self.w('silk-light')}'\nWALLPAPER_HDMI_A_1='{self.w('flow-light')}'\n"
                   f"WALLPAPER_DP_1='{self.w('silk-blue')}'\nWALLPAPER_MODE=fill\n")
        self.run_wl("dark")
        conf = self.prefs()
        self.assertIn(f"WALLPAPER='{self.w('silk-dark')}'", conf)
        self.assertIn(f"WALLPAPER_HDMI_A_1='{self.w('flow-dark')}'", conf)
        self.assertIn(f"WALLPAPER_DP_1='{self.w('silk-blue')}'", conf, "tapeta bez dvojice zustava")
        self.assertIn("WALLPAPER_MODE=fill", conf)
        self.run_wl("light")
        self.assertIn(f"WALLPAPER='{self.w('silk-light')}'", self.prefs())

    def test_wayland_default_link_switches(self):
        self.prefs(f"WALLPAPER='{self.w('light')}'\n")
        self.run_wl("dark")
        self.assertIn(f"WALLPAPER='{self.w('dark')}'", self.prefs())

    def test_x11_mode_switch_follows_pairs(self):
        self.wallpapers({"monitoreDP-1/workspace0": self.w("silk-light"), "monitoreDP-1/workspace1": self.w("twilight"),
                         "monitoreDP-1/workspace2": self.w("flow-light")})
        subprocess.run(["bash", APPEARANCE, "dark"], env=self.env, capture_output=True, timeout=20, check=True)
        sets = {row[4]: row[-1] for row in self.xfconf_sets()}
        self.assertEqual(sets.get("/backdrop/screen0/monitoreDP-1/workspace0/last-image"), self.w("silk-dark"))
        self.assertEqual(sets.get("/backdrop/screen0/monitoreDP-1/workspace2/last-image"), self.w("flow-dark"))
        self.assertNotIn("/backdrop/screen0/monitoreDP-1/workspace1/last-image", sets, "vlastni tapeta zustava")
        # prazdne plochy dostanou vychozi tapetu rezimu
        self.assertEqual(sets.get("/backdrop/screen0/monitoreDP-1/workspace3/last-image"), self.w("dark"))

    def test_keep_flow_wayland_once(self):
        self.prefs(f"WALLPAPER='{self.w('light')}'\nWALLPAPER_HDMI_A_1='{self.w('dark')}'\nBAR_OPACITY=50\n")
        self.run_wl("keep-flow")
        conf = self.prefs()
        self.assertIn(f"WALLPAPER='{self.w('flow-light')}'", conf, "stavajici uzivatel si necha Flow")
        self.assertIn(f"WALLPAPER_HDMI_A_1='{self.w('flow-dark')}'", conf)
        self.assertIn("BAR_OPACITY=50", conf)
        self.assertTrue(os.path.exists(os.path.join(self.state, "wallpaper-flow-kept")))
        # podruhe nic (uzivatel si pak treba vybere vychozi Silk)
        self.prefs(f"WALLPAPER='{self.w('light')}'\n")
        self.run_wl("keep-flow")
        self.assertEqual(self.prefs(), f"WALLPAPER='{self.w('light')}'\n")

    def first_wayland_login(self):
        """luxos-wayland-session runs this before the compositor starts, so without WAYLAND_DISPLAY."""
        for command in ["keep-flow", "import-wallpaper"]:
            subprocess.run(["bash", APPEARANCE, command], env=self.env, capture_output=True, timeout=20, check=True)

    def test_update_from_x11_keeps_chosen_wallpaper(self):
        self.prefs("BAR_STYLE=rounded\n")
        self.wallpapers({"monitoreDP-1/workspace0": self.w("twilight")})
        self.first_wayland_login()
        self.assertEqual(self.prefs(), f"BAR_STYLE=rounded\nWALLPAPER='{self.w('twilight')}'\n")

    def test_new_user_gets_default_wallpaper_of_the_mode(self):
        with open(os.path.join(self.state, "appearance"), "w") as f:
            f.write("dark\n")
        self.wallpapers({})
        subprocess.run(["bash", APPEARANCE, "import-wallpaper"], env=self.env, capture_output=True, timeout=20, check=True)
        self.assertEqual(self.prefs(), f"WALLPAPER='{self.w('dark')}'\n")

    def test_import_wallpaper_does_not_change_a_saved_one(self):
        self.prefs(f"WALLPAPER='{self.w('silk-blue')}'\n")
        self.wallpapers({"monitoreDP-1/workspace0": self.w("twilight")})
        self.first_wayland_login()
        self.assertEqual(self.prefs(), f"WALLPAPER='{self.w('silk-blue')}'\n")

    def test_keep_flow_keeps_own_wallpaper(self):
        self.prefs(f"WALLPAPER='{self.w('twilight')}'\n")
        self.run_wl("keep-flow")
        self.assertEqual(self.prefs(), f"WALLPAPER='{self.w('twilight')}'\n")

    def test_keep_flow_x11(self):
        self.wallpapers({"monitoreDP-1/workspace0": self.w("dark"), "monitoreDP-1/workspace1": self.w("silk-blue")})
        subprocess.run(["bash", APPEARANCE, "keep-flow"], env=self.env, capture_output=True, timeout=20, check=True)
        sets = {row[4]: row[-1] for row in self.xfconf_sets()}
        self.assertEqual(sets, {"/backdrop/screen0/monitoreDP-1/workspace0/last-image": self.w("flow-dark")})


if __name__ == "__main__":
    unittest.main()
