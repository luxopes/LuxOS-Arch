#!/usr/bin/env python3
"""LuxOS - testy Herniho rezimu (luxos-game-mode) bez roota: falesny /proc, cgroupfs, systemctl,
powerprofilesctl a busctl; priority vlaken se nemeni doopravdy (get/set nice a ioprio nahrazene).

    python3 packages/luxos-tweaks/tests/test-game-mode.py -v
"""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAEMON = HERE.parent / "files/game/luxos-game-mode"
USER_APPS = "/user.slice/user-1000.slice/user@1000.service/app.slice"


def load(env):
    os.environ.update(env)
    loader = importlib.machinery.SourceFileLoader("luxos_game_mode", str(DAEMON))
    spec = importlib.util.spec_from_loader("luxos_game_mode", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class World:
    """Falesny system: procesy, cgroup, prikazy (zapisuji do log)."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="gamemode-"))
        self.proc = self.root / "proc"
        self.cg = self.root / "cgroup"
        self.bin = self.root / "bin"
        self.log = self.root / "log"
        for d in (self.proc, self.cg, self.bin, self.root / "run"):
            d.mkdir(parents=True)
        (self.proc / "sys/vm").mkdir(parents=True)
        self.meminfo = self.root / "meminfo"
        self.meminfo.write_text("MemTotal: 16000000 kB\nMemAvailable: 4000000 kB\n"
                                "SwapTotal: 8192000 kB\nSwapFree: 4096000 kB\n")
        self.conf = self.root / "game-mode.conf"
        self.conf.write_text("")
        self.active_units = "luxos-care-update.service loaded active running LuxOS Care update\n" \
                            "luxos-guard.service loaded active running Lux Guard\n"
        self.profile = "balanced"
        self.dnd = "false"
        self.write_fakes()

    def write_fakes(self):
        L = f'echo "$(basename "$0") $*" >>"{self.log}"\n'
        (self.bin / "systemctl").write_text("#!/bin/sh\n" + L + f'''case "$1" in
  list-units) cat "{self.root}/units";;
  is-active) exit 3;;
esac
exit 0
''')
        (self.root / "units").write_text(self.active_units)
        (self.bin / "powerprofilesctl").write_text("#!/bin/sh\n" + L + f'''[ "$1" = get ] && cat "{self.root}/profile"
[ "$1" = set ] && echo "$2" >"{self.root}/profile"
exit 0
''')
        (self.root / "profile").write_text(self.profile + "\n")
        (self.bin / "busctl").write_text("#!/bin/sh\n" + L + f'''case "$*" in
  *GetDoNotDisturb*) echo "b $(cat "{self.root}/dnd")";;
esac
exit 0
''')
        (self.root / "dnd").write_text(self.dnd)
        for f in self.bin.iterdir():
            f.chmod(0o755)

    def env(self):
        return {"LUXOS_HOMES": str(self.root / "home"), "LUXOS_PROC": str(self.proc), "LUXOS_CGROUP": str(self.cg), "LUXOS_RUN": str(self.root / "run"),
                "LUXOS_GAME_CONF": str(self.conf), "LUXOS_MEMINFO": str(self.meminfo),
                "LUXOS_SYSTEMCTL": str(self.bin / "systemctl"), "LUXOS_BUSCTL": str(self.bin / "busctl"),
                "LUXOS_POWERPROFILESCTL": str(self.bin / "powerprofilesctl")}

    def add(self, pid, comm, ppid=1, uid=1000, cgroup=USER_APPS + "/app-luxos-x.scope", argv0=None, env=None,
            threads=1, policy=0, start=100):
        d = self.proc / str(pid)
        (d / "task").mkdir(parents=True)
        for i in range(threads):
            (d / "task" / str(pid + i)).mkdir()
        fields = ["S", str(ppid)] + ["0"] * 17 + [str(start)] + ["0"] * 18 + [str(policy)] + ["0"] * 10
        (d / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
        (d / "status").write_text(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
        (d / "cgroup").write_text(f"0::{cgroup}\n")
        (d / "cmdline").write_text((argv0 or comm) + "\0")
        (d / "environ").write_text("".join(f"{k}={v}\0" for k, v in (env or {}).items()))
        cgd = self.cg / cgroup.lstrip("/")
        cgd.mkdir(parents=True, exist_ok=True)
        if not (cgd / "memory.current").exists():
            (cgd / "memory.current").write_text(str(1 << 30))
        return pid

    def remove(self, pid):
        import shutil
        shutil.rmtree(self.proc / str(pid))

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


class GameModeTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.m = load(self.w.env())
        self.nice = {}
        self.io = {}
        self.m.get_nice = lambda tid: self.nice.get(tid, 0)
        self.m.set_nice = lambda tid, v: self.nice.__setitem__(tid, v) or True
        self.m.get_ioprio = lambda tid: self.io.get(tid, 0)
        self.m.set_ioprio = lambda tid, v: self.io.__setitem__(tid, v) or True
        self.aff = {}
        self.m.get_affinity = lambda tid: self.aff.get(tid, list(range(12)))
        self.m.set_affinity = lambda tid, cpus: self.aff.__setitem__(tid, sorted(cpus)) or True
        self.m.online_cpus = lambda: list(range(12))
        self.m.core_siblings = lambda c: [c - c % 2, c - c % 2 + 1]

    def desktop(self):
        w = self.w
        w.add(10, "luxwm", cgroup="/user.slice/user-1000.slice/session-3.scope")
        w.add(11, "pipewire", cgroup="/user.slice/user-1000.slice/user@1000.service/session.slice/pipewire.service")
        w.add(12, "wireplumber", cgroup=USER_APPS + "/wireplumber.service")
        w.add(20, "firefox", cgroup=USER_APPS + "/app-luxos-firefox.scope", threads=3)
        w.add(30, "steam", cgroup=USER_APPS + "/app-luxos-steam.scope")
        w.add(31, "steamwebhelper", ppid=30, cgroup=USER_APPS + "/app-luxos-steam.scope")
        w.add(40, "nicejob", cgroup=USER_APPS + "/app-luxos-y.scope")
        self.nice[40] = 5                                   # uzivatel sam nastavil nice
        w.add(41, "rtapp", cgroup=USER_APPS + "/app-luxos-z.scope", policy=1)
        w.add(50, "clamd", uid=0, cgroup="/system.slice/luxos-guard-clamd.service")

    def gm(self):
        g = self.m.GameMode()
        return g

    def test_no_game_does_nothing(self):
        self.desktop()
        g = self.gm()
        g.tick()
        self.assertFalse(g.active)
        self.assertEqual(self.nice.get(20, 0), 0)
        self.assertEqual(self.w.calls(), [])

    def test_steam_game_detection(self):
        self.desktop()
        w = self.w
        w.add(60, "reaper", ppid=30, cgroup=USER_APPS + "/app-luxos-steam.scope", env={"SteamAppId": "570"})
        w.add(61, "dota2", ppid=60, cgroup=USER_APPS + "/app-luxos-steam.scope", env={"SteamAppId": "570"},
              threads=4)
        procs = self.m.all_procs()
        roots, games = self.m.find_games(procs, set())
        self.assertEqual(roots, [61])
        self.assertEqual(games, {61})
        self.assertNotIn(30, games)                          # klient Steamu neni hra
        self.assertNotIn(50, procs)                          # systemove procesy se neprochazi

    def test_wine_game_and_helpers(self):
        w = self.w
        w.add(70, "wineserver", argv0="/usr/bin/wineserver")
        w.add(71, "services.exe", argv0="C:\\windows\\system32\\services.exe")
        w.add(72, "Game-Win64-Shi", argv0="Z:\\games\\Game\\Game-Win64-Shipping.exe")
        w.add(73, "child", ppid=72)
        roots, games = self.m.find_games(self.m.all_procs(), set())
        self.assertEqual(roots, [72])
        self.assertEqual(games, {72, 73})

    def test_windows_tools_and_installers_are_not_games(self):
        """An Adobe installer in Wine turned Game Mode on and Firefox got 2 of 12 CPUs (18 Dec 2026)."""
        programs = ["C:\\windows\\system32\\lsass.exe", "C:\\windows\\system32\\control.exe",
                    "C:\\Windows\\notepad.exe", "Z:\\home\\me\\CreativeCloudSet-Up.exe",
                    "C:\\Program Files (x86)\\Microsoft\\EdgeUpdate\\MicrosoftEdgeUpdate.exe"]
        for pid, program in enumerate(programs, 10):
            self.w.add(pid, program.split("\\")[-1][:15], argv0=program)
        self.assertEqual(self.m.find_games(self.m.all_procs(), set())[0], [])

        self.w.add(30, "witcher3.exe", argv0="C:\\Games\\witcher3.exe")
        self.w.add(31, "notepad.exe", argv0="C:\\windows\\notepad.exe", env={"LUXOS_GAME": "1"})
        self.assertEqual(sorted(self.m.find_games(self.m.all_procs(), set())[0]), [30, 31])

    def test_explicit_and_configured(self):
        w = self.w
        w.add(80, "supertuxkart")
        w.add(81, "mygame", env={"LUXOS_GAME": "1"})
        roots, _ = self.m.find_games(self.m.all_procs(), {"supertuxkart"})
        self.assertEqual(sorted(roots), [80, 81])

    def test_game_on_and_off(self):
        self.desktop()
        self.w.add(61, "dota2", ppid=30, cgroup=USER_APPS + "/app-luxos-steam.scope", env={"SteamAppId": "570"})
        g = self.gm()
        g.tick()
        for t in __import__("threading").enumerate():
            if t.daemon:
                t.join(5)
        self.assertTrue(g.active)
        # pozadi zpomalene: Firefox (vsechna vlakna), klient Steamu
        for tid in (20, 21, 22, 30, 31):
            self.assertEqual(self.nice.get(tid), 10, tid)
            self.assertEqual(self.io.get(tid), 3 << 13, tid)
            self.assertEqual(self.aff.get(tid), [10, 11], tid)         # pozadi na poslednim jadru
        self.assertNotIn(61, self.aff)                                  # hra smi vsude
        self.assertNotIn(11, self.aff)                                  # zvuk taky
        # hra, kompozitor, zvuk, nice uzivatele, realtime: beze zmeny
        for tid in (61, 10, 11, 12, 41):
            self.assertEqual(self.nice.get(tid, 0), 0, tid)
        self.assertEqual(self.nice[40], 5)
        calls = self.w.calls()
        self.assertIn("systemctl freeze luxos-care-update.service", calls)
        self.assertFalse(any("freeze luxos-guard.service" in c for c in calls), "Lux Guard must never be paused")
        self.assertIn("powerprofilesctl set performance", calls)
        self.assertTrue(any("SetDoNotDisturb b true" in c and "--machine=1000@.host" in c for c in calls), calls)
        state = json.loads((self.w.root / "run/game-mode.json").read_text())
        self.assertTrue(state["active"])
        self.assertEqual(state["games"], [{"pid": 61, "name": "dota2"}])
        # komprese pameti: hra (scope Steamu) ne, Firefox ano
        firefox = self.w.cg / USER_APPS.lstrip("/") / "app-luxos-firefox.scope/memory.reclaim"
        steam = self.w.cg / USER_APPS.lstrip("/") / "app-luxos-steam.scope/memory.reclaim"
        self.assertTrue(firefox.exists())
        self.assertFalse(steam.exists())

        # hra skoncila: rezim drzi END_DELAY, pak vse vrati
        self.w.remove(61)
        self.m.END_DELAY = 0
        g.tick()
        self.assertFalse(g.active)
        for tid in (20, 21, 22, 30, 31):
            self.assertEqual(self.nice.get(tid), 0, tid)
            self.assertEqual(self.io.get(tid), 0, tid)
            self.assertEqual(self.aff.get(tid), list(range(12)), tid)
        calls = self.w.calls()
        self.assertIn("systemctl thaw luxos-care-update.service", calls)
        self.assertIn("powerprofilesctl set balanced", calls)
        self.assertTrue(any("SetDoNotDisturb b false" in c for c in calls))

    def test_respects_user_choices(self):
        self.desktop()
        self.w.dnd = "true"                                  # uzivatel ma Nerusit sam
        self.w.profile = "performance"
        self.w.write_fakes()
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.w.remove(61)
        self.m.END_DELAY = 0
        g.tick()
        calls = self.w.calls()
        self.assertFalse(any("SetDoNotDisturb" in c for c in calls), calls)
        self.assertFalse(any("powerprofilesctl set" in c for c in calls), calls)

    def test_disabled(self):
        self.desktop()
        self.w.conf.write_text("ENABLED=no\n")
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.assertFalse(g.active)
        self.assertEqual(self.nice.get(20, 0), 0)

    def test_restores_after_crash(self):
        self.desktop()
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.assertEqual(self.nice.get(20), 10)
        # sluzba spadla (zadny stop); nova instance obnovi ze stavu v /run
        self.w.remove(61)
        g2 = self.gm()
        g2.load_stale()
        self.assertEqual(self.nice.get(20), 0)
        self.assertIn("systemctl thaw luxos-care-update.service", self.w.calls())

    def test_own_affinity_kept(self):
        """Program s vlastni affinitou (napr. omezeny uzivatelem) zustane, kde je."""
        self.desktop()
        self.aff[20] = [0, 1]
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.assertEqual(self.aff[20], [0, 1])
        self.assertEqual(self.aff[21], [10, 11])
        self.w.remove(61)
        self.m.END_DELAY = 0
        g.tick()
        self.assertEqual(self.aff[20], [0, 1])
        self.assertEqual(self.aff[21], list(range(12)))

    def test_inherited_threads_and_children_restored(self):
        """Vlakno a proces vznikle behem hry ze zpomaleneho programu zdedi nice, I/O i procesory - po hre zpet."""
        self.desktop()
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        # Firefox vytvoril nove vlakno 23 a podproces 90 (zdedeny stav od rodice)
        (self.w.proc / "20/task/23").mkdir()
        self.w.add(90, "firefox-child", ppid=20, cgroup=USER_APPS + "/app-luxos-firefox.scope")
        for tid in (23, 90):
            self.nice[tid], self.io[tid], self.aff[tid] = 10, 3 << 13, [10, 11]
        # jiny program s nice 10 od uzivatele (bez I/O idle) neni nas
        self.w.add(95, "userjob", cgroup=USER_APPS + "/app-luxos-q.scope")
        self.nice[95] = 10
        g.tick()
        # vlakno 24 vzniklo az po posledni kontrole (neni v zaznamu)
        (self.w.proc / "20/task/24").mkdir()
        self.nice[24], self.io[24], self.aff[24] = 10, 3 << 13, [10, 11]
        self.w.remove(61)
        self.m.END_DELAY = 0
        g.tick()
        for tid in (23, 24, 90):
            self.assertEqual(self.nice[tid], 0, tid)
            self.assertEqual(self.io[tid], 0, tid)
            self.assertEqual(self.aff[tid], list(range(12)), tid)
        self.assertEqual(self.nice[95], 10)

    def test_game_started_from_slowed_launcher_gets_cpus_back(self):
        """CS2 ze Steamu (Flatpak): Steam uz byl zpomaleny (bezi jina hra nebo kompilace shaderu), hra od nej
        zdedila nice +10, I/O idle a posledni jadro - herni rezim ji to musi vratit, ne nechat (trhani)."""
        self.desktop()
        flat = USER_APPS + "/app-flatpak-com.valvesoftware.Steam-1.scope"
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.assertEqual(self.nice[30], 10)                  # Steam na pozadi zpomaleny
        # Steam spusti reaper -> cs2 (dedi stav vlakna Steamu), cs2 vytvori dalsi vlakno
        self.w.add(70, "reaper", ppid=30, cgroup=flat, env={"SteamAppId": "730"})
        self.w.add(71, "cs2", ppid=70, cgroup=flat, env={"SteamAppId": "730"}, threads=2)
        for tid in (70, 71, 72):
            self.nice[tid], self.io[tid], self.aff[tid] = 10, 3 << 13, [10, 11]
        g.tick()
        for tid in (71, 72):
            self.assertEqual(self.nice[tid], 0, tid)
            self.assertEqual(self.io[tid], 0, tid)
            self.assertEqual(self.aff[tid], list(range(12)), tid)
        # vlakno hry vznikle pozdeji z jiz zdedeneho stavu taky
        (self.w.proc / "71/task/73").mkdir()
        self.nice[73], self.io[73], self.aff[73] = 10, 3 << 13, [10, 11]
        g.tick()
        self.assertEqual((self.nice[73], self.aff[73]), (0, list(range(12))))
        # hra s vlastnim nice od uzivatele (gamemoderun, nice -5) zustane
        self.w.add(80, "othergame", env={"LUXOS_GAME": "1"})
        self.nice[80] = -5
        g.tick()
        self.assertEqual(self.nice[80], -5)
        # po konci her Steam zpet
        for pid in (61, 70, 71, 80):
            self.w.remove(pid)
        self.m.END_DELAY = 0
        g.tick()
        self.assertEqual(self.nice[30], 0)

    def test_program_lowered_before_it_became_game_restored(self):
        """Proces zpomaleny jako program na pozadi a az potom poznany jako hra (luxos-game run az za chodu,
        GAMES= po HUP) dostane puvodni nice, I/O a procesory hned, ne az po konci herniho rezimu."""
        self.desktop()
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        self.assertEqual((self.nice[20], self.aff[20]), (10, [10, 11]))
        g.conf["GAMES"] = "firefox"
        g.tick()
        self.assertEqual((self.nice[20], self.io.get(20, 0), self.aff[20]), (0, 0, list(range(12))))
        self.assertNotIn(20, g.lowered)

    def test_shader_cache_is_not_a_game(self):
        """Predkompilace shaderu Steamu (fossilize_replay ma SteamAppId) neni hra a herni rezim nezapne."""
        self.desktop()
        self.w.add(75, "fossilize_replay", ppid=30, env={"SteamAppId": "730"})
        g = self.gm()
        g.tick()
        self.assertFalse(g.active)

    def user_conf(self, text, uid=1000):
        d = self.w.root / "home" / str(uid) / ".config/luxos"
        d.mkdir(parents=True, exist_ok=True)
        (d / "game-mode.conf").write_text(text)
        return d / "game-mode.conf"

    def test_flatpak_game_by_id(self):
        """Aplikace Herni rezim uklada u her z Flatpaku jejich id: proces v sandboxu ho ma v FLATPAK_ID."""
        w = self.w
        w.add(90, "java", env={"FLATPAK_ID": "org.prismlauncher.PrismLauncher"})
        w.add(91, "java", env={"FLATPAK_ID": "org.other.App"})
        roots, _ = self.m.find_games(self.m.all_procs(), {"org.prismlauncher.prismlauncher"})
        self.assertEqual(roots, [90])
        roots, _ = self.m.find_games(self.m.all_procs(), set())
        self.assertEqual(roots, [])
        # Steam z Flatpaku v GAMES: klient neni hra (Herni rezim by bezel cely cas, co je Steam otevreny)
        w.add(92, "steam", env={"FLATPAK_ID": "com.valvesoftware.Steam"})
        w.add(93, "steamwebhelper", env={"FLATPAK_ID": "com.valvesoftware.Steam"})
        w.add(94, "cs2", env={"FLATPAK_ID": "com.valvesoftware.Steam", "SteamAppId": "730"})
        roots, _ = self.m.find_games(self.m.all_procs(), {"com.valvesoftware.steam"})
        self.assertEqual(roots, [94], "jen hra (SteamAppId), ne klient Steamu")

    def test_sober_is_a_game_without_settings(self):
        """Roblox (Sober z Flathubu) je hra i bez pridani do seznamu her."""
        self.w.add(95, "sober", env={"FLATPAK_ID": "org.vinegarhq.Sober"})
        roots, _ = self.m.find_games(self.m.all_procs(), set())
        self.assertEqual(roots, [95])

    def test_user_reclaim_target(self):
        """"Co nejvic pameti" v aplikaci Herni rezim = RECLAIM_TARGET=70 hrace, jinak systemovych 50 %."""
        self.desktop()
        self.w.add(63, "mygame", env={"LUXOS_GAME": "1"})
        g = self.gm()
        targets = []
        g.reclaim_async = lambda games, procs, target_pct=None: targets.append(target_pct)
        self.user_conf("RECLAIM_TARGET=70\n")
        g.tick()
        self.assertTrue(g.active)
        self.assertEqual(targets, ["70"])
        mem = self.w.meminfo
        mem.write_text("MemTotal: 8000000 kB\nMemAvailable: 4800000 kB\n"
                       "SwapTotal: 4194304 kB\nSwapFree: 2097152 kB\n")
        procs = self.m.all_procs()
        firefox = self.w.cg / USER_APPS.lstrip("/") / "app-luxos-firefox.scope" / "memory.reclaim"
        g.reclaim({63}, procs, "50")
        self.assertFalse(firefox.exists(), "60 % volno, cil 50 %: nic")
        g.reclaim({63}, procs, "70")
        self.assertTrue(firefox.exists() and 0 < int(firefox.read_text()) <= 64 << 20)
        firefox.unlink()
        mem.write_text("MemTotal: 1000000 kB\nMemAvailable: 50000 kB\n"
                       "SwapTotal: 4194304 kB\nSwapFree: 1000 kB\n")
        self.assertEqual(g.reclaim({63}, procs, "70"), 0)
        self.assertFalse(firefox.exists())
        self.assertFalse((self.w.proc / "sys/vm/compact_memory").exists())

    def test_unit_has_no_boot_ordering_cycle(self):
        """power-profiles-daemon (>= 0.30) ma After=multi-user.target; Herni rezim je WantedBy=multi-user.target,
        takze After=power-profiles-daemon.service tvorilo cyklus a systemd jeho start pri bootu zahodil."""
        unit = (Path(__file__).resolve().parents[1] / "files/game/luxos-game-mode.service").read_text()
        after = " ".join(line.split("=", 1)[1] for line in unit.splitlines() if line.startswith("After="))
        self.assertNotIn("power-profiles-daemon", after)
        self.assertIn("WantedBy=multi-user.target", unit)

    def test_user_settings(self):
        """Nastaveni > Herni rezim (bez hesla, ~/.config/luxos/game-mode.conf hrace): vlastni hra (Hanakage
        z Godotu neni Steam ani Wine), vypnuti a volby se projevi pri dalsi kontrole bez restartu sluzby."""
        self.desktop()
        self.w.add(61, "Hanakage.x86_64", argv0="/home/u/games/build/Hanakage.x86_64")
        g = self.gm()
        g.tick()
        self.assertFalse(g.active)
        conf = self.user_conf("GAMES=Hanakage.x86_64\nQUIET=no\n")
        g.tick()
        self.assertTrue(g.active)
        self.assertEqual(self.nice[20], 10)
        self.assertFalse(any("SetDoNotDisturb" in c for c in self.w.calls()), "QUIET=no hrace")
        # hrac herni rezim vypne: po END_DELAY vse zpet, i kdyz hra bezi
        self.m.END_DELAY = 0
        conf.write_text("ENABLED=no\nGAMES=Hanakage.x86_64\n")
        __import__("os").utime(conf, ns=(1, 1))
        g.tick()
        self.assertFalse(g.active)
        self.assertEqual(self.nice[20], 0)
        # Steam hra jineho uzivatele (vlastni nastaveni nema) herni rezim zapne dal
        self.w.add(62, "game2", uid=1001, env={"SteamAppId": "1"})
        g.tick()
        self.assertTrue(g.active)

    def test_user_settings_file_is_checked(self):
        """Soubor nastaveni je v cizi domovske slozce: odkaz ani velky soubor root necte."""
        self.desktop()
        self.w.add(61, "mygame")
        target = self.w.root / "elsewhere.conf"
        target.write_text("GAMES=mygame\n")
        d = self.w.root / "home/1000/.config/luxos"
        d.mkdir(parents=True)
        (d / "game-mode.conf").symlink_to(target)
        g = self.gm()
        g.tick()
        self.assertFalse(g.active, "odkaz se necte")
        (d / "game-mode.conf").unlink()
        (d / "game-mode.conf").write_text("GAMES=mygame\n" + "#" * 5000 + "\n")
        g.tick()
        self.assertFalse(g.active, "soubor nad 4 KiB se necte")
        (d / "game-mode.conf").write_text("GAMES=mygame\nFREEZE=evil.service\n")
        g.tick()
        self.assertTrue(g.active)
        self.assertFalse(any("evil" in c for c in self.w.calls()), "FREEZE jen ze systemoveho nastaveni")

    def test_steam_runtime_launcher_is_not_a_game(self):
        """Skutecny pripad 2026-11-29: pomocna sluzba Steamu ma v /proc zkraceny nazev (comm, 15 znaku)
        "steam-runtime-l" a SteamAppId - herni rezim ji bral jako hru a drzel se zapnuty, dokud bezel Steam."""
        self.desktop()
        self.w.add(70, "steam-runtime-l", ppid=30, argv0="/home/u/.steam/steam-runtime-launcher-service",
                   env={"SteamAppId": "730"})
        g = self.gm()
        g.tick()
        self.assertFalse(g.active)

    def test_background_cpus(self):
        sib = lambda c: [c - c % 2, c - c % 2 + 1]           # noqa: E731
        one = lambda c: [c]                                  # noqa: E731
        cases = {1: [0], 2: [1], 4: [3], 8: [7], 12: [10, 11], 16: [14, 15], 32: [28, 29, 30, 31]}
        for n, want in cases.items():
            self.assertEqual(self.m.background_cpus(list(range(n)), sib), want, n)
        self.assertEqual(self.m.background_cpus(list(range(8)), one), [7])

    def test_pid_reuse_not_restored(self):
        self.desktop()
        self.w.add(61, "game", env={"LUXOS_GAME": "1"})
        g = self.gm()
        g.tick()
        # Firefox skoncil a jeho PID dostal jiny proces s nice 10 od uzivatele
        self.w.remove(20)
        self.w.add(20, "other", start=999)
        self.nice[20], self.io[20], self.aff[20] = 10, 0, list(range(12))   # vlastni stav noveho procesu
        self.w.remove(61)
        self.m.END_DELAY = 0
        g.tick()
        self.assertEqual(self.nice[20], 10)


if __name__ == "__main__":
    unittest.main()
