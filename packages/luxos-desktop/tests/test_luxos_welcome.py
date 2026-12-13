#!/usr/bin/env python3
"""LuxOS - Uvitani (files/lsl/luxos-welcome.lsl) v Xvfb a v luxwm headless: tlacitka po ctyrech (okno ne pres
1260 px jako drive yad na Waylandu), Aktualizovat otevre Aktualizace softwaru (ne Terminal se sudo lux update -
audit 1.0.2), Tmavy rezim prepne vzhled a popisek, LuxAI jen bez uctu, na live ISO Nainstalovat LuxOS, po zavreni
welcome-done.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      systemd-run --user --scope -p TasksMax=300 -p MemoryMax=2G -p MemorySwapMax=0 -- timeout 900 \\
      python3 -m unittest packages/luxos-desktop/tests/test_luxos_welcome.py -v

Spoustene programy jsou falesne (zapisuji, s cim byly spusteny).
"""
import os
import tempfile
import time
import unittest
from pathlib import Path

import lsl_app_harness as h

FAST_CPU = "".join(f"processor\t: {i}\nmodel name\t: AMD Ryzen 7 5800H with Radeon Graphics\n\n" for i in range(16))
SLOW_CPU = "".join(f"processor\t: {i}\nmodel name\t: Intel(R) Celeron(R) N4020 CPU @ 1.10GHz\n\n" for i in range(2))
N100_CPU = "".join(f"processor\t: {i}\nmodel name\t: Intel(R) N100\n\n" for i in range(4))
I5_CPU = "".join(f"processor\t: {i}\nmodel name\t: Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz\n\n" for i in range(8))
MEM_16 = "MemTotal:       16145020 kB\nMemFree:         1000000 kB\n"
MEM_4 = "MemTotal:        3842120 kB\nMemFree:          500000 kB\n"
MEM_3 = "MemTotal:        2931008 kB\n"
SAVER_HINT = "This computer is on the slower side"

COMMANDS = ["luxos-appearance", "luxos-update", "luxos-terminal", "luxos-store", "luxos-tour", "luxos-shortcuts",
            "luxos-account", "luxos-install-gui"]


def shots():
    out = h.REPO / "out/welcome-test"
    out.mkdir(parents=True, exist_ok=True)
    return out


def setUpModule():
    if not h.lslc_ok():
        raise unittest.SkipTest("lslc 0.11 is not installed")
    h.build("luxos-welcome")


class Base(unittest.TestCase):
    backend = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="welcome-", dir=h.private_dir()))
        self.env = h.base_env(self.tmp)
        self.env["PATH"] = str(h.fake_bin(self.tmp / "bin", COMMANDS + ["systemd-run"],
                                           {"systemd-run": h.SYSTEMD_RUN})) + ":" + os.environ["PATH"]
        # jako v relaci Wayland: bezi v docasne jednotce luxos-first-run (luxos-wayland-session)
        self.env["INVOCATION_ID"] = "0123456789abcdef0123456789abcdef"
        self.env["FAKE_OUT_luxos_appearance"] = "light"
        self.done = self.tmp / "config/luxos/welcome-done"
        # vychozi rychly pocitac (test nesmi zaviset na procesoru hostitele)
        self.machine(FAST_CPU, MEM_16)

    def machine(self, cpuinfo, meminfo):
        (self.tmp / "cpuinfo").write_text(cpuinfo)
        (self.tmp / "meminfo").write_text(meminfo)
        self.env["LUXOS_WELCOME_CPUINFO"] = str(self.tmp / "cpuinfo")
        self.env["LUXOS_WELCOME_MEMINFO"] = str(self.tmp / "meminfo")

    def run_app(self, script):
        app = self.backend([str(h.build("luxos-welcome"))], self.env, script, tmp=self.tmp)
        self.addCleanup(app.close)
        return app

    def calls(self):
        log = self.tmp / "fake.log"
        return log.read_text().splitlines() if log.exists() else []

    def buttons(self, dump):
        # GtkGrid vraci deti od posledniho pridaneho
        return [line.split("\t")[1] for line in dump if line.startswith("GtkButton\t")][::-1]


@unittest.skipUnless(h.HAVE_X11, "Xvfb, xdotool or dbus-run-session missing")
class X11(Base):
    backend = h.X11App

    def test_buttons_size_and_actions(self):
        app = self.run_app(["dump", "click Update", "click Dark Mode", "wait 300", "dump", "click Close"])
        first = app.wait_dump(1)
        self.assertEqual(self.buttons(first), ["Dark Mode", "LuxOS Store", "Update", "Sign in to LuxAI", "LuxOS Tour",
                                               "Shortcuts", "Close"])
        self.assertIn("GtkLabel\tWelcome to LuxOS", first)
        win = app.window("Welcome to LuxOS")
        self.assertLessEqual(win["width"], 820, win)
        self.assertLessEqual(win["height"], 420, win)
        self.assertIn("Light Mode", self.buttons(app.wait_dump(2)))
        app.wait_exit()
        calls = self.calls()
        self.assertIn("luxos-update", calls)
        self.assertNotIn("luxos-terminal", " ".join(calls))
        self.assertIn("luxos-appearance toggle", calls)
        self.assertTrue(self.done.exists())

    def test_live_and_signed_in(self):
        self.env["LUXOS_WELCOME_LIVE"] = "1"
        account = self.tmp / "config/luxai/account.json"
        account.parent.mkdir(parents=True)
        account.write_text('{"user": "x"}')
        app = self.run_app(["dump", "click Install LuxOS"])
        self.assertEqual(self.buttons(app.wait_dump()), ["Install LuxOS", "Dark Mode", "LuxOS Tour", "Shortcuts", "Close"])
        app.wait_exit()
        self.assertIn("luxos-install-gui", self.calls())
        self.assertTrue(self.done.exists())
        service = [c for c in self.calls() if c.startswith("systemd-run ")]
        self.assertEqual(len(service), 1, service)
        self.assertRegex(service[0], r"^systemd-run --user --quiet --collect --unit=app-luxos-installer-\d+ "
                         r"--property=Type=exec --property=PartOf=graphical-session.target -- luxos-install-gui$")

    def test_install_outside_service_without_scope(self):
        # relace X11 (luxos-session): Uvitani neni ve sluzbe, instalator se spusti primo
        del self.env["INVOCATION_ID"]
        self.env["LUXOS_WELCOME_LIVE"] = "1"
        app = self.run_app(["click Install LuxOS"])
        app.wait_exit()
        self.assertEqual(self.calls()[-1:], ["luxos-install-gui"])
        self.assertFalse([c for c in self.calls() if c.startswith("systemd-run ")])

    def test_live_nvidia_software_warning(self):
        """Zive ISO s NVIDIA RTX 20xx+ na nouveau (56-luxos-live-gpu.sh nastavi LUXOS_SOFTWARE_GL=1): varovani,
        ze bez akcelerace jsou hry a 3D pomale; jinde ne"""
        warn = "Your NVIDIA graphics card runs without acceleration in the live session"
        self.env["LUXOS_WELCOME_LIVE"] = "1"
        self.env["LUXOS_SOFTWARE_GL"] = "1"
        app = self.run_app(["dump"])
        dump = app.wait_dump()
        self.assertTrue(any(warn in line for line in dump), dump)
        win = app.window("Welcome to LuxOS")
        self.assertLessEqual(win["width"], 820, win)
        app.shot(shots() / "welcome-live-nvidia-x11.png")

    def test_installed_system_no_software_warning(self):
        self.env["LUXOS_SOFTWARE_GL"] = "1"
        app = self.run_app(["dump"])
        dump = app.wait_dump()
        self.assertIn("GtkLabel\tWelcome to LuxOS", dump)
        self.assertFalse(any("without acceleration" in line for line in dump), "jen na zivem ISO")

    def test_slow_machine_no_hint_on_x11(self):
        """Vzhled Vykon je ze Studia (Wayland): v relaci X11 se nedoporucuje"""
        self.machine(SLOW_CPU, MEM_4)
        app = self.run_app(["dump"])
        dump = app.wait_dump()
        self.assertNotIn("Use Performance Look", self.buttons(dump))
        self.assertFalse(any(SAVER_HINT in line for line in dump))

    def test_czech_width(self):
        self.env["LANG"] = "cs_CZ.UTF-8"
        app = self.run_app(["dump"])
        self.assertIn("Přihlásit se k LuxAI", self.buttons(app.wait_dump()))
        win = app.window("Vítejte v LuxOS")
        app.shot(shots() / "welcome-cs-x11.png")
        self.assertLessEqual(win["width"], 900, win)


@unittest.skipUnless(h.HAVE_WAYLAND, "luxwm (LUXWM_BUILD) or wl-test sysroot missing")
class Wayland(Base):
    backend = h.WaylandApp

    def test_wayland(self):
        self.env["LANG"] = "cs_CZ.UTF-8"
        app = self.run_app(["dump", "wait 3000", "click Prohlídka LuxOS", "click Zavřít"])
        d = app.wait_dump()
        self.assertIn("Zavřít", self.buttons(d))
        time.sleep(0.5)
        app.shot(shots() / "welcome-cs-wayland.png")
        app.wait_exit()
        self.assertIn("luxos-tour", self.calls())
        self.assertTrue(self.done.exists())

    def no_hint(self, cpu, mem):
        self.machine(cpu, mem)
        app = self.run_app(["dump", "click Close"])
        dump = app.wait_dump()
        self.assertNotIn("Use Performance Look", self.buttons(dump))
        self.assertFalse(any(SAVER_HINT in line for line in dump))
        app.wait_exit()

    def test_fast_machine_no_hint(self):
        self.no_hint(FAST_CPU, MEM_16)

    def test_ordinary_laptop_no_hint(self):
        self.no_hint(I5_CPU, MEM_16)

    def test_slow_machine_recommends_performance_look(self):
        self.machine(SLOW_CPU, MEM_4)
        app = self.run_app(["dump", "click Use Performance Look", "wait 500", "dump", "click Close"])
        first = app.wait_dump(1)
        self.assertEqual(self.buttons(first)[0], "Use Performance Look")
        hint = [line for line in first if SAVER_HINT in line]
        self.assertTrue(hint, first)
        self.assertIn("Intel Celeron N4020, 2 threads, 4 GB RAM", hint[0])
        time.sleep(0.5)
        app.shot(shots() / "welcome-slow-wayland.png")
        self.assertIn("Performance Look Is On", self.buttons(app.wait_dump(2)))
        app.wait_exit()
        appearance = (self.tmp / "config/luxos/appearance.conf").read_text()
        wm = (self.tmp / "config/luxwm/luxwm.conf").read_text()
        self.assertIn("BAR_OPACITY=100", appearance)
        self.assertIn("DOCK_OPACITY=100", appearance)
        for line in ("blur = no", "window_animations = 0", "slide_ms = 0"):
            self.assertIn(line, wm)
        # uz zapnuty vzhled Vykon: znovu se nedoporucuje (novy vypis, stary smazat)
        self.done.unlink()
        (self.tmp / "ui-test.out").unlink()
        app = self.run_app(["dump", "click Close"])
        dump = app.wait_dump()
        self.assertNotIn("Use Performance Look", self.buttons(dump))
        self.assertFalse(any(SAVER_HINT in line for line in dump))
        app.wait_exit()

    def hint(self, cpu, mem, text):
        self.machine(cpu, mem)
        app = self.run_app(["dump", "click Close"])
        dump = app.wait_dump()
        self.assertIn("Use Performance Look", self.buttons(dump))
        self.assertTrue(any(text in line for line in dump), (text, [l for l in dump if SAVER_HINT in l]))
        app.wait_exit()

    def test_low_power_processor(self):
        self.hint(N100_CPU, MEM_16, "Intel N100, 4 threads, 16 GB RAM")

    def test_little_memory(self):
        self.hint(FAST_CPU, MEM_3, "AMD Ryzen 7 5800H with Radeon Graphics, 16 threads, 3 GB RAM")


if __name__ == "__main__":
    unittest.main()
