#!/usr/bin/python3
"""lux_deb - balicky .deb (Debian, Ubuntu) v LuxOS: prevod na balik lux, ktery jde aktualizovat a odebrat.

  lux_deb.py convert SOUBOR.deb ADRESAR [--json] [--icon-dir ADRESAR]
      vytvori ADRESAR/<nazev>-deb-<verze>-<arch>.pkg.tar.zst; bez --json souhrn na stderr a cestu na stdout

Prevod bezi jako bezny uzivatel a nic z balicku nespousti:
- skripty balicku (preinst, postinst...) se nespousteji - jen se ohlasi,
- cesty Debianu se prevedou na rozlozeni LuxOS (/usr/lib/x86_64-linux-gnu, /lib, /lib64 -> /usr/lib;
  /bin, /sbin, /usr/sbin -> /usr/bin), /etc/apt a /etc/cron.daily (sprava repozitare Debianu) se vynechaji,
- bity setuid/setgid se odeberou (Electron chrome-sandbox: sandbox jde pres uzivatelske namespaces),
  zapis pro skupinu a ostatni take; vlastnik vseho je root,
- zavislosti: knihovny programu (ELF DT_NEEDED) mimo balicek -> balik repozitare podle provides
  (libasound.so.2 -> libasound.so=2-64), jinak vlastnik knihovny v systemu; nenalezene se ohlasi.
Balik ma jmeno <nazev>-deb (nekoliduje s balikem repozitare stejneho jmena) a skupinu luxos-deb
(podle ni ho pozna Obchod a pomocnik luxos-deb-helper).
Navratove kody: 0 ok, 1 chyba (text na stderr, s --json {"error": ...}), 2 spatne pouziti.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time

GROUP = "luxos-deb"
SUFFIX = "-deb"
MAX_DEB = 8 << 30               # vetsi .deb neni bezny (a prevod by trval dlouho)
MAX_META = 8 << 20              # control.tar, .desktop, ikona, skript k uprave cest
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")
LUX_ALPM = os.environ.get("LUX_ALPM", "/usr/lib/lux/lux_alpm.py")
LIB_ROOT = os.environ.get("LUX_DEB_ROOT", "/")      # testy: koren systemu pro hledani knihoven

# Rozlozeni Debianu -> LuxOS (poradi: delsi predpony drive)
MAP = (("usr/lib/x86_64-linux-gnu", "usr/lib"), ("usr/lib64", "usr/lib"), ("lib/x86_64-linux-gnu", "usr/lib"),
       ("lib64", "usr/lib"), ("lib", "usr/lib"), ("usr/sbin", "usr/bin"), ("sbin", "usr/bin"), ("bin", "usr/bin"))
DROP = ("etc/apt", "etc/cron.daily", "usr/share/lintian", "usr/share/menu", "usr/share/bug", "var/run", "run")
# Soubory, ktere meni chovani systemu (sluzby, pravidla zarizeni, prava, jadro): ohlasit pred instalaci
SENSITIVE = ("etc/", "boot/", "usr/lib/systemd/", "usr/lib/udev/", "usr/lib/modules/", "usr/lib/modprobe.d/",
             "usr/lib/sysctl.d/", "usr/lib/tmpfiles.d/", "usr/lib/sysusers.d/", "usr/lib/binfmt.d/",
             "usr/lib/environment.d/", "usr/lib/security/", "usr/lib/pam.d/", "usr/lib/firmware/",
             "usr/lib/NetworkManager/", "usr/share/polkit-1/", "usr/share/dbus-1/system", "usr/lib/sudoers")
SCRIPTS = ("preinst", "postinst", "prerm", "postrm", "config", "triggers")
DEBIAN_LIBDIR = "/usr/lib/x86_64-linux-gnu/"


class DebError(Exception):
    pass


_TR = None


def _(text):
    global _TR
    if _TR is None:
        _TR = lambda s: s  # noqa: E731
        sys.path.insert(0, "/usr/lib/luxos/python")
        try:
            from luxos_i18n import _ as tr
            _TR = tr
        except ImportError:
            pass
    return _TR(text)


# ---- archiv ar (.deb) ---------------------------------------------------------------------------

class Part(io.RawIOBase):
    """Cast souboru (clen archivu ar) jako samostatny soubor pro cteni."""

    def __init__(self, f, start, size):
        self.f, self.start, self.size, self.pos = f, start, size, 0

    def readable(self):
        return True

    def readinto(self, b):
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        self.f.seek(self.start + self.pos)
        data = self.f.read(n)
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def ar_members(f):
    if f.read(8) != b"!<arch>\n":
        raise DebError(_("This file is not a .deb package."))
    while True:
        h = f.read(60)
        if not h or h == b"\n":
            return
        if len(h) < 60 or h[58:60] != b"`\n":
            raise DebError(_("The .deb package is damaged."))
        name = h[:16].decode("ascii", "replace").strip().rstrip("/")
        try:
            size = int(h[48:58].decode("ascii").strip() or "0")
        except ValueError:
            raise DebError(_("The .deb package is damaged.")) from None
        start = f.tell()
        yield name, start, size
        f.seek(start + size + (size & 1))


def tar_mode(name):
    for ext, mode in ((".tar", "r|"), (".tar.gz", "r|gz"), (".tar.xz", "r|xz"), (".tar.bz2", "r|bz2"),
                      (".tar.zst", "r|zst")):
        if name.endswith(ext):
            return mode
    raise DebError(_("The .deb package uses an unsupported compression (%s).") % name)


# ---- cesty --------------------------------------------------------------------------------------

def clean(name):
    """Jmeno clena tar -> relativni cesta bez ./ ; None = koren. Absolutni cesty a .. odmitne."""
    if name.startswith("/") or "\0" in name:
        raise DebError(_("The .deb package contains an unsafe path: %s") % name)
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise DebError(_("The .deb package contains an unsafe path: %s") % name)
    return "/".join(parts) or None


def map_path(rel):
    for old, new in MAP:
        if rel == old or rel.startswith(old + "/"):
            return new + rel[len(old):]
    return rel


def dropped(rel):
    return any(rel == d or rel.startswith(d + "/") for d in DROP)


def map_symlink(orig_rel, new_rel, target):
    """Cil symbolickeho odkazu po prevodu cest (absolutni i relativni, napr. ../lib/x86_64-linux-gnu/x)."""
    if target.startswith("/"):
        parts = [p for p in target.split("/") if p not in ("", ".")]
        if ".." in parts:
            return target
        return "/" + map_path("/".join(parts)) if parts else target
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(orig_rel), target))
    if joined.startswith("..") or joined == ".":
        return target
    mapped = map_path(joined)
    if mapped == joined and posixpath.dirname(new_rel) == posixpath.dirname(orig_rel):
        return target
    return posixpath.relpath(mapped, posixpath.dirname(new_rel) or ".")


def sensitive(rel):
    return any(rel.startswith(p) or rel == p.rstrip("/") for p in SENSITIVE)


# ---- control ------------------------------------------------------------------------------------

def parse_control(text):
    fields, key = {}, None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and key:
            fields[key] += "\n" + line[1:]
        elif ":" in line:
            key, _sep, value = line.partition(":")
            key = key.strip()
            fields[key] = value.strip()
    return fields


def description(text):
    lines = (text or "").split("\n")
    summary = lines[0].strip()
    body = []
    for line in lines[1:]:
        line = line.strip()
        body.append("" if line == "." else line)
    return summary, "\n".join(body).strip()


def lux_version(debver):
    """Verze Debianu (epocha:upstream-revize) -> verze balicku lux (epocha:verze-1)."""
    epoch, sep, rest = debver.partition(":")
    if not sep:
        epoch, rest = "", debver
    if epoch and not epoch.isdigit():
        raise DebError(_("The .deb package has an invalid version: %s") % debver)
    ver = re.sub(r"[^A-Za-z0-9._+]", "_", rest.strip())
    if not ver:
        raise DebError(_("The .deb package has an invalid version: %s") % debver)
    if not ver[0].isalnum():
        ver = "0" + ver
    return (epoch + ":" if epoch and epoch != "0" else "") + ver + "-1"


# ---- ELF: knihovny, ktere program potrebuje ----------------------------------------------------------

def elf_info(f, size):
    """{"needed": [...], "soname": ...} pro ELF x86-64, jinak None. Cte jen hlavicky a dynamickou sekci."""
    f.seek(0)
    h = f.read(64)
    if len(h) < 64 or h[:4] != b"\x7fELF" or h[4] != 2 or h[5] != 1:
        return None
    if struct.unpack_from("<H", h, 18)[0] != 62:
        return None
    phoff = struct.unpack_from("<Q", h, 32)[0]
    phentsize, phnum = struct.unpack_from("<HH", h, 54)
    if phentsize < 56 or phnum > 512 or phoff + phentsize * phnum > size:
        return None
    f.seek(phoff)
    ph = f.read(phentsize * phnum)
    loads, dyn = [], None
    for i in range(phnum):
        p_type, _flags, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _align = struct.unpack_from(
            "<IIQQQQQQ", ph, i * phentsize)
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dyn = (p_offset, p_filesz)
    if dyn is None:
        return {"needed": [], "soname": None}
    off, dsz = dyn[0], min(dyn[1], 65536)
    if off + dsz > size:
        return None
    f.seek(off)
    d = f.read(dsz)
    needed, strtab, strsz, soname = [], None, 0, None
    for i in range(0, len(d) - 15, 16):
        tag, val = struct.unpack_from("<qQ", d, i)
        if tag == 0:
            break
        if tag == 1:
            needed.append(val)
        elif tag == 5:
            strtab = val
        elif tag == 10:
            strsz = val
        elif tag == 14:
            soname = val
    if strtab is None:
        return None
    soff = None
    for va, po, fs in loads:
        if va <= strtab < va + fs:
            soff = strtab - va + po
            break
    if soff is None:
        return None
    f.seek(soff)
    s = f.read(min(strsz, 16 << 20))

    def cstr(o):
        if not 0 <= o < len(s):
            return None
        e = s.find(b"\0", o)
        return s[o:e].decode("utf-8", "replace") if e >= 0 else None
    return {"needed": [n for n in (cstr(o) for o in needed) if n], "soname": cstr(soname) if soname is not None else None}


def provides_key(soname):
    """libasound.so.2 -> libasound.so=2-64 (provides knihoven v repozitarich Arch Linuxu)."""
    m = re.match(r"^(.+\.so)\.(\d+)(?:\.[0-9.]+)?$", soname)
    return f"{m.group(1)}={m.group(2)}-64" if m else None


def system_lib_dirs():
    root = LIB_ROOT
    dirs = ["/usr/lib"]
    conf = os.path.join(root, "etc/ld.so.conf.d")
    try:
        names = sorted(os.listdir(conf))
    except OSError:
        names = []
    for n in names:
        if not n.endswith(".conf"):
            continue
        try:
            with open(os.path.join(conf, n), encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    if line.startswith("/") and line not in dirs:
                        dirs.append(line)
        except OSError:
            pass
    return dirs


def alpm(*args):
    if not os.access(LUX_ALPM, os.X_OK):
        return None
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8", LUX_COLOR="never", NO_COLOR="1")
    try:
        r = subprocess.run([LUX_ALPM, *args], capture_output=True, text=True, timeout=120, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout


def resolve_libraries(sonames):
    """Knihovny mimo balicek -> (zavislosti, chybejici). Provides repozitare, jinak vlastnik souboru v systemu."""
    depends, missing = set(), []
    keys = {s: provides_key(s) for s in sonames}
    wanted = sorted({k for k in keys.values() if k})
    found = set()
    if wanted:
        out = alpm("resolve", "--", *wanted)
        for line in (out or "").splitlines():
            kind, _tab, key = line.partition("\t")
            if kind == "repo":
                found.add(key)
    dirs = system_lib_dirs()
    on_system = {}
    for s in sonames:
        if keys[s] in found:
            depends.add(keys[s])
            continue
        path = next((os.path.join(d, s) for d in dirs if os.path.exists(os.path.join(LIB_ROOT, d.lstrip("/"), s))), None)
        if path:
            on_system[path] = s
        else:
            missing.append(s)
    if on_system:
        out = alpm("owns", "--", *sorted(on_system))
        owned = set()
        for line in (out or "").splitlines():
            m = re.match(r"^(/\S+) is owned by (\S+) ", line)
            if m:
                depends.add(m.group(2))
                owned.add(m.group(1))
        # knihovna v systemu bez vlastnika (rucne nainstalovana): zavislost nejde zapsat, ale existuje
    return sorted(depends), sorted(missing)


# ---- prevod -------------------------------------------------------------------------------------

class Entry:
    __slots__ = ("orig", "rel", "member", "mode", "linkname")

    def __init__(self, orig, rel, member, mode, linkname=None):
        self.orig, self.rel, self.member, self.mode, self.linkname = orig, rel, member, mode, linkname


class HashReader:
    def __init__(self, f):
        self.f = f
        self.sha = hashlib.sha256()

    def read(self, n=-1):
        data = self.f.read(n)
        self.sha.update(data)
        return data


def mtree_escape(text):
    """Jmeno pro .MTREE jako bsdtar: mezery, ridici znaky, \\ # = a ne-ASCII jako \\ooo."""
    out = []
    for b in text.encode("utf-8", "surrogateescape"):
        c = chr(b)
        if b <= 32 or b >= 127 or c in "\\#=":
            out.append("\\%03o" % b)
        else:
            out.append(c)
    return "".join(out)


def mtree_name(rel):
    return mtree_escape("./" + rel)


class Deb:
    def __init__(self, path, workdir):
        self.path = path
        self.work = workdir
        self.fields = {}
        self.scripts = []
        self.entries = []
        self.dirs = {}
        self.setuid = []
        self.system = []
        self.rewritten = []
        self.elf_needed = set()
        self.bundled = set()
        self.desktops = {}      # rel -> text (uz s prevedenymi cestami)
        self.postinst = ""
        self.commands = []      # prikazy /usr/bin/x, ktere by vytvoril postinst (odkazy do /opt)
        self.size = 0
        self.spool = None

    # -- cteni --
    def open(self):
        try:
            st = os.stat(self.path)
        except OSError as e:
            raise DebError(_("The file cannot be read: %s") % e.strerror) from None
        if st.st_size > MAX_DEB:
            raise DebError(_("The .deb package is too large."))
        f = open(self.path, "rb")
        self.f = f
        members = {name: (start, size) for name, start, size in ar_members(f)}
        if "debian-binary" not in members:
            raise DebError(_("This file is not a .deb package."))
        start, size = members["debian-binary"]
        f.seek(start)
        if not f.read(min(size, 16)).startswith(b"2."):
            raise DebError(_("The .deb package has an unsupported format."))
        control = next((n for n in members if n.startswith("control.tar")), None)
        data = next((n for n in members if n.startswith("data.tar")), None)
        if not control or not data:
            raise DebError(_("The .deb package is damaged."))
        self.read_control(control, *members[control])
        self.data = (data, *members[data])
        return self

    def read_control(self, name, start, size):
        if size > MAX_META:
            raise DebError(_("The .deb package is damaged."))
        raw = io.BufferedReader(Part(self.f, start, size))
        try:
            with tarfile.open(fileobj=raw, mode=tar_mode(name)) as t:
                for m in t:
                    rel = clean(m.name)
                    if rel is None or not m.isfile():
                        continue
                    if rel == "control":
                        if m.size > MAX_META:
                            raise DebError(_("The .deb package is damaged."))
                        text = t.extractfile(m).read().decode("utf-8", "replace")
                        self.fields = parse_control(text)
                    elif rel in SCRIPTS:
                        self.scripts.append(rel)
                        if rel == "postinst" and m.size <= MAX_META:
                            self.postinst = t.extractfile(m).read().decode("utf-8", "replace")
        except (tarfile.TarError, EOFError, OSError, ValueError) as e:
            raise DebError(_("The .deb package is damaged.") + f" ({e})") from None
        pkg = self.fields.get("Package", "")
        if not NAME_RE.match(pkg) or len(pkg) > 100:
            raise DebError(_("The .deb package has an invalid name: %s") % pkg)
        arch = self.fields.get("Architecture", "")
        if arch not in ("amd64", "all"):
            raise DebError(_("The .deb package is for a different kind of computer (%s), not for this one (amd64).")
                           % (arch or "?"))
        self.version = lux_version(self.fields.get("Version", ""))

    def read_data(self):
        """Rozbali data.tar do jednoho necomprimovaneho souboru (nahodny pristup pro ELF) a projde cleny."""
        name, start, size = self.data
        self.spool = os.path.join(self.work, "data.tar")
        raw = io.BufferedReader(Part(self.f, start, size), 1 << 20)
        try:
            with tarfile.open(fileobj=raw, mode=tar_mode(name)) as src, \
                    tarfile.open(self.spool, "w", format=tarfile.PAX_FORMAT) as dst:
                for m in src:
                    if m.isfile():
                        dst.addfile(m, src.extractfile(m))
                    else:
                        dst.addfile(m)
        except (tarfile.TarError, EOFError, OSError, ValueError) as e:
            raise DebError(_("The .deb package is damaged.") + f" ({e})") from None
        self.tar = tarfile.open(self.spool, "r")
        seen = set()
        for m in self.tar.getmembers():
            orig = clean(m.name)
            if orig is None:
                continue
            rel = map_path(orig)
            if dropped(rel) or dropped(orig):
                continue
            if m.isdir():
                self.dirs.setdefault(rel, m)
                continue
            if not (m.isfile() or m.issym() or m.islnk()):
                raise DebError(_("The .deb package contains a special file that is not supported: %s") % orig)
            if rel in seen:
                continue
            seen.add(rel)
            mode = m.mode & 0o7777
            if mode & 0o6000:
                self.setuid.append("/" + rel)
            mode &= 0o1755 if m.isfile() else 0o777
            linkname = None
            if m.issym():
                linkname = map_symlink(orig, rel, m.linkname)
            elif m.islnk():
                target = clean(m.linkname)
                if target is None:
                    raise DebError(_("The .deb package is damaged."))
                linkname = map_path(target)
            self.entries.append(Entry(orig, rel, m, mode, linkname))
            if sensitive(rel):
                self.system.append("/" + rel)
            if m.isfile():
                self.size += m.size
                self.bundled.add(posixpath.basename(rel))
                self.scan_file(rel, m)
        # pevne odkazy libalpm pri instalaci tise vynecha (soubor chybi): zapsat jako kopii ciloveho souboru
        files = {e.rel: e for e in self.entries if e.member.isfile()}
        for e in list(self.entries):
            if e.member.islnk():
                target = files.get(e.linkname)
                if target is None:
                    raise DebError(_("The .deb package is damaged."))
                e.member, e.linkname, e.mode = target.member, None, target.mode
                self.size += target.member.size
                self.bundled.add(posixpath.basename(e.rel))

    def add_commands(self):
        """Prikaz v /usr/bin, ktery skript postinst vytvori odkazem (electron-builder: ln -sf nebo
        update-alternatives --install). Skript se nespousti - jen se z nej precte cil a odkaz je soucasti baliku."""
        q = r"['\"]?"
        pairs = []
        for m in re.finditer(r"update-alternatives\s+--install\s+" + q + r"(/usr/bin/[\w.+-]+)" + q + r"\s+" + q
                             + r"[\w.+-]+" + q + r"\s+" + q + r"(/[^'\"\s;|&]+)", self.postinst):
            pairs.append((m.group(1), m.group(2)))
        for m in re.finditer(r"\bln\s+-s[fnT]*\s+" + q + r"(/[^'\"\s;|&]+)" + q + r"\s+" + q
                             + r"(/usr/bin/[\w.+-]+)", self.postinst):
            pairs.append((m.group(2), m.group(1)))
        have = {e.rel for e in self.entries}
        files = {e.rel for e in self.entries if e.member.isfile()}
        for link, target in pairs:
            rel = clean(link.lstrip("/"))
            dest = map_path(clean(target.lstrip("/")) or "")
            if not rel or rel in have or dest not in files:
                continue
            info = tarfile.TarInfo(rel)
            info.type, info.linkname, info.mtime = tarfile.SYMTYPE, "/" + dest, int(time.time())
            self.entries.append(Entry(rel, rel, info, 0o777, "/" + dest))
            have.add(rel)
            self.commands.append("/" + rel)

    def scan_file(self, rel, m):
        f = self.tar.extractfile(m)
        info = elf_info(f, m.size)
        if info:
            self.elf_needed.update(info["needed"])
            if info["soname"]:
                self.bundled.add(info["soname"])
            return
        if rel.startswith("usr/share/applications/") and rel.endswith(".desktop") and m.size <= MAX_META:
            f.seek(0)
            text = f.read().decode("utf-8", "replace")
            self.desktops[rel] = text.replace(DEBIAN_LIBDIR, "/usr/lib/")
            if self.desktops[rel] != text:
                self.rewritten.append("/" + rel)

    def rewrite_text(self, e):
        """Spoustece a skripty v /usr/bin s cestou /usr/lib/x86_64-linux-gnu -> /usr/lib."""
        if e.rel in self.desktops and e.member.name.endswith(".desktop"):
            return self.desktops[e.rel].encode("utf-8")
        if e.rel.startswith("usr/bin/") and e.member.size <= MAX_META:
            f = self.tar.extractfile(e.member)
            data = f.read()
            if data.startswith(b"#!") and DEBIAN_LIBDIR.encode() in data:
                self.rewritten.append("/" + e.rel)
                return data.replace(DEBIAN_LIBDIR.encode(), b"/usr/lib/")
        return None

    # -- souhrn --
    def launchers(self):
        out = []
        for rel, text in sorted(self.desktops.items()):
            entry = {}
            group = False
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("["):
                    group = line == "[Desktop Entry]"
                    continue
                if group and "=" in line:
                    k, _sep, v = line.partition("=")
                    entry.setdefault(k.strip(), v.strip())
            if entry.get("Type", "Application") != "Application":
                continue
            out.append({"desktop": "/" + rel, "name": entry.get("Name", ""), "icon": entry.get("Icon", ""),
                        "exec": entry.get("Exec", ""),
                        "hidden": entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true"})
        return out

    def icon_entry(self, icon):
        if not icon:
            return None
        files = {e.rel: e for e in self.entries if e.member.isfile() or e.member.issym()}
        if icon.startswith("/"):
            rel = map_path(icon.lstrip("/"))
            return files.get(rel)
        best = None
        for e in files.values():
            m = re.match(r"^usr/share/icons/hicolor/(\d+)x\d+/apps/" + re.escape(icon) + r"\.(png|svg)$", e.rel)
            score = None
            if m:
                score = min(int(m.group(1)), 512)
            elif re.match(r"^usr/share/icons/hicolor/scalable/apps/" + re.escape(icon) + r"\.svg$", e.rel):
                score = 1000
            elif re.match(r"^usr/share/pixmaps/" + re.escape(icon) + r"\.(png|svg)$", e.rel):
                score = 1
            if score is not None and e.member.isfile() and (best is None or score > best[0]):
                best = (score, e)
        return best[1] if best else None

    def save_icon(self, icon_dir, icon):
        e = self.icon_entry(icon)
        if e is None or not e.member.isfile() or e.member.size > MAX_META:
            return None
        ext = os.path.splitext(e.rel)[1] or ".png"
        os.makedirs(icon_dir, exist_ok=True)
        path = os.path.join(icon_dir, self.name() + ext)
        with open(path, "wb") as out:
            out.write(self.tar.extractfile(e.member).read())
        return path

    def name(self):
        return self.fields["Package"] + SUFFIX

    def arch(self):
        return "x86_64" if self.fields.get("Architecture") == "amd64" else "any"

    # -- zapis baliku --
    def pkginfo(self, depends):
        summary, _long = description(self.fields.get("Description", ""))
        lines = [f"# Generated by lux_deb.py from {os.path.basename(self.path)}",
                 f"pkgname = {self.name()}", f"pkgbase = {self.name()}", f"xdata = pkgtype=pkg",
                 f"pkgver = {self.version}", f"pkgdesc = {summary or self.fields['Package']}"]
        home = self.fields.get("Homepage", "")
        if re.match(r"^https?://\S+$", home):
            lines.append(f"url = {home}")
        lines += [f"builddate = {int(time.time())}",
                  "packager = " + re.sub(r"[\n\r]", " ", ("LuxOS .deb import (" + self.fields.get("Maintainer", "?") + ")")[:200]),
                  f"size = {self.size}", f"arch = {self.arch()}", "license = custom", f"group = {GROUP}"]
        lines += [f"depend = {d}" for d in depends]
        return ("\n".join(lines) + "\n").encode("utf-8")

    def write(self, out_path, depends):
        now = int(time.time())
        mtree = ["#mtree", "/set type=file uid=0 gid=0 mode=644"]
        all_dirs = set(self.dirs)
        for e in self.entries:
            parent = posixpath.dirname(e.rel)
            while parent:
                all_dirs.add(parent)
                parent = posixpath.dirname(parent)
        # upravene texty (cesta Debianu) predem: velikost v .PKGINFO musi odpovidat obsahu
        texts = {}
        for e in self.entries:
            if e.member.isfile():
                data = self.rewrite_text(e)
                if data is not None:
                    texts[e.rel] = data
                    self.size += len(data) - e.member.size
        tmp = out_path + ".part"
        with tarfile.open(tmp, "w:zst", format=tarfile.GNU_FORMAT) as t:
            def add(info, data=None):
                info.uid = info.gid = 0
                info.uname = info.gname = "root"
                t.addfile(info, data)

            info = self.pkginfo(depends)
            ti = tarfile.TarInfo(".PKGINFO")
            ti.size, ti.mtime, ti.mode = len(info), now, 0o644
            add(ti, io.BytesIO(info))
            mtree.append(f"./.PKGINFO time={now}.0 size={len(info)} sha256digest={hashlib.sha256(info).hexdigest()}")
            for d in sorted(all_dirs):
                ti = tarfile.TarInfo(d)
                ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                src = self.dirs.get(d)
                ti.mtime = int(src.mtime) if src else now
                add(ti)
                mtree.append(f"{mtree_name(d)} time={ti.mtime}.0 mode=755 type=dir")
            for e in self.entries:
                m = e.member
                ti = tarfile.TarInfo(e.rel)
                ti.mtime = int(m.mtime)
                ti.mode = e.mode
                if m.issym():
                    ti.type, ti.linkname, ti.mode = tarfile.SYMTYPE, e.linkname, 0o777
                    add(ti)
                    mtree.append(f"{mtree_name(e.rel)} time={ti.mtime}.0 mode=777 type=link link={mtree_escape(e.linkname)}")
                    continue
                data = texts.get(e.rel)
                if data is not None:
                    ti.size = len(data)
                    reader = HashReader(io.BytesIO(data))
                else:
                    ti.size = m.size
                    reader = HashReader(self.tar.extractfile(m))
                add(ti, reader)
                mode = "" if ti.mode == 0o644 else " mode=%o" % ti.mode
                mtree.append(f"{mtree_name(e.rel)} time={ti.mtime}.0{mode} size={ti.size} sha256digest={reader.sha.hexdigest()}")
            body = gzip.compress(("\n".join(mtree) + "\n").encode("utf-8"), mtime=0)
            ti = tarfile.TarInfo(".MTREE")
            ti.size, ti.mtime, ti.mode = len(body), now, 0o644
            add(ti, io.BytesIO(body))
        os.replace(tmp, out_path)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def userns_sandbox():
    """Electron/Chromium bez setuid chrome-sandbox potrebuje uzivatelske namespaces."""
    for p, bad in (("/proc/sys/kernel/unprivileged_userns_clone", "0"), ("/proc/sys/user/max_user_namespaces", "0")):
        try:
            with open(p) as f:
                if f.read().strip() == bad:
                    return False
        except OSError:
            pass
    return True


def convert(deb_path, out_dir, icon_dir=None):
    os.makedirs(out_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix=".lux-deb-", dir=out_dir)
    try:
        deb = Deb(deb_path, work).open()
        deb.read_data()
        deb.add_commands()
        if not deb.entries:
            raise DebError(_("The .deb package contains no files."))
        needed = sorted(n for n in deb.elf_needed if n not in deb.bundled)
        depends, missing = resolve_libraries(needed)
        name = deb.name()
        out = os.path.join(out_dir, f"{name}-{deb.version.replace(':', '_')}-{deb.arch()}.pkg.tar.zst")
        deb.write(out, depends)
        summary, long_desc = description(deb.fields.get("Description", ""))
        launchers = deb.launchers()
        main = next((x for x in launchers if not x["hidden"]), launchers[0] if launchers else None)
        warnings = []
        if deb.scripts:
            warnings.append({"kind": "scripts", "items": deb.scripts})
        if deb.setuid:
            warnings.append({"kind": "setuid", "items": deb.setuid,
                             "sandbox": userns_sandbox()})
        if deb.system:
            warnings.append({"kind": "system", "items": deb.system})
        if missing:
            warnings.append({"kind": "missing", "items": missing})
        if not any(not x["hidden"] for x in launchers):
            warnings.append({"kind": "nolauncher", "items": []})
        result = {"package": out, "sha256": sha256_file(out), "name": name, "deb_name": deb.fields["Package"],
                  "title": (main or {}).get("name") or deb.fields["Package"], "version": deb.version,
                  "deb_version": deb.fields.get("Version", ""), "summary": summary, "description": long_desc,
                  "homepage": deb.fields.get("Homepage", ""), "maintainer": deb.fields.get("Maintainer", ""),
                  "size": deb.size, "arch": deb.arch(), "depends": depends, "missing": missing,
                  "launchers": launchers, "commands": deb.commands, "warnings": warnings, "rewritten": deb.rewritten, "icon": None}
        if icon_dir and main:
            result["icon"] = deb.save_icon(icon_dir, main["icon"])
        deb.tar.close()
        deb.f.close()
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summary_text(r):
    lines = [_("Package %s %s (from %s %s)") % (r["name"], r["version"], r["deb_name"], r["deb_version"])]
    if r["summary"]:
        lines.append("  " + r["summary"])
    lines.append("  " + _("Size: %s") % human_size(r["size"]))
    if r["depends"]:
        lines.append("  " + _("Needs from the repository: %s") % ", ".join(r["depends"]))
    for w in r["warnings"]:
        lines.append("! " + warning_text(w))
    return "\n".join(lines)


def human_size(n):
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return str(n)


def short_list(items, limit=4):
    text = ", ".join(items[:limit])
    return text + (" …" if len(items) > limit else "")


def warning_text(w):
    kind, items = w["kind"], w["items"]
    if kind == "scripts":
        return _("The package's own setup scripts are not run (%s). Most apps work without them.") % short_list(items)
    if kind == "setuid":
        if w.get("sandbox", True):
            return _("Special administrator rights were removed from: %s") % short_list(items)
        return _("Special administrator rights were removed from: %s. The app may not start without them.") % short_list(items)
    if kind == "system":
        return _("The package changes system settings: %s") % short_list(items)
    if kind == "missing":
        return _("Some libraries were not found: %s. The app may not start.") % short_list(items)
    if kind == "nolauncher":
        return _("The package has no app for the Launchpad, it is used from Terminal.")
    return kind


def main(argv=None):
    p = argparse.ArgumentParser(prog="lux_deb.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("convert")
    c.add_argument("deb")
    c.add_argument("outdir")
    c.add_argument("--json", action="store_true")
    c.add_argument("--icon-dir")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        r = convert(args.deb, args.outdir, args.icon_dir)
    except DebError as e:
        if args.json:
            print(json.dumps({"error": str(e)}))
        else:
            print(str(e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print(summary_text(r), file=sys.stderr)
        print(r["package"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
