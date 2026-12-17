#!/usr/bin/env python3
"""luxos-deb-helper (pkexec, instalace balicku pripraveneho z .deb): instaluje jen soubor se stejnym kontrolnim
souctem, jaky Obchod ukazal, a jen balik z .deb (skupina luxos-deb, jmeno *-deb). Bez roota: lux_alpm je
falesny (LUXOS_DEB_HELPER_ALPM), slozka pro kopii docasna (LUXOS_DEB_HELPER_CACHE).

    python3 -m unittest packages/luxos-store/tests/test_deb_helper.py -v
"""
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(HERE, "..", "files", "luxos-deb-helper")

FAKE = """#!/bin/bash
[[ $1 == available ]] && exit 0
printf '%s\\n' "$*" >> "$FAKE_LOG"
# kopie baliku, ktery by se instaloval (pomocnik ji po skonceni smaze)
cp -- "${@: -1}" "$FAKE_LOG.pkg"
echo "@@PHASE install"
"""


def package(path, name="example-deb", group="luxos-deb"):
    info = f"pkgname = {name}\npkgver = 1.0-1\narch = x86_64\n" + (f"group = {group}\n" if group else "")
    with tarfile.open(path, "w:zst") as t:
        ti = tarfile.TarInfo(".PKGINFO")
        ti.size = len(info)
        t.addfile(ti, io.BytesIO(info.encode()))
        ti = tarfile.TarInfo("opt/x/file")
        ti.size = 3
        t.addfile(ti, io.BytesIO(b"abc"))
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class DebHelper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="deb-helper-")
        self.alpm = os.path.join(self.tmp, "alpm")
        with open(self.alpm, "w") as f:
            f.write(FAKE)
        os.chmod(self.alpm, 0o755)
        self.log = os.path.join(self.tmp, "log")
        self.cache = os.path.join(self.tmp, "cache")
        self.env = {"PATH": "/usr/bin:/bin", "LUXOS_DEB_HELPER_ALPM": self.alpm, "LUXOS_DEB_HELPER_CACHE": self.cache,
                    "FAKE_LOG": self.log}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_helper(self, *args):
        return subprocess.run(["bash", HELPER, *args], capture_output=True, text=True, env=self.env, timeout=60)

    def installed(self):
        return os.path.exists(self.log)

    def test_installs_verified_copy(self):
        pkg = os.path.join(self.tmp, "example-deb-1.0-1-x86_64.pkg.tar.zst")
        sha = package(pkg)
        r = self.run_helper(sha, pkg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.log) as f:
            line = f.read().strip()
        self.assertTrue(line.startswith("--machine -y install -- " + self.cache + "/install."), line)
        # instaluje se kopie ze slozky pomocnika (ne soubor uzivatele), stejny obsah; kopie po instalaci smazana
        with open(self.log + ".pkg", "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), sha)
        self.assertEqual(os.listdir(self.cache), [])
        self.assertEqual(oct(os.stat(self.cache).st_mode & 0o777), "0o700")

    def test_changed_file_refused(self):
        pkg = os.path.join(self.tmp, "example-deb-1.0-1-x86_64.pkg.tar.zst")
        sha = package(pkg)
        package(pkg, name="other-deb")             # podvrzeny po zobrazeni v Obchode
        r = self.run_helper(sha, pkg)
        self.assertEqual(r.returncode, 1)
        self.assertIn("@@ERROR changed", r.stdout)
        self.assertFalse(self.installed())

    def test_only_packages_from_deb(self):
        for name, group in (("example", "luxos-deb"), ("example-deb", None), ("example-deb", "base"),
                            ("sudo", "luxos-deb")):
            pkg = os.path.join(self.tmp, f"{name}-1.0-1-x86_64.pkg.tar.zst")
            sha = package(pkg, name=name, group=group)
            r = self.run_helper(sha, pkg)
            self.assertEqual(r.returncode, 1, (name, group))
            self.assertIn("not a package prepared from a .deb file", r.stderr)
        self.assertFalse(self.installed())

    def test_bad_arguments(self):
        pkg = os.path.join(self.tmp, "example-deb-1.0-1-x86_64.pkg.tar.zst")
        sha = package(pkg)
        link = os.path.join(self.tmp, "link-deb-1.0-1-x86_64.pkg.tar.zst")
        os.symlink(pkg, link)
        for args in ((), (sha,), ("abc", pkg), (sha.upper(), pkg), (sha, "relative.pkg.tar.zst"),
                     (sha, pkg.replace(".zst", ".xz")), (sha, pkg, "extra")):
            r = self.run_helper(*args)
            self.assertEqual(r.returncode, 2, args)
        for args in ((sha, link), (sha, os.path.join(self.tmp, "missing-deb-1-1-x86_64.pkg.tar.zst"))):
            r = self.run_helper(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("missing", r.stderr)
        self.assertFalse(self.installed())

    def test_damaged_package(self):
        pkg = os.path.join(self.tmp, "example-deb-1.0-1-x86_64.pkg.tar.zst")
        with open(pkg, "wb") as f:
            f.write(b"not a package")
        with open(pkg, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        r = self.run_helper(sha, pkg)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.installed())


if __name__ == "__main__":
    unittest.main()
