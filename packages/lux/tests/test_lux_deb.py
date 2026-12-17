#!/usr/bin/env python3
"""lux_deb.py: prevod balicku .deb na balik lux (lux install soubor.deb, Obchod LuxOS).

Syntetické .deb (ar + control.tar + data.tar) s malymi ELF soubory se znamymi DT_NEEDED; repozitar a vlastnici
knihoven predstira falesny lux_alpm.py. Kontroluje se vysledny balik (cesty, prava, vlastnik, .PKGINFO, .MTREE),
odmitnute nebezpecne vstupy a ze se nic z balicku nespousti.

    python3 -m unittest packages/lux/tests/test_lux_deb.py -v
"""
import gzip
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LUX_DIR = os.path.dirname(HERE)
sys.path.insert(0, LUX_DIR)
import lux_deb  # noqa: E402


def elf(needed, soname=None):
    """Nejmensi ELF64 x86-64 s dynamickou sekci (DT_NEEDED, DT_SONAME, DT_STRTAB, DT_STRSZ)."""
    strtab = b"\0"
    offs = []
    for n in needed + ([soname] if soname else []):
        offs.append(len(strtab))
        strtab += n.encode() + b"\0"
    base = 0x400000
    dyn_off = 64 + 2 * 56
    entries = [(1, o) for o in offs[:len(needed)]]
    if soname:
        entries.append((14, offs[-1]))
    nent = len(entries) + 3
    str_off = dyn_off + nent * 16
    entries += [(5, base + str_off), (10, len(strtab)), (0, 0)]
    dyn = b"".join(struct.pack("<qQ", t, v) for t, v in entries)
    total = str_off + len(strtab)
    hdr = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\0" * 8
    hdr += struct.pack("<HHIQQQIHHHHHH", 3, 62, 1, 0, 64, 0, 0, 64, 56, 2, 64, 0, 0)
    ph = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, total, total, 0x1000)
    ph += struct.pack("<IIQQQQQQ", 2, 6, dyn_off, base + dyn_off, base + dyn_off, len(dyn), len(dyn), 8)
    return hdr + ph + dyn + strtab


def tar_bytes(entries, comp="xz"):
    """entries: [(jmeno, druh, data|cil, mode)] -> tar (komprese gz/xz/zst/'')."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:" + comp if comp else "w", format=tarfile.GNU_FORMAT) as t:
        for name, kind, data, mode in entries:
            ti = tarfile.TarInfo(name)
            ti.mode, ti.mtime, ti.uid, ti.gid = mode, 1700000000, 1000, 1000
            if kind == "dir":
                ti.type = tarfile.DIRTYPE
                t.addfile(ti)
            elif kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, data
                t.addfile(ti)
            elif kind == "hard":
                ti.type, ti.linkname = tarfile.LNKTYPE, data
                t.addfile(ti)
            elif kind == "fifo":
                ti.type = tarfile.FIFOTYPE
                t.addfile(ti)
            else:
                ti.size = len(data)
                t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def ar(members):
    out = b"!<arch>\n"
    for name, data in members:
        out += f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
        out += data + (b"\n" if len(data) % 2 else b"")
    return out


CONTROL = """Package: {pkg}
Version: {ver}
Architecture: {arch}
Maintainer: Example Vendor <dev@example.invalid>
Installed-Size: 1234
Depends: libgtk-3-0, libnss3 (>= 2:3.22)
Homepage: https://example.invalid/app
Description: Example app for tests
 A longer description.
 .
 Second paragraph.
"""

POSTINST = """#!/bin/sh
set -e
chown root:root '/opt/Example/chrome-sandbox'
chmod 4755 '/opt/Example/chrome-sandbox'
if type update-alternatives 2>/dev/null >&1; then
    update-alternatives --install '/usr/bin/example' 'example' '/opt/Example/example' 100 || ln -sf '/opt/Example/example' '/usr/bin/example'
else
    ln -sf '/opt/Example/example' '/usr/bin/example'
fi
touch /tmp/lux-deb-postinst-must-not-run
"""


def make_deb(path, data, pkg="example", ver="1:2.0~beta-3ubuntu1", arch="amd64", postinst=POSTINST,
             data_comp="xz", control_comp="gz", extra=None):
    control = [("./control", "file", CONTROL.format(pkg=pkg, ver=ver, arch=arch).encode(), 0o644)]
    if postinst:
        control.append(("./postinst", "file", postinst.encode(), 0o755))
    ext = {"gz": ".gz", "xz": ".xz", "zst": ".zst", "": ""}
    members = [("debian-binary", b"2.0\n"),
               ("control.tar" + ext[control_comp], tar_bytes(control, control_comp)),
               ("data.tar" + ext[data_comp], tar_bytes(data, data_comp))]
    with open(path, "wb") as f:
        f.write(ar(members + (extra or [])))
    return path


DESKTOP = b"""[Desktop Entry]
Name=Example
Exec=/opt/Example/example %U
Icon=example
Type=Application
Categories=Development;
[Desktop Action New]
Name=Ignored
Exec=/usr/lib/x86_64-linux-gnu/example/helper
"""

APP = elf(["libbundled.so", "libasound.so.2", "libc.so.6", "libmissing.so.7"])
BUNDLED = elf(["libc.so.6"], soname="libbundled.so")
HELPER = elf(["libasound.so.2"], soname="libhelper.so.1")


def standard_data():
    return [
        ("./", "dir", None, 0o755),
        ("./opt/", "dir", None, 0o775),
        ("./opt/Example/", "dir", None, 0o755),
        ("./opt/Example/example", "file", APP, 0o755),
        ("./opt/Example/libbundled.so", "file", BUNDLED, 0o644),
        ("./opt/Example/chrome-sandbox", "file", b"sandbox", 0o4755),
        ("./opt/Example/world-writable", "file", b"x", 0o666),
        ("./opt/Example/name with space", "file", b"space", 0o644),
        ("./usr/lib/x86_64-linux-gnu/libhelper.so.1", "file", HELPER, 0o644),
        ("./usr/lib/x86_64-linux-gnu/libhelper.so", "sym", "libhelper.so.1", 0o777),
        ("./usr/sbin/example-admin", "file", b"#!/bin/sh\nexec /usr/lib/x86_64-linux-gnu/example/run \"$@\"\n", 0o755),
        ("./usr/bin/example-tool", "sym", "../lib/x86_64-linux-gnu/libhelper.so.1", 0o777),
        ("./lib/udev/rules.d/70-example.rules", "file", b"# rule\n", 0o644),
        ("./etc/apt/sources.list.d/example.list", "file", b"deb https://example.invalid stable main\n", 0o644),
        ("./etc/cron.daily/example", "file", b"#!/bin/sh\n", 0o755),
        ("./etc/example.conf", "file", b"key=value\n", 0o644),
        ("./usr/share/applications/example.desktop", "file", DESKTOP, 0o644),
        ("./usr/share/icons/hicolor/48x48/apps/example.png", "file", b"PNG48", 0o644),
        ("./usr/share/icons/hicolor/256x256/apps/example.png", "file", b"PNG256", 0o644),
        ("./usr/share/doc/example/copyright", "file", b"(c)\n", 0o644),
        ("./usr/share/lintian/overrides/example", "file", b"x\n", 0o644),
        ("./opt/Example/hardlink", "hard", "./opt/Example/libbundled.so", 0o644),
    ]


FAKE_ALPM = r'''#!/usr/bin/python3
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_ALPM_LOG"], "a") as f:
    f.write(" ".join(args) + "\n")
if args[0] == "resolve":
    for k in args[2:]:
        print(("repo" if k in ("libasound.so=2-64",) else "none") + "\t" + k)
elif args[0] == "owns":
    for p in args[2:]:
        if p.endswith("/libc.so.6"):
            print(p + " is owned by glibc 2.44-1")
        else:
            print("No package owns " + p, file=sys.stderr)
'''


class DebCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lux-deb-test-")
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(os.path.join(self.root, "usr/lib"))
        open(os.path.join(self.root, "usr/lib/libc.so.6"), "w").close()
        self.alpm = os.path.join(self.tmp, "lux_alpm.py")
        with open(self.alpm, "w") as f:
            f.write(FAKE_ALPM)
        os.chmod(self.alpm, 0o755)
        self.log = os.path.join(self.tmp, "alpm.log")
        self.env = dict(os.environ, LUX_ALPM=self.alpm, LUX_DEB_ROOT=self.root, FAKE_ALPM_LOG=self.log,
                        LANG="C.UTF-8", LC_ALL="C.UTF-8")
        self.out = os.path.join(self.tmp, "out")
        if os.path.exists("/tmp/lux-deb-postinst-must-not-run"):
            os.unlink("/tmp/lux-deb-postinst-must-not-run")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def convert(self, deb, *extra):
        r = subprocess.run([sys.executable, os.path.join(LUX_DIR, "lux_deb.py"), "convert", "--json", *extra,
                            deb, self.out], capture_output=True, text=True, env=self.env, timeout=120)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip() else {}, r.stderr

    def package(self, path):
        t = tarfile.open(path, "r:zst")
        members = {m.name: m for m in t.getmembers()}
        info = t.extractfile(".PKGINFO").read().decode()
        mtree = gzip.decompress(t.extractfile(".MTREE").read()).decode()
        return t, members, info, mtree


class TestConvert(DebCase):
    def test_full_conversion(self):
        deb = make_deb(os.path.join(self.tmp, "example_2.0_amd64.deb"), standard_data())
        rc, r, err = self.convert(deb, "--icon-dir", os.path.join(self.tmp, "icons"))
        self.assertEqual(rc, 0, err + json.dumps(r))
        self.assertEqual(r["name"], "example-deb")
        self.assertEqual(r["version"], "1:2.0_beta_3ubuntu1-1")
        self.assertEqual(r["title"], "Example")
        self.assertEqual(r["summary"], "Example app for tests")
        self.assertEqual(r["description"], "A longer description.\n\nSecond paragraph.")
        self.assertTrue(r["package"].endswith("example-deb-1_2.0_beta_3ubuntu1-1-x86_64.pkg.tar.zst"), r["package"])
        with open(r["package"], "rb") as f:
            self.assertEqual(r["sha256"], hashlib.sha256(f.read()).hexdigest())
        # zavislosti: repozitar (provides), vlastnik v systemu; bundled a libhelper v balicku nejsou zavislost
        self.assertEqual(r["depends"], ["glibc", "libasound.so=2-64"])
        self.assertEqual(r["missing"], ["libmissing.so.7"])
        kinds = {w["kind"]: w for w in r["warnings"]}
        self.assertEqual(set(kinds), {"scripts", "setuid", "system", "missing"})
        self.assertEqual(kinds["setuid"]["items"], ["/opt/Example/chrome-sandbox"])
        self.assertIn("/usr/lib/udev/rules.d/70-example.rules", kinds["system"]["items"])
        self.assertIn("/etc/example.conf", kinds["system"]["items"])
        self.assertEqual(r["commands"], ["/usr/bin/example"])
        with open(r["icon"], "rb") as f:
            self.assertEqual(f.read(), b"PNG256")
        # postinst se nespustil
        self.assertFalse(os.path.exists("/tmp/lux-deb-postinst-must-not-run"))

        t, m, info, mtree = self.package(r["package"])
        # cesty Debianu -> LuxOS, vynechane soubory sravy repozitare
        for path in ("usr/lib/libhelper.so.1", "usr/bin/example-admin", "usr/lib/udev/rules.d/70-example.rules",
                     "usr/share/doc/example/copyright", "opt/Example/name with space"):
            self.assertIn(path, m)
        for path in ("usr/lib/x86_64-linux-gnu/libhelper.so.1", "usr/sbin/example-admin", "lib",
                     "etc/apt/sources.list.d/example.list", "etc/cron.daily/example", "usr/share/lintian/overrides/example"):
            self.assertNotIn(path, m)
        # vsechny nadrazene slozky jsou v baliku (odebrani je smaze), 0755
        for d in ("opt", "opt/Example", "usr", "usr/lib", "usr/lib/udev", "usr/share/icons/hicolor/48x48/apps"):
            self.assertTrue(m[d].isdir(), d)
            self.assertEqual(m[d].mode, 0o755, d)
        # vlastnik root, bez setuid a bez zapisu pro ostatni
        for mem in m.values():
            self.assertEqual((mem.uid, mem.gid, mem.uname, mem.gname), (0, 0, "root", "root"), mem.name)
            self.assertFalse(mem.mode & (stat.S_ISUID | stat.S_ISGID), mem.name)
            if not mem.issym():
                self.assertFalse(mem.mode & 0o022, mem.name)
        self.assertEqual(m["opt/Example/chrome-sandbox"].mode, 0o755)
        self.assertEqual(m["opt/Example/world-writable"].mode, 0o644)
        # odkazy: relativni cil do x86_64-linux-gnu prepocitany, prikaz z postinst
        self.assertEqual(m["usr/bin/example-tool"].linkname, "../lib/libhelper.so.1")
        self.assertEqual(m["usr/lib/libhelper.so"].linkname, "libhelper.so.1")
        self.assertEqual(m["usr/bin/example"].linkname, "/opt/Example/example")
        # pevny odkaz jako kopie (libalpm pevne odkazy pri instalaci vynecha)
        self.assertTrue(m["opt/Example/hardlink"].isfile())
        self.assertEqual(t.extractfile("opt/Example/hardlink").read(), BUNDLED)
        # cesta Debianu v .desktop a skriptu v /usr/bin prepsana
        self.assertIn(b"Exec=/usr/lib/example/helper", t.extractfile("usr/share/applications/example.desktop").read())
        self.assertIn(b"exec /usr/lib/example/run", t.extractfile("usr/bin/example-admin").read())
        self.assertEqual(t.extractfile("opt/Example/example").read(), APP)
        # .PKGINFO
        lines = info.splitlines()
        for want in ("pkgname = example-deb", "pkgver = 1:2.0_beta_3ubuntu1-1", "arch = x86_64", "group = luxos-deb",
                     "depend = glibc", "depend = libasound.so=2-64", "url = https://example.invalid/app",
                     "pkgdesc = Example app for tests"):
            self.assertIn(want, lines)
        self.assertFalse([x for x in lines if x.startswith("depends")])
        size = sum(mem.size for mem in m.values() if mem.isfile() and not mem.name.startswith("."))
        self.assertIn(f"size = {size}", lines)
        # .MTREE: kazdy soubor s velikosti a sha256 skutecneho obsahu, mezera escapovana
        for line in mtree.splitlines():
            if " size=" in line and "sha256digest=" in line and not line.startswith("./."):
                name = line.split(" ", 1)[0][2:].replace("\\040", " ")
                digest = line.split("sha256digest=")[1].split()[0]
                self.assertEqual(hashlib.sha256(t.extractfile(name).read()).hexdigest(), digest, name)
        self.assertIn("./opt/Example/name\\040with\\040space ", mtree)
        self.assertIn("./usr/bin/example time=", mtree)
        t.close()
        # pomocny adresar prevodu uklizen
        self.assertEqual(sorted(os.listdir(self.out)), [os.path.basename(r["package"])])

    def test_compressions_and_arch_all(self):
        for i, (dc, cc) in enumerate((("gz", "xz"), ("zst", "zst"), ("", "gz"))):
            data = [("./usr/share/example/readme", "file", b"hi\n", 0o644)]
            deb = make_deb(os.path.join(self.tmp, f"c{i}.deb"), data, pkg=f"plain{i}", ver="3.1", arch="all",
                           postinst=None, data_comp=dc, control_comp=cc)
            rc, r, err = self.convert(deb)
            self.assertEqual(rc, 0, err + json.dumps(r))
            self.assertEqual((r["arch"], r["version"], r["depends"]), ("any", "3.1-1", []))
            self.assertEqual([w["kind"] for w in r["warnings"]], ["nolauncher"])

    def test_upgrade_versions_compare(self):
        # novejsi .deb = vyssi verze balicku lux (aktualizace instalaci noveho .deb)
        vercmp = shutil.which("vercmp") or "/usr/lib/lux/alpm/bin/vercmp"
        if not os.path.exists(vercmp):
            self.skipTest("vercmp")
        pairs = [("0.0.212", "0.0.213"), ("1.2.3-1", "1.2.3-2"), ("2.0", "1:1.0"), ("1.9", "1.10")]
        for old, new in pairs:
            a, b = lux_deb.lux_version(old), lux_deb.lux_version(new)
            out = subprocess.run([vercmp, a, b], capture_output=True, text=True).stdout.strip()
            self.assertEqual(out, "-1", (old, new, a, b))


class TestRefused(DebCase):
    def refused(self, deb, text):
        rc, r, err = self.convert(deb)
        self.assertEqual(rc, 1, json.dumps(r))
        self.assertIn(text, r.get("error", ""))
        self.assertFalse(os.path.exists(self.out) and [n for n in os.listdir(self.out) if n.endswith(".zst")])

    def test_path_traversal(self):
        self.refused(make_deb(os.path.join(self.tmp, "a.deb"), [("../../etc/passwd", "file", b"x", 0o644)]),
                     "unsafe path")
        self.refused(make_deb(os.path.join(self.tmp, "b.deb"), [("/etc/passwd", "file", b"x", 0o644)]),
                     "unsafe path")
        self.refused(make_deb(os.path.join(self.tmp, "c.deb"), [("./usr/../../x", "file", b"x", 0o644)]),
                     "unsafe path")

    def test_special_file(self):
        self.refused(make_deb(os.path.join(self.tmp, "f.deb"), [("./opt/x/fifo", "fifo", None, 0o644)]),
                     "special file")

    def test_other_architecture(self):
        self.refused(make_deb(os.path.join(self.tmp, "arm.deb"), [("./opt/x", "file", b"x", 0o644)], arch="arm64"),
                     "different kind of computer (arm64)")

    def test_not_a_deb_and_damaged(self):
        p = os.path.join(self.tmp, "x.deb")
        with open(p, "wb") as f:
            f.write(b"PK\x03\x04 zip file")
        self.refused(p, "not a .deb")
        good = make_deb(os.path.join(self.tmp, "g.deb"), standard_data())
        with open(good, "rb") as f:
            data = f.read()
        cut = os.path.join(self.tmp, "cut.deb")
        with open(cut, "wb") as f:
            f.write(data[:len(data) // 2])
        self.refused(cut, "damaged")

    def test_bad_name_and_version(self):
        self.refused(make_deb(os.path.join(self.tmp, "n.deb"), [("./opt/x", "file", b"x", 0o644)], pkg="Bad Name"),
                     "invalid name")
        self.refused(make_deb(os.path.join(self.tmp, "v.deb"), [("./opt/x", "file", b"x", 0o644)], ver="x:1.0"),
                     "invalid version")

    def test_empty(self):
        self.refused(make_deb(os.path.join(self.tmp, "e.deb"), [("./", "dir", None, 0o755)]), "no files")


class TestUnits(unittest.TestCase):
    def test_elf_needed(self):
        info = lux_deb.elf_info(io.BytesIO(APP), len(APP))
        self.assertEqual(info["needed"], ["libbundled.so", "libasound.so.2", "libc.so.6", "libmissing.so.7"])
        self.assertIsNone(lux_deb.elf_info(io.BytesIO(b"#!/bin/sh\n"), 10))
        # 32bitovy ELF a poskozene hlavicky: zadna vyjimka
        self.assertIsNone(lux_deb.elf_info(io.BytesIO(b"\x7fELF\x01\x01" + b"\0" * 58), 64))
        bad = bytearray(APP)
        bad[32:40] = struct.pack("<Q", 10 ** 9)
        self.assertIsNone(lux_deb.elf_info(io.BytesIO(bytes(bad)), len(bad)))

    def test_provides_key(self):
        self.assertEqual(lux_deb.provides_key("libasound.so.2"), "libasound.so=2-64")
        self.assertEqual(lux_deb.provides_key("libssl.so.3.0.1"), "libssl.so=3-64")
        self.assertEqual(lux_deb.provides_key("libgtk-3.so.0"), "libgtk-3.so=0-64")
        self.assertIsNone(lux_deb.provides_key("libffmpeg.so"))

    def test_map_symlink(self):
        self.assertEqual(lux_deb.map_symlink("usr/bin/x", "usr/bin/x", "/usr/lib/x86_64-linux-gnu/y"), "/usr/lib/y")
        self.assertEqual(lux_deb.map_symlink("usr/bin/x", "usr/bin/x", "../share/x/run"), "../share/x/run")
        self.assertEqual(lux_deb.map_symlink("usr/sbin/x", "usr/bin/x", "../lib/x86_64-linux-gnu/y"), "../lib/y")
        self.assertEqual(lux_deb.map_symlink("bin/sh2", "usr/bin/sh2", "dash"), "dash")


if __name__ == "__main__":
    unittest.main()
