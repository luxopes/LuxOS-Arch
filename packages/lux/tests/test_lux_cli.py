"""Testy prikazu lux (bash) se zastupnym backendem: ktere volani libalpm/pacmanu z prikazu vznikne.

    python3 -m unittest discover -s packages/lux/tests -v

Bez rootu a bez site: sudo, lux-engine, lux-engine-conf, lux-engine-key, lux-config, curl a backend jsou
nahrazene skripty,
ktere jen zapisi sve argumenty. "lux fix" bezi v uzivatelskem jmennem prostoru (unshare -r).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LUX = os.path.join(HERE, "..", "lux")

STUB = """#!/bin/bash
n=$(basename "$0")
# nastroj jadra predany v LUX_ENGINE z adresare .../alpm/ se zapisuje zvlast (alpm-lux-engine)
[[ $(basename "$(dirname "$0")") == alpm ]] && n=alpm-$n
printf '%s\\n' "$*" >>"$LOG/$n.log"
case "$(basename "$0")" in
  lux_alpm.py)
    for a in "$@"; do
      case $a in
        available) exit ${ALPM_AVAILABLE_RC:-0} ;;
        check-updates) printf '%b' "${CHECK_OUT-}"; exit ${CHECK_RC:-2} ;;
        resolve) shift_done=1 ;;
      esac
    done
    if [[ " $* " == *" resolve "* ]]; then
      for a in "${@:$#}"; do :; done
      seen=0
      for a in "$@"; do
        ((seen)) && { [[ $a == nope || " ${NOT_IN_REPO-} " == *" $a "* ]] && printf 'none\\t%s\\n' "$a" || printf 'repo\\t%s\\n' "$a"; }
        [[ $a == -- ]] && seen=1
      done
    fi
    exit 0 ;;
  sudo|pkexec) exec "$@" ;;
  lux-engine|pacman)
    case $1 in
      -Qdtq) echo orphan-lib ;;
      -Q) [[ $2 == archlinux-keyring ]] && exit 0; exit 1 ;;
      -Sp|-Sg) for a; do [[ " ${NOT_IN_REPO-} " == *" $a "* ]] && exit 1; done; exit 0 ;;
    esac
    exit 0 ;;
  lux-engine-conf)
    case $1 in
      DBPath) echo "$FAKEDB/" ;;
      CacheDir) echo "$FAKEDB/cache/" ;;
      GPGDir) echo "$FAKEDB/gnupg/" ;;
      LogFile) echo "$FAKEDB/lux.log" ;;
    esac ;;
  lux-config)
    case $1 in
      env) [[ ${LUX_CONFIG_RC:-0} == 0 ]] || { echo "lux: error in the configuration: /etc/lux/lux.conf:3: unknown key 'x'" >&2; exit 1; }
           printf 'AUR=%s\nREVIEW_PKGBUILD=1\nFLATPAK=%s\nCLEAN_KEEP=3\nLUX_ENGINE_CONF=/run/lux/engine.conf\n' "${FAKE_COMMUNITY:-0}" "${FAKE_COMMUNITY:-0}" ;;
      check) exit ${LUX_CONFIG_RC:-0} ;;
      mirrors-import) cp "$2" "$4.converted" ;;
    esac ;;
  reflector)
    # REFLECTOR_FOUND: pocet nalezenych zrcadel (s --country REFLECTOR_COUNTRY_FOUND), 0 = nic
    found=${REFLECTOR_FOUND:-3}; [[ " $* " == *" --country "* ]] && found=${REFLECTOR_COUNTRY_FOUND:-$found}
    for a; do [[ $prev == --save ]] && for ((i = 1; i <= found; i++)); do
        echo "Server = https://x$i/\\$repo/os/\\$arch"; done >"$a"; prev=$a; done
    exit ${REFLECTOR_RC:-0} ;;
  timedatectl) echo yes ;;
  curl|jq|lux-engine-key|flatpak) exit 1 ;;
esac
exit 0
"""


class CLIBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lux-cli-test-")
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "log")
        self.db = os.path.join(self.tmp, "db")
        for d in (self.bin, self.log, self.db, os.path.join(self.tmp, "cfg", "lux"),
                  os.path.join(self.db, "gnupg"), os.path.join(self.db, "cache")):
            os.makedirs(d)
        with open(os.path.join(self.db, "gnupg", "pubring.gpg"), "w") as f:
            f.write("x")
        for name in ("lux_alpm.py", "sudo", "pkexec", "lux-engine", "lux-engine-conf", "lux-engine-key", "lux-config",
                     "timedatectl", "curl", "jq", "flatpak", "reflector", "lux_system.py"):
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write(STUB)
            os.chmod(p, 0o755)
        with open(os.path.join(self.db, "lux.log"), "w") as f:
            f.write("[2026-10-20T10:00:00+0200] [ALPM] installed htop (3.3.0-1)\n"
                    "[2026-10-21T11:00:00+0200] [ALPM] upgraded firefox (130.0-1 -> 131.0-1)\n"
                    "[2026-10-21T12:00:00+0200] [ALPM] removed vlc (3.0.21-1)\n"
                    "[2026-10-21T12:00:01+0200] [ALPM] transaction completed\n")
        self.env = {
            "PATH": self.bin + ":/usr/bin:/bin",
            "HOME": self.tmp,
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "cfg"),
            "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
            "LUX_ALPM": os.path.join(self.bin, "lux_alpm.py"),
            "LUX_CONFIG": os.path.join(self.bin, "lux-config"),
            "LUX_SYSTEM": os.path.join(self.bin, "lux_system.py"),
            # nastroje jadra (v LuxOS /usr/lib/lux/alpm/bin): zastupne skripty, i v PATH pro roota
            "LUX_ENGINE_BIN": self.bin,
            "LOG": self.log,
            "FAKEDB": self.db,
            # odkazy na aplikace z Flathubu (luxos-desktop): nikdy skutecny /usr/lib/luxos/luxos-apps-sync
            "LUX_APPS_SYNC": os.path.join(self.bin, "luxos-apps-sync"),
            "LUX_APPS_DIR": os.path.join(self.tmp, "luxos-apps"),
            "LUX_FLATPAK_EXPORTS": os.path.join(self.tmp, "flatpak-exports"),
            # nikdy skutecny luxos-sandbox (sandbox uzivatele)
            "LUX_SANDBOX": os.path.join(self.tmp, "no-luxos-sandbox"),
            "LANG": "C.UTF-8",
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lux(self, *args, env=None, prefix=()):
        e = dict(self.env, **(env or {}))
        r = subprocess.run(list(prefix) + ["bash", LUX] + list(args), env=e, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def calls(self, name):
        try:
            with open(os.path.join(self.log, name + ".log")) as f:
                return [x for x in f.read().splitlines()]
        except OSError:
            return []

    def backend(self):
        """Volani backendu bez uvodnich voleb (--color, --lang...)."""
        out = []
        for line in self.calls("lux_alpm.py"):
            if line == "available":
                continue
            words = line.split()
            while words and words[0].startswith("-") and words[0] != "--":
                words.pop(0)
                if words and words[0] in ("C.UTF-8",):
                    words.pop(0)
            out.append(" ".join(words))
        return out


class CLI(CLIBase):
    def test_domain(self):
        """lux domain: preda vse prikazu lux-domain (balik luxos-domain), -y jako --yes; bez baliku rada."""
        stub = os.path.join(self.bin, "lux-domain")
        with open(stub, "w") as f:
            f.write(STUB)
        os.chmod(stub, 0o755)
        rc, out = self.lux("-y", "domain", "join", "firma.local", "-U", "admin", env={"LUX_DOMAIN": stub})
        self.assertEqual(rc, 0, out)
        rc, out = self.lux("domain", "status", "--json", env={"LUX_DOMAIN": stub})
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.calls("lux-domain"), ["join firma.local -U admin --yes", "status --json"])
        rc, out = self.lux("domain", "status", env={"LUX_DOMAIN": os.path.join(self.tmp, "missing")})
        self.assertEqual(rc, 1)
        self.assertIn("lux install luxos-domain", out)

    def test_system(self):
        """lux system: show/check bez roota, diff/apply/init pres sudo, -y se preda dal."""
        rc, out = self.lux("system", "show")
        self.assertEqual(rc, 0, out)
        rc, out = self.lux("-y", "system", "apply", "--no-snapshot", "/tmp/x.lsl")
        self.assertEqual(rc, 0, out)
        rc, out = self.lux("sys", "diff", "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.calls("lux_system.py"), ["show", "apply -y --no-snapshot /tmp/x.lsl", "diff --json"])
        sudo = self.calls("sudo")
        self.assertEqual(len(sudo), 2)                   # apply a diff, show ne
        self.assertTrue(all("lux_system.py" in c for c in sudo), sudo)
        rc, out = self.lux("system")
        self.assertEqual(rc, 0)
        self.assertIn("lux system <", out)
        self.assertIn("man luxos-system", out)
        rc, out = self.lux("system", "nonsense")
        self.assertEqual(rc, 1)
        rc, out = self.lux("system", "edit", env={"LUX_SYSTEM_FILE": os.path.join(self.tmp, "missing.lsl")})
        self.assertEqual(rc, 1)
        self.assertIn("lux system init", out)

    def test_help(self):
        rc, out = self.lux("--help")
        self.assertEqual(rc, 0)
        for cmd in ("install", "remove", "update, upgrade", "reinstall", "autoremove", "owns", "fix",
                    "list --upgradable", "history"):
            self.assertIn(cmd, out)
        self.assertNotIn("pacman", out)
        self.assertIn("config check, edit", out)

    def test_man_page_covers_help(self):
        """lux(1) popisuje kazdy prikaz a volbu z lux --help (pri novem prikazu doplnit i lux.1)."""
        import re
        rc, out = self.lux("--help", env={"NO_COLOR": "1"})
        self.assertEqual(rc, 0)
        with open(os.path.join(HERE, "..", "lux.1")) as f:
            man = f.read().replace("\\-", "-")
        words = set()
        for line in out.splitlines():
            m = re.match(r"^  (\S.*?)\s{2,}\S", line)
            if not m or m.group(1).startswith("("):
                continue
            for w in re.split(r"[ ,]+", m.group(1)):
                if w and not w.startswith(("<", "[")):
                    words.add(w.strip("[]"))
        self.assertIn("check", words)
        self.assertIn("--verbose", words)
        missing = sorted(w for w in words if not re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", man))
        self.assertEqual(missing, [], "lux.1 does not describe: " + ", ".join(missing))

    def test_check_lists_updates(self):
        """lux check: dostupne aktualizace z docasne kopie seznamu (bez roota), pocet a co dal."""
        rc, out = self.lux("check", env={"NO_COLOR": "1", "CHECK_RC": "0",
                                         "CHECK_OUT": "firefox 131.0-1 -> 132.0-1\\nvlc 3.0.21-1 -> 3.0.22-1\\n"})
        self.assertEqual(rc, 0, out)
        self.assertIn("firefox 131.0-1 → 132.0-1", out)
        self.assertIn("2 update(s) available - run: lux update", out)
        self.assertIn("check-updates", self.backend())
        self.assertEqual(self.calls("sudo"), [])
        rc, out = self.lux("check-updates", env={"NO_COLOR": "1"})       # CHECK_RC 2 = zadne
        self.assertEqual(rc, 0, out)
        self.assertIn("System up to date", out)
        rc, out = self.lux("check", env={"NO_COLOR": "1", "CHECK_RC": "1",
                                         "CHECK_OUT": "The package lists could not be refreshed.\\n"})
        self.assertEqual(rc, 1)
        self.assertIn("could not be refreshed", out)

    def test_broken_config_refuses(self):
        """Chyba v /etc/lux/lux.conf: lux nic neudela, rekne soubor a radek a jak to zkontrolovat."""
        rc, out = self.lux("install", "htop", env={"LUX_CONFIG_RC": "1"})
        self.assertEqual(rc, 1)
        self.assertIn("/etc/lux/lux.conf:3: unknown key 'x'", out)
        self.assertIn("lux config check", out)
        self.assertEqual(self.backend(), [])
        rc, out = self.lux("config", "check", env={"LUX_CONFIG_RC": "1"})
        self.assertEqual(rc, 1)
        self.assertEqual(self.calls("lux-config")[-1], "check")
        rc, out = self.lux("--help", env={"LUX_CONFIG_RC": "1"})
        self.assertEqual(rc, 0)

    def test_settings_from_lux_config(self):
        """AUR/FLATPAK/CLEAN_KEEP z lux-config env (lux.conf + ~/.config/lux/lux.conf)."""
        rc, out = self.lux("clean")
        self.assertEqual(rc, 0, out)
        self.assertIn("keeping 3 versions", out)
        self.assertIn("clean --keep 3 --keep-uninstalled 0", self.backend())
        self.assertEqual(self.calls("paccache"), [])

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def mirrors(self, **env):
        ml = os.path.join(self.tmp, "mirrorlist")
        zt = os.path.join(self.tmp, "zone.tab")
        with open(zt, "w") as f:
            f.write("# tzdb\nCZ\t+5005+01426\tEurope/Prague\nSG\t+0117+10351\tAsia/Singapore\n")
        rc, out = self.lux("mirrors", env=dict({"LUX_MIRRORLIST": ml, "LUX_ZONETAB": zt}, **env), prefix=("unshare", "-r"))
        conv = None
        if os.path.exists(ml + ".converted"):
            with open(ml + ".converted") as f:
                conv = [x for x in f.read().splitlines() if not x.startswith("#")]
        return rc, out, self.calls("reflector"), conv

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_mirrors_country_from_time_zone_then_geo(self):
        """Zrcadla v zemi podle casoveho pasma serazena podle rychlosti, za nimi geo.mirror.pkgbuild.com
        (driv 20 nejcerstvejsich zrcadel sveta: Singapur prvni, 200 kB/s - hlaseni 17. 12. 2026)."""
        rc, out, calls, conv = self.mirrors(LUX_TIMEZONE="Europe/Prague")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(calls), 1, calls)
        self.assertIn("--country CZ ", calls[0])
        self.assertIn("--sort rate", calls[0])
        self.assertEqual(conv, ["Server = https://x1/$repo/os/$arch", "Server = https://x2/$repo/os/$arch",
                                "Server = https://x3/$repo/os/$arch",
                                "Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch"])
        imp = [c for c in self.calls("lux-config") if c.startswith("mirrors-import")][0]
        self.assertTrue(imp.endswith("--output " + os.path.join(self.tmp, "mirrorlist")))

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_mirrors_world_when_country_has_too_few_or_unknown_zone(self):
        for env in ({"LUX_TIMEZONE": "Europe/Prague", "REFLECTOR_COUNTRY_FOUND": "1"},
                    {"LUX_TIMEZONE": "Mars/Base"}, {"LUX_TIMEZONE": ""}):
            open(os.path.join(self.log, "reflector.log"), "w").close()
            rc, out, calls, conv = self.mirrors(**env)
            self.assertEqual(rc, 0, out)
            self.assertFalse("--country" in calls[-1], (env, calls))
            self.assertEqual(len(calls), 2 if "REFLECTOR_COUNTRY_FOUND" in env else 1, (env, calls))
            self.assertEqual(len(conv), 4, conv)
            self.assertEqual(conv[-1], "Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch")

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_mirrors_nothing_found_keeps_list(self):
        for env in ({"REFLECTOR_FOUND": "0"}, {"REFLECTOR_RC": "1"}):
            for name in ("reflector.log", "lux-config.log"):
                open(os.path.join(self.log, name), "w").close()
            rc, out, calls, conv = self.mirrors(LUX_TIMEZONE="Europe/Prague", **env)
            self.assertNotEqual(rc, 0, env)
            self.assertEqual(len(calls), 2, calls)
            self.assertEqual([c for c in self.calls("lux-config") if c.startswith("mirrors-import")], [])
            self.assertIn("mirror list was not changed", out)

    def test_install_through_backend_as_root(self):
        rc, out = self.lux("install", "htop")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.backend(), ["resolve -- htop", "install --needed -- htop"])
        sudo = self.calls("sudo")
        self.assertEqual(len(sudo), 1)
        # sudo nastavi vlastni PATH: lux preda pevnou cestu s nastroji jadra (hooky, skriptlety), ne PATH uzivatele
        self.assertIn(f"/usr/bin/env PATH={self.bin}:/usr/local/sbin:/usr/local/bin:/usr/bin LUX_COLOR=never LANG=C.UTF-8",
                      sudo[0])
        self.assertNotIn(":/bin ", sudo[0])
        self.assertIn("--color=never", sudo[0])
        self.assertNotIn(" -y ", sudo[0])                     # bez -y se nic nepotvrzuje samo

    def test_engine_tools_on_path(self):
        """Nastroje jadra jsou mimo PATH: lux je prida na zacatek (pro sebe, makepkg, hooky...)."""
        probe = os.path.join(self.bin, "lux-path-probe")
        out = subprocess.run(["bash", "-c", f'source <(sed -n "1,/^# --- Vystup/p" "{LUX}"); echo "$PATH"'],
                             env=dict(self.env, LUX_ENGINE_BIN="/opt/engine"), capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "/opt/engine:" + self.env["PATH"], out.stderr)
        out = subprocess.run(["bash", "-c", f'source <(sed -n "1,/^# --- Vystup/p" "{LUX}"); echo "$PATH"'],
                             env=dict(self.env, LUX_ENGINE_BIN="/opt/engine", PATH="/usr/bin:/opt/engine"),
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "/usr/bin:/opt/engine")          # bez duplicit
        self.assertFalse(os.path.exists(probe))

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_configs_auto_merge_and_config_diff(self):
        """lux configs nejdriv slouci samo (hodnota uzivatele zustane); lux config-diff vypise cekajici
        soubory a --keep/--merge rozhodne bez otazky."""
        etc = os.path.join(self.tmp, "etc")
        os.makedirs(etc)
        for name, text in (("a.conf", "[a]\nx = 5\n"), ("a.conf.luxnew", "[a]\nx = 1\nn = 2\n"),
                           ("b.conf", "opt yes\n"), ("b.conf.luxnew", "opt no\n")):
            with open(os.path.join(etc, name), "w") as f:
                f.write(text)
        env = {"LUX_CONFIGS_ROOT": etc, "LUX_CONFIGMERGE": os.path.join(HERE, "..", "lux_configmerge.py")}
        rc, out = self.lux("-y", "configs", env=env, prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("your settings were kept", out)
        self.assertIn("lux config-diff", out)
        with open(os.path.join(etc, "a.conf")) as f:
            self.assertEqual(f.read(), "[a]\nx = 5\nn = 2\n")
        self.assertEqual(sorted(os.listdir(etc)), ["a.conf", "a.conf.lux-old", "b.conf", "b.conf.luxnew"])
        rc, out = self.lux("config-diff", env=env, prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("b.conf.luxnew", out)
        rc, out = self.lux("config-diff", os.path.join(etc, "b.conf"), "--keep", env=env, prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("Kept your version", out)
        self.assertEqual(sorted(os.listdir(etc)), ["a.conf", "a.conf.lux-old", "b.conf"])
        rc, out = self.lux("config-diff", env=env, prefix=("unshare", "-r"))
        self.assertIn("No pending config files", out)

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_configs_own_implementation(self):
        """lux configs: vlastni porovnani .luxnew/.luxsave i starsich .pacnew/.pacsave (bez pacdiff);
        s -y se nic nemeni."""
        etc = os.path.join(self.tmp, "etc")
        os.makedirs(etc)
        for name, text in (("a.conf", "old\n"), ("a.conf.pacnew", "new\n"), ("b.conf.pacsave", "saved\n"),
                           ("c.conf", "old c\n"), ("c.conf.luxnew", "new c\n"), ("d.conf.luxsave", "saved d\n")):
            with open(os.path.join(etc, name), "w") as f:
                f.write(text)
        env = {"LUX_CONFIGS_ROOT": etc}
        rc, out = self.lux("-y", "configs", env=env, prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("a.conf", out)
        self.assertIn("-old", out)                   # rozdil
        self.assertIn("+new", out)
        self.assertIn("b.conf.pacsave", out)
        self.assertIn("+new c", out)
        self.assertIn("d.conf.luxsave", out)
        self.assertNotIn("d.conf.luxsave.luxsave", out)
        self.assertEqual(sorted(os.listdir(etc)), ["a.conf", "a.conf.pacnew", "b.conf.pacsave",
                                                   "c.conf", "c.conf.luxnew", "d.conf.luxsave"])
        for name in os.listdir(etc):
            os.unlink(os.path.join(etc, name))
        rc, out = self.lux("configs", env=env, prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("No pending config files", out)
        self.assertEqual(self.calls("sudo"), [])

    def deb(self, name="example"):
        sys.path.insert(0, HERE)
        import test_lux_deb
        path = os.path.join(self.tmp, name + "_1.0_amd64.deb")
        test_lux_deb.make_deb(path, [("./opt/Example/run", "file", test_lux_deb.elf(["libasound.so.2"]), 0o755),
                                     ("./usr/share/applications/example.desktop", "file", test_lux_deb.DESKTOP, 0o644)],
                              pkg=name, ver="1.0-2", postinst=None)
        return path

    def deb_env(self):
        return {"LUX_DEB": os.path.join(os.path.dirname(LUX), "lux_deb.py")}

    def test_install_deb_converts_then_installs_file(self):
        rc, out = self.lux("-y", "install", self.deb(), env=self.deb_env())
        self.assertEqual(rc, 0, out)
        installs = [c for c in self.calls("lux_alpm.py") if " install " in f" {c} "]
        self.assertEqual(len(installs), 1, self.calls("lux_alpm.py"))
        self.assertRegex(installs[0], r"install --needed -- .*/cache/lux-deb\.\w+/example-deb-1\.0_2-1-x86_64\.pkg\.tar\.zst$")
        self.assertIn("not checked by LuxOS", out)
        # pripraveny balik smazan
        self.assertEqual([n for n in os.listdir(os.path.join(self.tmp, "cache")) if n.startswith("lux-deb.")], [])

    def test_install_deb_refused_for_luxai_and_damaged(self):
        rc, out = self.lux("-y", "install", self.deb(), env=dict(self.deb_env(), LUXAI_AGENT="1"))
        self.assertNotEqual(rc, 0)
        self.assertIn("LuxAI does not install downloaded .deb packages", out)
        bad = os.path.join(self.tmp, "bad.deb")
        with open(bad, "wb") as f:
            f.write(b"!<arch>\nbroken")
        rc, out = self.lux("-y", "install", bad, env=self.deb_env())
        self.assertNotEqual(rc, 0)
        self.assertIn(".deb package", out)
        self.assertEqual([c for c in self.calls("lux_alpm.py") if " install " in f" {c} "], [])
        self.assertEqual([n for n in os.listdir(os.path.join(self.tmp, "cache")) if n.startswith("lux-deb.")], [])

    def test_install_not_found_installs_nothing(self):
        rc, out = self.lux("install", "htop", "nope")
        self.assertEqual(rc, 1)
        self.assertIn("Package 'nope' not found", out)
        self.assertEqual(self.backend(), ["resolve -- htop nope"])

    def test_yes_and_verbose_passed(self):
        rc, out = self.lux("-y", "--verbose", "upgrade")
        self.assertEqual(rc, 0, out)
        line = [x for x in self.calls("lux_alpm.py") if "update" in x][0]
        self.assertIn(" -y ", " " + line + " ")
        self.assertIn("--verbose", line)
        self.assertTrue(line.endswith("update"))

    def test_commands_map_to_backend(self):
        for args, want in ((("remove", "htop"), "remove -- htop"),
                           (("remove", "-n", "htop"), "remove --nosave -- htop"),
                           (("--nosave", "remove", "htop"), "remove --nosave -- htop"),
                           (("reinstall", "htop"), "reinstall -- htop"),
                           (("autoremove",), "autoremove"),
                           (("list", "--upgradable"), "list --upgradable"),
                           (("list",), "list --installed"),
                           (("list", "fire"), "list --installed -- fire"),
                           (("files", "htop"), "files -- htop"),
                           (("owns", "/usr/bin/htop"), "owns -- /usr/bin/htop"),
                           (("owner", "/usr/bin/htop"), "owns -- /usr/bin/htop"),
                           (("search", "vim"), "search -- vim"),
                           (("info", "htop"), "info -- htop")):
            os.unlink(os.path.join(self.log, "lux_alpm.py.log")) if self.calls("lux_alpm.py") else None
            rc, out = self.lux(*args)
            self.assertIn(want, self.backend(), (args, out))

    def test_datasaver_flag(self):
        os.makedirs(os.path.join(self.tmp, "cfg", "luxos"))
        open(os.path.join(self.tmp, "cfg", "luxos", "datasaver"), "w").close()
        self.lux("install", "htop")
        self.assertTrue(any("--datasaver" in x for x in self.calls("lux_alpm.py") if "install" in x))

    def test_no_color_and_lang(self):
        self.lux("search", "vim", env={"LANG": "cs_CZ.UTF-8", "NO_COLOR": "1"})
        line = [x for x in self.calls("lux_alpm.py") if "search" in x][0]
        self.assertIn("--color=never", line)
        self.assertIn("--lang cs_CZ.UTF-8", line)

    def test_fallback_to_engine(self):
        for env in ({"LUX_BACKEND": "engine"}, {"ALPM_AVAILABLE_RC": "3"}):
            shutil.rmtree(self.log)
            os.makedirs(self.log)
            rc, out = self.lux("-y", "install", "htop", env=env)
            self.assertEqual(rc, 0, out)
            self.assertIn("-S --needed --noconfirm htop", self.calls("lux-engine"))
            self.assertEqual(self.backend(), [])
            rc, out = self.lux("-y", "remove", "htop", env=env)
            self.assertIn("-Rs --noconfirm htop", self.calls("lux-engine"))
            rc, out = self.lux("-y", "remove", "-n", "htop", env=env)
            self.assertIn("-Rns --noconfirm htop", self.calls("lux-engine"))
            rc, out = self.lux("-y", "autoremove", env=env)
            self.assertIn("-Rns --noconfirm orphan-lib", self.calls("lux-engine"))
            rc, out = self.lux("-y", "reinstall", "htop", env=env)
            self.assertIn("-S --noconfirm htop", self.calls("lux-engine"))
            rc, out = self.lux("list", "--upgradable", env=env)
            self.assertIn("-Qu", self.calls("lux-engine"))

    def test_fallback_uses_engine_tool(self):
        """Zalozni cesta vola nastroj jadra z LUX_ENGINE (v LuxOS /usr/lib/lux/alpm/bin/lux-engine)."""
        alpm = os.path.join(self.tmp, "alpm")
        os.makedirs(alpm)
        real = os.path.join(alpm, "lux-engine")
        with open(real, "w") as f:
            f.write(STUB)
        os.chmod(real, 0o755)
        env = {"LUX_BACKEND": "engine", "LUX_ENGINE": real}
        for args in (("-y", "install", "htop"), ("-y", "remove", "htop"), ("-y", "autoremove"),
                     ("-y", "reinstall", "htop"), ("list", "--upgradable"), ("list",), ("files", "htop"),
                     ("owns", "/usr/bin/htop"), ("info", "htop"), ("search", "htop"), ("doctor",)):
            self.lux(*args, env=env)
        real_calls = self.calls("alpm-lux-engine")
        for want in ("-S --needed --noconfirm htop", "-Rs --noconfirm htop", "-Rns --noconfirm orphan-lib",
                     "-S --noconfirm htop", "-Qu", "-Q", "-Qlq -- htop", "-Qo -- /usr/bin/htop"):
            self.assertIn(want, real_calls)
        self.assertTrue(any(x.startswith("-Ss") for x in real_calls), real_calls)
        self.assertEqual(self.calls("lux-engine"), [])

    def test_doctor_no_all_good_after_warnings(self):
        """lux doctor: po upozorneni (nepotrebny balik) uz ne "Everything looks good" (regrese audit 1.0.2)."""
        alpm = os.path.join(self.tmp, "alpm-doc")
        os.makedirs(alpm)
        real = os.path.join(alpm, "lux-engine")
        with open(real, "w") as f:
            f.write(STUB)
        os.chmod(real, 0o755)
        rc, out = self.lux("doctor", env={"LUX_BACKEND": "engine", "LUX_ENGINE": real})
        self.assertIn("unneeded package", out)
        self.assertNotIn("Everything looks good", out)
        if rc == 0:
            self.assertIn("No serious problems - see the notes above", out)

    def test_luxos_090_engine_before_replacement(self):
        """LuxOS 0.9.0 (luxos-pacman): jen alpm/pacman a bez lux-config - lux funguje, lux update jadro vymeni."""
        alpm = os.path.join(self.tmp, "old-alpm")
        os.makedirs(alpm)
        with open(os.path.join(alpm, "pacman"), "w") as f:
            f.write(STUB)
        os.chmod(os.path.join(alpm, "pacman"), 0o755)
        rc, out = self.lux("-y", "install", "htop", env={"LUX_BACKEND": "engine", "LUX_ENGINE_BIN": alpm,
                                                         "LUX_CONFIG": "/nonexistent"})
        self.assertEqual(rc, 0, out)
        self.assertIn("-S --needed --noconfirm htop", self.calls("pacman"))

    def test_history(self):
        rc, out = self.lux("history")
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("upgraded", lines[1])
        self.assertIn("firefox", lines[1])
        self.assertIn("2026-10-21 11:00", lines[1])
        rc, out = self.lux("history", "htop")
        self.assertEqual(len(out.splitlines()), 1)
        rc, out = self.lux("history", "1")
        self.assertIn("vlc", out)
        self.assertEqual(len(out.splitlines()), 1)

    # -- snimky systemu (luxos-care) --
    SNAPS = ('[{"name": "2026-10-25_10-00-00", "label": "LuxOS (before update of 2026-10-25 10:00)"},'
             ' {"name": "2026-10-26_14-03-12", "label": "LuxOS (before update of 2026-10-26 14:03)"}]')

    def care_stub(self, cmdline="quiet splash"):
        care = os.path.join(self.bin, "luxos-care")
        with open(care, "w") as f:
            f.write('#!/bin/bash\nprintf "%s\\n" "$*" >>"$LOG/luxos-care.log"\n'
                    '[[ $1 == snapshots && $2 == --json ]] && printf "%s" "$SNAPS"\nexit 0\n')
        os.chmod(care, 0o755)
        os.unlink(os.path.join(self.bin, "jq"))           # skutecny jq
        cl = os.path.join(self.tmp, "cmdline")
        with open(cl, "w") as f:
            f.write(cmdline + "\n")
        return {"LUX_CARE": care, "LUX_CMDLINE": cl, "SNAPS": self.SNAPS, "NO_COLOR": "1"}

    def lux_input(self, text, *args, env=None):
        r = subprocess.run(["bash", LUX] + list(args), env=dict(self.env, **(env or {})), input=text,
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    @unittest.skipUnless(shutil.which("jq"), "jq")
    def test_snapshots_and_snapshot(self):
        env = self.care_stub()
        rc, out = self.lux("snapshots", env=env)
        self.assertEqual(rc, 0, out)
        rc, out = self.lux("snapshot", env=env)
        self.assertEqual(self.calls("luxos-care"), ["snapshots", "snapshot"])

    @unittest.skipUnless(shutil.which("jq"), "jq")
    def test_rollback_choose_and_confirm(self):
        env = self.care_stub()
        rc, out = self.lux_input("1\ny\n", "rollback", env=env)
        self.assertEqual(rc, 0, out)
        self.assertLess(out.index("2026-10-26 14:03"), out.index("2026-10-25 10:00"))     # nejnovejsi prvni
        self.assertEqual(self.calls("luxos-care"), ["snapshots --json", "rollback 2026-10-26_14-03-12 --yes"])

    @unittest.skipUnless(shutil.which("jq"), "jq")
    def test_rollback_localized_names(self):
        env = self.care_stub()
        env["SNAPS"] = ('[{"name": "2026-10-26_14-03-12", "label": "LuxOS (before update of 2026-10-26 14:03)",'
                        ' "label_local": "LuxOS (před aktualizací 2026-10-26 14:03)"}]')
        rc, out = self.lux_input("1\nn\n", "rollback", env=env)
        self.assertIn("LuxOS (před aktualizací 2026-10-26 14:03)", out)
        self.assertNotIn("before update", out)

    @unittest.skipUnless(shutil.which("jq"), "jq")
    def test_rollback_default_no(self):
        env = self.care_stub()
        rc, out = self.lux_input("2\n\n", "rollback", env=env)
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.calls("luxos-care"), ["snapshots --json"])
        rc, out = self.lux_input("", "rollback", "2020-01-01_00-00-00", env=env)
        self.assertIn("No such snapshot", out)

    @unittest.skipUnless(shutil.which("jq"), "jq")
    def test_rollback_booted_snapshot(self):
        env = self.care_stub("rw luxos.snapshot=2026-10-25_10-00-00 systemd.volatile=overlay")
        rc, out = self.lux("-y", "rollback", env=env)
        self.assertEqual(rc, 0, out)
        self.assertIn("running from a snapshot", out)
        self.assertEqual(self.calls("luxos-care")[-1], "rollback 2026-10-25_10-00-00 --yes")

    def test_rollback_without_care(self):
        rc, out = self.lux("rollback", env={"LUX_CARE": "/nonexistent"})
        self.assertNotEqual(rc, 0)
        self.assertIn("LuxOS Care", out)

    @unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-r", "true"]).returncode == 0,
                         "unshare -r neni k dispozici")
    def test_fix_removes_stale_lock_and_refreshes_keys(self):
        lock = os.path.join(self.db, "db.lck")
        open(lock, "w").close()
        open(os.path.join(self.db, "cache", "x.pkg.tar.zst.part"), "w").close()
        rc, out = self.lux("-y", "__fix", prefix=("unshare", "-r"))
        self.assertEqual(rc, 1, out)                 # lux-engine-key (zastupny) selze -> srozumitelna chyba
        self.assertIn("Could not load the signing keys", out)
        self.assertFalse(os.path.exists(lock))
        self.assertFalse(os.path.exists(os.path.join(self.db, "cache", "x.pkg.tar.zst.part")))
        # s fungujicim lux-engine-key: klice se obnovi pres backend
        with open(os.path.join(self.bin, "lux-engine-key"), "w") as f:
            f.write("#!/bin/bash\nprintf '%s\\n' \"$*\" >>\"$LOG/lux-engine-key.log\"\n")
        rc, out = self.lux("-y", "__fix", prefix=("unshare", "-r"))
        self.assertEqual(rc, 0, out)
        self.assertIn("--populate", self.calls("lux-engine-key"))
        # obnovene seznamy baliku jen s aktualizaci celeho systemu (update = klice napred + sysupgrade),
        # nikdy jen klice (-Sy bez -u: pozdejsi lux install by byl castecnou aktualizaci)
        self.assertIn("update", self.backend())
        self.assertNotIn("install --refresh --needed -- archlinux-keyring", self.backend())
        self.assertIn("Package manager repaired", out)

    def test_fix_needs_root_and_keeps_live_lock(self):
        rc, out = self.lux("__fix")
        self.assertEqual(rc, 1)
        # bezici spravce baliku: zamek zustane
        lock = os.path.join(self.db, "db.lck")
        open(lock, "w").close()
        # proces se jmenem "lux-engine" (prctl PR_SET_NAME) = bezici spravce baliku: zamek zustane
        fake = subprocess.Popen(["python3", "-c", "import time, ctypes; "
                                 "ctypes.CDLL(None).prctl(15, b'lux-engine', 0, 0, 0); time.sleep(10)"])
        try:
            time.sleep(0.3)
            rc, out = self.lux("-y", "__fix", prefix=("unshare", "-r"))
            self.assertIn("Another package manager is running (lux-engine)", out)
            self.assertTrue(os.path.exists(lock))
        finally:
            fake.kill()
            fake.wait()

    def test_doctor_first_issue_not_also_ok(self):
        """lux doctor: prvni problem (issues 0 -> 1) nesmi vypsat zaroven "OK" ((issues++) vracel 1)."""
        for name, body in (("find", '[[ " $* " == *" /etc "* ]] && { echo /etc/x.luxnew; exit 0; }\n'
                                    'exec /usr/bin/find "$@"\n'),
                           ("systemctl", "exit 0\n")):
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write("#!/bin/bash\n" + body)
            os.chmod(p, 0o755)
        rc, out = self.lux("doctor")
        self.assertIn("config file(s) to merge", out)
        self.assertNotIn("No pending config files", out)
        self.assertEqual(rc, 1)


class CommunityInStore(CLIBase):
    """Alt-C in the terminal store searches the AUR and Flathub for the typed text."""
    FZF = """#!/bin/bash
n=$(($(cat "$LOG/count" 2>/dev/null) + 1))
echo $n >"$LOG/count"
cat >"$LOG/rows$n"
cat "$LOG/answer$n" 2>/dev/null || exit 130
[[ $(wc -l <"$LOG/answer$n") -gt 2 ]]
"""
    COMMUNITY = """#!/bin/bash
echo "$*" >>"$LOG/community.log"
case $1 in
  aur-search) printf 'claude-code\\t2.1-1\\tCoding tool\\n' ;;
  flathub-search) printf 'org.example.App\\tExample\\tAn app\\ticon\\n' ;;
esac
"""

    def setUp(self):
        super().setUp()
        for name, text in (("fzf", self.FZF), ("community", self.COMMUNITY)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        sync = os.path.join(self.tmp, "sync")
        os.makedirs(sync)
        open(os.path.join(sync, "core.db"), "w").close()
        self.env.update(LUX_COMMUNITY=os.path.join(self.bin, "community"), LUX_SYNC_DIR=sync,
                        FAKE_COMMUNITY="1")

    def store(self, *answers):
        """Runs the store; every answer is what fzf prints: the typed text, the key, the selected rows."""
        for number, answer in enumerate(answers, 1):
            with open(os.path.join(self.log, f"answer{number}"), "w") as f:
                f.write(answer)
        code, out = self.lux("tui")
        self.assertEqual(code, 0, out)
        return out

    def rows(self, number):
        with open(os.path.join(self.log, f"rows{number}")) as f:
            return [line.split("\t")[1:] for line in f.read().splitlines()]

    def test_search_without_a_match_in_repositories(self):
        self.store("claude code\nalt-c\n")
        self.assertEqual(self.calls("community"), ["aur-search -- claude code", "flathub-search -- claude code"])
        self.assertEqual(self.rows(2), [["claude-code", "Coding tool"], ["org.example.App", "An app"]])

    def test_failed_installation_keeps_the_store_open(self):
        out = self.store("claude\nalt-c\n", "\nenter\nshown\tclaude-code\tCoding tool\n")
        self.assertIn("'claude-code' not found", out)       # the stub of the AUR knows no package
        self.assertFalse([c for c in self.backend() if c.startswith("resolve")])   # the AUR only
        self.assertEqual(len(self.rows(3)), 2)

    def test_enter_without_a_match_keeps_the_store_open(self):
        self.store("nothing\nenter\n")
        self.assertTrue(os.path.exists(os.path.join(self.log, "rows2")))


class CommunityUpdate(unittest.TestCase):
    """lux update: nova verze balicku z komunity v systemu se potvrzuje vzdy, i s -y."""
    def run_review(self, update, yes, answer, verdict="safe"):
        src = open(LUX).read()
        funcs = ""
        for name in ("ask", "system_needs_tty", "review_allows"):
            start = src.index("\n%s() {" % name) + 1
            funcs += src[start:src.index("\n}\n", start) + 3]
        snippet = ('T() { local f=$1; shift; printf "$f" "$@"; }; warn() { echo "W: $*"; }; B= R=\n' + funcs +
                   "YES=%d COMMUNITY_TARGET=system COMMUNITY_UPDATE=%d REVIEW_VERDICT=%s\n"
                   "review_allows pkg && echo RESULT=yes || echo RESULT=no\n" % (yes, update, verdict))
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
            f.write(snippet)
        try:
            # skutecny terminal (system_needs_tty), odpoved na otazku na jeho vstupu
            r = subprocess.run(["script", "-qec", "bash " + f.name, "/dev/null"], input=answer + "\n",
                               capture_output=True, text=True, timeout=30)
        finally:
            os.unlink(f.name)
        return r.stdout

    def test_update_with_yes_still_asks(self):
        out = self.run_review(update=1, yes=1, answer="n")
        self.assertIn("Build and install pkg?", out)
        self.assertIn("RESULT=no", out)
        self.assertIn("RESULT=yes", self.run_review(update=1, yes=1, answer="y"))

    def test_unreviewed_update_asks_instead_of_refusing(self):
        self.assertIn("RESULT=yes", self.run_review(update=1, yes=1, answer="y", verdict="unreviewed"))

    def test_plain_install_with_yes_unchanged(self):
        out = self.run_review(update=0, yes=1, answer="n")
        self.assertNotIn("Build and install pkg?", out)
        self.assertIn("RESULT=yes", out)

    def test_dangerous_never_into_system(self):
        self.assertIn("RESULT=no", self.run_review(update=1, yes=0, answer="y", verdict="dangerous"))


class UpdateCommunity(unittest.TestCase):
    """lux update: balicky z komunity v systemu i v sandboxu; balicky LuxOS se v AUR nehledaji."""
    def run_update(self, foreign, sandbox, aur, extra=""):
        src = open(LUX).read()
        funcs = ""
        for name in ("aur_outdated", "cmd_update"):
            start = src.index("\n%s() {" % name) + 1
            funcs += src[start:src.index("\n}\n", start) + 3]
        d = tempfile.mkdtemp(prefix="lux-upd-test-")
        self.addCleanup(shutil.rmtree, d, True)
        for name, out in (("engine", foreign), ("sandbox", sandbox)):
            with open(os.path.join(d, name + ".txt"), "w") as f:
                f.write(out)
            with open(os.path.join(d, name), "w") as f:
                f.write("#!/bin/sh\nexec cat %s.txt\n" % os.path.join(d, name))
            os.chmod(os.path.join(d, name), 0o755)
        aur_json = "[" + ",".join('{"Name":"%s","Version":"%s"}' % kv for kv in aur.items()) + "]"
        snippet = ('T() { local f=$1; shift; printf "$f" "$@"; }; say() { echo "S: $*"; }; warn() { echo "W: $*"; }\n'
                   'ok() { echo "OK: $*"; }; alpm_ok() { return 0; }; alpm_root() { return 0; }; lp_updates() { :; }\n'
                   "aur_info() { echo AURQ \"$@\" >&2; echo '%s'; }\n"
                   'aur_install() { echo "INSTALL $COMMUNITY_TARGET $*"; }\n'
                   "B= R= D= G= AUR=1 ONLY= FLATPAK=0 LUX_ENGINE=%s/engine LUX_SANDBOX=%s/sandbox\n%s"
                   "%s\ncmd_update\n" % (aur_json, d, d, funcs, extra))
        r = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, timeout=60)
        return r.stdout, r.stderr

    def test_sandbox_packages_get_updates(self):
        out, err = self.run_update("", "pi-agent-bin 1.0-1\nnodejs 22.0-1\n", {"pi-agent-bin": "1.1-1"})
        self.assertIn("INSTALL sandbox pi-agent-bin", out)
        self.assertNotIn("nodejs", out.split("INSTALL")[-1])

    def test_luxos_packages_not_looked_up_in_aur(self):
        out, err = self.run_update("luxos-mail 1.0.0-15\nlux-foo 1-1\nyay 12-1\n", "",
                                   {"luxos-mail": "99-1", "yay": "13-1"})
        self.assertIn("INSTALL system yay", out)
        self.assertNotIn("luxos-mail", out + err)

    def test_lux_apps_installed_from_fresh_index(self):
        # root ma vlastni kopii seznamu .lux; musi nainstalovat verzi, kterou lux update prave vypsal
        out, err = self.run_update("", "", {}, extra='lp_updates() { echo "notes 1.0 1.1"; }\n'
                                   'as_root() { echo "ROOT $*"; }; LUX_SELF=lux')
        self.assertIn("ROOT /usr/bin/env LUX_REFRESH=1 lux __lux-install notes", out)


class FlathubProgress(unittest.TestCase):
    """The Store sets LUX_PROGRESS=1: lux turns the flatpak progress into "@@PROGRESS download <percent>".
    The fake flatpak prints what flatpak 1.18 prints without a terminal (two refs, Portuguese words)."""
    FLATPAK = ("#!/bin/bash\n"
               "[[ $1 == remote-list ]] && { echo flathub; exit 0; }\n"
               "echo \"$*\" >> \"$LOG\"\n"
               "[[ $* == *--noninteractive* ]] && { echo 'Installing…'; exit 0; }\n"
               "printf 'Proceed with these changes? [Y/n]: y\\n\\n'\n"
               "printf 'A instalar 1/2… ░░░  0%%  0 bytes/s\\n'\n"
               "printf 'A instalar 1/2… ██░ 50%%  5.6 MB/s  00:02\\n'\n"
               "printf 'A instalar 1/2… ███ 100%%  5.6 MB/s\\n'\n"
               "printf 'A instalar 2/2… █░░ 10%%  5.6 MB/s\\n'\n"
               "printf 'A instalar 2/2… ███ 100%%  5.6 MB/s\\n'\n"
               "echo 'Installation complete.'\n"
               "exit ${FLATPAK_RC:-0}\n")

    def install(self, env):
        tmp = tempfile.mkdtemp(prefix="lux-flathub-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "flatpak"), "w") as f:
            f.write(self.FLATPAK)
        os.chmod(os.path.join(tmp, "flatpak"), 0o755)
        with open(LUX) as f:
            src = f.read()
        funcs = ""
        for name in ("flathub_install", "flatpak_progress"):
            start = src.index("\n%s() {" % name) + 1
            funcs += src[start:src.index("\n}\n", start) + 3]
        snippet = ('set -o pipefail; T() { local f=$1; shift; printf "$f" "$@"; }; say() { :; }; ask() { :; }\n'
                   'die() { echo "DIE $*"; exit 1; }; need_flatpak() { :; }; flatpak_menu_sync() { echo SYNC; }\n'
                   'LUX_COMMUNITY=false\n' + funcs + 'flathub_install org.example.App; echo "RC=$?"\n')
        log = os.path.join(tmp, "log")
        r = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, PATH=tmp + ":/usr/bin:/bin", LOG=log, **env))
        with open(log) as f:
            return r.stdout, f.read().splitlines()

    def test_store_gets_percent_of_whole_install(self):
        out, calls = self.install({"LUX_PROGRESS": "1"})
        percents = [line.split()[-1] for line in out.splitlines() if line.startswith("@@PROGRESS download ")]
        self.assertEqual(percents, ["0", "25", "50", "55", "100"])
        self.assertNotIn("A instalar", out)
        self.assertIn("Installation complete.", out)
        self.assertIn("SYNC", out)
        self.assertEqual(calls[-1], "install -y flathub org.example.App")

    def test_failed_flatpak_fails_install(self):
        out, _calls = self.install({"LUX_PROGRESS": "1", "FLATPAK_RC": "1"})
        self.assertNotIn("SYNC", out)
        self.assertNotIn("RC=0", out)

    def test_terminal_keeps_noninteractive(self):
        out, calls = self.install({})
        self.assertEqual(calls[-1], "install -y --noninteractive flathub org.example.App")
        self.assertNotIn("@@PROGRESS", out)


class AurDiffBase(unittest.TestCase):
    """Rozdil skriptu u aktualizace: proti naposledy sestavene verzi, ne proti poslednimu stazeni."""
    def test_declined_update_stays_in_next_diff(self):
        src = open(LUX).read()
        start = src.index("\naur_fetch() {") + 1
        func = src[start:src.index("\n}\n", start) + 3]
        d = tempfile.mkdtemp(prefix="lux-aurdiff-")
        self.addCleanup(shutil.rmtree, d, True)
        up = os.path.join(d, "srv", "tool.git")
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=master"]

        def commit(text):
            with open(os.path.join(up, "PKGBUILD"), "w") as f:
                f.write(text)
            subprocess.run(g + ["-C", up, "add", "PKGBUILD"], check=True, capture_output=True)
            subprocess.run(g + ["-C", up, "commit", "-qm", text], check=True, capture_output=True)
            return subprocess.run(["git", "-C", up, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        os.makedirs(up)
        subprocess.run(g + ["init", "-q", up], check=True)
        v1 = commit("pkgver=1\n")
        snippet = ('T() { printf "$1"; }; die() { echo "DIE $*"; exit 1; }\n' + func +
                   'LUX_CACHE=%s/cache LUX_AUR_GIT=%s/srv\naur_fetch tool; echo "PREV=$AUR_PREV_HEAD"\n' % (d, d))

        def fetch(build=False):
            body = snippet + ('git -C "$AUR_GIT" update-ref refs/lux/built HEAD\n' if build else "")
            r = subprocess.run(["bash", "-c", body], capture_output=True, text=True, timeout=60)
            self.assertNotIn("DIE", r.stdout, r.stderr)
            return r.stdout.split("PREV=")[1].strip()
        fetch(build=True)                       # instalace v1
        commit("pkgver=2\n")
        self.assertEqual(fetch(), v1)           # aktualizace na v2 odmitnuta (nesestaveno)
        commit("pkgver=3\n")
        self.assertEqual(fetch(), v1)           # dalsi rozdil zase od v1, v2 se neschova



class TestRemoveSystemFileNote(unittest.TestCase):
    """lux remove: balik porad v /etc/luxos/system.lsl -> upozorneni (hlaseni 2026-12-12: Thunderbird
    odebrany rucne, lux system diff ho chtel vratit)."""

    def note(self, lsl, removed, still_installed=()):
        src = open(LUX).read()
        start = src.index("\nsystem_file_note() {") + 1
        func = src[start:src.index("\n}\n", start) + 3]
        d = tempfile.mkdtemp(prefix="lux-note-test-")
        self.addCleanup(shutil.rmtree, d, True)
        conf = os.path.join(d, "system.lsl")
        with open(conf, "w") as f:
            f.write(lsl)
        engine = os.path.join(d, "engine")
        with open(engine, "w") as f:
            f.write("#!/bin/sh\ncase \" %s \" in *\" $3 \"*) exit 0;; esac\nexit 1\n" % " ".join(still_installed))
        os.chmod(engine, 0o755)
        snippet = ('T() { local f=$1; shift; printf "$f" "$@"; }; warn() { echo "W: $*"; }\n'
                   "B= R= LUX_ENGINE=%s LUX_SYSTEM_FILE=%s\n%s\nsystem_file_note \"$@\"\n" % (engine, conf, func))
        r = subprocess.run(["bash", "-c", snippet, "_", *removed], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    LSL = ('{\n  "packages": [\n    "firefox",\n    "thunderbird",\n    "thunderbird-i18n-pt-br",\n  ],\n'
           '  # "mail": "evolution"\n}\n')

    def test_listed_package_warns(self):
        out = self.note(self.LSL, ["thunderbird", "thunderbird-i18n-pt-br"])
        self.assertIn("W: thunderbird thunderbird-i18n-pt-br is still listed in", out)
        self.assertIn("lux system edit", out)

    def test_unlisted_commented_or_prefix_is_quiet(self):
        self.assertEqual(self.note(self.LSL, ["htop"]), "")
        self.assertEqual(self.note(self.LSL, ["evolution"]), "")      # jen v komentari
        self.assertEqual(self.note(self.LSL, ["thunder"]), "")        # jen cast jmena

    def test_not_removed_or_no_file_is_quiet(self):
        self.assertEqual(self.note(self.LSL, ["thunderbird"], still_installed=["thunderbird"]), "")
        src = open(LUX).read()
        self.assertIn('[[ -r $LUX_SYSTEM_FILE ]] || return 0', src)


class TestDoctorLogNoise(unittest.TestCase):
    def test_known_firmware_noise_not_counted(self):
        """Hlaseni 2026-12-12 (Celeron N4020): 5 hlasek BIOSu/ovladacu = "! 5 error messages"; ted 0, jina chyba se pocita."""
        src = open(LUX).read()
        line = next(l for l in src.splitlines() if l.startswith("DOCTOR_LOG_NOISE="))
        log = ("x86/cpu: SGX disabled or unsupported by BIOS.\nvirt/tdx: TDX not supported by the host platform\n"
               "i915 0000:00:02.0: [drm] *ERROR* conflict detected with stolen region: [mem 0x7c000000-0x7fffffff]\n"
               "wlo1: nl80211: kernel reports: multicast RX registrations are not supported\n"
               "gkr-pam: couldn't unlock the login keyring.\n")
        run = lambda text: subprocess.run(["bash", "-c", line + '\nprintf %s "$1" | grep -cvE "$DOCTOR_LOG_NOISE"', "_", text],
                                          capture_output=True, text=True).stdout.strip()
        self.assertEqual(run(log), "0")
        self.assertEqual(run(log + "ext4-fs error (device sda2): bad block\n"), "1")

if __name__ == "__main__":
    unittest.main()
