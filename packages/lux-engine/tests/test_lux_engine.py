"""Testy baliku lux-engine (jadro lux: libalpm a nastroje z pacmanu Arch Linuxu, bez prikazu pacman).

    python3 -m unittest discover -s packages/lux-engine/tests -v

Bez rootu, bez site a bez sestaveni pacmanu: package() bezi nad napodobeninou vystupu
"meson install" (stejne cesty jako skutecny balik pacman v Archu).
"""
import configparser
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.normpath(os.path.join(HERE, ".."))
ROOT = os.path.normpath(os.path.join(PKG, "..", ".."))
ENGINE_BIN = "/usr/lib/lux/alpm/bin"
TOOLS = ("pacman", "pacman-key", "pacman-conf", "pacman-db-upgrade")
ENGINE_TOOLS = ("lux-engine", "lux-engine-key", "lux-engine-conf", "lux-engine-db-upgrade")
OTHER_BIN = ("makepkg", "makepkg-template", "repo-add", "repo-elephant", "repo-remove", "testpkg", "vercmp")
MAN8 = ("makepkg", "pacman", "pacman-conf", "pacman-db-upgrade", "pacman-key", "repo-add", "repo-remove",
        "testpkg", "vercmp")
MAN5 = ("BUILDINFO", "PKGBUILD", "alpm-hooks", "makepkg.conf", "pacman-hooks", "pacman.conf")

# Konec bash doplnovani pacmanu z Archu (completions/pacman; makepkg a pacman-key jsou odkazy na nej)
BASH_COMPLETION = """_pacman() { :; }
_makepkg() { :; }
_pacman_key() { :; }
complete -F _pacman pacman
complete -F _makepkg makepkg
complete -F _pacman_key -o default pacman-key

# ex:et ts=2 sw=2 ft=sh
"""
ZSH_COMPLETION = """#compdef pacman pacman.static=pacman pacman-conf pacman-key makepkg

# copy this file to /usr/share/zsh/site-functions/_pacman
_makepkg() { : }
_pacman_comp "$@"
"""


# Radky meson.build z pacmanu 7.1.0 (meson.build radky 72-77 a smycka mkdir), ktere LuxOS meni
MESON_SNIPPET = """conf.set_quoted('SYSHOOKDIR', join_paths(DATAROOTDIR, 'libalpm/hooks/'))
conf.set_quoted('CONFFILE', join_paths(SYSCONFDIR, 'pacman.conf'))
conf.set_quoted('DBPATH', join_paths(LOCALSTATEDIR, 'lib/pacman/'))
conf.set_quoted('GPGDIR', join_paths(SYSCONFDIR, 'pacman.d/gnupg/'))
conf.set_quoted('LOGFILE', join_paths(LOCALSTATEDIR, 'log/pacman.log'))
conf.set_quoted('CACHEDIR', join_paths(LOCALSTATEDIR, 'cache/pacman/pkg/'))
conf.set_quoted('HOOKDIR', join_paths(SYSCONFDIR, 'pacman.d/hooks/'))
configure_file(
  input : 'etc/pacman.conf.in',
  output : 'pacman.conf',
  configuration : substs,
  install_dir : SYSCONFDIR)
foreach path : [
	join_paths(LOCALSTATEDIR, 'lib/pacman/'),
	join_paths(LOCALSTATEDIR, 'cache/pacman/pkg/'),
	join_paths(DATAROOTDIR, 'makepkg-template/'),
	]
endforeach
  '       conf file           : @0@'.format(join_paths(SYSCONFDIR, 'pacman.conf')),
"""


def pkgbuild(expr):
    r = subprocess.run(["bash", "-c", f'set -e; cd "{PKG}"; source PKGBUILD; {expr}'],
                       capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout


class Pkgbuild(unittest.TestCase):
    def test_syntax(self):
        for f in ("PKGBUILD", "makepkg-lux-engine.conf", "lux-engine-keyrings", "lux-engine-wrapper",
                  "lux-engine-wkd-sync"):
            r = subprocess.run(["bash", "-n", os.path.join(PKG, f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, (f, r.stderr))

    def test_metadata(self):
        out = pkgbuild('echo "$pkgname|$pkgver|$pkgrel|${provides[*]}|${conflicts[*]}|${replaces[*]}|'
                       '${#source[@]}|${#sha256sums[@]}|${options[*]}|${backup[*]}|$pkgdesc"').strip().split("|")
        name, ver, rel, provides, conflicts, replaces, nsrc, nsum, options, backup, desc = out
        self.assertEqual(name, "lux-engine")
        self.assertEqual(provides.split(), [f"pacman={ver}", "libalpm.so", f"luxos-pacman={ver}"])
        self.assertEqual(conflicts.split(), ["pacman", "luxos-pacman"])
        self.assertEqual(replaces.split(), ["pacman", "luxos-pacman"])
        self.assertEqual(nsrc, nsum)
        self.assertIn("!debug", options)
        self.assertEqual(backup.split(), ["etc/lux/lux.conf", "etc/lux/mirrorlist", "etc/makepkg.conf",
                                          "etc/makepkg.conf.d/fortran.conf", "etc/makepkg.conf.d/rust.conf"])
        deps = pkgbuild('printf "%s\\n" "${depends[@]}"').split()
        self.assertNotIn("pacman-mirrorlist", deps)
        self.assertIn("python", deps)       # lux-config a migrace
        self.assertNotIn("pacman for", desc)
        # verze odpovida tagu Archu v hlavicce a patch level commitu
        self.assertRegex(ver, r"^\d+\.\d+\.\d+(\.r\d+\.g[0-9a-f]{7})?$")
        self.assertRegex(rel, r"^\d+(\.\d+)?$")
        commit = pkgbuild('echo "$_git_patch_level_commit"').strip()
        if ".g" in ver:
            self.assertTrue(commit.startswith(ver.rsplit(".g", 1)[1]))
        with open(os.path.join(PKG, "PKGBUILD")) as f:
            self.assertIn(f"tag {ver}-{rel.split('.')[0]}", f.read())

    def test_local_sources_match_checksums(self):
        """Soubory prevzate z Archu jsou beze zmeny (stejne soucty jako v PKGBUILDu Archu)."""
        pairs = pkgbuild('for i in "${!source[@]}"; do echo "${source[i]}|${sha256sums[i]}"; done')
        n = 0
        for line in pairs.splitlines():
            src, s = line.split("|")
            if "://" in src:
                continue
            with open(os.path.join(PKG, src), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), s, src)
            n += 1
        self.assertEqual(n, 8)      # vcetne vlastnich zaplat 0003 a 0004

    def test_pgp_keys_match_validpgpkeys(self):
        fprs = pkgbuild('printf "%s\\n" "${validpgpkeys[@]}"').split()
        self.assertEqual(sorted(f + ".asc" for f in fprs), sorted(os.listdir(os.path.join(PKG, "keys", "pgp"))))

    def test_lux_conf_is_luxos_installer_conf(self):
        """Stejny obsah jako konfigurace instalatoru: aktualizace baliku nevytvori .pacnew."""
        with open(os.path.join(PKG, "lux.conf"), "rb") as a, \
                open(os.path.join(ROOT, "packages", "luxos-installer", "files", "lux.conf"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_no_pacman_conf_in_package_sources(self):
        self.assertFalse(os.path.exists(os.path.join(PKG, "pacman.conf")))

    def test_prepare_paths(self):
        """prepare(): sed nad radky meson.build a skriptu z pacmanu 7.1 (stejne jako ve zdrojich Archu)."""
        tmp = tempfile.mkdtemp(prefix="lux-engine-prep-")
        try:
            os.makedirs(os.path.join(tmp, "pacman", "scripts"))
            with open(os.path.join(tmp, "pacman", "meson.build"), "w") as f:
                f.write(MESON_SNIPPET)
            with open(os.path.join(tmp, "pacman", "scripts", "pacman-key.sh.in"), "w") as f:
                f.write("CONFIG=${CONFIG:-@sysconfdir@/pacman.conf}\nprintf x '@sysconfdir@/pacman.d/gnupg'\n")
            with open(os.path.join(tmp, "pacman", "scripts", "pacman-db-upgrade.sh.in"), "w") as f:
                f.write("conffile=${conffile:-@sysconfdir@/pacman.conf}\n")
            # preklady hlasek se zaplatou 0003 (*.luxnew/*.luxsave)
            for d in ("lib/libalpm", "src/pacman"):
                os.makedirs(os.path.join(tmp, "pacman", d, "po"))
                for name in ("cs.po", "x.pot"):
                    with open(os.path.join(tmp, "pacman", d, "po", name), "w") as f:
                        f.write('msgid "%s installed as %s.pacnew\\n"\nmsgstr "%s jako %s.pacnew\\n"\n'
                                'msgid "%s saved as %s.pacsave\\n"\n')
            with open(os.path.join(tmp, "pacman", "lib", "libalpm", "add.c"), "w") as f:
                f.write('strcpy(filename + filename_len, ".luxnew");\n')
            for rel in ("doc/alpm-hooks.5.asciidoc", "test/pacman/pmrule.py"):
                os.makedirs(os.path.dirname(os.path.join(tmp, "pacman", rel)), exist_ok=True)
                with open(os.path.join(tmp, "pacman", rel), "w") as f:
                    f.write("'.luxnew'\n")
            script = (f'source "{PKG}/PKGBUILD"; error() {{ echo "ERROR: $*" >&2; }}; msg2() {{ :; }}; '
                      f'git() {{ :; }}; _git_patch_level_commit=; source=(); srcdir="{tmp}"; cd "{tmp}"; prepare')
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(tmp, "pacman", "meson.build")) as f:
                m = f.read()
            for want in ("'CONFFILE', '/run/lux/engine.conf'", "'lib/lux/'", "'lux/keyring/'", "'log/lux.log'",
                         "'cache/lux/pkg/'", "'lux/hooks/'"):
                self.assertIn(want, m)
            with open(os.path.join(tmp, "pacman", "src", "pacman", "po", "cs.po")) as f:
                self.assertEqual(f.read(), 'msgid "%s installed as %s.luxnew\\n"\nmsgstr "%s jako %s.luxnew\\n"\n'
                                           'msgid "%s saved as %s.luxsave\\n"\n')
            self.assertNotIn("lib/pacman", m)
            self.assertNotIn("pacman.d", m)
            with open(os.path.join(tmp, "pacman", "scripts", "pacman-key.sh.in")) as f:
                self.assertEqual(f.read(), "CONFIG=${CONFIG:-/run/lux/engine.conf}\nprintf x '/etc/lux/keyring'\n")
            # zmena v Archu (radek jinak) = chyba, ne tichy pacman
            with open(os.path.join(tmp, "pacman", "meson.build"), "w") as f:
                f.write(MESON_SNIPPET.replace("'CONFFILE', join_paths(SYSCONFDIR, 'pacman.conf')",
                                              "'CONFFILE', join_paths(SYSCONFDIR, 'pacman2.conf')"))
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            # zaplata 0003 neuplna (upstream pridal dalsi .pacnew) = chyba
            with open(os.path.join(tmp, "pacman", "meson.build"), "w") as f:
                f.write(MESON_SNIPPET)
            with open(os.path.join(tmp, "pacman", "lib", "libalpm", "add.c"), "a") as f:
                f.write('snprintf(p, n, "%s.pacnew", file);\n')
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(".pacnew/.pacsave left", r.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Package(unittest.TestCase):
    """package() nad napodobeninou vystupu meson install."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lux-engine-test-")
        src, pkgdir = os.path.join(cls.tmp, "src"), os.path.join(cls.tmp, "pkg")
        os.makedirs(os.path.join(src, "pacman"))
        for f in ("makepkg.conf", "alpm.sysusers", "fortran.conf", "rust.conf"):
            shutil.copy(os.path.join(PKG, f), src)
        fx = os.path.join(cls.tmp, "fixture")
        os.makedirs(fx)
        with open(os.path.join(fx, "bash"), "w") as f:
            f.write(BASH_COMPLETION)
        with open(os.path.join(fx, "zsh"), "w") as f:
            f.write(ZSH_COMPLETION)
        meson = f"""
meson() {{
    [[ $1 == install ]] || return 1
    local d=$DESTDIR f
    mkdir -p "$d/usr/bin" "$d/etc/makepkg.conf.d" "$d/usr/share/man/man5" "$d/usr/share/man/man8" \\
        "$d/usr/share/bash-completion/completions" "$d/usr/share/zsh/site-functions" "$d/usr/lib"
    for f in {' '.join(TOOLS + OTHER_BIN)}; do printf '#!/bin/sh\\n' >"$d/usr/bin/$f"; chmod 755 "$d/usr/bin/$f"; done
    printf 'ELF /run/lux/engine.conf /var/lib/lux/\\n' >"$d/usr/bin/pacman"
    printf 'ELF /run/lux/engine.conf\\n' >"$d/usr/bin/pacman-conf"
    printf '#!/bin/bash\\nCONFIG=${{CONFIG:-/run/lux/engine.conf}}\\nd=$(pacman-conf --config="$CONFIG" gpgdir)\\n' >"$d/usr/bin/pacman-key"
    printf '#!/bin/bash\\ndbroot=$(pacman-conf --config="$conffile" dbpath)\\n' >"$d/usr/bin/pacman-db-upgrade"
    printf '#!/bin/bash\\nPACMAN=${{PACMAN:-pacman}}\\nlockfile="$(pacman-conf DBPath)/db.lck"\\n' >"$d/usr/bin/makepkg"
    : >"$d/etc/pacman.conf"
    for f in {' '.join(MAN8)}; do : >"$d/usr/share/man/man8/$f.8"; done
    for f in {' '.join(MAN5)}; do : >"$d/usr/share/man/man5/$f.5"; done
    cp "{fx}/bash" "$d/usr/share/bash-completion/completions/pacman"
    ln -s pacman "$d/usr/share/bash-completion/completions/makepkg"
    ln -s pacman "$d/usr/share/bash-completion/completions/pacman-key"
    cp "{fx}/zsh" "$d/usr/share/zsh/site-functions/_pacman"
    printf 'ELF %%s.luxnew %%s.luxsave\n' >"$d/usr/lib/libalpm.so.16"
}}
error() {{ echo "ERROR: $*" >&2; }}
"""
        script = (f'set -e; source "{PKG}/PKGBUILD"; {meson}\n'
                  f'srcdir="{src}" pkgdir="{pkgdir}" startdir="{PKG}"; cd "$srcdir"; package')
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        cls.result = r
        cls.pkgdir = pkgdir

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def p(self, *parts):
        return os.path.join(self.pkgdir, *parts)

    def test_package_succeeds(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_no_pacman_command_in_path_dirs(self):
        for d in ("usr/bin", "usr/sbin", "usr/local/bin"):
            if os.path.isdir(self.p(d)):
                self.assertEqual([f for f in os.listdir(self.p(d)) if "pacman" in f], [], d)
        for f in OTHER_BIN:
            self.assertTrue(os.access(self.p("usr/bin", f), os.X_OK), f)

    def test_engine_tools_renamed(self):
        with open(os.path.join(PKG, "lux-engine-wrapper"), "rb") as f:
            wrapper = f.read()
        for t in ENGINE_TOOLS:
            self.assertTrue(os.access(self.p(ENGINE_BIN.lstrip("/"), t), os.X_OK), t)
            with open(self.p(ENGINE_BIN.lstrip("/"), t), "rb") as f:
                self.assertEqual(f.read(), wrapper, t)          # spousteci skript
            self.assertTrue(os.access(self.p("usr/lib/lux/alpm/libexec", t), os.X_OK), t)
        # zadny soubor pacman* v jadre lux (ani odkaz z LuxOS 0.9 - docasne ho vytvori jen migrace)
        for d, _dirs, files in os.walk(self.p("usr/lib/lux")):
            for f in files + _dirs:
                self.assertNotIn("pacman", f, os.path.join(d, f))
        self.assertFalse(os.path.lexists(self.p("usr/lib/lux/alpm/pacman")))

    def test_internal_tool_names(self):
        with open(self.p("usr/bin/makepkg")) as f:
            mk = f.read()
        self.assertIn("PACMAN=${PACMAN:-lux-engine}\n", mk)
        self.assertIn("$(lux-engine-conf DBPath)", mk)
        for t in ("lux-engine-key", "lux-engine-db-upgrade"):
            with open(self.p("usr/lib/lux/alpm/libexec", t)) as f:
                text = f.read()
            self.assertIn("lux-engine-conf --config", text)
            self.assertNotIn("pacman-conf", text)

    def test_lux_conf_and_mirrorlist(self):
        self.assertFalse(os.path.exists(self.p("etc/pacman.conf")))
        for a, b in (("etc/lux/lux.conf", "lux.conf"), ("usr/share/lux/lux.conf.default", "lux.conf"),
                     ("etc/lux/mirrorlist", "mirrorlist"), ("usr/share/lux/mirrorlist.default", "mirrorlist")):
            with open(self.p(a)) as f, open(os.path.join(PKG, b)) as g:
                self.assertEqual(f.read(), g.read(), a)
        self.assertTrue(os.path.isdir(self.p("etc/lux/conf.d")))
        self.assertTrue(os.access(self.p("usr/lib/lux/lux_config.py"), os.X_OK))
        self.assertEqual(os.readlink(self.p("usr/lib/lux/lux-config")), "lux_config.py")

    def test_gnupg_sockets_for_lux_keyring(self):
        wants = sorted(os.listdir(self.p("usr/lib/systemd/system/sockets.target.wants")))
        self.assertIn("gpg-agent@etc-lux-keyring.socket", wants)
        self.assertFalse([w for w in wants if "pacman" in w])

    def test_migration_hook(self):
        with open(self.p("usr/share/libalpm/hooks/00-lux-engine-migrate.hook")) as f:
            text = f.read()
        for line in ("Type = Package", "Target = lux-engine", "When = PostTransaction",
                     "Exec = /usr/share/libalpm/scripts/lux-engine-migrate hook"):
            self.assertIn(line + "\n", text)
        self.assertTrue(os.access(self.p("usr/share/libalpm/scripts/lux-engine-migrate"), os.X_OK))
        # bezi pred ostatnimi hooky (klicenky uz potrebuji /etc/lux/keyring a lux.conf)
        hooks = sorted(os.listdir(self.p("usr/share/libalpm/hooks")))
        self.assertEqual(hooks[0], "00-lux-engine-migrate.hook")

    def test_no_pacman_manuals(self):
        for m in ("man8/pacman.8", "man8/pacman-key.8", "man8/pacman-conf.8", "man8/pacman-db-upgrade.8",
                  "man5/pacman-hooks.5", "man5/pacman.conf.5"):
            self.assertFalse(os.path.lexists(self.p("usr/share/man", m)), m)
        for m in ("man8/makepkg.8", "man8/vercmp.8", "man5/PKGBUILD.5", "man5/alpm-hooks.5"):
            self.assertTrue(os.path.exists(self.p("usr/share/man", m)), m)

    def test_completions_only_for_makepkg(self):
        bc = self.p("usr/share/bash-completion/completions")
        self.assertEqual(sorted(os.listdir(bc)), ["makepkg"])
        self.assertFalse(os.path.islink(os.path.join(bc, "makepkg")))
        with open(os.path.join(bc, "makepkg")) as f:
            text = f.read()
        completes = [ln for ln in text.splitlines() if ln.startswith("complete ")]
        self.assertEqual(completes, ["complete -F _makepkg makepkg"])
        # bash doplnovani pro makepkg funguje (soubor jde nacist, registruje jen makepkg)
        r = subprocess.run(["bash", "-c", f'source "{bc}/makepkg"; complete -p'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), "complete -F _makepkg makepkg".split())
        zc = self.p("usr/share/zsh/site-functions")
        self.assertEqual(sorted(os.listdir(zc)), ["_makepkg"])
        with open(os.path.join(zc, "_makepkg")) as f:
            self.assertEqual(f.readline().strip(), "#compdef makepkg")

    def test_makepkg_dropin_installed(self):
        self.assertTrue(os.path.isfile(self.p("etc/makepkg.conf.d/lux-engine.conf")))
        self.assertFalse(os.path.exists(self.p("etc/makepkg.conf.d/luxos-pacman.conf")))

    def test_systemd_dropins(self):
        units = sorted(os.listdir(self.p("usr/lib/systemd/system")))
        self.assertFalse([u for u in units if "paccache" in u or "pacman" in u], units)
        path = self.p("usr/lib/systemd/system", "archlinux-keyring-wkd-sync.service.d", "lux-engine.conf")
        with open(path) as f:
            text = f.read()
        self.assertIn("Environment=PATH=/usr/lib/lux/alpm/bin:/usr/local/sbin:/usr/local/bin:/usr/bin\n", text)
        lines = [ln for ln in text.splitlines() if ln.startswith(("ExecStart=", "ReadWritePaths=", "Condition"))]
        self.assertEqual(lines, ["ConditionPathIsDirectory=", "ConditionPathIsReadWrite=",
                                 "ConditionPathIsDirectory=/etc/lux/keyring/", "ConditionPathIsReadWrite=/etc/lux/keyring/",
                                 "ExecStart=", "ExecStart=/usr/lib/lux/alpm/lux-engine-wkd-sync",
                                 "ReadWritePaths=", "ReadWritePaths=/etc/lux/keyring"])
        self.assertTrue(os.access(self.p("usr/lib/lux/alpm/lux-engine-wkd-sync"), os.X_OK))
        self.assertEqual(os.readlink(self.p("usr/lib/systemd/system/multi-user.target.wants/lux-engine-config.service")),
                         "../lux-engine-config.service")
        # zadna globalni zmena PATH (system.conf.d by se dostala i do relaci uzivatelu pres lightdm)
        self.assertFalse(os.path.exists(self.p("usr/lib/systemd/system.conf.d")))

    def test_packagekit_uses_the_paths_of_lux(self):
        with open(self.p("usr/lib/systemd/system/packagekit.service.d/lux-engine.conf")) as f:
            self.assertIn("BindReadOnlyPaths=/usr/lib/lux/alpm/packagekit.conf:/etc/PackageKit/alpm.d/pacman.conf\n", f.read())
        with open(self.p("usr/lib/lux/alpm/packagekit.conf")) as f:
            text = f.read()
        for line in ("DBPath = /var/lib/lux/", "GPGDir = /etc/lux/keyring/", "Include = /run/lux/engine.conf"):
            self.assertIn(line + "\n", text)

    def test_keyring_hook_installed(self):
        hook = self.p("usr/share/libalpm/hooks/lux-engine-keyrings.hook")
        with open(hook) as f:
            text = f.read()
        for line in ("Type = Path", "Target = usr/share/pacman/keyrings/*.gpg", "When = PostTransaction",
                     "Exec = /usr/share/libalpm/scripts/lux-engine-keyrings", "NeedsTargets",
                     "Operation = Install", "Operation = Upgrade"):
            self.assertIn(line + "\n", text)
        self.assertTrue(os.access(self.p("usr/share/libalpm/scripts/lux-engine-keyrings"), os.X_OK))


class ProtectedEngine(unittest.TestCase):
    def test_only_host_package_writes_use_the_protection_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            care = directory / "care"
            care.write_text('#!/bin/bash\n[[ $1 == protect && $2 == exec && $3 == -- ]] || exit 1\n'
                            'shift 3\necho protected\nexec "$@"\n')
            care.chmod(0o755)
            native = directory / "native"
            native.mkdir()
            for name in ("lux-engine", "lux-engine-conf"):
                engine = native / name
                engine.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\nexit 17\n')
                engine.chmod(0o755)
            wrapper = (Path(PKG) / "lux-engine-wrapper").read_text()
            wrapper = wrapper.replace("/usr/bin/luxos-care", str(care)).replace("$EUID == 0", "0 == 0")
            for name in ("lux-engine", "lux-engine-conf"):
                (directory / name).write_text(wrapper)
            (directory / "pacman").symlink_to("lux-engine")
            env = dict(os.environ, LUX_ENGINE_LIBEXEC=str(native))
            for name, args, guarded in (
                ("lux-engine", ["-U", "--asdeps", "/tmp/local.pkg.tar.zst"], True),
                ("pacman", ["-S", "--asdeps", "--needed", "--", "gtk3"], True),
                ("lux-engine", ["-Syu"], True),
                ("lux-engine", ["--remove", "htop"], True),
                ("lux-engine", ["-Sy"], False),
                ("lux-engine", ["-Sw", "gtk3"], False),
                ("lux-engine", ["-Sp", "gtk3"], False),
                ("lux-engine", ["-Ss", "gtk3"], False),
                ("lux-engine", ["-Syu", "--root", "/mnt"], False),
                ("lux-engine", ["-Syu", "--sysroot=/mnt"], False),
                ("lux-engine", ["-Q", "gtk3"], False),
                ("lux-engine-conf", ["-S"], False),
            ):
                with self.subTest(name=name, args=args):
                    argv = ["--config", "/tmp/engine.conf", *args]
                    proc = subprocess.run(["bash", directory / name, *argv], env=env,
                                          capture_output=True, text=True, timeout=5)
                    self.assertEqual(proc.returncode, 17, proc.stderr)
                    self.assertEqual(proc.stdout.splitlines(), (["protected"] if guarded else []) + argv)


class MakepkgDropin(unittest.TestCase):
    CONF = os.path.join(PKG, "makepkg-lux-engine.conf")

    def source(self, pre, show):
        # without stdin, bash reads ~/.bashrc when stdin is a socket
        r = subprocess.run(["bash", "-c", f'{pre}; source "{self.CONF}"; source "{self.CONF}"; {show}'],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_pacman_and_path(self):
        self.assertEqual(self.source("unset PACMAN", 'echo "$PACMAN"'), ENGINE_BIN + "/lux-engine")
        self.assertEqual(self.source("PACMAN=powerpill", 'echo "$PACMAN"'), "powerpill")
        # pacman-conf (zamek databaze v makepkg) jmenem; PATH bez duplicit i pri dvojim nacteni
        self.assertEqual(self.source(":", 'echo "$PATH"'), ENGINE_BIN + ":/usr/bin:/bin")
        self.assertEqual(self.source(":", "bash -c 'echo $PATH'"), ENGINE_BIN + ":/usr/bin:/bin")  # exportovane

    def test_pacman_auth_passes_engine_path_through_sudo(self):
        if not shutil.which("sudo"):
            self.skipTest("sudo neni k dispozici")
        out = self.source("unset PACMAN_AUTH", 'printf "%s\\n" "${PACMAN_AUTH[@]}"').splitlines()
        self.assertEqual(out, ["sudo", "-k", "/usr/bin/env",
                               "PATH=/usr/lib/lux/alpm/bin:/usr/local/sbin:/usr/local/bin:/usr/bin"])
        out = self.source("PACMAN_AUTH=(doas)", 'printf "%s\\n" "${PACMAN_AUTH[@]}"')
        self.assertEqual(out, "doas")

    def test_nounset_safe(self):
        self.source("set -u; unset PACMAN PACMAN_AUTH", "echo ok")


class KeyringScript(unittest.TestCase):
    """lux-engine-keyrings: lux-engine-key --populate pro klicenky z cilu hooku."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lux-engine-keys-")
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp, "log")
        self.gpg = os.path.join(self.tmp, "gnupg")
        os.makedirs(self.gpg)
        with open(os.path.join(self.bin, "lux-engine-key"), "w") as f:
            f.write('#!/bin/bash\necho "lux-engine-key $*" >>"$KEYS_LOG"\n'
                    '[[ $1 == -l ]] && exit "${KEYS_LIST_RC:-0}"\nexit 0\n')
        with open(os.path.join(self.bin, "lux-engine-conf"), "w") as f:
            f.write(f'#!/bin/bash\necho "{self.gpg}/"\n')
        for n in ("lux-engine-key", "lux-engine-conf"):
            os.chmod(os.path.join(self.bin, n), 0o755)
        with open(os.path.join(PKG, "lux-engine-keyrings")) as f:
            src = f.read()
        self.assertIn("export PATH=/usr/lib/lux/alpm/bin:", src)
        self.script = os.path.join(self.tmp, "lux-engine-keyrings")
        with open(self.script, "w") as f:
            f.write(src.replace("export PATH=/usr/lib/lux/alpm/bin:", f"export PATH={self.bin}:"))
        os.chmod(self.script, 0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, stdin, env=None):
        e = {"PATH": "/usr/bin:/bin", "KEYS_LOG": self.log}
        e.update(env or {})
        r = subprocess.run([self.script], input=stdin, capture_output=True, text=True, env=e)
        try:
            with open(self.log) as f:
                calls = f.read().splitlines()
        except OSError:
            calls = []
        return r.returncode, calls

    def test_populates_triggered_keyrings(self):
        rc, calls = self.run_script("usr/share/pacman/keyrings/archlinux.gpg\nusr/share/pacman/keyrings/luxos.gpg\n")
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["lux-engine-key -l", "lux-engine-key --populate archlinux luxos"])

    def test_uninitialized_keyring_is_left_alone(self):
        rc, calls = self.run_script("usr/share/pacman/keyrings/archlinux.gpg\n", env={"KEYS_LIST_RC": "1"})
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["lux-engine-key -l"])

    def test_no_targets(self):
        rc, calls = self.run_script("")
        self.assertEqual((rc, calls), (0, []))
        rc, calls = self.run_script("usr/share/pacman/keyrings/.gpg\nusr/share/pacman/keyrings/x-trusted\n")
        self.assertEqual((rc, calls), (0, []))

    def test_removes_lock_never(self):
        conf = os.path.join(self.gpg, "gpg.conf")
        with open(conf, "w") as f:
            f.write("no-greeting\nlock-never\nkeyserver-options timeout=10\n")
        rc, _calls = self.run_script("usr/share/pacman/keyrings/archlinux.gpg\n")
        self.assertEqual(rc, 0)
        with open(conf) as f:
            self.assertEqual(f.read(), "no-greeting\nkeyserver-options timeout=10\n")


if __name__ == "__main__":
    unittest.main()
