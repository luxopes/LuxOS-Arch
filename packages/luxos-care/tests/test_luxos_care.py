"""Testy rozhodovaci logiky LuxOS Care (bez rootu, bez zasahu do systemu: vse v docasnem koreni).

    python3 -m unittest discover -s packages/luxos-care/tests -v
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(HERE, "..", "files")
sys.path.insert(0, FILES)
# luxos_i18n (balik luxos-i18n) - pri testech z repozitare
sys.path.insert(0, os.path.join(HERE, "..", "..", "luxos-i18n", "files"))

import luxos_care as care  # noqa: E402


class Root(unittest.TestCase):
    """Docasny koren pro cesty P(...)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="luxos-care-test-")
        self._old = care.ROOT
        care.ROOT = self.root

    def tearDown(self):
        care.ROOT = self._old
        shutil.rmtree(self.root, ignore_errors=True)

    def w(self, path, text=""):
        p = self.root + path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def r(self, path):
        with open(self.root + path) as f:
            return f.read()

    def snapshot(self, base):
        out = {}
        for d, _s, files in os.walk(self.root + base):
            for f in files:
                p = os.path.join(d, f)
                with open(p, "rb") as fh:
                    out[p[len(self.root):]] = hashlib.sha256(fh.read()).hexdigest()
        return out


# ---- podminky ---------------------------------------------------------------------------
class Conditions(unittest.TestCase):
    def test_battery(self):
        self.assertEqual(care.battery_ok(None, []), (True, ""))                       # desktop
        self.assertEqual(care.battery_ok(True, [(10, "Charging")]), (True, ""))
        self.assertEqual(care.battery_ok(False, [(39, "Discharging")]), (False, "battery"))
        self.assertEqual(care.battery_ok(False, [(40, "Discharging")]), (True, ""))
        self.assertEqual(care.battery_ok(None, [(15, "Charging")]), (True, ""))        # USB-C bez Mains
        self.assertEqual(care.battery_ok(False, [(15, "Charging")]), (False, "battery"))
        self.assertEqual(care.battery_ok(False, [(80, "Discharging"), (10, "Discharging")]), (True, ""))
        self.assertEqual(care.battery_ok(False, [(30, "Discharging"), (20, "Discharging")]), (False, "battery"))

    def test_metered_values(self):
        self.assertEqual(care.metered_value("u 1"), "yes")
        self.assertEqual(care.metered_value("u 3"), "yes")       # guess-yes (hotspot z telefonu)
        self.assertEqual(care.metered_value("u 2"), "no")
        self.assertEqual(care.metered_value("u 4"), "no")
        self.assertEqual(care.metered_value("u 0"), "unknown")
        self.assertEqual(care.metered_value("yes"), "yes")
        self.assertEqual(care.metered_value("yes (guessed)"), "yes")
        self.assertEqual(care.metered_value("no (guessed)"), "no")
        self.assertEqual(care.metered_value("unknown"), "unknown")
        self.assertEqual(care.metered_value(""), "unknown")

    def test_conditions(self):
        good = {"metered": "no", "connectivity": "full", "ac": True, "batteries": [(90, "Full")]}
        self.assertEqual(care.conditions_ok(good), (True, ""))
        self.assertEqual(care.conditions_ok(dict(good, metered="yes")), (False, "metered"))
        self.assertEqual(care.conditions_ok(dict(good, metered="unknown")), (True, ""))
        for c in ("none", "limited", "portal"):
            self.assertEqual(care.conditions_ok(dict(good, connectivity=c)), (False, "offline"))
        for c in ("none", "portal"):
            self.assertEqual(care.conditions_ok(dict(good, connectivity=c), manual=True), (False, "offline"))
        # neprosla jen kontrola NetworkManageru: rucni "Aktualizovat" to zkusi
        self.assertEqual(care.conditions_ok(dict(good, connectivity="limited"), manual=True), (True, ""))
        low = dict(good, ac=False, batteries=[(25, "Discharging")])
        self.assertEqual(care.conditions_ok(low), (False, "battery"))
        # rucni aktualizace: uzivatel rozhodl (merene pripojeni), ale nizka baterie se respektuje
        self.assertEqual(care.conditions_ok(dict(low, metered="yes"), manual=True), (False, "battery"))
        # metered ma prednost pred baterii v duvodu
        self.assertEqual(care.conditions_ok(dict(low, metered="yes")), (False, "metered"))
        # Sporic baterie: automaticky jen s nabijeckou (i pri dost nabite baterii)
        full_bat = dict(good, ac=False, batteries=[(90, "Discharging")])
        self.assertEqual(care.conditions_ok(full_bat), (True, ""))
        self.assertEqual(care.conditions_ok(dict(full_bat, powersaver=True)), (False, "battery"))
        self.assertEqual(care.conditions_ok(dict(good, powersaver=True)), (True, ""))
        self.assertEqual(care.conditions_ok(dict(good, ac=None, batteries=[(50, "Charging")], powersaver=True)),
                         (True, ""))
        self.assertEqual(care.conditions_ok(dict(good, batteries=[], ac=None, powersaver=True)), (True, ""))
        self.assertEqual(care.conditions_ok(dict(full_bat, powersaver=True), manual=True), (True, ""))

    def test_backoff_and_due(self):
        self.assertEqual(care.backoff(0), 0)
        self.assertEqual(care.backoff(1), 3600)
        self.assertEqual(care.backoff(2), 7200)
        self.assertEqual(care.backoff(3), 14400)
        self.assertEqual(care.backoff(10), 24 * 3600)
        t = 1_000_000
        self.assertTrue(care.update_due({}, t))
        self.assertFalse(care.update_due({"last_success": t - 3600}, t))
        self.assertTrue(care.update_due({"last_success": t - 21 * 3600}, t))
        self.assertFalse(care.update_due({"last_success": 0, "next_attempt": t + 10}, t))
        self.assertTrue(care.update_due({"last_success": 0, "next_attempt": t - 10}, t))


class PowerSysfs(Root):
    def ps(self, name, **kv):
        for k, v in kv.items():
            self.w(f"/sys/class/power_supply/{name}/{k}", v + "\n")

    def test_laptop_on_battery(self):
        self.ps("AC", type="Mains", online="0")
        self.ps("BAT0", type="Battery", capacity="35", status="Discharging")
        self.ps("hidpp_battery_0", type="Battery", capacity="5", status="Discharging", scope="Device")
        ac, bats = care.power_supplies()
        self.assertEqual(ac, False)
        self.assertEqual(bats, [(35, "Discharging")])        # baterie mysi se nepocita
        self.assertEqual(care.battery_ok(ac, bats), (False, "battery"))

    def test_laptop_charging(self):
        self.ps("ADP1", type="Mains", online="1")
        self.ps("BAT0", type="Battery", capacity="12", status="Charging")
        self.assertEqual(care.battery_ok(*care.power_supplies()), (True, ""))

    def test_desktop(self):
        self.assertEqual(care.power_supplies(), (None, []))


# ---- spravce baliku -----------------------------------------------------------------------------
class Pacman(unittest.TestCase):
    def test_stale_lock(self):
        self.assertTrue(care.stale_lock(True, False, 600))
        self.assertFalse(care.stale_lock(True, True, 6000))       # pacman bezi
        self.assertFalse(care.stale_lock(True, False, 30))        # cerstvy zamek
        self.assertFalse(care.stale_lock(False, False, 6000))

    def test_lock_holders_known(self):
        """Kazdy, kdo muze drzet db.lck, je v seznamu (jinak by Pece smazala zamek bezici transakce)."""
        for name in ("lux", "lux_alpm.py", "lux-engine", "pamac-daemon", "packagekitd"):
            self.assertIn(name, care.PKG_MANAGERS)

    def test_engine_running_sees_lux(self):
        import subprocess
        d = tempfile.mkdtemp(prefix="care-comm-")
        self.addCleanup(shutil.rmtree, d, True)
        exe = os.path.join(d, "lux")
        os.symlink(shutil.which("sleep"), exe)
        p = subprocess.Popen([exe, "30"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(50):
            try:
                with open(f"/proc/{p.pid}/comm") as f:
                    if f.read().strip() == "lux":
                        break
            except OSError:
                pass
            time.sleep(0.02)
        self.assertTrue(care.engine_running())

    def test_running_lux_without_lock_does_not_postpone_update(self):
        # `lux search | less` nebo necinny packagekitd: zadny db.lck -> aktualizace pokracuje
        root = tempfile.mkdtemp(prefix="care-busy-")
        self.addCleanup(shutil.rmtree, root, True)
        with mock.patch.object(care, "ROOT", root), mock.patch.object(care, "engine_running", lambda: True), \
                mock.patch.object(care, "set_progress"), mock.patch.object(care, "check_updates", return_value=[]):
            self.assertEqual(care.Updater().run_update()["result"], "nothing")
            os.makedirs(os.path.dirname(root + care.DB_LOCK))
            open(root + care.DB_LOCK, "w").close()
            self.assertEqual(care.Updater().run_update()["result"], "busy")

    def test_errors(self):
        self.assertEqual(care.classify_engine_error("error: failed to init transaction (unable to lock database)"),
                         "locked")
        self.assertEqual(care.classify_engine_error("error: foo: signature from \"X\" is unknown trust"), "keyring")
        self.assertEqual(care.classify_engine_error("error: failed retrieving file 'core.db'"), "network")
        self.assertEqual(care.classify_engine_error("a: /usr/bin/x exists in filesystem\nconflicting files"), "conflict")
        self.assertEqual(care.classify_engine_error("error: Partition / too full: not enough free disk space"), "disk")
        self.assertEqual(care.classify_engine_error("something odd"), "unknown")

    def test_interrupted(self):
        ok = ["[x] [ALPM] transaction started\n", "[x] [ALPM] upgraded a\n", "[x] [ALPM] transaction completed\n"]
        self.assertFalse(care.interrupted_transaction(ok))
        self.assertTrue(care.interrupted_transaction(ok + ["[y] [ALPM] transaction started\n", "[y] [ALPM] upgraded b\n"]))
        self.assertFalse(care.interrupted_transaction(ok + ["[y] [ALPM] transaction started\n",
                                                            "[y] [ALPM] transaction failed\n"]))
        self.assertFalse(care.interrupted_transaction([]))


class Mode(Root):
    def test_default_and_switch(self):
        self.assertEqual(care.mode(), "carefree")                 # soubor chybi
        self.w("/etc/luxos/care.conf", "# installer\nMODE=classic\nOTHER=1\n")
        self.assertEqual(care.mode(), "classic")
        care.set_mode("carefree")
        text = self.r("/etc/luxos/care.conf")
        self.assertIn("MODE=carefree", text)
        self.assertIn("OTHER=1", text)
        self.assertIn("# installer", text)
        self.assertEqual(text.count("MODE="), 1)
        self.w("/etc/luxos/care.conf", "MODE=bogus\n")
        self.assertEqual(care.mode(), "carefree")
        with self.assertRaises(ValueError):
            care.set_mode("rm -rf /")


# ---- planovac procesu (sched_ext) -------------------------------------------------------
class Scheduler(Root):
    def test_setting_and_switch(self):
        self.assertEqual(care.scheduler_setting(), "lavd")        # soubor chybi
        self.w("/etc/luxos/scheduler.conf", "# komentar\nSCHEDULER=default\nARGS=--autopower\n")
        self.assertEqual(care.scheduler_setting(), "default")
        self.w("/usr/bin/scx_lavd", "#!/bin/sh\n")
        os.chmod(self.root + "/usr/bin/scx_lavd", 0o755)
        care.set_scheduler("lavd")
        text = self.r("/etc/luxos/scheduler.conf")
        self.assertIn("SCHEDULER=lavd", text)
        self.assertIn("ARGS=--autopower", text)
        self.assertIn("# komentar", text)
        self.assertEqual(text.count("SCHEDULER="), 1)
        for bad in ("bpfland", "../x", "rm -rf /", ""):             # nenainstalovany / neplatny
            with self.assertRaises(ValueError):
                care.set_scheduler(bad)
        self.w("/etc/luxos/scheduler.conf", "SCHEDULER=$(evil)\n")
        self.assertEqual(care.scheduler_setting(), "lavd")

    def test_running(self):
        self.assertEqual(care.scheduler_running(), (False, ""))   # jadro bez sched_ext
        self.w("/sys/kernel/sched_ext/state", "disabled\n")
        self.assertEqual(care.scheduler_running(), (True, ""))
        self.w("/sys/kernel/sched_ext/state", "enabled\n")
        self.w("/sys/kernel/sched_ext/root/ops", "lavd_1.1.4_g0\n")
        self.assertEqual(care.scheduler_running(), (True, "lavd_1.1.4_g0"))


# ---- skryta nabidka zavadece (GRUB) -----------------------------------------------------
GRUB_LUXOS = ('GRUB_DEFAULT=0\nGRUB_TIMEOUT=1\nGRUB_DISTRIBUTOR="LuxOS"\n'
              'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\nGRUB_TIMEOUT_STYLE=hidden\n')


class BootMenu(Root):
    def test_grub_text(self):
        new = care.grub_fast_menu(GRUB_LUXOS)
        self.assertIn("GRUB_TIMEOUT=0\n", new)
        self.assertIn("GRUB_TIMEOUT_STYLE=hidden\n", new)
        self.assertEqual(new.replace("GRUB_TIMEOUT=0", "GRUB_TIMEOUT=1"), GRUB_LUXOS)
        # vlastni hodnoty uzivatele zustavaji
        self.assertIsNone(care.grub_fast_menu(GRUB_LUXOS.replace("GRUB_TIMEOUT=1", "GRUB_TIMEOUT=5")))
        self.assertIsNone(care.grub_fast_menu(GRUB_LUXOS.replace("=hidden", "=menu")))
        self.assertIsNone(care.grub_fast_menu(GRUB_LUXOS.replace('"LuxOS"', '"Arch"')))
        self.assertIsNone(care.grub_fast_menu(GRUB_LUXOS + "GRUB_TIMEOUT=3\n"))   # posledni plati

    def test_migrate_once(self):
        self.w("/etc/default/grub", GRUB_LUXOS)
        self.w("/boot/grub/grub.cfg", "menuentry LuxOS {}\n")
        calls = []
        with mock.patch.object(care, "have", return_value=True), \
                mock.patch.object(care, "run", side_effect=lambda cmd, **k: (calls.append(cmd), (0, ""))[1]):
            self.assertEqual(care.boot_menu_migrate(), 0)
            self.assertIn("GRUB_TIMEOUT=0", self.r("/etc/default/grub"))
            self.assertEqual(calls, [["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]])
            # podruhe uz nic (ani kdyby uzivatel vratil 1)
            self.w("/etc/default/grub", GRUB_LUXOS)
            self.assertEqual(care.boot_menu_migrate(), 0)
            self.assertEqual(len(calls), 1)
            self.assertIn("GRUB_TIMEOUT=1", self.r("/etc/default/grub"))

    def test_migrate_failure_restores(self):
        self.w("/etc/default/grub", GRUB_LUXOS)
        self.w("/boot/grub/grub.cfg", "x\n")
        with mock.patch.object(care, "have", return_value=True), \
                mock.patch.object(care, "run", return_value=(1, "error")):
            self.assertEqual(care.boot_menu_migrate(), 1)
        self.assertEqual(self.r("/etc/default/grub"), GRUB_LUXOS)
        self.assertFalse(os.path.exists(self.root + care.BOOT_MENU_DONE))

    def test_systemd_boot_untouched(self):
        # UEFI (systemd-boot) instalace: zadny /etc/default/grub - jen znacka hotovo
        with mock.patch.object(care, "run") as run:
            self.assertEqual(care.boot_menu_migrate(), 0)
            run.assert_not_called()
        self.assertTrue(os.path.exists(self.root + care.BOOT_MENU_DONE))


# ---- zalozni jadro ----------------------------------------------------------------------
class KeepChoice(unittest.TestCase):
    def test_choose(self):
        # nabehlo nove jadro N (good=N), aktualizace N -> M: ponechat N
        self.assertEqual(care.choose_keep(["6.10.1-zen1-1-zen"], "6.10.1-zen1-1-zen", False), "6.10.1-zen1-1-zen")
        # N nikdy nenabehlo (good = zalozni P je k dispozici): N se nezachova, P zustava
        self.assertIsNone(care.choose_keep(["6.10.1-zen1-1-zen"], "6.9.9-zen1-1-zen", True))
        # zadna informace o startu (cerstva instalace): odebirane jadro
        self.assertEqual(care.choose_keep(["6.10.1-zen1-1-zen"], "", False), "6.10.1-zen1-1-zen")
        # good uz neexistuje: odebirane jadro
        self.assertEqual(care.choose_keep(["6.10.1-zen1-1-zen"], "6.1-old", False), "6.10.1-zen1-1-zen")
        self.assertIsNone(care.choose_keep([], "x", False))

    def test_targets(self):
        t = ["usr/lib/modules/6.10.1-zen1-1-zen/vmlinuz", "usr/lib/modules/6.10.1-zen1-1-zen/vmlinuz",
             "usr/src/nvidia-560/dkms.conf", "/usr/lib/modules/6.9-x/vmlinuz", "usr/lib/modules/a/b/vmlinuz"]
        self.assertEqual(care.versions_from_targets(t), ["6.10.1-zen1-1-zen", "6.9-x"])

    def test_entry_names(self):
        self.assertEqual(care.entry_tries("luxos+3.conf"), (3, 0))
        self.assertEqual(care.entry_tries("luxos+0-3.conf"), (0, 3))
        self.assertEqual(care.entry_tries("luxos.conf"), (None, None))
        self.assertEqual(care.entry_id("luxos+2-1.conf"), "luxos.conf")
        self.assertEqual(care.entry_id("luxos-ab12+3.conf"), "luxos-ab12.conf")


MAIN_ENTRY = """title   LuxOS
linux   /vmlinuz-linux-zen
initrd  /initramfs-linux-zen.img
options root=UUID=1234 rw rootflags=subvol=@ quiet splash
"""
ERASE_LOADER = "default luxos.conf\ntimeout 0\nconsole-mode max\neditor no\n"


class BootLayouts(Root):
    VER = "6.10.1-zen1-1-zen"

    def kernel(self, ver, owned_pkgbase=False):
        self.w(f"/usr/lib/modules/{ver}/vmlinuz", "KERNEL " + ver)
        self.w(f"/usr/lib/modules/{ver}/kernel/x.ko", "mod")
        if owned_pkgbase:
            self.w(f"/usr/lib/modules/{ver}/pkgbase", "linux-zen\n")
        self.w(f"/var/lib/luxos-care/kernel/initramfs-{ver}.img", "INITRD " + ver)

    def test_erase_install(self):
        """(a) cely disk: ESP v /boot, loader.conf od instalatoru -> automaticky navrat."""
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.w("/boot/loader/entries/luxos-fallback.conf", MAIN_ENTRY.replace("initramfs-linux-zen.img",
                                                                               "initramfs-linux-zen-fallback.img"))
        self.kernel(self.VER)
        lay = care.detect_layout()
        self.assertEqual(lay["kind"], "sdboot")
        self.assertTrue(lay["loader_owned"])
        self.assertEqual(lay["prev_vmlinuz"], "/boot/vmlinuz-linux-zen-prev")
        ok, why = care.install_prev_boot(lay, self.VER)
        self.assertTrue(ok, why)
        prev = self.r("/boot/loader/entries/luxos-prev.conf")
        self.assertIn("title   LuxOS (previous kernel)", prev)
        self.assertIn("linux   /vmlinuz-linux-zen-prev", prev)
        self.assertIn("initrd  /initramfs-linux-zen-prev.img", prev)
        self.assertIn("options root=UUID=1234 rw rootflags=subvol=@ quiet splash", prev)
        self.assertIn(f"version {self.VER}", prev)
        self.assertIn("sort-key luxos-prev", prev)
        self.assertEqual(self.r("/boot/vmlinuz-linux-zen-prev"), "KERNEL " + self.VER)
        self.assertEqual(self.r("/boot/initramfs-linux-zen-prev.img"), "INITRD " + self.VER)
        self.assertIn("sort-key luxos\n", self.r("/boot/loader/entries/luxos.conf"))
        # Secure Boot (luxos-secureboot nainstalovany): nepodepsane zalozni jadro -> upozorneni v nazvu
        self.w(care.SB_CERT, "LUXOS-CERT")
        ok, why = care.install_prev_boot(lay, self.VER)
        self.assertTrue(ok, why)
        self.assertIn("title   LuxOS (previous kernel - needs Secure Boot off)",
                      self.r("/boot/loader/entries/luxos-prev.conf"))
        loader = self.r("/boot/loader/loader.conf")
        self.assertIn("default luxos*", loader)
        self.assertNotIn("default luxos.conf", loader)
        self.assertIn("timeout 0", loader)
        # vzor default luxos* + sort-key: pri vadne hlavni polozce (+0-3, razena na konec) vybere zalozni
        self.assertTrue(care.loader_owned("/boot", "luxos"))            # znacka -> stale vlastni
        care.install_prev_boot(care.detect_layout(), self.VER)          # idempotentni
        self.assertEqual([ln for ln in self.r("/boot/loader/loader.conf").splitlines() if ln.startswith("default")],
                         ["default luxos*"])
        # pokusy noveho jadra
        lay = care.detect_layout()
        self.assertTrue(care.arm_trial(lay))
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos+3.conf"))
        self.assertFalse(os.path.exists(self.root + "/boot/loader/entries/luxos.conf"))
        os.rename(self.root + "/boot/loader/entries/luxos+3.conf", self.root + "/boot/loader/entries/luxos+0-3.conf")
        self.assertTrue(care.main_entry_bad())
        care.reset_trial()
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos+3.conf"))
        self.assertFalse(care.main_entry_bad())
        # odebrani zalozniho: jen vlastni soubory
        care.remove_prev_boot(care.detect_layout())
        self.assertFalse(os.path.exists(self.root + "/boot/loader/entries/luxos-prev.conf"))
        self.assertFalse(os.path.exists(self.root + "/boot/vmlinuz-linux-zen-prev"))
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos-fallback.conf"))

    def test_shared_esp_foreign_loader(self):
        """(d) notebook uzivatele: ESP v /boot sdileny s Kali, loader.conf patri Kali."""
        kali_loader = "default kali.conf\ntimeout 5\n"
        self.w("/boot/loader/loader.conf", kali_loader)
        self.w("/boot/loader/entries/kali.conf", "title Kali\nlinux /kali/vmlinuz\n")
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.w("/boot/loader/entries/luxos-fallback.conf", MAIN_ENTRY)
        self.w("/boot/EFI/systemd/systemd-bootx64.efi", "kali sd-boot")
        self.w("/boot/kali/vmlinuz", "kali kernel")
        self.kernel(self.VER)
        before = self.snapshot("/boot")
        lay = care.detect_layout()
        self.assertEqual(lay["kind"], "sdboot")
        self.assertFalse(lay["loader_owned"])
        ok, why = care.install_prev_boot(lay, self.VER)
        self.assertTrue(ok, why)
        after = self.snapshot("/boot")
        added = set(after) - set(before)
        changed = {k for k in before if before[k] != after.get(k)}
        self.assertEqual(added, {"/boot/loader/entries/luxos-prev.conf", "/boot/vmlinuz-linux-zen-prev",
                                 "/boot/initramfs-linux-zen-prev.img"})
        self.assertEqual(changed, set())                       # zadny cizi ani instalatoruv soubor
        self.assertNotIn("sort-key", self.r("/boot/loader/entries/luxos-prev.conf"))
        self.assertEqual(self.r("/boot/loader/loader.conf"), kali_loader)
        care.arm_trial(care.detect_layout())                   # jen vlastni polozka
        self.assertEqual(sorted(os.listdir(self.root + "/boot/loader/entries")),
                         ["kali.conf", "luxos+3.conf", "luxos-fallback.conf", "luxos-prev.conf"])
        # vynucene zalozni: cizi loader.conf se neupravuje -> jednorazove pres bootctl
        care.kwrite("prev", self.VER)
        with mock.patch.object(care, "have", return_value=True), \
                mock.patch.object(care, "run", return_value=(0, "")) as run:
            ok, _o = care.use_previous_kernel()
        self.assertTrue(ok)
        run.assert_called_with(["bootctl", "set-oneshot", "luxos-prev.conf"], timeout=30)
        self.assertEqual(self.r("/boot/loader/loader.conf"), kali_loader)

    def test_freespace(self):
        """(b) sdileny ESP s Windows v /efi, jadro v EFI/LuxOS/<id> (luxos-esp-sync)."""
        self.w("/etc/luxos/esp.conf", "ESP_DIR=/efi/EFI/LuxOS/ab12cd\nKERNEL=linux-zen\n")
        self.w("/efi/loader/loader.conf", "default luxos-ab12cd.conf\ntimeout 3\nconsole-mode max\neditor no\n")
        self.w("/efi/loader/entries/luxos-ab12cd.conf",
               "title   LuxOS\nlinux   /EFI/LuxOS/ab12cd/vmlinuz-linux-zen\n"
               "initrd  /EFI/LuxOS/ab12cd/initramfs-linux-zen.img\noptions root=UUID=9 rw\n")
        self.w("/efi/EFI/Microsoft/Boot/bootmgfw.efi", "windows")
        self.kernel(self.VER)
        before = self.snapshot("/efi/EFI/Microsoft")
        lay = care.detect_layout()
        self.assertEqual(lay["kind"], "sdboot")
        self.assertTrue(lay["freespace"])
        self.assertTrue(lay["loader_owned"])
        self.assertEqual(lay["prev_vmlinuz"], "/efi/EFI/LuxOS/ab12cd/vmlinuz-linux-zen-prev")
        ok, why = care.install_prev_boot(lay, self.VER)
        self.assertTrue(ok, why)
        prev = self.r("/efi/loader/entries/luxos-ab12cd-prev.conf")
        self.assertIn("linux   /EFI/LuxOS/ab12cd/vmlinuz-linux-zen-prev", prev)
        self.assertIn("initrd  /EFI/LuxOS/ab12cd/initramfs-linux-zen-prev.img", prev)
        self.assertIn("default luxos-ab12cd*", self.r("/efi/loader/loader.conf"))
        self.assertEqual(before, self.snapshot("/efi/EFI/Microsoft"))
        care.arm_trial(care.detect_layout())
        self.assertTrue(os.path.exists(self.root + "/efi/loader/entries/luxos-ab12cd+3.conf"))
        # jine nez instalatorovo loader.conf (napr. upravene uzivatelem) se nepovazuje za vlastni
        self.w("/efi/loader/loader.conf", "default @saved\ntimeout 3\n")
        self.assertFalse(care.detect_layout()["loader_owned"])

    def test_esp_full(self):
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.kernel(self.VER)
        with mock.patch.object(care, "free_bytes", return_value=1024):
            ok, why = care.install_prev_boot(care.detect_layout(), self.VER)
        self.assertEqual((ok, why), (False, "esp_full"))
        self.assertFalse(os.path.exists(self.root + "/boot/loader/entries/luxos-prev.conf"))

    def test_grub(self):
        self.w("/boot/grub/grub.cfg", "### BEGIN /etc/grub.d/10_linux ###\n")
        self.kernel(self.VER)
        lay = care.detect_layout()
        self.assertEqual(lay["kind"], "grub")
        calls = []
        with mock.patch.object(care, "have", return_value=True), \
                mock.patch.object(care, "run", side_effect=lambda c, **k: (calls.append(c), (0, ""))[1]):
            ok, why = care.install_prev_boot(lay, self.VER)
            self.assertTrue(ok, why)
            self.assertTrue(care.arm_trial(lay))
        self.assertEqual(self.r("/boot/luxos-prev/vmlinuz"), "KERNEL " + self.VER)
        self.assertIn(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"], calls)
        self.assertIn(["grub-editenv", "/boot/grub/grubenv", "set", "luxos_tries=3"], calls)

    def test_no_bootloader(self):
        self.kernel(self.VER)
        self.assertEqual(care.install_prev_boot(care.detect_layout(), self.VER), (False, "no_bootloader"))


class KernelHooks(Root):
    """Pre/post hook na falesnem koreni (pacman je nahrazen)."""
    OLD, NEW = "6.10.1-zen1-1-zen", "6.10.2-zen1-1-zen"

    def setUp(self):
        super().setUp()
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.owned = set()
        for v in (self.OLD,):
            self.install(v)
        self.w("/boot/vmlinuz-linux-zen", "KERNEL " + self.OLD)
        self.w("/boot/initramfs-linux-zen.img", "BOOTED INITRD " + self.OLD)
        self.patches = [
            mock.patch.object(care, "owned_by_package", side_effect=lambda p: p in self.owned),
            mock.patch.object(care, "installed_version", return_value="6.10.2.zen1-1"),
            mock.patch.object(care, "run", return_value=(0, "")),
            mock.patch.object(care, "running_kernel", return_value=self.OLD),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def install(self, v):
        self.w(f"/usr/lib/modules/{v}/vmlinuz", "KERNEL " + v)
        self.w(f"/usr/lib/modules/{v}/pkgbase", "linux-zen\n")
        self.w(f"/usr/lib/modules/{v}/kernel/fs/x.ko.zst", "x")
        self.w(f"/usr/lib/modules/{v}/updates/dkms/nvidia.ko.zst", "nvidia for " + v)
        self.owned.add(f"/usr/lib/modules/{v}/vmlinuz")

    def pacman_upgrade(self, old, new):
        """Simulace: pacman smaze soubory stareho jadra, DKMS jeho moduly, nainstaluje nove."""
        shutil.rmtree(self.root + f"/usr/lib/modules/{old}")
        self.owned.discard(f"/usr/lib/modules/{old}/vmlinuz")
        self.install(new)
        self.w("/boot/vmlinuz-linux-zen", "KERNEL " + new)
        self.w("/boot/initramfs-linux-zen.img", "INITRD " + new)

    def test_upgrade_keeps_booted_kernel(self):
        care.kwrite("good", self.OLD)
        care.kernel_pre([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        self.pacman_upgrade(self.OLD, self.NEW)
        care.kernel_post([f"usr/lib/modules/{self.NEW}/vmlinuz", f"usr/lib/modules/{self.OLD}/vmlinuz"])
        d = self.root + f"/usr/lib/modules/{self.OLD}"
        self.assertEqual(self.r(f"/usr/lib/modules/{self.OLD}/vmlinuz"), "KERNEL " + self.OLD)
        self.assertEqual(self.r(f"/usr/lib/modules/{self.OLD}/updates/dkms/nvidia.ko.zst"), "nvidia for " + self.OLD)
        self.assertFalse(os.path.exists(d + "/pkgbase"))
        self.assertEqual(care.kread("prev"), self.OLD)
        self.assertEqual(care.kept_list(), [self.OLD])
        # initramfs, se kterym jadro opravdu nabehlo (ne nove sestavene)
        self.assertEqual(self.r("/boot/initramfs-linux-zen-prev.img"), "BOOTED INITRD " + self.OLD)
        self.assertEqual(self.r("/boot/vmlinuz-linux-zen-prev"), "KERNEL " + self.OLD)
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos+3.conf"))
        self.assertFalse(os.listdir(self.root + "/var/lib/luxos-care/kernel/staging"))
        st = care.load_state()
        self.assertTrue(st["prev_kernel_ok"])
        self.assertTrue(st["auto_fallback"])

    def test_modules_return_after_power_loss(self):
        """The power went off after the old modules were removed: the unit gives them back at the next start."""
        care.kwrite("good", self.OLD)
        care.kernel_pre([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        shutil.rmtree(self.root + f"/usr/lib/modules/{self.OLD}/kernel")
        os.unlink(self.root + f"/usr/lib/modules/{self.OLD}/vmlinuz")
        with open(os.path.join(FILES, "systemd/luxos-care-kernel-modules.service"), encoding="utf-8") as f:
            unit = f.read().replace("%v", self.OLD)
        saved, missing = re.findall(r"^ConditionPathExists=(!?/.*)$", unit, re.M)
        self.assertTrue(os.path.exists(self.root + saved))
        self.assertFalse(os.path.exists(self.root + missing.lstrip("!")))
        command = re.search(r"^ExecStart=(.*)$", unit, re.M).group(1).split()
        subprocess.run([part if part.startswith("/usr/bin/") else part.replace("/", self.root + "/", 1)
                        if part.startswith("/") else part for part in command], check=True)
        self.assertEqual(self.r(f"/usr/lib/modules/{self.OLD}/vmlinuz"), "KERNEL " + self.OLD)
        self.assertEqual(self.r(f"/usr/lib/modules/{self.OLD}/kernel/fs/x.ko.zst"), "x")

    def test_replaced_file_is_saved_before_its_directory(self):
        path, saved = os.path.join(self.root, "loader.conf"), []
        with mock.patch.object(care.os, "fsync", lambda fd: saved.append(os.readlink(f"/proc/self/fd/{fd}"))):
            care.atomic_write(path, "timeout 0\n")
        self.assertEqual(saved[-2:], [path, self.root])

    def test_only_a_removed_package_deletes_the_kernel_from_boot(self):
        care.kernel_removed(["linux-firmware"])
        care.run.assert_not_called()
        care.kernel_removed(["linux-zen"])
        care.run.assert_called_once_with([care.MKINITCPIO_HOOK, "remove"], timeout=300,
                                         input=f"usr/lib/modules/{self.OLD}/vmlinuz\n")
        with open(os.path.join(FILES, "hooks-admin/60-mkinitcpio-remove.hook"), encoding="utf-8") as f:
            hook = f.read()
        self.assertIn("Type = Package\nOperation = Remove\n", hook)

    def test_unfinished_update_is_found(self):
        self.w("/var/log/lux.log", "[ALPM] transaction started\n[ALPM] transaction completed\n")
        self.assertFalse(care.interrupted_update())
        self.w("/var/lib/lux/unfinished", "luxos-branding\n")
        self.assertTrue(care.interrupted_update())

    def test_old_kernel_in_boot_is_found(self):
        self.assertFalse(care.old_kernel_in_boot("linux-zen"))
        self.install(self.NEW)
        self.assertTrue(care.old_kernel_in_boot("linux-zen"))
        os.unlink(self.root + "/boot/vmlinuz-linux-zen")
        self.assertTrue(care.old_kernel_in_boot("linux-zen"))
        self.assertFalse(care.old_kernel_in_boot("linux-missing"))

    def test_second_upgrade_without_reboot_keeps_tested_kernel(self):
        care.kwrite("good", self.OLD)
        care.kernel_pre([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        self.pacman_upgrade(self.OLD, self.NEW)
        care.kernel_post([f"usr/lib/modules/{self.NEW}/vmlinuz"])
        newer = "6.10.3-zen1-1-zen"
        care.kernel_pre([f"usr/lib/modules/{self.NEW}/vmlinuz"])          # NEW nikdy nenabehlo
        self.pacman_upgrade(self.NEW, newer)
        care.kernel_post([f"usr/lib/modules/{newer}/vmlinuz"])
        self.assertEqual(care.kread("prev"), self.OLD)
        self.assertFalse(os.path.exists(self.root + f"/usr/lib/modules/{self.NEW}"))
        self.assertTrue(os.path.exists(self.root + f"/usr/lib/modules/{self.OLD}/vmlinuz"))

    def test_after_reboot_into_new_old_prev_is_cleaned(self):
        care.kwrite("good", self.OLD)
        care.kernel_pre([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        self.pacman_upgrade(self.OLD, self.NEW)
        care.kernel_post([f"usr/lib/modules/{self.NEW}/vmlinuz"])
        # restart do NEW, start v poradku
        care.kwrite("good", self.NEW)
        newer = "6.10.3-zen1-1-zen"
        with mock.patch.object(care, "running_kernel", return_value=self.NEW):
            care.kernel_pre([f"usr/lib/modules/{self.NEW}/vmlinuz"])
            self.pacman_upgrade(self.NEW, newer)
            care.kernel_post([f"usr/lib/modules/{newer}/vmlinuz"])
        self.assertEqual(care.kread("prev"), self.NEW)
        self.assertEqual(care.kept_list(), [self.NEW])
        self.assertFalse(os.path.exists(self.root + f"/usr/lib/modules/{self.OLD}"))      # presne jedno zalozni
        self.assertEqual(self.r("/boot/vmlinuz-linux-zen-prev"), "KERNEL " + self.NEW)
        self.assertIn(f"version {self.NEW}", self.r("/boot/loader/entries/luxos-prev.conf"))

    def test_running_prev_is_never_deleted(self):
        care.kwrite("kept", "old-running")
        self.w("/usr/lib/modules/old-running/vmlinuz", "x")
        with mock.patch.object(care, "running_kernel", return_value="old-running"):
            care.cleanup_kept("other")
        self.assertTrue(os.path.exists(self.root + "/usr/lib/modules/old-running/vmlinuz"))

    def test_removed_kept_kernel_forgets_dkms(self):
        """Smazane zalozni jadro: zaznamy DKMS pryc (jinak dkms remove + depmod na neexistujici jadro)."""
        gone, keep = "7.2.12-1-luxos", "7.2.13-1-luxos"
        care.kwrite("kept", gone)
        self.w(f"/usr/lib/modules/{gone}/vmlinuz", "x")
        for k in (gone, keep):
            self.w(f"/var/lib/dkms/nvidia/615.78.08/{k}/x86_64/module/nvidia.ko.zst", "ko")
        os.symlink(f"615.78.08/{gone}/x86_64", self.root + f"/var/lib/dkms/nvidia/kernel-{gone}-x86_64")
        os.symlink(f"615.78.08/{keep}/x86_64", self.root + f"/var/lib/dkms/nvidia/kernel-{keep}-x86_64")
        self.w("/var/lib/dkms/nvidia/615.78.08/source/dkms.conf", "PACKAGE_NAME=nvidia")
        with mock.patch.object(care, "running_kernel", return_value=keep):
            care.cleanup_kept(keep)
        d = self.root + "/var/lib/dkms/nvidia"
        self.assertFalse(os.path.exists(f"{d}/615.78.08/{gone}"))
        self.assertFalse(os.path.lexists(f"{d}/kernel-{gone}-x86_64"))
        self.assertTrue(os.path.exists(f"{d}/615.78.08/{keep}/x86_64/module/nvidia.ko.zst"))
        self.assertTrue(os.path.islink(f"{d}/kernel-{keep}-x86_64"))
        self.assertTrue(os.path.exists(f"{d}/615.78.08/source/dkms.conf"))
        # nesmyslne jmeno jadra nic nesmaze
        self.assertEqual(care.dkms_forget(".."), [])
        self.assertEqual(care.dkms_forget(""), [])

    def test_other_kernel_package_ignored(self):
        self.w(f"/usr/lib/modules/6.6-lts/vmlinuz", "lts")
        self.w(f"/usr/lib/modules/6.6-lts/pkgbase", "linux-lts\n")
        care.kernel_pre(["usr/lib/modules/6.6-lts/vmlinuz"])
        self.assertFalse(os.path.exists(self.root + "/var/lib/luxos-care/kernel/staging/6.6-lts"))

    def test_fresh_install_no_prev(self):
        care.kernel_post([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos.conf"))      # bez pokusu
        self.assertFalse(os.path.exists(self.root + "/boot/loader/entries/luxos-prev.conf"))

    def test_dkms_change_rebuilds_prev_initramfs(self):
        care.kwrite("good", self.OLD)
        care.kernel_pre([f"usr/lib/modules/{self.OLD}/vmlinuz"])
        self.pacman_upgrade(self.OLD, self.NEW)
        care.kernel_post([f"usr/lib/modules/{self.NEW}/vmlinuz"])
        with mock.patch.object(care, "build_prev_initramfs",
                               side_effect=lambda v, out: (care.atomic_write(out, "REBUILT " + v), True)[1]) as b:
            care.kernel_post(["usr/src/nvidia-565/dkms.conf"])
        b.assert_called_once()
        self.assertEqual(self.r("/boot/initramfs-linux-zen-prev.img"), "REBUILT " + self.OLD)
        self.assertTrue(os.path.exists(self.root + "/boot/loader/entries/luxos+3.conf"))   # pokusy nezmeneny


class KernelSwitch(Root):
    """Prechod linux-zen -> linux-luxos: nove jadro v zavadeci, puvodni jako zalozni, 3 pokusy."""
    ZEN, LUX = "7.2.11-zen1-1-zen", "7.2.12-1-luxos"

    def setUp(self):
        super().setUp()
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.w("/boot/loader/entries/luxos-fallback.conf",
               "title   LuxOS (safe mode)\nlinux   /vmlinuz-linux-zen\ninitrd  /initramfs-linux-zen-fallback.img\n")
        self.pkgs = {"linux-zen": "7.2.11.zen1-1", "linux-zen-headers": "7.2.11.zen1-1"}
        self.add_kernel(self.ZEN, "linux-zen")
        self.w("/boot/initramfs-linux-zen.img", "BOOTED INITRD " + self.ZEN)
        care.kwrite("good", self.ZEN)
        self.calls = []
        self.dkms_built = True
        self.patches = [
            mock.patch.object(care, "installed_version", side_effect=lambda p: self.pkgs.get(p, "")),
            mock.patch.object(care, "owned_by_package", return_value=False),
            mock.patch.object(care, "run", side_effect=self.fake_run),
            mock.patch.object(care, "running_kernel", return_value=self.ZEN),
            mock.patch.object(care, "have", side_effect=lambda c: c in ("mkinitcpio", "dkms")),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def add_kernel(self, v, base):
        self.w(f"/usr/lib/modules/{v}/vmlinuz", "KERNEL " + v)
        self.w(f"/usr/lib/modules/{v}/pkgbase", base + "\n")
        self.w(f"/usr/lib/modules/{v}/updates/dkms/nvidia.ko.zst", "nvidia for " + v)
        self.w(f"/boot/vmlinuz-{base}", "KERNEL " + v)
        self.w(f"/boot/initramfs-{base}.img", "INITRD " + v)

    def fake_run(self, cmd, timeout=600, input=None, env=None):
        self.calls.append(cmd)
        if cmd[:2] == [care.ENGINE, "-S"]:
            for p in cmd[4:]:
                self.pkgs[p] = "7.2.12-1"
            self.add_kernel(self.LUX, "linux-luxos")
            self.w("/usr/src/nvidia-580/dkms.conf", "x")
        elif cmd[:2] == [care.ENGINE, "-R"]:
            care.kernel_pre([f"usr/lib/modules/{self.ZEN}/vmlinuz"])
            shutil.rmtree(self.root + f"/usr/lib/modules/{self.ZEN}")
            for f in ("/boot/vmlinuz-linux-zen", "/boot/initramfs-linux-zen.img"):
                os.unlink(self.root + f)
            for p in cmd[3:]:
                self.pkgs.pop(p, None)
            care.kernel_post([f"usr/lib/modules/{self.ZEN}/vmlinuz"])
        elif cmd[:2] == ["dkms", "status"]:
            return 0, ("nvidia/580, %s, x86_64: installed\n" % cmd[3]) if self.dkms_built else ""
        elif cmd[:1] == ["mkinitcpio"]:
            care.atomic_write(self.root + cmd[-1], "BUILT " + cmd[2])
        return 0, ""

    def test_switch(self):
        ok, why = care.kernel_switch()
        self.assertTrue(ok, why)
        self.assertIn([care.ENGINE, "-S", "--needed", "--noconfirm", "linux-luxos", "linux-luxos-headers"], self.calls)
        self.assertIn([care.ENGINE, "-R", "--noconfirm", "linux-zen", "linux-zen-headers"], self.calls)
        self.assertEqual(care.config()["KERNEL"], "linux-luxos")
        main = self.r("/boot/loader/entries/luxos+3.conf")              # nove jadro: 3 pokusy
        self.assertIn("linux   /vmlinuz-linux-luxos", main)
        self.assertIn("initrd  /initramfs-linux-luxos.img", main)
        self.assertIn("options root=UUID=1234 rw rootflags=subvol=@ quiet splash", main)
        self.assertIn("/initramfs-linux-luxos-fallback.img", self.r("/boot/loader/entries/luxos-fallback.conf"))
        # puvodni jadro (i s moduly DKMS a initramfs, se kterym nabehlo) je zalozni
        self.assertEqual(care.kread("prev"), self.ZEN)
        self.assertEqual(self.r(f"/usr/lib/modules/{self.ZEN}/updates/dkms/nvidia.ko.zst"), "nvidia for " + self.ZEN)
        self.assertEqual(self.r("/boot/vmlinuz-linux-luxos-prev"), "KERNEL " + self.ZEN)
        self.assertEqual(self.r("/boot/initramfs-linux-luxos-prev.img"), "BOOTED INITRD " + self.ZEN)
        prev = self.r("/boot/loader/entries/luxos-prev.conf")
        self.assertIn("linux   /vmlinuz-linux-luxos-prev", prev)
        self.assertIn("title   LuxOS (previous kernel)", prev)
        self.assertEqual(care.kread("switch_from"), "")
        self.assertEqual(care.kernel_switch(), (True, "already"))

    def test_dkms_not_built_keeps_old_kernel(self):
        self.dkms_built = False
        self.assertEqual(care.kernel_switch(), (False, "dkms"))
        self.assertEqual(care.config()["KERNEL"], "linux-zen")
        self.assertIn("vmlinuz-linux-zen", self.r("/boot/loader/entries/luxos.conf"))
        self.assertFalse(any(c[:2] == [care.ENGINE, "-R"] for c in self.calls))

    def test_install_failure_changes_nothing(self):
        with mock.patch.object(care, "run", return_value=(1, "error: failed to retrieve")):
            self.assertEqual(care.kernel_switch(), (False, "install_failed"))
        self.assertEqual(care.config()["KERNEL"], "linux-zen")
        self.assertEqual(self.r("/boot/loader/entries/luxos.conf"), MAIN_ENTRY)


class Reboot(Root):
    def test_needs_reboot(self):
        self.w("/usr/lib/modules/7.2.11-zen1-1-zen/vmlinuz", "k")
        self.w("/usr/lib/modules/7.2.11-zen1-1-zen/pkgbase", "linux-zen\n")
        self.w("/usr/lib/modules/7.2.10-zen1-1-zen/vmlinuz", "k")          # zachovane zalozni
        with mock.patch.object(care, "running_kernel", return_value="7.2.11-zen1-1-zen"):
            self.assertFalse(care.needs_reboot())
        with mock.patch.object(care, "running_kernel", return_value="7.2.10-zen1-1-zen"):
            self.assertTrue(care.needs_reboot())                             # nove jadro ceka
            care.kwrite("prev", "7.2.10-zen1-1-zen")
            with mock.patch.object(care, "main_entry_bad", return_value=True):
                self.assertFalse(care.needs_reboot())                        # nove selhalo: restart nepomuze


class NewConfigs(Root):
    """Nove konfiguracni soubory z aktualizaci: *.luxnew/*.luxsave i starsi *.pacnew/*.pacsave."""

    def test_both_suffixes_found(self):
        for path in ("/etc/a.conf.luxnew", "/etc/x/b.conf.luxsave", "/etc/c.conf.pacnew", "/etc/d.conf.pacsave",
                     "/etc/e.conf", "/etc/ssl/f.pem.luxnew", "/usr/g.conf.luxnew"):
            self.w(path)
        self.assertEqual(care.find_new_configs(), ["/etc/a.conf.luxnew", "/etc/c.conf.pacnew",
                                                   "/etc/d.conf.pacsave", "/etc/x/b.conf.luxsave"])

    def test_merge_runs_first_only_as_root_on_real_system(self):
        """Pred zapisem do stavu se *.luxnew slouci (lux_configmerge.py merge); v testovacim koreni
        ani bez rootu se nic nespousti."""
        with mock.patch.object(care, "run", return_value=(0, "")) as run:
            care.find_new_configs()                                  # testovaci koren
            run.assert_not_called()
            with mock.patch.object(care, "ROOT", ""), mock.patch.object(care.os, "geteuid", return_value=0), \
                    mock.patch.object(care.os.path, "isfile", return_value=True), \
                    mock.patch.object(care.os, "walk", return_value=iter(())):
                care.find_new_configs()
            run.assert_called_once()
            self.assertEqual(run.call_args[0][0], ["python3", care.CONFIG_MERGE, "merge", "--quiet"])
            run.reset_mock()
            with mock.patch.object(care, "ROOT", ""), mock.patch.object(care.os, "geteuid", return_value=1000), \
                    mock.patch.object(care.os, "walk", return_value=iter(())):
                care.find_new_configs()
            run.assert_not_called()

    def test_old_state_key_read(self):
        self.assertEqual(care.new_configs({"pacnew": ["/etc/a.conf.pacnew"]}), ["/etc/a.conf.pacnew"])
        self.assertEqual(care.new_configs({"new_configs": ["/etc/a.conf.luxnew"], "pacnew": ["x"]}),
                         ["/etc/a.conf.luxnew"])
        self.assertEqual(care.new_configs({}), [])


# ---- katalog a AI -----------------------------------------------------------------------
class Catalog(Root):
    def test_valid_action(self):
        self.assertTrue(care.valid_action("restart_unit", "lightdm.service"))
        self.assertTrue(care.valid_action("reinstall_package", "nvidia-utils"))
        self.assertTrue(care.valid_action("dkms_autoinstall", "6.10.1-zen1-1-zen"))
        self.assertTrue(care.valid_action("clean_cache"))
        for bad in (("restart_unit", "x; rm -rf /"), ("restart_unit", "--help.service"[0:0] + "a b.service"),
                    ("restart_unit", None), ("reinstall_package", "-Rdd"), ("reinstall_package", "a b"),
                    ("dkms_autoinstall", "../../etc"), ("clean_cache", "x"), ("rm", None),
                    ("run_shell", "ls"), ("reinstall_package", "$(id)")):
            self.assertFalse(care.valid_action(*bad), bad)

    def test_execute_rejects_invalid(self):
        with mock.patch.object(care, "run") as run:
            self.assertEqual(care.execute_action("restart_unit", "a;b"), (False, "invalid action"))
            self.assertEqual(care.execute_action("format_disk"), (False, "invalid action"))
            run.assert_not_called()

    def problem_state(self, mode="carefree"):
        self.w("/etc/luxos/care.conf", f"MODE={mode}\n")
        st = {"problems": [{"id": "unit:lightdm.service", "title": "A system service failed: %s",
                            "args": ["lightdm.service"], "severity": "serious",
                            "ai": {"request_id": "0123456789ab", "status": "pending",
                                   "options": [{"n": 1, "action": "restart_unit", "target": "lightdm.service",
                                                "label": "Restart"},
                                               {"n": 0, "action": "none", "target": "", "label": "none"}]}}]}
        care.save_state(st)

    def test_apply_ai_choice(self):
        self.problem_state()
        with mock.patch.object(care, "execute_action", return_value=(True, "")) as ex, \
                mock.patch.object(care, "_still_present", return_value=False), \
                mock.patch.object(care, "safe_check"):
            self.assertEqual(care.apply_ai_choice("0123456789ab", 5)[1], "option not offered")
            self.assertEqual(care.apply_ai_choice("ffffffffffff", 1)[1], "unknown request")
            self.assertEqual(care.apply_ai_choice("../etc", 1)[1], "invalid request")
            ex.assert_not_called()
            ok, _o = care.apply_ai_choice("0123456789ab", 1)
            self.assertTrue(ok)
            ex.assert_called_once_with("restart_unit", "lightdm.service")
            # podruhe uz ne (pozadavek vyrizeny)
            self.assertEqual(care.apply_ai_choice("0123456789ab", 1)[1], "already handled")
        h = care.read_history()
        self.assertEqual(h[-1]["source"], "ai")
        self.assertEqual(h[-1]["action"], "restart_unit")
        ev = care.read_json(care.EVENTS, {})
        self.assertEqual(ev["events"][-1]["kind"], "repaired")
        self.assertTrue(ev["events"][-1]["ai"])

    def test_apply_ai_choice_classic(self):
        self.problem_state("classic")
        with mock.patch.object(care, "execute_action") as ex:
            self.assertEqual(care.apply_ai_choice("0123456789ab", 1)[1], "classic mode")
            ex.assert_not_called()

    def test_ai_daily_limit(self):
        self.problem_state()
        for _i in range(care.AI_ACTIONS_PER_DAY):
            care.history("repair", source="ai", action="restart_unit", ok=True)
        with mock.patch.object(care, "execute_action") as ex:
            self.assertEqual(care.apply_ai_choice("0123456789ab", 1)[1], "daily limit")
            ex.assert_not_called()

    def test_do_check_rules_and_ai_request(self):
        """carefree: pravidlo jednou, pak dotaz pro AI; classic: jen hlaseni."""
        prob = care.make_problem("unit:cups.service", "A system service failed: %s",
                                 rules=[("restart_unit", "cups.service")],
                                 options=[("restart_unit", "cups.service"), ("reinstall_package", "cups")],
                                 args=["cups.service"])
        with mock.patch.object(care, "detect_problems", return_value=[dict(prob)]), \
                mock.patch.object(care, "diagnosis", return_value="diag"), \
                mock.patch.object(care, "find_new_configs", return_value=[]), \
                mock.patch.object(care, "needs_reboot", return_value=False), \
                mock.patch.object(care, "execute_action", return_value=(False, "failed")) as ex:
            care.do_check()
            ex.assert_called_once_with("restart_unit", "cups.service")
            st = care.load_state()
            req = st["problems"][0]["ai"]
            self.assertEqual(req["status"], "pending")
            self.assertEqual([o["action"] for o in req["options"]], ["restart_unit", "reinstall_package", "none"])
            self.assertEqual(req["options"][-1]["n"], 0)
            rid = req["request_id"]
            care.do_check()                       # stejny den: pravidlo ani dotaz se neopakuji
            self.assertEqual(ex.call_count, 1)
            self.assertEqual(care.load_state()["problems"][0]["ai"]["request_id"], rid)
        kinds = [e["kind"] for e in care.read_json(care.EVENTS, {})["events"]]
        self.assertEqual(kinds, ["problem"])     # upozorneni jen jednou

    def test_do_check_classic_reports_only(self):
        self.w("/etc/luxos/care.conf", "MODE=classic\n")
        prob = care.make_problem("stale_lock", "The package manager was left locked", rules=["remove_db_lock"],
                                 options=[("remove_db_lock", None)])
        with mock.patch.object(care, "detect_problems", return_value=[prob]), \
                mock.patch.object(care, "find_new_configs", return_value=[]), \
                mock.patch.object(care, "needs_reboot", return_value=False), \
                mock.patch.object(care, "execute_action") as ex:
            care.do_check()
            ex.assert_not_called()
        st = care.load_state()
        self.assertNotIn("ai", st["problems"][0])

    def test_rule_fixes(self):
        prob = care.make_problem("stale_lock", "The package manager was left locked", rules=["remove_db_lock"],
                                 options=[("remove_db_lock", None)])
        with mock.patch.object(care, "detect_problems", side_effect=[[prob], []]), \
                mock.patch.object(care, "find_new_configs", return_value=[]), \
                mock.patch.object(care, "needs_reboot", return_value=False), \
                mock.patch.object(care, "execute_action", return_value=(True, "")):
            care.do_check()
        self.assertEqual(care.load_state()["problems"], [])
        ev = care.read_json(care.EVENTS, {})["events"]
        self.assertEqual(ev[-1]["kind"], "repaired")

    def test_once_per_kernel_not_looping(self):
        """Opakovane selhani noveho jadra: "zkusit znovu" jen jednou pro danou verzi."""
        prob = care.make_problem("fallback_kernel", "x", rules=["retry_new_kernel"],
                                 options=[("retry_new_kernel", None)], once_per="6.10.2")
        with mock.patch.object(care, "detect_problems", return_value=[dict(prob)]), \
                mock.patch.object(care, "diagnosis", return_value="d"), \
                mock.patch.object(care, "find_new_configs", return_value=[]), \
                mock.patch.object(care, "needs_reboot", return_value=False), \
                mock.patch.object(care, "execute_action", return_value=(True, "")) as ex:
            care.do_check()
            st = care.load_state()
            st["attempts"] = {}                  # novy den
            care.save_state(st)
            care.do_check()
        self.assertEqual(ex.call_count, 1)


class LuxBackend(unittest.TestCase):
    """Transakce pres lux (libalpm) misto pacmanu; bez lux/pyalpm zustava pacman."""

    def setUp(self):
        self._ok = care._lux_ok

    def tearDown(self):
        care._lux_ok = self._ok

    def test_mapping(self):
        L = care.LUX_ALPM
        base = [L, "--machine", "-y", "--color=never"]
        self.assertEqual(care.lux_command(["-Syuw"]), base + ["upgrade", "--refresh", "--download-only"])
        self.assertEqual(care.lux_command(["-Su"]), base + ["upgrade"])
        self.assertEqual(care.lux_command(["-Syu", "--noconfirm", "--noprogressbar"]), base + ["upgrade", "--refresh"])
        self.assertEqual(care.lux_command(["-Sy", "--needed", "archlinux-keyring", "luxos-keyring"]),
                         base + ["install", "--refresh", "--needed", "--", "archlinux-keyring", "luxos-keyring"])
        self.assertEqual(care.lux_command(["-S", "linux"]), base + ["install", "--", "linux"])
        self.assertEqual(care.lux_command(["-U", "/var/cache/lux/pkg/linux-6.11-1-x86_64.pkg.tar.zst"]),
                         base + ["install", "--", "/var/cache/lux/pkg/linux-6.11-1-x86_64.pkg.tar.zst"])
        # nezname nebo podezrele argumenty -> jen lux-engine
        self.assertIsNone(care.lux_command(["-Rns", "x"]))
        self.assertIsNone(care.lux_command(["-S", "--overwrite", "*", "x"]))
        self.assertIsNone(care.lux_command(["-S", "a;b"]))
        self.assertIsNone(care.lux_command(["-U", "relative.pkg.tar.zst"]))
        self.assertIsNone(care.lux_command([]))

    def test_pm_uses_lux_or_engine(self):
        care._lux_ok = True
        self.assertEqual(care.pm(["-Su"])[0], care.LUX_ALPM)
        self.assertEqual(care.pm(["-Rns", "x"])[:2], [care.ENGINE, "--noconfirm"])
        care._lux_ok = False
        self.assertEqual(care.pm(["-Su"]), [care.ENGINE, "--noconfirm", "--noprogressbar", "--color", "never", "-Su"])
        self.assertEqual(care.pm(["-Syu", "--noconfirm", "--noprogressbar"]),
                         [care.ENGINE, "--noconfirm", "--noprogressbar", "--color", "never", "-Syu"])

    def test_fallback_uses_engine_tool(self):
        """Bez lux vola nastroj jadra lux-engine (/usr/lib/lux/alpm/bin), zadny prikaz pacman."""
        care._lux_ok = False
        self.assertEqual(care.ENGINE, "/usr/lib/lux/alpm/bin/lux-engine")
        self.assertEqual(care.pm(["-Su"])[0], "/usr/lib/lux/alpm/bin/lux-engine")
        with open(care.__file__) as f:
            src = f.read()
        self.assertNotRegex(src, r'\[\s*"(pacman|pacman-key|paccache|checkupdates)"\s*,')
        for path in ("/var/lib/pacman", "/var/cache/pacman", "/var/log/pacman.log"):
            self.assertNotIn(path, src)

    def test_paths(self):
        self.assertEqual((care.DB_LOCK, care.ENGINE_LOG, care.PKG_CACHE),
                         ("/var/lib/lux/db.lck", "/var/log/lux.log", "/var/cache/lux/pkg"))

    def test_check_updates_db_root_not_in_tmp(self):
        """Root nepouziva predvidatelnou /tmp/lux-checkupdates-0 (kdokoli ji muze predem zalozit)."""
        with mock.patch.object(care.os, "geteuid", return_value=0):
            db = care.check_updates_db()
        self.assertEqual(db, care.P("/var/lib/luxos-care/checkupdates"))
        self.assertFalse(db.startswith("/tmp"))
        with mock.patch.object(care.os, "geteuid", return_value=1000), \
                mock.patch.object(care.os, "getuid", return_value=1000), \
                mock.patch.dict(care.os.environ, {"TMPDIR": ""}):
            self.assertEqual(care.check_updates_db(), "/tmp/lux-checkupdates-1000")

    def test_check_updates_engine_refuses_foreign_or_linked_dir(self):
        """Zaloha bez pyalpm nezapisuje do cizi slozky, do odkazu ani do slozky zapisovatelne pro jine."""
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "victim")
            os.mkdir(target)
            link = os.path.join(d, "db-link")
            os.symlink(target, link)
            loose = os.path.join(d, "loose")
            os.mkdir(loose)
            os.chmod(loose, 0o777)
            for db in (link, loose):
                with mock.patch.object(care, "check_updates_db", return_value=db), \
                        mock.patch.object(care, "run") as r:
                    rc, msg = care.check_updates_engine()
                self.assertEqual(rc, 1, db)
                self.assertIn("does not belong", msg)
                r.assert_not_called()
            self.assertEqual(os.listdir(target), [])
            with mock.patch.object(care, "check_updates_db", return_value=loose), \
                    mock.patch.object(care.os, "geteuid", return_value=os.geteuid() + 1), \
                    mock.patch.object(care, "run") as r:
                os.chmod(loose, 0o700)
                self.assertEqual(care.check_updates_engine()[0], 1)
                r.assert_not_called()

    def test_check_updates_uses_lux(self):
        out = "glibc 2.42-1 -> 2.42-2\nfirefox 131.0-1 -> 132.0-1\n"
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(0, out)) as r:
            self.assertEqual(care.check_updates(), [("glibc", "2.42-1", "2.42-2"), ("firefox", "131.0-1", "132.0-1")])
            cmd = r.call_args[0][0]
            self.assertEqual(cmd[0], care.LUX_ALPM)
            self.assertIn("check-updates", cmd)
            self.assertEqual(cmd[cmd.index("--db") + 1], care.check_updates_db())
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(2, "")):
            self.assertEqual(care.check_updates(), [])
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(1, "network")):
            self.assertIsNone(care.check_updates())

    def test_clean_cache_uses_lux(self):
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(0, "")) as r:
            care.clean_cache(keep=1)
            cmd = r.call_args[0][0]
            self.assertEqual(cmd[0], care.LUX_ALPM)
            self.assertEqual(cmd[cmd.index("clean"):], ["clean", "--keep", "1", "--keep-uninstalled", "0"])

    def test_commands_get_engine_tools_on_path(self):
        """Spoustene prikazy (lux-engine, lux-engine-key, hooky transakci) najdou nastroje jadra;
        proces sam PATH nemeni (modul nacitaji i aplikace v relaci uzivatele)."""
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            rc, out = care.run(["sh", "-c", 'echo "$PATH"'])
            self.assertEqual((rc, out.strip()), (0, "/usr/lib/lux/alpm/bin:/usr/bin:/bin"))
            self.assertEqual(os.environ["PATH"], "/usr/bin:/bin")
        with mock.patch.dict(os.environ, {"PATH": "/usr/lib/lux/alpm/bin:/usr/bin"}):
            self.assertEqual(care.engine_env()["PATH"], "/usr/lib/lux/alpm/bin:/usr/bin")
        with open(care.__file__) as f:
            src = f.read()
        self.assertNotIn("dict(os.environ, LC_ALL", src)      # kazde spusteni pres engine_env

    def test_lux_available_checks_backend(self):
        care._lux_ok = None
        with mock.patch.object(care, "LUX_ALPM", "/nonexistent/lux_alpm.py"):
            self.assertFalse(care.lux_available())
        care._lux_ok = None
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(3, "pyalpm is not installed")) as r:
            self.assertFalse(care.lux_available())
            self.assertEqual(r.call_args[0][0][1:], ["available"])
        care._lux_ok = None
        with mock.patch.object(care.os, "access", return_value=True), \
                mock.patch.object(care, "run", return_value=(0, "ok")):
            self.assertTrue(care.lux_available())

    def test_updater_progress_and_errors_from_lux_output(self):
        """Vystup lux --machine: prubeh z radku 'upgrading x...', chyby a konflikty jako u pacmanu."""
        out = "\n".join(["@@PLAN upgrade 2 100 100", "Packages (2) a-2-1 linux-6.11.2-1", "@@PHASE install",
                         "upgrading a...", "upgrading linux...", ":: Running post-transaction hooks...",
                         "@@PHASE hooks", "@@DONE 0"]) + "\n"
        care._lux_ok = True
        seen = []

        class P:
            def __init__(self, cmd, **_kw):
                seen.append(cmd)
                self.stdout = iter(out.splitlines(True))

            def wait(self):
                return 0

            def poll(self):
                return 0
        prog = []
        with mock.patch.object(care.subprocess, "Popen", P), \
                mock.patch.object(care, "set_progress", lambda *a, **k: prog.append((a, k))), \
                mock.patch.object(care, "have", return_value=False):
            rc, text = care.Updater().transact(["-Su"], "install", total=2, base=0.6, span=0.37)
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0][0], care.LUX_ALPM)
        self.assertEqual([k.get("done") for _a, k in prog if k.get("done")], [1, 2])
        self.assertEqual(prog[-1][0][2], "hooks")
        err = "error: failed to commit transaction (conflicting files)\n" \
              "linux: /usr/lib/modules/6.11.2-arch1-1/vmlinuz exists in filesystem\n" \
              "@@ERROR conflict Some files of the new packages already exist on the system (file conflict).\n"
        self.assertEqual(care.classify_engine_error(err), "conflict")
        self.assertEqual(care.classify_engine_error(
            "error: failed to init transaction (unable to lock database)\n@@ERROR locked x"), "locked")
        self.assertEqual(care.classify_engine_error(
            "error: failed retrieving file 'a.pkg.tar.zst' from m : timeout\n@@ERROR network x"), "network")


class Redact(unittest.TestCase):
    def test_redact(self):
        text = ("Oct 20 host1 lightdm[1]: user antonin from 192.168.1.20 mac aa:bb:cc:dd:ee:ff "
                "/home/antonin/secret.txt token=abcdEFGH1234 mail a.b@example.com "
                "Cookie: lux_account_session=0123456789abcdef0123456789abcdef password: hunter2 "
                "Antonin Tomecek logged in")
        out = care.redact(text, names={"antonin", "Antonin Tomecek"}, host="host1")
        for leak in ("antonin", "192.168", "aa:bb", "secret.txt" if False else "/home/antonin", "abcdEFGH1234",
                     "a.b@example.com", "0123456789abcdef0123456789abcdef", "hunter2", "Tomecek", "host1"):
            self.assertNotIn(leak, out, leak)
        self.assertIn("lightdm", out)
        self.assertIn("/home/USER", out)


# ---- relace (luxos-hub) --------------------------------------------------------------
class Session(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi  # noqa: F401
            import luxos_care_session as s
            cls.s = s
        except ImportError as e:  # pragma: no cover
            raise unittest.SkipTest(str(e))

    def test_parse_choice(self):
        opts = [{"n": 1}, {"n": 2}, {"n": 0}]
        self.assertEqual(self.s.parse_choice('{"option": 2, "reason": "ok"}', opts), (2, "ok"))
        self.assertEqual(self.s.parse_choice('```json\n{"option": "1", "reason": "r"}\n```', opts), (1, "r"))
        self.assertEqual(self.s.parse_choice('{"option": 7}', opts)[0], None)            # nenabidnuto
        self.assertEqual(self.s.parse_choice('{"option": true}', opts)[0], None)
        self.assertEqual(self.s.parse_choice('{"command": "rm -rf /"}', opts)[0], None)
        self.assertEqual(self.s.parse_choice("run sudo pacman -Rdd glibc", opts)[0], None)
        self.assertEqual(self.s.parse_choice(None, opts)[0], None)

    def test_new_events(self):
        t = 10_000
        evs = [{"seq": 1, "time": t - 7200, "kind": "updated"}, {"seq": 2, "time": t - 60, "kind": "repaired", "title": "a"},
               {"seq": 3, "time": t - 30, "kind": "repaired", "title": "a"}, {"seq": 4, "time": t, "kind": "updated"}]
        self.assertEqual([e["seq"] for e in self.s.new_events(evs, 0, True, t)], [3, 4])
        self.assertEqual([e["seq"] for e in self.s.new_events(evs, 0, False, t)], [3, 4])   # 2x updated -> posledni
        self.assertEqual([e["seq"] for e in self.s.new_events(evs, 3, False, t)], [4])

    def test_notifications(self):
        n = self.s.notification_for({"kind": "updated", "count": 5, "reboot": True})
        self.assertIn("restart", [a for a, _l in n[2]])
        self.assertIsNotNone(self.s.notification_for({"kind": "updates_available", "count": 3}))
        n = self.s.notification_for({"kind": "repaired", "title": "A system service failed: %s",
                                     "args": ["cups.service"], "ai": True})
        self.assertIn("cups.service", n[1])
        self.assertIsNone(self.s.notification_for({"kind": "bogus"}))

    def test_messages_contain_only_options(self):
        p = {"title": "t", "ai": {"diagnosis": "d", "options": [{"n": 1, "label": "Restart a failed system service: x"}]}}
        msgs = self.s.build_messages(p)
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("1: Restart", msgs[1]["content"])
        self.assertNotIn("sessionToken", json.dumps(msgs))


if __name__ == "__main__":
    unittest.main()


class TscFix(Root):
    """Plany poplach TSC (Ryzen 5000): tsc=nowatchdog do polozek LuxOS, jen jednou a jen kdyz plati."""
    CPU = "processor\t: 0\nflags\t\t: fpu tsc constant_tsc nonstop_tsc rdtscp\n"
    KLOG_OLD = "clocksource: Marking clocksource tsc-early unstable due to frequency skew\n"
    KLOG_NEW = "clocksource: Marking clocksource 'tsc' as unstable because the skew is too large:\n"

    def setUp(self):
        super().setUp()
        self.w("/proc/cpuinfo", self.CPU)
        self.w("/proc/cmdline", "root=UUID=1234 rw quiet splash\n")
        self.w("/sys/devices/system/clocksource/clocksource0/current_clocksource", "hpet\n")
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.w("/boot/loader/entries/luxos-fallback.conf",
               "title   LuxOS (safe mode)\nlinux   /vmlinuz-linux-zen\ninitrd  /initramfs-linux-zen-fallback.img\n"
               "options root=UUID=1234 rw\n")
        self.w("/boot/loader/entries/windows.conf", "title Windows\nefi /EFI/x.efi\noptions keep\n")
        self.klog = self.KLOG_OLD
        self.p = mock.patch.object(care, "run", side_effect=lambda cmd, **kw: (0, self.klog))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_detection(self):
        f = care.tsc_false_alarm
        self.assertTrue(f(self.KLOG_OLD, self.CPU, "quiet", "hpet"))
        self.assertTrue(f(self.KLOG_NEW, self.CPU, "quiet", "hpet"))
        self.assertFalse(f("", self.CPU, "quiet", "hpet"))                             # zadny poplach
        self.assertFalse(f(self.KLOG_OLD, "flags\t: fpu tsc\n", "quiet", "hpet"))      # TSC neni invariantni
        self.assertFalse(f(self.KLOG_OLD, self.CPU, "quiet tsc=nowatchdog", "hpet"))   # uz nastaveno
        self.assertFalse(f(self.KLOG_OLD, self.CPU, "quiet tsc=unstable", "hpet"))     # rozhodl uzivatel
        self.assertFalse(f(self.KLOG_OLD, self.CPU, "quiet", "tsc"))

    def test_sdboot_entries(self):
        self.assertTrue(care.tsc_fix())
        self.assertIn("options root=UUID=1234 rw rootflags=subvol=@ quiet splash tsc=nowatchdog\n",
                      self.r("/boot/loader/entries/luxos.conf"))
        self.assertIn("options root=UUID=1234 rw tsc=nowatchdog\n", self.r("/boot/loader/entries/luxos-fallback.conf"))
        self.assertEqual(self.r("/boot/loader/entries/windows.conf"), "title Windows\nefi /EFI/x.efi\noptions keep\n")
        before = self.r("/boot/loader/entries/luxos.conf")
        self.assertFalse(care.tsc_fix())                                   # podruhe nic
        self.assertEqual(self.r("/boot/loader/entries/luxos.conf"), before)

    def test_no_alarm_no_change(self):
        self.klog = "clocksource: Switched to clocksource tsc\n"
        self.assertFalse(care.tsc_fix())
        self.assertEqual(self.r("/boot/loader/entries/luxos.conf"), MAIN_ENTRY)

    def test_previous_kernel_entry_inherits(self):
        care.tsc_fix()
        lay = care.detect_layout()
        text = care.prev_entry_text(self.r("/boot/loader/entries/luxos.conf"), lay, "7.2.11-zen1-1-zen")
        self.assertIn("tsc=nowatchdog", text)


class CrashSafety(Root):
    """Zaznam kernel panicu (EFI pstore) na UEFI a i915.enable_dc=0 na Intel Gemini Lake (N4020):
    jen chybejici parametry, jen polozky LuxOS, jednou; vlastni hodnota uzivatele ma prednost."""
    GLK = ("processor\t: 0\nvendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 122\n"
           "model name\t: Intel(R) Celeron(R) N4020 CPU @ 1.10GHz\n\n"
           "processor\t: 1\nvendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 122\n\n")
    OTHER = GLK.replace("122", "140")

    def setUp(self):
        super().setUp()
        self.w("/proc/cpuinfo", self.GLK)
        self.w("/proc/cmdline", "root=UUID=1234 rw quiet splash\n")
        os.makedirs(self.root + "/sys/firmware/efi", exist_ok=True)
        self.w("/boot/loader/loader.conf", ERASE_LOADER)
        self.w("/boot/loader/entries/luxos.conf", MAIN_ENTRY)
        self.w("/boot/loader/entries/windows.conf", "title Windows\nefi /EFI/x.efi\noptions keep\n")

    def test_gemini_lake_detection(self):
        self.assertTrue(care.gemini_lake(self.GLK))
        self.assertFalse(care.gemini_lake(self.OTHER))                              # jiny Intel
        self.assertFalse(care.gemini_lake(self.GLK.replace("GenuineIntel", "AuthenticAMD")))
        self.assertFalse(care.gemini_lake(self.GLK.replace("cpu family\t: 6", "cpu family\t: 23")))
        self.assertFalse(care.gemini_lake(""))

    def test_params(self):
        f = care.crash_safety_params
        self.assertEqual(f(self.GLK, "quiet", True), ["efi_pstore.pstore_disable=0", "i915.enable_dc=0"])
        self.assertEqual(f(self.GLK, "quiet", False), ["i915.enable_dc=0"])             # BIOS: bez EFI pstore
        self.assertEqual(f(self.OTHER, "quiet", True), ["efi_pstore.pstore_disable=0"])
        self.assertEqual(f(self.OTHER, "quiet", False), [])
        # vlastni hodnoty uzivatele se neprepisuji
        self.assertEqual(f(self.GLK, "quiet i915.enable_dc=2 efi_pstore.pstore_disable=1", True), [])

    def test_sdboot(self):
        self.assertTrue(care.crash_safety_fix())
        self.assertIn("options root=UUID=1234 rw rootflags=subvol=@ quiet splash efi_pstore.pstore_disable=0 "
                      "i915.enable_dc=0\n", self.r("/boot/loader/entries/luxos.conf"))
        self.assertEqual(self.r("/boot/loader/entries/windows.conf"), "title Windows\nefi /EFI/x.efi\noptions keep\n")
        before = self.r("/boot/loader/entries/luxos.conf")
        self.assertFalse(care.crash_safety_fix())                         # podruhe nic (uz v polozce)
        self.assertEqual(self.r("/boot/loader/entries/luxos.conf"), before)

    def test_already_on_cmdline(self):
        self.w("/proc/cmdline", "root=UUID=1234 rw efi_pstore.pstore_disable=0 i915.enable_dc=0\n")
        self.assertFalse(care.crash_safety_fix())
        self.assertEqual(self.r("/boot/loader/entries/luxos.conf"), MAIN_ENTRY)

    def test_update_preserves_pending_boot_options_and_init_args(self):
        main = "/boot/loader/entries/luxos+3.conf"
        os.remove(self.root + "/boot/loader/entries/luxos.conf")
        self.w("/proc/cmdline", "quiet efi_pstore.pstore_disable=0 i915.enable_dc=0\n")
        self.w(main, MAIN_ENTRY.rstrip() + ' i915.enable_dc=2 quiet -- efi_pstore.pstore_disable=1\n')
        with mock.patch.object(care, "undo_unbooted_idle_workaround") as undo:
            self.assertTrue(care.crash_safety_fix(after_update=True))
            self.assertFalse(care.crash_safety_fix(after_update=True))
        undo.assert_not_called()
        self.assertIn("i915.enable_dc=2 quiet efi_pstore.pstore_disable=0 -- efi_pstore.pstore_disable=1\n",
                      self.r(main))
        self.assertNotIn("i915.enable_dc=0", self.r(main))

    def test_other_cpu_only_pstore(self):
        self.w("/proc/cpuinfo", self.OTHER)
        self.assertTrue(care.crash_safety_fix())
        text = self.r("/boot/loader/entries/luxos.conf")
        self.assertIn("efi_pstore.pstore_disable=0", text)
        self.assertNotIn("i915", text)

    def test_tsc_fix_still_works_with_shared_writer(self):
        with mock.patch.object(care, "run", return_value=(0, "clocksource: Marking clocksource tsc-early unstable\n")):
            self.w("/proc/cpuinfo", "processor\t: 0\nflags\t\t: fpu tsc constant_tsc nonstop_tsc\n")
            self.w("/sys/devices/system/clocksource/clocksource0/current_clocksource", "hpet\n")
            self.assertTrue(care.tsc_fix())
        self.assertTrue(care.crash_safety_fix())
        line = [l for l in self.r("/boot/loader/entries/luxos.conf").splitlines() if l.startswith("options")][0]
        self.assertEqual(line.split().count("tsc=nowatchdog"), 1)
        self.assertEqual(line.split().count("efi_pstore.pstore_disable=0"), 1)

    def test_grub(self):
        for f in ("/boot/loader/loader.conf", "/boot/loader/entries/luxos.conf", "/boot/loader/entries/windows.conf"):
            os.remove(self.root + f)
        self.w("/boot/grub/grub.cfg", "### BEGIN /etc/grub.d/10_linux ###\n")
        self.w("/etc/default/grub", GRUB_LUXOS)
        with mock.patch.object(care, "detect_layout", return_value={"kind": "grub"}), \
                mock.patch.object(care, "update_grub") as upd:
            self.assertTrue(care.crash_safety_fix())
            self.assertIn('GRUB_CMDLINE_LINUX_DEFAULT="quiet splash efi_pstore.pstore_disable=0 i915.enable_dc=0"\n',
                          self.r("/etc/default/grub"))
            self.assertEqual(upd.call_count, 1)
            self.assertFalse(care.crash_safety_fix())                     # podruhe nic
            self.assertEqual(upd.call_count, 1)

    def test_failed_grub_update_restores_defaults(self):
        self.w("/etc/default/grub", GRUB_LUXOS)
        with mock.patch.object(care, "detect_layout", return_value={"kind": "grub"}), \
                mock.patch.object(care, "update_grub", return_value=False):
            with self.assertRaisesRegex(OSError, "regenerate GRUB"):
                care.crash_safety_fix(after_update=True)
        self.assertEqual(self.r("/etc/default/grub"), GRUB_LUXOS)

    def test_update_preserves_grub_options_shared_by_all_entries(self):
        self.w("/etc/default/grub", GRUB_LUXOS + 'GRUB_CMDLINE_LINUX="i915.enable_dc=2"\n')
        with mock.patch.object(care, "detect_layout", return_value={"kind": "grub"}), \
                mock.patch.object(care, "update_grub"):
            self.assertTrue(care.crash_safety_fix(after_update=True))
        self.assertIn('GRUB_CMDLINE_LINUX="i915.enable_dc=2"\n', self.r("/etc/default/grub"))
        self.assertNotIn("i915.enable_dc=0", self.r("/etc/default/grub"))

    def test_no_boot_files_no_crash(self):
        with mock.patch.object(care, "detect_layout", return_value={"kind": "unknown"}):
            self.assertFalse(care.crash_safety_fix())

    def idle_test_fixture(self):
        os.makedirs(self.root + care.EFIVARS)
        self.w("/boot/vmlinuz-linux-zen", "kernel")
        self.w("/boot/initramfs-linux-zen.img", "initramfs")
        self.w("/boot/loader/entries/luxos.conf",
               MAIN_ENTRY.rstrip() + " nowatchdog intel_idle.max_cstate=1 i915.enable_dc=0 "
               "efi_pstore.pstore_disable=0\n")

    def test_idle_rollback_restores_loaded_options_for_normal_entry(self):
        self.idle_test_fixture()
        main = "/boot/loader/entries/luxos.conf"
        fallback = "/boot/loader/entries/luxos-fallback.conf"
        original = self.r(main).replace("intel_idle.max_cstate=1 ", "").rstrip() + (
            ' extra="two  spaces" intel_idle.max_cstate=0 processor.max_cstate=1 -- processor.max_cstate=7\n')
        self.w(main, original)
        self.w(fallback, original)
        self.w(care.ASUS_IDLE_DONE, "luxos.conf\n")
        selected = self.root + care.EFIVARS + "/LoaderEntrySelected-" + care.LOADER_GUID
        with open(selected, "wb") as stream:
            stream.write(b"\0" * 4 + "luxos.conf\0".encode("utf-16-le"))
        self.w("/proc/cmdline", "quiet i915.enable_dc=0 efi_pstore.pstore_disable=0 intel_idle.max_cstate=1")
        self.assertTrue(care.crash_safety_fix())
        self.assertIn('extra="two  spaces" intel_idle.max_cstate=1 -- processor.max_cstate=7',
                      self.r(main))
        self.assertNotIn("intel_idle.max_cstate=0", self.r(main))
        self.assertEqual(self.r(fallback), original)
        self.assertFalse(care.crash_safety_fix())

    def test_idle_rollback_requires_marker_and_a_known_previous_setting(self):
        self.idle_test_fixture()
        main = "/boot/loader/entries/luxos.conf"
        current = self.r(main).replace("intel_idle.max_cstate=1 ", "").rstrip() + (
            " intel_idle.max_cstate=0 processor.max_cstate=1\n")
        self.w(main, current)
        self.assertFalse(care.undo_unbooted_idle_workaround("quiet"))
        self.w(care.ASUS_IDLE_DONE, "luxos.conf\n")
        selected = self.root + care.EFIVARS + "/LoaderEntrySelected-" + care.LOADER_GUID
        with open(selected, "wb") as stream:
            stream.write(b"\0" * 4 + "luxos-fallback.conf\0".encode("utf-16-le"))
        self.assertFalse(care.undo_unbooted_idle_workaround("quiet"))
        with open(selected, "wb") as stream:
            stream.write(b"\0" * 4 + "luxos.conf\0".encode("utf-16-le"))
        self.assertFalse(care.undo_unbooted_idle_workaround("quiet processor.max_cstate=1 intel_idle.max_cstate=0"))
        self.assertEqual(self.r(main), current)

    @mock.patch.object(care, "have", return_value=True)
    @mock.patch.object(care, "run", return_value=(0, ""))
    def test_idle_oneshot_clones_normal_entry(self, run, _have):
        self.idle_test_fixture()
        original = self.snapshot("/boot")
        care.arm_gemini_idle_test()
        entry = "0-luxos-gemini-idle-test.conf"
        test = care.parse_entry(self.r("/boot/loader/entries/" + entry))
        normal = care.parse_entry(self.r("/boot/loader/entries/luxos.conf"))
        self.assertEqual(test["linux"], normal["linux"])
        self.assertEqual(test["initrd"], normal["initrd"])
        self.assertEqual(test["options"][0].split(),
                         [word for word in normal["options"][0].split() if word != "intel_idle.max_cstate=1"]
                         + ["intel_idle.max_cstate=0", "processor.max_cstate=1"])
        current = self.snapshot("/boot")
        self.assertEqual({name: current[name] for name in original}, original)
        run.assert_called_once_with(["bootctl", "set-oneshot", entry], timeout=30)

    @mock.patch.object(care, "have", return_value=True)
    @mock.patch.object(care, "run", return_value=(0, ""))
    def test_idle_oneshot_preserves_quotes_and_init_arguments(self, _run, _have):
        self.idle_test_fixture()
        main = "/boot/loader/entries/luxos.conf"
        self.w(main, self.r(main).rstrip() + ' extra="two  spaces" -- processor.max_cstate=7\n')
        care.arm_gemini_idle_test()
        options = care.parse_entry(self.r("/boot/loader/entries/0-luxos-gemini-idle-test.conf"))["options"][0]
        self.assertTrue(options.endswith(
            'extra="two  spaces" intel_idle.max_cstate=0 processor.max_cstate=1 -- processor.max_cstate=7'))

    @mock.patch.object(care, "have", return_value=True)
    @mock.patch.object(care, "run", return_value=(1, "EFI write failed"))
    def test_idle_oneshot_failure_removes_test_entry(self, run, _have):
        self.idle_test_fixture()
        original = self.snapshot("/boot")
        with self.assertRaisesRegex(ValueError, "EFI write failed"):
            care.arm_gemini_idle_test()
        self.assertEqual(self.snapshot("/boot"), original)
        run.assert_called_once()

    @mock.patch.object(care, "have", return_value=True)
    @mock.patch.object(care, "run")
    def test_idle_oneshot_preserves_scheduled_boot(self, run, _have):
        self.idle_test_fixture()
        var = self.root + care.EFIVARS + "/LoaderEntryOneShot-" + care.LOADER_GUID
        with open(var, "wb") as stream:
            stream.write(b"\0" * 4 + "recovery.conf\0".encode("utf-16-le"))
        original = self.snapshot("/boot")
        with self.assertRaisesRegex(ValueError, "already scheduled"):
            care.arm_gemini_idle_test()
        self.assertEqual(self.snapshot("/boot"), original)
        run.assert_not_called()

    @mock.patch.object(care, "run")
    def test_idle_oneshot_on_other_cpu(self, run):
        self.idle_test_fixture()
        self.w("/proc/cpuinfo", self.OTHER)
        with self.assertRaisesRegex(ValueError, "Gemini Lake"):
            care.arm_gemini_idle_test()
        run.assert_not_called()


# ---- nabidka zavadece po nepovedenem startu --------------------------------------------------
class RescueMenu(Root):
    """Prvni start po zmene systemu zapne nabidku systemd-boot pro pristi start (LoaderConfigTimeout),
    uspesny start ji vypne; hodnotu, kterou si nastavil uzivatel, LuxOS nemeni."""

    def setUp(self):
        super().setUp()
        self.w("/boot/loader/entries/luxos.conf", "title LuxOS\nlinux /vmlinuz-linux-luxos\n")
        self.w("/boot/loader/loader.conf", "default luxos.conf\ntimeout 0\nconsole-mode max\neditor no\n")
        os.makedirs(self.root + care.EFIVARS)
        self.calls = []
        p1 = mock.patch.object(care, "run", self.fake_run)
        p2 = mock.patch.object(care, "have", lambda c: True)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def setvar(self, value):
        with open(self.root + care.TIMEOUT_VAR, "wb") as f:
            f.write(b"\x07\x00\x00\x00" + (value + "\0").encode("utf-16-le"))

    def fake_run(self, cmd, timeout=600, **_kw):
        self.calls.append(cmd)
        if cmd[:2] == ["bootctl", "set-timeout"]:
            if cmd[2]:
                self.setvar(cmd[2])
            else:
                os.unlink(self.root + care.TIMEOUT_VAR)
        return 0, ""

    def test_arm_then_disarm(self):
        care.mark_verify_boot()
        self.assertTrue(os.path.exists(self.root + care.VERIFY_BOOT))
        self.assertTrue(care.rescue_menu_arm())
        self.assertEqual(care.loader_timeout_var(), "10")
        self.assertFalse(care.rescue_menu_arm())              # uz zapnuto: zadny dalsi zapis do NVRAM
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(care.rescue_menu_disarm())
        self.assertIsNone(care.loader_timeout_var())
        self.assertFalse(os.path.exists(self.root + care.VERIFY_BOOT))

    def test_user_timeout_untouched(self):
        self.setvar("5")
        self.assertFalse(care.rescue_menu_arm())
        self.assertFalse(care.rescue_menu_disarm())
        self.assertEqual(care.loader_timeout_var(), "5")
        self.assertEqual(self.calls, [])

    def test_disarm_without_var_writes_nothing(self):
        self.assertFalse(care.rescue_menu_disarm())
        self.assertEqual(self.calls, [])

    def test_no_bootloader_writes_nothing(self):
        shutil.rmtree(self.root + "/boot/loader")
        self.assertFalse(care.rescue_menu_arm())
        self.assertEqual(self.calls, [])


class RescueMenuGrub(Root):
    """BIOS (GRUB): luxos_menu=1 v grubenv, luxos-snapshots.cfg pak ukaze nabidku na 10 s."""

    def setUp(self):
        super().setUp()
        self.w("/boot/grub/grub.cfg", "")
        self.w(care.GRUBENV, "# GRUB Environment Block\n")
        self.env = {}
        self.calls = []
        for p in (mock.patch.object(care, "run", self.fake_run), mock.patch.object(care, "have", lambda c: True)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, cmd, timeout=600, **_kw):
        self.calls.append(cmd)
        if cmd[0] == "grub-editenv":
            if cmd[2] == "list":
                return 0, "".join(f"{k}={v}\n" for k, v in self.env.items())
            if cmd[2] == "set":
                k, v = cmd[3].split("=", 1)
                self.env[k] = v
            if cmd[2] == "unset":
                self.env.pop(cmd[3], None)
        return 0, ""

    def test_arm_then_disarm(self):
        self.env["luxos_tries"] = "2"
        self.assertTrue(care.rescue_menu_arm())
        self.assertEqual(self.env, {"luxos_tries": "2", "luxos_menu": "1"})
        n = len(self.calls)
        self.assertFalse(care.rescue_menu_arm())               # uz zapnuto - nic nepsat
        self.assertFalse(any(c[2] == "set" for c in self.calls[n:]))
        self.assertTrue(care.rescue_menu_disarm())
        self.assertEqual(self.env, {"luxos_tries": "2"})       # pocitadlo jadra zustava

    def test_disarm_without_var_writes_nothing(self):
        self.assertFalse(care.rescue_menu_disarm())
        self.assertFalse(any(c[2] in ("set", "unset") for c in self.calls if c[0] == "grub-editenv"))


class QuietHistory(Root):
    def test_quiet_keeps_file_record(self):
        with mock.patch.dict(os.environ, {"LUXOS_CARE_QUIET": "1"}), mock.patch.object(care, "log") as lg:
            care.history("rollback", ok=True)
        lg.assert_not_called()
        self.assertIn('"kind": "rollback"', self.r(care.HISTORY))
        with mock.patch.dict(os.environ, {"LUXOS_CARE_QUIET": ""}), mock.patch.object(care, "log") as lg:
            care.history("rollback", ok=True)
        lg.assert_called_once()


class HideAutoEntries(Root):
    """Zalozni shim v EFI/BOOT/BOOTX64.EFI: systemd-boot ho ukazoval jako "EFI Default Loader"."""

    def setUp(self):
        super().setUp()
        self.w("/boot/loader/entries/luxos.conf", "title LuxOS\nlinux /vmlinuz-linux-luxos\n")
        self.w("/boot/loader/loader.conf", "default luxos.conf\ntimeout 0\nconsole-mode max\neditor no\n")
        for d in ("BOOT", "LuxOS", "systemd", "Linux"):
            os.makedirs(self.root + "/boot/EFI/" + d, exist_ok=True)

    def test_whole_disk_hidden_once(self):
        lay = care.detect_layout()
        self.assertTrue(care.hide_auto_entries(lay))
        text = self.r("/boot/loader/loader.conf")
        self.assertIn("\nauto-entries no\n", text)
        self.assertIn("default luxos.conf", text)
        lay = care.detect_layout()
        self.assertTrue(lay["loader_owned"])                    # loader.conf porad patri LuxOS
        self.assertFalse(care.hide_auto_entries(lay))           # jen jednou

    def test_other_system_on_esp_keeps_auto_entries(self):
        os.makedirs(self.root + "/boot/EFI/Microsoft")
        self.assertFalse(care.hide_auto_entries(care.detect_layout()))
        self.assertNotIn("auto-entries", self.r("/boot/loader/loader.conf"))

    def test_foreign_loader_conf_untouched(self):
        self.w("/boot/loader/loader.conf", "default arch.conf\ntimeout 5\n")
        self.assertFalse(care.hide_auto_entries(care.detect_layout()))
        self.assertEqual(self.r("/boot/loader/loader.conf"), "default arch.conf\ntimeout 5\n")


class DiskErrors(Root):
    def test_names_the_disk(self):
        partition = os.path.join(self.root, "sys/devices/usb1/block/sdd/sdd1")
        os.makedirs(partition)
        os.makedirs(os.path.join(self.root, "sys/class/block"))
        os.makedirs(os.path.join(os.path.dirname(partition), "device"))
        for path, text in ((partition + "/partition", "1"), (os.path.dirname(partition) + "/device/model", "WDC 500\n")):
            with open(path, "w") as f:
                f.write(text)
        for name, target in (("sdd", os.path.dirname(partition)), ("sdd1", partition)):
            os.symlink(target, os.path.join(self.root, "sys/class/block", name))
        text = ("I/O error, dev sdd, sector 236677120 op 0x0:(READ)\n"
                "Buffer I/O error on dev sdd1, logical block 29584391, async page read\n"
                "EXT4-fs error (device sda2): ext4_lookup:1: inode #2\n")
        self.assertEqual(care.errors_by_disk(text), "sdd (WDC 500): 2, sda2: 1")
        self.assertEqual(care.errors_by_disk("EXT4-fs (sda2): Remounting filesystem read-only"), "sda2: 1")


class UpdateDetails(Root):
    """Historie: co presne se aktualizovalo (stara -> nova verze) - ulozene pri transakci, u starsich
    zaznamu dohledane v zaznamu jadra (jen cteni)."""

    LOG = ("[2026-11-19T09:00:00+0100] [ALPM] upgraded old-update (1-1 -> 2-1)\n"
           "[2026-11-19T10:00:00+0100] [PACMAN] Running 'lux-engine -Sy --needed archlinux-keyring'\n"
           "[2026-11-19T10:00:01+0100] [ALPM] transaction started\n"
           "[2026-11-19T10:00:02+0100] [ALPM] upgraded archlinux-keyring (20261001-1 -> 20261101-1)\n"
           "[2026-11-19T10:00:03+0100] [ALPM] transaction completed\n"
           "[2026-11-19T10:01:00+0100] [ALPM] upgraded firefox (149.0-1 -> 150.0-1)\n"
           "[2026-11-19T10:01:01+0100] [ALPM] installed libnew (0.4-1)\n"
           "[2026-11-19T10:01:02+0100] [ALPM] removed oldlib (2.1-3)\n"
           "[2026-11-19T10:01:03+0100] [ALPM] reinstalled bash (5.3-1)\n"
           "[2026-11-19T10:01:04+0100] [ALPM] downgraded mesa (26.1-2 -> 26.0-1)\n"
           "[2026-11-19T10:01:05+0100] [ALPM] upgraded archlinux-keyring (20261101-1 -> 20261102-1)\n"
           "[2026-11-19T10:01:06+0100] [ALPM] installed tmpdep (1-1)\n"
           "[2026-11-19T10:01:07+0100] [ALPM] removed tmpdep (1-1)\n"
           "[2026-11-19T10:01:08+0100] [ALPM] running 'zz-luxos-protect.hook'...\n"
           "garbage line\n")

    @staticmethod
    def t(stamp):
        return care.log_time(stamp)

    def test_parse_sample_log(self):
        ch = care.parse_engine_changes(self.LOG.splitlines())
        by = {c["name"]: c for c in ch}
        self.assertEqual([c["name"] for c in ch], sorted(by))                     # serazene
        self.assertNotIn("tmpdep", by)                                             # nainstalovano a odstraneno
        self.assertEqual(by["firefox"], {"name": "firefox", "action": "upgraded", "old": "149.0-1", "new": "150.0-1"})
        self.assertEqual(by["libnew"], {"name": "libnew", "action": "installed", "old": "", "new": "0.4-1"})
        self.assertEqual(by["oldlib"], {"name": "oldlib", "action": "removed", "old": "2.1-3", "new": ""})
        self.assertEqual(by["bash"]["action"], "reinstalled")
        self.assertEqual((by["mesa"]["action"], by["mesa"]["old"], by["mesa"]["new"]), ("downgraded", "26.1-2", "26.0-1"))
        # klice dvakrat (nejdriv samostatne, pak v cele aktualizaci): prvni stara, posledni nova verze
        self.assertEqual((by["archlinux-keyring"]["old"], by["archlinux-keyring"]["new"]), ("20261001-1", "20261102-1"))

    def test_parse_time_window(self):
        start, end = self.t("2026-11-19T10:00:00+0100"), self.t("2026-11-19T10:01:00+0100")
        names = [c["name"] for c in care.parse_engine_changes(self.LOG.splitlines(), start, end)]
        self.assertEqual(names, ["archlinux-keyring", "firefox"])
        self.assertEqual(care.parse_engine_changes(self.LOG.splitlines(), end + 3600, end + 7200), [])
        self.assertEqual(care.log_time("bad"), 0)

    def test_changes_since_offset(self):
        self.w(care.ENGINE_LOG, "[2026-11-18T08:00:00+0100] [ALPM] upgraded before (1-1 -> 1-2)\n")
        off = care.engine_log_size()
        with open(self.root + care.ENGINE_LOG, "a") as f:
            f.write(self.LOG)
        names = [c["name"] for c in care.engine_changes_since(off)]
        self.assertNotIn("before", names)
        self.assertIn("firefox", names)
        # zaznam se mezitim zkratil (rotace): cte se novy soubor od zacatku
        self.w(care.ENGINE_LOG, "[2026-11-19T11:00:00+0100] [ALPM] upgraded after (1 -> 2)\n")
        self.assertEqual([c["name"] for c in care.engine_changes_since(off + 10 ** 6)], ["after"])
        os.unlink(self.root + care.ENGINE_LOG)
        self.assertEqual(care.engine_changes_since(0), [])
        self.assertEqual(care.engine_log_size(), 0)

    def _do_update(self, run_update, rc=0):
        with mock.patch.object(care, "load_state", return_value={}), \
                mock.patch.object(care, "mode", return_value="carefree"), \
                mock.patch.object(care, "current_env", return_value={}), \
                mock.patch.object(care, "conditions_ok", return_value=(True, "")), \
                mock.patch.object(care, "CareLock", return_value=mock.MagicMock()), \
                mock.patch.object(care, "update_state"), mock.patch.object(care, "save_state"), \
                mock.patch.object(care, "clear_progress"), mock.patch.object(care, "log"), \
                mock.patch.object(care, "find_new_configs", return_value=[]), \
                mock.patch.object(care, "needs_reboot", return_value=False), \
                mock.patch.object(care, "safe_check"), mock.patch.object(care, "kernel_migrate"), \
                mock.patch.object(care, "add_event") as ev, \
                mock.patch.object(care.Updater, "run_update", run_update), \
                mock.patch("signal.signal"):
            self.assertEqual(care.do_update(manual=True), rc)
        return ev

    def test_update_records_package_list(self):
        self.w(care.ENGINE_LOG, "[2026-11-18T08:00:00+0100] [ALPM] upgraded before (1-1 -> 1-2)\n")

        def run_update(up):
            with open(self.root + care.ENGINE_LOG, "a") as f:     # "transakce" zapise do zaznamu jadra
                f.write(self.LOG)
            return {"result": "ok", "packages": ["archlinux-keyring", "firefox", "mesa"], "kernel": False}
        ev = self._do_update(run_update)
        h = care.read_history()[-1]
        self.assertEqual((h["kind"], h["ok"], h["count"]), ("update", True, 3))
        names = [c["name"] for c in h["changes"]]
        self.assertIn("firefox", names)
        self.assertNotIn("before", names)                     # jen tato transakce
        self.assertEqual(care.history_changes(h), h["changes"])
        ev.assert_called_once()

    def test_failed_update_keeps_partial_changes(self):
        os.makedirs(self.root + "/var/log")                     # zaznam jadra jeste neexistuje

        def run_update(up):
            with open(self.root + care.ENGINE_LOG, "a") as f:
                f.write("[2026-11-19T10:00:02+0100] [ALPM] upgraded luxos-keyring (1-1 -> 2-1)\n")
            return {"result": "failed", "error": "network", "packages": ["luxos-keyring", "x"]}
        self._do_update(run_update, rc=1)
        h = care.read_history()[-1]
        self.assertFalse(h["ok"])
        self.assertEqual([c["name"] for c in h["changes"]], ["luxos-keyring"])

    def test_old_entry_found_in_log_window(self):
        self.w(care.ENGINE_LOG, self.LOG)
        t = self.t("2026-11-19T10:01:30+0100")
        old = {"time": t, "kind": "update", "ok": True, "count": 2, "packages": ["firefox", "mesa", "old-update"]}
        ch = care.history_changes(old)
        self.assertEqual([c["name"] for c in ch], ["firefox", "mesa", "old-update"])
        self.assertEqual(ch[0]["new"], "150.0-1")
        # predchozi aktualizace v 9:30 -> jeji balicky (old-update v 9:00) uz nepatri sem
        ch = care.history_changes(old, since=self.t("2026-11-19T09:30:00+0100"))
        self.assertEqual([c["name"] for c in ch], ["firefox", "mesa"])

    def test_old_entry_without_data(self):
        old = {"time": self.t("2026-11-19T10:02:00+0100"), "kind": "update", "ok": True, "count": 34}
        self.assertIsNone(care.history_changes(old))                               # zadny zaznam, zadne nazvy
        self.w(care.ENGINE_LOG, self.LOG)
        self.assertIsNone(care.history_changes({"time": self.t("2026-11-20T10:00:00+0100"), "kind": "update"}))
        # jen nazvy z historie, zaznam jadra uz nic nema -> nazvy bez verzi
        names = care.history_changes({"time": self.t("2026-11-25T10:00:00+0100"), "kind": "update",
                                      "packages": ["zeta", "alpha"]})
        self.assertEqual([(c["name"], c["old"], c["new"]) for c in names], [("alpha", "", ""), ("zeta", "", "")])
        self.assertIsNone(care.history_changes({"time": 1, "kind": "update", "ok": False, "error": "network"}))
        self.assertIsNone(care.history_changes({"time": 1, "kind": "repair", "action": "clean_cache"}))
        self.assertEqual(care.history_changes({"kind": "repair", "changes": []}), [])

    def test_history_stays_small_and_log_line_short(self):
        big = [{"name": f"pkg{i:04d}", "action": "upgraded", "old": "1.0-1", "new": "1.0-2"} for i in range(400)]
        with mock.patch.object(care, "log") as lg, mock.patch.dict(os.environ, {"LUXOS_CARE_QUIET": ""}):
            for _i in range(60):
                care.history("update", ok=True, count=400, changes=big)
        self.assertNotIn("pkg0001", lg.call_args[0][0])                            # do logu jen pocet
        self.assertIn('"changes": 400', lg.call_args[0][0])
        self.assertLessEqual(os.path.getsize(self.root + care.HISTORY), 512 * 1024)
        self.assertGreaterEqual(len(care.read_history()), 10)
        self.assertEqual(len(care.read_history()[-1]["changes"]), 400)

    def test_package_desktop_files(self):
        self.w("/var/lib/lux/local/firefox-150.0-1/files",
               "%FILES%\nusr/\nusr/share/applications/\nusr/share/applications/firefox.desktop\n"
               "usr/share/applications/sub/x.desktop\nusr/bin/firefox\n")
        self.w("/var/lib/lux/local/firefox-developer-edition-150.0-1/files",
               "%FILES%\nusr/share/applications/firefox-developer-edition.desktop\n")
        want = [self.root + "/usr/share/applications/firefox.desktop"]
        self.assertEqual(care.package_desktop_files("firefox", "150.0-1"), want)
        self.assertEqual(care.package_desktop_files("firefox"), want)               # bez verze
        self.assertEqual(care.package_desktop_files("firefox", "149.0-1"), want)    # starsi verze uz neni
        self.assertEqual(care.package_desktop_files("missing"), [])
