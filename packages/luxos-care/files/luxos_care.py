"""LuxOS Care - system bez udrzby: automaticke aktualizace, zalozni jadro a samooprava.

Rezim je v /etc/luxos/care.conf (MODE=carefree|classic, chybi = carefree):

  carefree  aktualizace se instaluji samy (ne na merenem pripojeni, ne na baterii pod 40 %),
            zname problemy se opravi pravidly, nezname vybere LuxAI Flash z bezpecneho katalogu
  classic   jen kontrola a upozorneni ("N aktualizaci k dispozici", nalezene problemy)

Stav pro aplikaci a relaci (vse citelne pro uzivatele, nic tajneho):
  /var/lib/luxos-care/state.json     posledni aktualizace, cekajici aktualizace, problemy
  /var/lib/luxos-care/events.json    posledni udalosti pro upozorneni (luxos-hub)
  /var/lib/luxos-care/history.jsonl  auditni zaznam (aktualizace, opravy, rozhodnuti AI)
  /run/luxos-care/progress.json      prubeh prave bezici aktualizace

LUXOS_CARE_ROOT predradi vsem cestam jiny koren (testy).
"""
import collections
import contextlib
import fcntl
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = os.environ.get("LUXOS_CARE_ROOT", "").rstrip("/")


def P(path):
    """Cesta v (pripadne testovacim) koreni."""
    return ROOT + path


CONF = "/etc/luxos/care.conf"
ESP_CONF = "/etc/luxos/esp.conf"
STATE_DIR = "/var/lib/luxos-care"
RUN_DIR = "/run/luxos-care"
STATE = STATE_DIR + "/state.json"
EVENTS = STATE_DIR + "/events.json"
HISTORY = STATE_DIR + "/history.jsonl"
PROGRESS = RUN_DIR + "/progress.json"
LOCK = RUN_DIR + "/lock"
KSTATE = STATE_DIR + "/kernel"
STAGING = KSTATE + "/staging"
MODULES = "/usr/lib/modules"
MKINITCPIO_HOOK = "/usr/share/libalpm/scripts/mkinitcpio"
DB_LOCK = "/var/lib/lux/db.lck"
ENGINE_LOG = "/var/log/lux.log"
UNFINISHED = "/var/lib/lux/unfinished"      # packages of an interrupted update, written by lux
PKG_CACHE = "/var/cache/lux/pkg"
# Nastroje jadra lux (lux-engine, lux-engine-key, lux-engine-conf) jsou mimo PATH. Spoustene prikazy
# (lux, lux-engine) i hooky transakci je dostanou v PATH (engine_env); proces sam PATH nemeni (modul
# nacita i aplikace v relaci uzivatele). Konfiguraci jadra (/run/lux/engine.conf) zajisti nastroje samy.
ENGINE_BIN = "/usr/lib/lux/alpm/bin"
ENGINE = ENGINE_BIN + "/lux-engine"


def engine_env(**extra):
    """Prostredi pro spoustene prikazy: PATH s nastroji jadra na zacatku (bez duplicit)."""
    path = [p for p in os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/bin").split(":")
            if p and p != ENGINE_BIN]
    return dict(os.environ, PATH=":".join([ENGINE_BIN] + path), **extra)
GRUBENV = "/boot/grub/grubenv"
GRUB_PREV_DIR = "/boot/luxos-prev"

MODES = ("carefree", "classic")
BATTERY_MIN = 40            # % - pod touto hranici bez nabijeni se neaktualizuje
UPDATE_EVERY = 20 * 3600    # automaticka aktualizace nejvys jednou za den
CHECK_EVERY = 20 * 3600     # klasicky rezim: kontrola aktualizaci jednou za den
BACKOFF_BASE = 3600
BACKOFF_MAX = 24 * 3600
AI_ACTIONS_PER_DAY = 3
NOTIFY_FAIL_AFTER = 3       # upozornit az po N neuspesnych pokusech za sebou


def log(msg):
    print(f"luxos-care: {msg}", file=sys.stderr, flush=True)


def now():
    return int(time.time())


# ---- konfigurace -------------------------------------------------------------------------
def read_kv(path):
    d = {}
    try:
        with open(P(path)) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return d


def config():
    c = read_kv(CONF)
    if c.get("MODE") not in MODES:
        c["MODE"] = "carefree"
    c.setdefault("KERNEL", read_kv(ESP_CONF).get("KERNEL") or "linux-zen")
    return c


def mode():
    return config()["MODE"]


def set_mode(m):
    if m not in MODES:
        raise ValueError(m)
    path = P(CONF)
    lines, found = [], False
    try:
        with open(path) as f:
            for line in f:
                if line.strip().startswith("MODE="):
                    if not found:
                        lines.append(f"MODE={m}\n")
                    found = True
                else:
                    lines.append(line)
    except OSError:
        lines = ["# LuxOS Care - carefree (automatic updates and repairs) | classic (notify only)\n"]
    if not found:
        lines.append(f"MODE={m}\n")
    atomic_write(path, "".join(lines), 0o644)


# ---- planovac procesu (sched_ext) ----------------------------------------------------------
# /etc/luxos/scheduler.conf (balik luxos-tweaks): SCHEDULER=lavd|default, v system.lsl
# kernel.scheduler = "lavd" | "default". Spousti ho luxos-scheduler.service; chyba = normalni
# planovac jadra (EEVDF), start pocitace na nem nikdy neceka.
SCHED_CONF = "/etc/luxos/scheduler.conf"
SCHED_UNIT = "luxos-scheduler.service"
SCHED_SYS = "/sys/kernel/sched_ext"
SCHED_DEFAULT = "lavd"
SCHED_NAME_RE = re.compile(r"^[a-z0-9_]{1,32}$")


def scheduler_setting():
    v = read_kv(SCHED_CONF).get("SCHEDULER", "").strip().lower() or SCHED_DEFAULT
    return v if SCHED_NAME_RE.match(v) else SCHED_DEFAULT


def scheduler_valid(name):
    """default nebo nainstalovany planovac scx_<name> (lavd z balicku scx-scheds)."""
    if name == "default":
        return True
    return bool(SCHED_NAME_RE.match(name or "")) and os.access(P(f"/usr/bin/scx_{name}"), os.X_OK)


def set_scheduler(name):
    if not scheduler_valid(name):
        raise ValueError(name)
    set_conf_key(SCHED_CONF, "SCHEDULER", name)


def scheduler_running():
    """(podpora v jadre, jmeno bezici planovace sched_ext nebo "")."""
    try:
        with open(P(SCHED_SYS + "/state")) as f:
            state = f.read().strip()
    except OSError:
        return False, ""
    if state != "enabled":
        return True, ""
    try:
        with open(P(SCHED_SYS + "/root/ops")) as f:
            return True, f.read().strip() or "sched_ext"
    except OSError:
        return True, "sched_ext"


# ---- skryta nabidka zavadece (jednorazovy krok LuxOS 1.0) ------------------------------------
# Instalator do 1.0 psal pro GRUB (BIOS) GRUB_TIMEOUT=1 se skrytou nabidkou; nove 0 (nabidka:
# drzet Shift / mackat Esc). Meni se jen nase vychozi hodnota - vlastni nastaveni uzivatele zustava.
# systemd-boot mel na celem disku timeout 0 od zacatku; 3 s pri jinych systemech zustavaji.
GRUB_DEFAULTS = "/etc/default/grub"
BOOT_MENU_DONE = STATE_DIR + "/boot-menu-fast"
_GRUB_KEY_RE = re.compile(r"^\s*(GRUB_TIMEOUT|GRUB_TIMEOUT_STYLE|GRUB_DISTRIBUTOR)=(.*)$")


def grub_fast_menu(text):
    """Text /etc/default/grub s GRUB_TIMEOUT=0, pokud ma jeste vychozi hodnoty LuxOS, jinak None."""
    vals = {}
    for line in text.splitlines():
        m = _GRUB_KEY_RE.match(line)
        if m:
            vals[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    if (vals.get("GRUB_DISTRIBUTOR") != "LuxOS" or vals.get("GRUB_TIMEOUT") != "1"
            or vals.get("GRUB_TIMEOUT_STYLE") != "hidden"):
        return None
    return re.sub(r"(?m)^(\s*)GRUB_TIMEOUT=.*$", r"\1GRUB_TIMEOUT=0", text)


def boot_menu_migrate():
    """Jednou po aktualizaci (luxos-care.install): GRUB_TIMEOUT 1 -> 0. 0 = hotovo nebo neni co delat."""
    if os.path.exists(P(BOOT_MENU_DONE)):
        return 0
    try:
        with open(P(GRUB_DEFAULTS)) as f:
            old = f.read()
    except OSError:
        old = None
    new = grub_fast_menu(old) if old else None
    if new is not None and os.path.isfile(P("/boot/grub/grub.cfg")) and have("grub-mkconfig"):
        atomic_write(P(GRUB_DEFAULTS), new, 0o644)
        rc, out = run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"], timeout=300)
        if rc != 0:
            # Puvodni stav zpet, priste znovu
            atomic_write(P(GRUB_DEFAULTS), old, 0o644)
            log(f"grub-mkconfig failed: {out[-500:]}")
            return 1
        history("boot_menu", timeout=0)
    atomic_write(P(BOOT_MENU_DONE), f"{now()}\n", 0o644)
    return 0


# ---- soubory stavu -----------------------------------------------------------------------
def replace_file(tmp, dst):
    """Renames tmp to dst and saves it. On FAT the name leads to the deleted old content until the file itself is saved."""
    os.replace(tmp, dst)
    for path in (dst, os.path.dirname(dst) or "."):
        with contextlib.suppress(OSError):
            fd = os.open(path, os.O_RDONLY)
            os.fsync(fd)
            os.close(fd)


def atomic_write(path, text, mode_bits=0o644):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode_bits)
        replace_file(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def safe_copy(src, dst, tmp_suffix=".new"):
    """Kopie na EFI/boot oddil: docasny soubor, fsync, kontrola velikosti, atomicke prejmenovani.
    Pri chybe (napr. plny oddil) docasny soubor smaze a vyhodi OSError - stary dst zustava beze zmeny."""
    tmp = dst + tmp_suffix
    try:
        shutil.copyfile(src, tmp)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        if os.path.getsize(tmp) != os.path.getsize(src):
            raise OSError(f"short copy of {src}")
        replace_file(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path, default):
    try:
        with open(P(path)) as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(path, data):
    atomic_write(P(path), json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def load_state():
    return read_json(STATE, {})


def save_state(st):
    write_json(STATE, st)


def update_state(**kw):
    st = load_state()
    st.update(kw)
    save_state(st)
    return st


def add_event(kind, **data):
    """Udalost pro upozorneni v relaci; luxos-hub si pamatuje posledni videne seq."""
    ev = read_json(EVENTS, {"seq": 0, "events": []})
    ev["seq"] = int(ev.get("seq", 0)) + 1
    item = {"seq": ev["seq"], "time": now(), "kind": kind}
    item.update(data)
    ev["events"] = (ev.get("events") or [])[-49:] + [item]
    write_json(EVENTS, ev)
    return item


def history(kind, **data):
    """Auditni zaznam (jeden JSON na radek), drzi se poslednich 1000 zaznamu."""
    item = {"time": now(), "kind": kind}
    item.update(data)
    path = P(HISTORY)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    try:
        if os.path.getsize(path) > 512 * 1024:
            with open(path) as f:
                lines = f.readlines()[-1000:]
            # seznamy baliku (changes) jsou dlouhe: drzet i velikost, ne jen pocet zaznamu
            size = sum(len(x.encode()) for x in lines)
            while len(lines) > 10 and size > 512 * 1024:
                size -= len(lines.pop(0).encode())
            atomic_write(path, "".join(lines))
    except OSError:
        pass
    # LuxOS Recovery (LUXOS_CARE_QUIET=1): zaznam jen do historie, ne technicky radek na obrazovku
    if not os.environ.get("LUXOS_CARE_QUIET"):
        short = {k: (len(v) if k == "changes" else v) for k, v in data.items()}
        log(f"{kind}: {json.dumps(short, ensure_ascii=False)}")
    return item


def read_history(limit=200):
    out = []
    try:
        with open(P(HISTORY)) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out[-limit:]


# ---- co se zmenilo: balicky k zaznamu historie (okno Aktualizace softwaru je ukaze po kliknuti) -----
# "[2026-11-16T17:55:01+0100] [ALPM] upgraded xfwm4 (4.20.0-2.2 -> 4.20.0-2.4)"
ALPM_CHANGE_RE = re.compile(r"^\[([^\]]+)\] \[ALPM\] (installed|upgraded|downgraded|reinstalled|removed) (\S+) \((.*)\)$")


def engine_log_size():
    try:
        return os.path.getsize(P(ENGINE_LOG))
    except OSError:
        return 0


def log_time(stamp):
    """Cas radku zaznamu jadra ("2026-11-16T17:55:01+0100") -> epocha, 0 = neznamy."""
    import datetime
    try:
        return int(datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except ValueError:
        return 0


def parse_engine_changes(lines, start=0, end=0):
    """[{name, action, old, new}] serazene podle nazvu z radku zaznamu jadra, volitelne jen v casovem okne
    start..end. Vic zmen jednoho baliku (klice a pak cela aktualizace) = jedna: prvni stara a posledni
    nova verze; nainstalovany a hned odstraneny balicek zmizi."""
    out = {}
    for line in lines:
        m = ALPM_CHANGE_RE.match(line.rstrip("\n"))
        if not m:
            continue
        stamp, action, name, vers = m.groups()
        if start or end:
            t = log_time(stamp)
            if not t or (start and t < start) or (end and t > end):
                continue
        if action in ("upgraded", "downgraded"):
            old, _sep, new = vers.partition(" -> ")
        elif action == "removed":
            old, new = vers, ""
        elif action == "reinstalled":
            old = new = vers
        else:
            old, new = "", vers
        prev = out.get(name)
        if prev:
            old = prev["old"]
            if not old and not new:
                del out[name]
                continue
            if not old:
                action = "installed"
            elif not new:
                action = "removed"
            elif old == new:
                action = "reinstalled"
            elif action not in ("upgraded", "downgraded"):
                action = prev["action"] if prev["action"] in ("upgraded", "downgraded") else "upgraded"
        out[name] = {"name": name, "action": action, "old": old, "new": new}
    return [out[k] for k in sorted(out)]


def read_log_end(path, limit=8 * 1024 * 1024, offset=None):
    """Radky zaznamu (jen cteni): od offset (zmenseny soubor = novy zaznam od zacatku), jinak konec."""
    try:
        with open(P(path), "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            start = max(0, size - limit)
            if offset is not None and offset <= size:
                start = max(start, offset)
            f.seek(start)
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    if start and (offset is None or start != offset) and lines:
        lines = lines[1:]                     # prvni radek je useknuty
    return lines


def engine_changes_since(offset):
    """Zmeny baliku zapsane do zaznamu jadra od offset (engine_log_size() pred transakci)."""
    return parse_engine_changes(read_log_end(ENGINE_LOG, offset=offset))


def history_changes(h, since=0):
    """Zmeny baliku k zaznamu historie: ulozene pri transakci (od LuxOS 1.0.3), u starsich aktualizaci
    dohledane v zaznamu jadra (jen cteni) v okne pred casem zaznamu (nejvys 3 h, ne pred predchozi
    aktualizaci `since`) a omezene na ulozene nazvy. Bez verzi aspon nazvy; None = nic nevime."""
    if isinstance(h.get("changes"), list):
        return h["changes"]
    if h.get("kind") != "update" or not h.get("ok", True):
        return None
    t = int(h.get("time") or 0)
    names = {n for n in (h.get("packages") or []) if isinstance(n, str)}
    if t:
        start = max(t - 3 * 3600, int(since or 0) + 1)
        # starsi zaznam spravce baliku presunul lux-engine-migrate do lux.log, staci jeden soubor
        ch = parse_engine_changes(read_log_end(ENGINE_LOG), start, t + 120)
        if names:
            ch = [c for c in ch if c["name"] in names]
        if ch:
            return ch
    if names:
        return [{"name": n, "action": "upgraded", "old": "", "new": ""} for n in sorted(names)]
    return None


def package_desktop_files(name, version=""):
    """Soubory .desktop baliku podle mistni databaze (/var/lib/lux/local/<nazev>-<verze>/files)."""
    import glob
    base = P("/var/lib/lux/local")
    dirs = [os.path.join(base, f"{name}-{version}")] if version else []
    if not dirs or not os.path.isdir(dirs[0]):
        # verze bez "-" v pkgver: zbytek za nazvem je presne "verze-vydani"
        dirs = [d for d in glob.glob(os.path.join(glob.escape(base), glob.escape(name) + "-*"))
                if os.path.basename(d)[len(name) + 1:].count("-") == 1]
    out = []
    for d in dirs[:1]:
        try:
            with open(os.path.join(d, "files"), errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("usr/share/applications/") and line.endswith(".desktop") \
                            and line.count("/") == 3:
                        out.append(P("/" + line))
        except OSError:
            pass
    return out


def set_progress(phase, fraction, text="", **extra):
    data = {"phase": phase, "fraction": round(max(0.0, min(1.0, fraction)), 3), "text": text,
            "pid": os.getpid(), "time": now()}
    data.update(extra)
    try:
        write_json(PROGRESS, data)
    except OSError:
        pass


def clear_progress():
    try:
        os.unlink(P(PROGRESS))
    except OSError:
        pass


class CareLock:
    """Jen jedna operace LuxOS Care najednou (aktualizace, kontrola, oprava)."""

    def __init__(self, wait=False):
        self.wait = wait
        self.fd = None

    def __enter__(self):
        os.makedirs(P(RUN_DIR), exist_ok=True)
        self.fd = os.open(P(LOCK), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except BlockingIOError:
            os.close(self.fd)
            self.fd = None
            raise
        return self

    def __exit__(self, *_a):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)


# ---- spousteni prikazu -------------------------------------------------------------------
def run(cmd, timeout=600, input=None, env=None):
    """(navratovy kod, vystup stdout+stderr). Nikdy nevyhazuje vyjimku."""
    e = engine_env(LC_ALL="C", LANG="C")
    if env:
        e.update(env)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input, env=e)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except OSError as ex:
        return 127, str(ex)


def have(cmd):
    return shutil.which(cmd) is not None


@contextlib.contextmanager
def system_writable():
    """Ochrana systemu (luxos_protect): /usr zapisovatelny jen po dobu bloku. Chyba ochrany operaci
    nezastavi tady - transakci pripadne zastavi hook 00-0-luxos-protect (AbortOnFail)."""
    with contextlib.ExitStack() as stack:
        try:
            import luxos_protect
            stack.enter_context(luxos_protect.writable())
        except Exception as e:  # noqa: BLE001
            log(f"protected system files stay read-only: {e}")
        yield


# ---- podminky pro automatickou aktualizaci -----------------------------------------------
def power_supplies(base="/sys/class/power_supply"):
    """(ac_online: True/False/None, [(kapacita %, status)]) ze sysfs."""
    ac, bats = None, []
    try:
        names = sorted(os.listdir(P(base)))
    except OSError:
        return None, []
    for n in names:
        d = os.path.join(P(base), n)

        def rd(f, d=d):
            try:
                with open(os.path.join(d, f)) as fh:
                    return fh.read().strip()
            except OSError:
                return ""
        typ = rd("type")
        if typ == "Mains" or (typ in ("USB", "USB_C", "USB_PD") and rd("online")):
            if rd("online") == "1":
                ac = True
            elif ac is None:
                ac = False
        elif typ == "Battery" and rd("scope") != "Device":     # baterie mysi apod. nepocitat
            cap = rd("capacity")
            if cap.isdigit():
                bats.append((int(cap), rd("status")))
    return ac, bats


def battery_ok(ac_online, batteries, minimum=BATTERY_MIN):
    """Smi se aktualizovat z hlediska napajeni? -> (ok, duvod)."""
    if not batteries:
        return True, ""                       # stolni pocitac
    if ac_online:
        return True, ""
    if any(st in ("Charging", "Full") for _c, st in batteries) and ac_online is not False:
        return True, ""
    level = sum(c for c, _s in batteries) / len(batteries)
    if level >= minimum:
        return True, ""
    return False, "battery"


# NM: NMMetered 0 unknown, 1 yes, 2 no, 3 guess-yes, 4 guess-no
def metered_value(text):
    """Hodnota z `busctl get-property ... Metered` ("u 1") nebo `nmcli -g GENERAL.METERED` ("yes (guessed)")."""
    t = (text or "").strip().lower()
    m = re.match(r"^u\s+(\d+)$", t)
    if m:
        return {"1": "yes", "3": "yes", "2": "no", "4": "no"}.get(m.group(1), "unknown")
    if t.startswith("yes"):
        return "yes"
    if t.startswith("no"):
        return "no"
    return "unknown"


def nm_metered():
    """'yes' kdyz je primarni pripojeni merene (Sporic dat nebo sdileni z telefonu)."""
    if have("busctl"):
        rc, out = run(["busctl", "get-property", "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
                       "org.freedesktop.NetworkManager", "Metered"], timeout=10)
        if rc == 0:
            v = metered_value(out)
            if v != "unknown":
                return v
    if have("nmcli"):
        rc, out = run(["nmcli", "-t", "-f", "DEVICE,STATE", "device"], timeout=10)
        vals = []
        for line in out.splitlines() if rc == 0 else []:
            dev, _s, st = line.partition(":")
            if st == "connected" and dev != "lo":
                rc2, m = run(["nmcli", "-g", "GENERAL.METERED", "device", "show", dev], timeout=10)
                if rc2 == 0:
                    vals.append(metered_value(m))
        if "yes" in vals:
            return "yes"
        if vals:
            return "no"
    return "unknown"


def nm_connectivity():
    """full | limited | portal | none | unknown (bez NetworkManageru: zkusi DNS)."""
    if have("nmcli"):
        rc, out = run(["nmcli", "-g", "CONNECTIVITY", "general"], timeout=15)
        if rc == 0 and out.strip():
            return out.strip().splitlines()[0]
    try:
        socket.setdefaulttimeout(5)
        socket.getaddrinfo("geo.mirror.pkgbuild.com", 443)
        return "full"
    except OSError:
        return "none"
    finally:
        socket.setdefaulttimeout(None)


def conditions_ok(env, manual=False):
    """Rozhodnuti, zda ted aktualizovat. env: metered, connectivity, ac, batteries. -> (ok, duvod)."""
    conn = env.get("connectivity", "unknown")
    # "limited" = neprosla jen kontrola NetworkManageru (jeden server, v nekterych sitich blokovany);
    # rucni aktualizaci to nebrani - kdyz sit opravdu nejde, ohlasi to stahovani
    if conn in ("none", "portal") or (conn == "limited" and not manual):
        return False, "offline"
    if manual:
        # rucni aktualizace: uzivatel rozhodl sam, ale nizkou baterii respektujeme
        ok, why = battery_ok(env.get("ac"), env.get("batteries") or [])
        if not ok:
            return False, why
        return True, ""
    if env.get("metered") == "yes":
        return False, "metered"
    ok, why = battery_ok(env.get("ac"), env.get("batteries") or [])
    if not ok:
        return False, why
    # Sporic baterie (luxos-powersaver): automaticky jen s nabijeckou
    bats = env.get("batteries") or []
    if env.get("powersaver") and bats and env.get("ac") is not True and \
            not any(st in ("Charging", "Full") for _c, st in bats):
        return False, "battery"
    return True, ""


def current_env():
    ac, bats = power_supplies()
    return {"metered": nm_metered(), "connectivity": nm_connectivity(), "ac": ac, "batteries": bats,
            "powersaver": os.path.exists(P("/run/luxos/powersaver"))}


def backoff(failures):
    """Pauza po N neuspesnych pokusech za sebou: 1 h, 2 h, 4 h ... max 24 h."""
    if failures <= 0:
        return 0
    return min(BACKOFF_MAX, BACKOFF_BASE * (2 ** (failures - 1)))


def update_due(st, t=None, every=UPDATE_EVERY):
    """Je cas na automatickou aktualizaci? (posledni uspech + odklad po chybach)."""
    t = now() if t is None else t
    nxt = int(st.get("next_attempt", 0) or 0)
    if t < nxt:
        return False
    last = int(st.get("last_success", 0) or 0)
    return t - last >= every


# ---- spravce baliku: blokovani a aktualizace ---------------------------------------------------
# stejne jako PKG_MANAGERS v /usr/bin/lux; navic samotny lux (mezi kroky transakce) a demoni pamac/PackageKit,
# kteri drzi db.lck - beh kohokoli z nich = zamek neni opusteny
PKG_MANAGERS = {"lux", "lux-engine", "lux-engine-key", "pacman", "yay", "paru", "pamac", "pacman-key", "makepkg",
                "pacstrap", "lux_alpm.py", "pamac-daemon", "packagekitd"}

# Transakce dela lux (libalpm: stejna databaze, podpisy a hooky jako jadro) ve strojovem rezimu;
# jeho vystup obsahuje i radky ve stylu jadra ("upgrading x...", "error: ...", "x: /f exists in
# filesystem"), takze prubeh i rozpoznani chyb zustavaji stejne. Bez lux/pyalpm se pouzije lux-engine.
LUX_ALPM = os.environ.get("LUXOS_CARE_LUX_ALPM", "/usr/lib/lux/lux_alpm.py")
_lux_ok = None


def lux_available():
    global _lux_ok
    if _lux_ok is None:
        _lux_ok = os.access(LUX_ALPM, os.X_OK) and run([LUX_ALPM, "available"], timeout=120)[0] == 0
    return _lux_ok


def lux_command(args):
    """Argumenty jadra, ktere LuxOS Care pouziva -> prikaz lux; None = jen lux-engine."""
    a = [x for x in args if x not in ("--noconfirm", "--noprogressbar")]
    base = [LUX_ALPM, "--machine", "-y", "--color=never"]
    if not a:
        return None
    op, rest = a[0], a[1:]
    if op == "-Syuw" and not rest:
        return base + ["upgrade", "--refresh", "--download-only"]
    if op == "-Su" and not rest:
        return base + ["upgrade"]
    if op == "-Syu" and not rest:
        return base + ["upgrade", "--refresh"]
    if op in ("-S", "-Sy") and rest:
        names = [x for x in rest if x != "--needed"]
        if names and all(PKG_RE.match(n) for n in names):
            return base + ["install"] + (["--refresh"] if op == "-Sy" else []) + \
                (["--needed"] if "--needed" in rest else []) + ["--"] + names
    if op == "-U" and len(rest) == 1 and rest[0].startswith("/"):
        return base + ["install", "--", rest[0]]
    return None


def pm(args):
    """Prikaz pro transakci: lux, kdyz je k dispozici, jinak lux-engine (bez otazek a progress baru)."""
    cmd = lux_command(args) if lux_available() else None
    return cmd or [ENGINE, "--noconfirm", "--noprogressbar", "--color", "never"] + \
        [x for x in args if x not in ("--noconfirm", "--noprogressbar")]


def engine_running():
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            with open(f"/proc/{pid}/comm") as f:
                if f.read().strip() in PKG_MANAGERS:
                    return True
        except OSError:
            pass
    return False


def stale_lock(lock_exists, manager_running, lock_age, min_age=120):
    """db.lck je opusteny (zadny spravce baliku nebezi a zamek neni cerstvy)."""
    return bool(lock_exists) and not manager_running and lock_age >= min_age


def remove_stale_lock():
    path = P(DB_LOCK)
    try:
        age = time.time() - os.stat(path).st_mtime
    except OSError:
        return False
    if stale_lock(True, engine_running(), age):
        os.unlink(path)
        return True
    return False


def check_updates_db():
    """Docasna databaze lux_alpm.py check-updates. Root (sluzby Pece) pouziva vlastni slozku
    v /var/lib/luxos-care: /tmp/lux-checkupdates-0 muze predem zalozit kdokoli (zablokoval by
    kontrolu aktualizaci a zaloha bez pyalpm by do ni zapisovala jako root). Bezny uzivatel
    stejnou cestu jako check_updates_db v lux_alpm."""
    if os.geteuid() == 0:
        return P(STATE_DIR + "/checkupdates")
    return os.path.join(os.environ.get("TMPDIR") or "/tmp", f"lux-checkupdates-{os.getuid()}")


def own_private_dir(path):
    """Slozka patri tomuto uzivateli, neni to odkaz a nikdo jiny do ni nesmi zapisovat."""
    st = os.lstat(path)
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022


def check_updates_engine():
    """Zaloha bez pyalpm: totez nastrojem jadra (docasna kopie databaze, systemova se nemeni)."""
    db = check_updates_db()
    try:
        os.makedirs(db, mode=0o700, exist_ok=True)
        if not own_private_dir(db):
            return 1, f"{db} does not belong to this user"
        os.makedirs(os.path.join(db, "sync"), mode=0o700, exist_ok=True)
        if not own_private_dir(os.path.join(db, "sync")):
            return 1, f"{db}/sync does not belong to this user"
        if not os.path.lexists(os.path.join(db, "local")):
            os.symlink("/var/lib/lux/local", os.path.join(db, "local"))
        for f in os.listdir("/var/lib/lux/sync"):
            src = os.path.join("/var/lib/lux/sync", f)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(db, "sync", f))
    except OSError as e:
        return 1, str(e)
    rc, out = run([ENGINE, "-Sy", "--dbpath", db, "--logfile", "/dev/null", "--disable-sandbox"], timeout=600)
    if rc != 0:
        return 1, out
    rc, out = run([ENGINE, "-Qu", "--dbpath", db], timeout=120)
    return (0 if out.strip() else 2), out


def check_updates():
    """Seznam cekajicich aktualizaci [(nazev, stara, nova)] bez zasahu do systemove databaze
    (lux check-updates synchronizuje do docasne kopie). None = nepodarilo se zjistit."""
    if not os.access(LUX_ALPM, os.X_OK):
        return None
    rc, out = run([LUX_ALPM, "--color=never", "check-updates", "--db", check_updates_db()], timeout=600)
    if rc == 3:
        rc, out = check_updates_engine()
    if rc not in (0, 2):          # 2 = zadne aktualizace
        return None
    res = []
    for line in out.splitlines():
        m = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)$", line.strip())
        if m:
            res.append(m.groups())
    return res


ENGINE_ERRORS = [
    ("unable to lock database", "locked"),
    ("could not lock database", "locked"),
    ("signature from", "keyring"),
    ("invalid or corrupted package (PGP signature)", "keyring"),
    ("unknown trust", "keyring"),
    ("required key missing from keyring", "keyring"),
    ("not enough free disk space", "disk"),
    ("No space left on device", "disk"),
    ("conflicting files", "conflict"),
    ("are in conflict", "conflict"),
    ("could not satisfy dependencies", "deps"),
    ("unable to satisfy dependency", "deps"),
    ("failed retrieving file", "network"),
    ("failed to synchronize all databases", "network"),
    ("Could not resolve host", "network"),
    ("download library error", "network"),
]


def classify_engine_error(output):
    for needle, kind in ENGINE_ERRORS:
        if needle.lower() in (output or "").lower():
            return kind
    return "unknown"


class Updater:
    """Aktualizace systemu: klice -> stazeni (-Syuw) -> instalace z cache (-Su). Bez castecnych aktualizaci."""

    def __init__(self, manual=False):
        self.manual = manual
        self.proc = None
        self.stopping = False
        self.output = []

    def stop(self, *_a):
        """SIGTERM (vypnuti): stahovani se prerusi, instalace se nechá dobehnout."""
        self.stopping = True
        p = self.proc
        if p is not None and getattr(p, "luxos_phase", "") == "download" and p.poll() is None:
            p.send_signal(signal.SIGINT)

    def transact(self, args, phase, total=0, sizes=None, base=0.0, span=1.0, timeout=7200):
        """Spusti transakci (lux, jinak lux-engine) a z vystupu pocita prubeh. Vraci (rc, vystup)."""
        cmd = pm(args)
        if phase != "download":
            with system_writable():
                return self._transact(cmd, args, phase, total, sizes, base, span, timeout)
        return self._transact(cmd, args, phase, total, sizes, base, span, timeout)

    def _transact(self, cmd, args, phase, total, sizes, base, span, timeout):
        if have("systemd-inhibit") and os.path.exists("/run/systemd/system") and phase == "install":
            cmd = ["systemd-inhibit", "--what=shutdown:sleep:handle-lid-switch", "--who=LuxOS",
                   "--why=Installing updates", "--mode=block"] + cmd
        env = engine_env(LC_ALL="C", LANG="C")
        out, done = [], [0]
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                         env=env, stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            return 127, str(e)
        self.proc.luxos_phase = phase
        stop_poll = threading.Event()
        if phase == "download" and sizes:
            threading.Thread(target=self._poll_download, args=(sizes, base, span, stop_poll), daemon=True).start()
        proc = self.proc
        expired = threading.Event()

        def expire():
            # Cteni radku muze cekat navzdy bez vystupu. Potomci take mohou drzet rouru
            # po skonceni spoustece (napr. systemd-inhibit). Instalace (-Su) se nesmi prerusit
            # tvrde hned: nejdriv SIGTERM, az po 30 s SIGKILL cele skupiny.
            expired.set()
            try:
                proc.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                pass
            def hard():
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if phase != "install":
                # stahovani se smi prerusit hned (nema rozdelanou transakci); potomci drzici vystupni
                # rouru nesmi drzet cekajici cteni
                hard()
            else:
                # instalace (-Su): nejdriv SIGTERM, az po 30 s SIGKILL cele skupiny
                t2 = threading.Timer(30, hard)
                t2.daemon = True
                t2.start()

        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        try:
            for line in proc.stdout:
                out.append(line)
                if phase == "install" and line.startswith(":: Running post-transaction hooks"):
                    set_progress("install", base + span, "hooks")
                elif phase == "install" and total:
                    if re.match(r"^(installing|upgrading|reinstalling|downgrading|removing) \S+\.\.\.", line):
                        done[0] += 1
                        name = line.split()[1].rstrip(".")
                        set_progress("install", base + span * min(1.0, done[0] / total), name,
                                     done=done[0], total=total)
            rc = proc.wait()
        finally:
            timer.cancel()
            stop_poll.set()
        close = getattr(proc.stdout, "close", None)
        if close:
            close()
        self.proc = None
        if expired.is_set():
            rc = 124
            out.append(f"\nluxos-care: command timed out after {timeout:g} seconds\n")
        text = "".join(out)
        self.output.append(text[-20000:])
        return rc, text

    def _poll_download(self, sizes, base, span, stop):
        total = sum(sizes.values()) or 1
        while not stop.wait(0.7):
            got = 0
            for root, _d, files in os.walk(PKG_CACHE):
                if root.count(os.sep) - PKG_CACHE.count(os.sep) > 1:
                    continue
                for fn in files:
                    name = fn[:-5] if fn.endswith(".part") else fn
                    if name in sizes:
                        try:
                            got += min(os.path.getsize(os.path.join(root, fn)), sizes[name])
                        except OSError:
                            pass
            set_progress("download", base + span * min(1.0, got / total), "", bytes=got, total_bytes=total)

    def download_plan(self):
        """{nazev souboru: velikost} pro balicky, ktere jeste nejsou v cache."""
        rc, out = run([ENGINE, "-Sup", "--print-format", "%l %s"], timeout=120)
        sizes = {}
        if rc != 0:
            return sizes
        for line in out.splitlines():
            parts = line.split()
            if len(parts) == 2 and "://" in parts[0] and parts[1].isdigit():
                fn = parts[0].rsplit("/", 1)[-1]
                if not os.path.exists(os.path.join(PKG_CACHE, fn)):
                    sizes[fn] = int(parts[1])
        return sizes

    def run_update(self):
        """-> dict(result=ok|nothing|failed|stopped, error, packages, kernel)"""
        set_progress("check", 0.02, "")
        if os.path.exists(P(DB_LOCK)):
            # bez zamku nic nezapisuje: `lux search | less` nebo necinny packagekitd aktualizaci neodkladaji
            if engine_running():
                return {"result": "busy"}          # uzivatel prave pracuje s balicky - pozdeji
            if not remove_stale_lock():
                return {"result": "failed", "error": "locked"}
            history("repair", action="remove_db_lock", source="rule", ok=True, title="Removed a stale package manager lock")
        pending = check_updates()
        if pending is None:
            return {"result": "failed", "error": "network"}
        if not pending:
            return {"result": "nothing", "packages": []}
        names = [p[0] for p in pending]
        set_progress("check", 0.05, "", total=len(names))

        # 1. Nejdriv klice (doporucena vyjimka z pravidla "zadne castecne aktualizace")
        keyrings = [k for k in ("archlinux-keyring", "luxos-keyring") if k in names]
        if keyrings and not self.stopping:
            set_progress("keyring", 0.06, " ".join(keyrings))
            rc, out = self.retry(lambda: self.transact(["-Sy", "--needed"] + keyrings, "keyring"))
            if rc != 0:
                return {"result": "failed", "error": classify_engine_error(out), "packages": names}

        # 2. Stazeni vseho (synchronizace databaze + -w); preruseni je bezpecne
        if self.stopping:
            return {"result": "stopped"}
        sizes = self.download_plan_after_sync()
        rc, out = self.retry(lambda: self.transact(["-Syuw"], "download", sizes=sizes, base=0.08, span=0.52))
        if self.stopping:
            return {"result": "stopped"}
        if rc != 0:
            return {"result": "failed", "error": classify_engine_error(out), "packages": names}

        # 3. Instalace z cache (bez site, nepreruzi se vypnutim - viz TimeoutStopSec)
        rc, out = run([ENGINE, "-Qu"], timeout=60)
        total = len([x for x in out.splitlines() if x.strip()]) if rc == 0 else len(names)
        kernel_before = installed_version(config()["KERNEL"])
        rc, out = self.transact(["-Su"], "install", total=max(total, 1), base=0.6, span=0.37)
        if rc != 0 and release_kept_conflicts(out):
            rc, out = self.transact(["-Su"], "install", total=max(total, 1), base=0.6, span=0.37)
        if rc != 0:
            return {"result": "failed", "error": classify_engine_error(out), "packages": names}
        kernel_after = installed_version(config()["KERNEL"])
        set_progress("cleanup", 0.98, "")
        clean_cache()
        return {"result": "ok", "packages": names, "kernel": kernel_before != kernel_after,
                "kernel_version": kernel_after}

    def download_plan_after_sync(self):
        # Velikosti stahovani zname az po synchronizaci; -Sup s docasnou databazi z check-updates
        dbpath = check_updates_db()
        if os.path.isdir(dbpath):
            rc, out = run([ENGINE, "-Sup", "--dbpath", dbpath, "--logfile", "/dev/null",
                           "--print-format", "%l %s"], timeout=120)
            sizes = {}
            if rc == 0:
                for line in out.splitlines():
                    parts = line.split()
                    if len(parts) == 2 and "://" in parts[0] and parts[1].isdigit():
                        fn = parts[0].rsplit("/", 1)[-1]
                        if not os.path.exists(os.path.join(PKG_CACHE, fn)):
                            sizes[fn] = int(parts[1])
                return sizes
        return self.download_plan()

    def retry(self, fn, attempts=3, delays=(20, 90)):
        """Opakovani pri chybach site (kratke, v ramci jednoho behu); jine chyby hned vraci."""
        rc, out = 1, ""
        for i in range(attempts):
            rc, out = fn()
            if rc == 0 or self.stopping or classify_engine_error(out) != "network":
                return rc, out
            if i < attempts - 1:
                time.sleep(delays[min(i, len(delays) - 1)])
        return rc, out


def installed_version(pkg):
    rc, out = run([ENGINE, "-Q", pkg], timeout=30)
    return out.split()[1] if rc == 0 and len(out.split()) >= 2 else ""


def clean_cache(keep=2):
    """Cache balicku: posledni verze instalovanych (oprava z cache), odinstalovane pryc."""
    if os.access(LUX_ALPM, os.X_OK):
        run([LUX_ALPM, "--machine", "--color=never", "clean", "--keep", str(keep), "--keep-uninstalled", "0"],
            timeout=300)


# Nove konfiguracni soubory z aktualizaci (libalpm v lux-engine; .pacnew/.pacsave do LuxOS 1.0)
NEW_CONFIG_SUFFIXES = (".luxnew", ".luxsave", ".pacnew", ".pacsave")


CONFIG_MERGE = "/usr/lib/lux/lux_configmerge.py"


def merge_new_configs():
    """Nove verze konfigurace (*.luxnew) se slouci samy - hodnoty uzivatele zustanou (lux >= 0.3.0-24;
    po transakci to dela uz hook, tady zbyle soubory). Jen jako root na skutecnem systemu."""
    if ROOT or os.geteuid() != 0 or not os.path.isfile(CONFIG_MERGE):
        return
    run(["python3", CONFIG_MERGE, "merge", "--quiet"], timeout=120)


def find_new_configs():
    merge_new_configs()
    res = []
    for root, dirs, files in os.walk(P("/etc")):
        dirs[:] = [d for d in dirs if d not in ("ssl", "ca-certificates")]
        res += [os.path.join(root, f)[len(ROOT):] for f in files if f.endswith(NEW_CONFIG_SUFFIXES)]
    return sorted(res)


def new_configs(st):
    """Seznam ze stavu (klic "pacnew" zapisovaly verze do LuxOS 1.0)."""
    return st.get("new_configs", st.get("pacnew", []))


def running_kernel():
    return os.uname().release


def needs_reboot():
    """Bezi jine jadro, nez je nainstalovane (aktualizace jadra ceka na restart). Pri startu se
    zaloznim jadrem po vadnem novem restart nepomuze - to resi samooprava, ne upozorneni."""
    if not installed_kernels():
        return False
    if running_kernel() in installed_kernels():
        return False
    return not (is_prev_running() and main_entry_bad())


# ---- automaticka aktualizace (sluzba) ----------------------------------------------------
def do_update(manual=False):
    """Telo luxos-care-update.service. carefree: aktualizace; classic: jen kontrola."""
    st = load_state()
    m = mode()
    if not manual and m == "classic":
        return do_check_updates(st)
    if not manual and not update_due(st):
        log("update not due")
        return 0
    env = current_env()
    ok, why = conditions_ok(env, manual=manual)
    if not ok:
        log(f"update skipped: {why}")
        update_state(last_skip=now(), last_skip_reason=why)
        if manual:
            add_event("update_skipped", reason=why)
        return 0
    try:
        lock = CareLock()
        lock.__enter__()
    except BlockingIOError:
        log("another LuxOS Care operation is running")
        return 0
    up = Updater(manual=manual)
    signal.signal(signal.SIGTERM, up.stop)
    # Ctrl-C v terminalu (sudo luxos-care update): lux bezi ve vlastni session a signal nedostane;
    # konec tohoto procesu by mu zavrel rouru uprostred instalace. Proto stejne jako SIGTERM.
    signal.signal(signal.SIGINT, up.stop)
    log_start = engine_log_size()
    try:
        update_state(updating=True, update_started=now())
        res = up.run_update()
    except Exception as e:  # noqa: BLE001 - stav se musi zapsat vzdy
        res = {"result": "failed", "error": f"internal: {e}"}
    finally:
        clear_progress()
        lock.__exit__()
    # co presne se nainstalovalo (stara -> nova verze), at je v historii videt
    try:
        changes = engine_changes_since(log_start)
    except Exception as e:  # noqa: BLE001 - podrobnosti nesmi rozbit zapis vysledku
        log(f"update details: {e}")
        changes = []
    st = load_state()
    st["updating"] = False
    st["last_attempt"] = now()
    st["new_configs"] = find_new_configs()
    st.pop("pacnew", None)
    r = res.get("result")
    if r in ("ok", "nothing"):
        st.update(last_success=now(), failures=0, next_attempt=0, pending=[], last_error="")
        if r == "ok":
            st["last_update"] = now()
            st["last_update_packages"] = res.get("packages", [])
            st["needs_reboot"] = bool(res.get("kernel")) or needs_reboot()
            history("update", ok=True, packages=res.get("packages", []), count=len(res.get("packages", [])),
                    kernel=bool(res.get("kernel")), manual=manual, changes=changes)
            add_event("updated", count=len(res.get("packages", [])), reboot=st["needs_reboot"])
        save_state(st)
        if r == "ok":
            safe_check(after_update=True)
        try:
            with CareLock():
                kernel_migrate()
        except BlockingIOError:
            pass
        except Exception as e:  # noqa: BLE001 - prechod jadra nesmi rozbit aktualizaci
            log(f"kernel switch failed: {e}")
        return 0
    if r in ("stopped", "busy"):
        save_state(st)
        return 0
    st["failures"] = int(st.get("failures", 0)) + 1
    st["next_attempt"] = now() + backoff(st["failures"])
    st["last_error"] = res.get("error", "unknown")
    st["last_error_output"] = redact("\n".join(up.output)[-3000:])
    save_state(st)
    extra = {"changes": changes} if changes else {}
    history("update", ok=False, error=st["last_error"], failures=st["failures"], manual=manual, **extra)
    if manual or st["failures"] >= NOTIFY_FAIL_AFTER:
        add_event("update_failed", error=st["last_error"])
    safe_check(after_update=True)
    return 1


def do_check_updates(st=None, force=False):
    """Klasicky rezim (a tlacitko Zkontrolovat): seznam aktualizaci, upozorneni pri zmene."""
    st = st or load_state()
    if not force and now() - int(st.get("last_check_updates", 0) or 0) < CHECK_EVERY:
        return 0
    env = current_env()
    ok, why = conditions_ok(env, manual=force)
    if not ok:
        log(f"check skipped: {why}")
        return 0
    pending = check_updates()
    if pending is None:
        return 1
    st = load_state()
    old = {p[0] for p in st.get("pending", [])}
    st["pending"] = [list(p) for p in pending]
    st["last_check_updates"] = now()
    st["new_configs"] = find_new_configs()
    st.pop("pacnew", None)
    save_state(st)
    if pending and ({p[0] for p in pending} - old) and mode() == "classic":
        add_event("updates_available", count=len(pending))
    return 0


# ---- zalozni jadro -----------------------------------------------------------------------
def kread(name, default=""):
    try:
        with open(P(f"{KSTATE}/{name}")) as f:
            return f.read().strip()
    except OSError:
        return default


def kwrite(name, value):
    atomic_write(P(f"{KSTATE}/{name}"), value + "\n")


def kept_list():
    return [v for v in kread("kept").split() if v]


def pkgbase(ver):
    try:
        with open(P(f"{MODULES}/{ver}/pkgbase")) as f:
            return f.read().strip()
    except OSError:
        return ""


def owned_by_package(path):
    rc, _o = run([ENGINE, "-Qoq", "--", path], timeout=60)
    return rc == 0


def versions_from_targets(lines):
    out = []
    for t in lines:
        m = re.match(r"^/?usr/lib/modules/([^/]+)/vmlinuz$", t.strip())
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def kernel_removed(packages):
    """PreTransaction: delete the boot files of kernels whose package is removed, not updated."""
    kernels = [f"usr/lib/modules/{v}/vmlinuz" for v in installed_kernels() if pkgbase(v) in packages]
    if kernels:
        run([MKINITCPIO_HOOK, "remove"], timeout=300, input="\n".join(kernels) + "\n")
    return 0


def choose_keep(removed, good, good_available):
    """Ktere z odebiranych jader si nechat jako zalozni (nejvys jedno).

    removed         verze jader, ktera transakce odebira (stejny pkgbase)
    good            posledni jadro, se kterym system uspesne nabehl (luxos-care-boot)
    good_available  jeho moduly v systemu zustanou (je zachovane nebo se neodebira)
    """
    if good and good in removed:
        return good
    if good and good_available:
        return None            # mezitim nespustene jadro nenahradi overene zalozni
    return sorted(removed, key=_verkey)[-1] if removed else None


def _verkey(v):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", v)]


def copy_tree_linked(src, dst):
    """Kopie adresare pres pevne odkazy (bez mista navic); jinde obycejna kopie."""
    def link_or_copy(s, d):
        try:
            os.link(s, d)
        except OSError:
            shutil.copy2(s, d)
    shutil.copytree(src, dst, symlinks=True, copy_function=link_or_copy, dirs_exist_ok=True)


def kernel_pre(targets):
    """PreTransaction: odebirane jadro, se kterym system naposled nabehl, odlozit do STAGING."""
    kernel = config()["KERNEL"]
    # Pri prechodu na jine jadro (kernel_switch) se odebirane puvodni jadro stane zaloznim
    kernels = {kernel, kread("switch_from")} - {""}
    removed = [v for v in versions_from_targets(targets) if pkgbase(v) in kernels]
    if not removed:
        return 0
    good = kread("good")
    good_available = bool(good) and good not in removed and os.path.isfile(P(f"{MODULES}/{good}/vmlinuz"))
    keep = choose_keep(removed, good, good_available)
    if not keep:
        log(f"keeping the previous kernel {kread('prev') or '-'} (newer one never booted)")
        return 0
    src = P(f"{MODULES}/{keep}")
    dst = P(f"{STAGING}/{keep}")
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    copy_tree_linked(src, dst)
    # Initramfs, se kterym jadro opravdu nabehlo (jen pokud /boot patri k teto verzi)
    for name in sorted(kernels):
        vml = P(f"/boot/vmlinuz-{name}")
        img = P(f"/boot/initramfs-{name}.img")
        if os.path.isfile(vml) and os.path.isfile(img) and _same_file(vml, os.path.join(src, "vmlinuz")):
            shutil.copy2(img, os.path.join(dst, ".luxos-initramfs.img"))
    log(f"saved kernel {keep} as the previous kernel")
    return 0


# ---- Secure Boot ----------------------------------------------------------------------------
# Jadro (snimku, zalozni) startuje se zapnutym Secure Boot jen podepsane klicem LuxOS (luxos-secureboot,
# shim). Starsi kopie z doby pred podepisovanim podepsat nejde (klic ma jen spravce) - polozka se proto
# jen oznaci a obnova pouzije podepsane jadro hlavni polozky.
SB_CERT = "/usr/share/luxos/secureboot/luxos-secureboot.cer"
SB_SUFFIX = " - needs Secure Boot off"


def pe_signatures(path):
    """Bloky podpisu Authenticode (tabulka certifikatu PE) souboru EFI -> [bytes] (prazdne = nepodepsany)."""
    import struct
    try:
        with open(path, "rb") as f:
            d = f.read()
        pe = struct.unpack_from("<I", d, 0x3c)[0]
        if d[pe:pe + 4] != b"PE\0\0":
            return []
        magic = struct.unpack_from("<H", d, pe + 24)[0]
        off = pe + 24 + (144 if magic == 0x20b else 128)
        va, size = struct.unpack_from("<II", d, off)
        out, p = [], va
        while size and p + 8 <= min(va + size, len(d)):
            ln = struct.unpack_from("<I", d, p)[0]
            if ln < 8:
                break
            out.append(d[p + 8:p + ln])
            p += (ln + 7) & ~7
        return out
    except (OSError, struct.error):
        return []


def sb_unsigned(path):
    """Jadro neni podepsane klicem LuxOS (a luxos-secureboot je nainstalovany) -> se Secure Boot nenastartuje.
    Bez luxos-secureboot (certifikatu) se nic neoznacuje. Kontrola = certifikat LuxOS v podpisu; kryptografii
    overuje az shim pri startu."""
    try:
        with open(P(SB_CERT), "rb") as f:
            cert = f.read()
    except OSError:
        return False
    if not cert or not os.path.isfile(path):
        return False
    return not any(cert in blob for blob in pe_signatures(path))


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def restore_staged():
    """PostTransaction: odlozena jadra vratit do /usr/lib/modules (uz mimo spravu pacmanu)."""
    restored = []
    base = P(STAGING)
    for ver in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        src = os.path.join(base, ver)
        dst = P(f"{MODULES}/{ver}")
        if os.path.isfile(os.path.join(dst, "vmlinuz")) and owned_by_package(f"{MODULES}/{ver}/vmlinuz"):
            shutil.rmtree(src, ignore_errors=True)       # jadro nakonec zustalo nainstalovane
            continue
        img = os.path.join(src, ".luxos-initramfs.img")
        if os.path.isfile(img):
            os.makedirs(P(KSTATE), exist_ok=True)
            shutil.move(img, P(f"{KSTATE}/initramfs-{ver}.img"))
        if not os.path.exists(dst):
            try:
                os.rename(src, dst)
            except OSError:
                shutil.copytree(src, dst, symlinks=True)
                shutil.rmtree(src, ignore_errors=True)
        else:
            copy_tree_linked(src, dst)              # zbytky (napr. prazdne adresare) doplnit
            shutil.rmtree(src, ignore_errors=True)
        # Bez pkgbase: mkinitcpio pro nej nevytvari preset, pacman ho nepovazuje za sve
        try:
            os.unlink(os.path.join(dst, "pkgbase"))
        except OSError:
            pass
        restored.append(ver)
    return restored


def release_kept_conflicts(output):
    """pacman odmitl instalaci, protoze zachovane zalozni jadro ma stejnou verzi jako instalovany
    balicek (napr. navrat na starsi jadro): zalozni kopii uvolnit, aby se dal balicek nainstalovat.
    Vraci seznam uvolnenych verzi (nikdy ne bezici jadro)."""
    kept = set(kept_list())
    hit = set()
    for m in re.finditer(r"/usr/lib/modules/([^/\s]+)/\S* exists in filesystem", output or ""):
        if m.group(1) in kept and m.group(1) != running_kernel():
            hit.add(m.group(1))
    for v in sorted(hit):
        with system_writable():
            shutil.rmtree(P(f"{MODULES}/{v}"), ignore_errors=True)
        try:
            os.unlink(P(f"{KSTATE}/initramfs-{v}.img"))
        except OSError:
            pass
        if kread("prev") == v:
            kwrite("prev", "")
            remove_prev_boot(detect_layout())
        kwrite("kept", " ".join(x for x in kept_list() if x != v))
        history("kernel", ok=True, released=v, title="Released the kept kernel for reinstallation")
    return sorted(hit)


def dkms_forget(kver):
    """Zaznamy DKMS (/var/lib/dkms/MODUL/VERZE/JADRO, MODUL/kernel-JADRO-ARCH) smazaneho zalozniho jadra.
    Bez toho hook 71-dkms-remove pri dalsi aktualizaci ovladace (NVIDIA) volal "dkms remove" a depmod
    pro jadro, ktere uz neexistuje ("depmod: ERROR: could not open directory /lib/modules/...",
    /var/log/lux.log majitele 13. 11. 2026)."""
    base = P("/var/lib/dkms")
    if not kver or "/" in kver or kver in (".", "..") or not os.path.isdir(base):
        return []
    removed = []
    for mod in sorted(os.listdir(base)):
        mdir = os.path.join(base, mod)
        if not os.path.isdir(mdir) or os.path.islink(mdir):
            continue
        for entry in sorted(os.listdir(mdir)):
            path = os.path.join(mdir, entry)
            if entry.startswith(f"kernel-{kver}-") and os.path.islink(path):
                os.unlink(path)
                removed.append(f"{mod}/{entry}")
            elif os.path.isdir(path) and not os.path.islink(path):
                kdir = os.path.join(path, kver)
                if os.path.isdir(kdir) and not os.path.islink(kdir):
                    shutil.rmtree(kdir, ignore_errors=True)
                    removed.append(f"{mod}/{entry}/{kver}")
    if removed:
        log(f"forgot DKMS builds of removed kernel {kver}: {' '.join(removed)}")
    return removed


def cleanup_kept(prev):
    """Drzet presne jedno zalozni jadro; starsi odstranit (nikdy ne bezici)."""
    keep = []
    running = running_kernel()
    for v in kept_list():
        d = P(f"{MODULES}/{v}")
        if v == prev:
            keep.append(v)
        elif v == running:
            keep.append(v)            # smaze se pri pristi transakci po restartu
        elif os.path.isdir(d) and not owned_by_package(f"{MODULES}/{v}/vmlinuz"):
            shutil.rmtree(d, ignore_errors=True)
            try:
                os.unlink(P(f"{KSTATE}/initramfs-{v}.img"))
            except OSError:
                pass
            dkms_forget(v)
            log(f"removed older kept kernel {v}")
    if prev and prev not in keep and os.path.isdir(P(f"{MODULES}/{prev}")):
        keep.append(prev)
    kwrite("kept", " ".join(keep))


# -- zavadec --
ENTRY_RE = r"(?:\+\d+(?:-\d+)?)?\.conf$"


def parse_entry(text):
    d = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        k, _sp, v = s.partition(" ")
        d.setdefault(k, []).append(v.strip())
    return d


def entry_tries(fname):
    """luxos+2-1.conf -> (2, 1); bez pocitadla (None, None)."""
    m = re.search(r"\+(\d+)(?:-(\d+))?\.conf$", fname)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2) or 0)


def entry_id(fname):
    return re.sub(r"\+\d+(?:-\d+)?(\.conf)$", r"\1", fname)


def detect_layout():
    """Jak LuxOS startuje. dict(kind=sdboot|grub|none, ...). Nikdy nesaha na cizi soubory."""
    kernel = config()["KERNEL"]
    esp = read_kv(ESP_CONF)
    if esp.get("ESP_DIR"):
        # (b) sdileny ESP: jadro se kopiruje do EFI/LuxOS/<id> (luxos-esp-sync)
        esp_dir = esp["ESP_DIR"]
        root = esp_dir.split("/EFI/")[0] if "/EFI/" in esp_dir else os.path.dirname(esp_dir)
        ident = os.path.basename(esp_dir.rstrip("/"))
        return _sdboot_layout(root, f"luxos-{ident}", kernel, kdir=esp_dir, freespace=True)
    for root in ("/boot", "/efi", "/boot/efi"):
        if os.path.isdir(P(f"{root}/loader/entries")):
            lay = _sdboot_layout(root, "luxos", kernel)
            if lay["main"]:
                return lay
    if os.path.isfile(P("/boot/grub/grub.cfg")):
        return {"kind": "grub", "kernel": kernel, "kdir": GRUB_PREV_DIR,
                "prev_vmlinuz": f"{GRUB_PREV_DIR}/vmlinuz", "prev_initrd": f"{GRUB_PREV_DIR}/initramfs.img"}
    return {"kind": "none", "kernel": kernel}


def _sdboot_layout(root, name, kernel, kdir=None, freespace=False):
    entries = f"{root}/loader/entries"
    main = None
    try:
        files = sorted(os.listdir(P(entries)))
    except OSError:
        files = []
    for f in files:
        if re.fullmatch(re.escape(name) + ENTRY_RE, f):
            main = f
            break
    lay = {"kind": "sdboot", "kernel": kernel, "esp": root, "entries": entries, "main": main, "name": name,
           "prev_entry": f"{name}-prev.conf", "freespace": freespace}
    linux_dir = None
    if main:
        try:
            with open(P(f"{entries}/{main}")) as fh:
                e = parse_entry(fh.read())
            linux = (e.get("linux") or [""])[0]
            if linux.startswith("/"):
                linux_dir = os.path.dirname(linux)
        except OSError:
            pass
    if kdir is None:
        kdir = root + (linux_dir if linux_dir and linux_dir != "/" else "")
        rel = linux_dir if linux_dir and linux_dir != "/" else ""
    else:
        rel = kdir[len(root):] if kdir.startswith(root) else "/" + os.path.basename(kdir)
    lay["kdir"] = kdir
    lay["rel"] = rel
    lay["prev_vmlinuz"] = f"{kdir}/vmlinuz-{kernel}-prev"
    lay["prev_initrd"] = f"{kdir}/initramfs-{kernel}-prev.img"
    lay["loader_owned"] = loader_owned(root, name)
    return lay


INSTALLER_LOADERS = {
    # (a) cely disk: loader.conf zapsal instalator LuxOS
    "luxos": ["default luxos.conf", "timeout 0", "console-mode max", "editor no"],
}
CARE_MARK = "# luxos-care:"


def loader_owned(root, name):
    """loader.conf patri LuxOS (zapsal ho instalator LuxOS nebo uz ho upravil LuxOS Care).
    Cizi loader.conf (Kali, jiny systemd-boot) se nikdy neupravuje."""
    try:
        with open(P(f"{root}/loader/loader.conf")) as f:
            text = f.read()
    except OSError:
        return False
    if CARE_MARK in text:
        return True
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    lines = [" ".join(ln.split()) for ln in lines]
    if name == "luxos":
        return lines == INSTALLER_LOADERS["luxos"]
    # (b) sdileny ESP: instalator zapisuje loader.conf jen kdyz zadny nebyl
    return lines == [f"default {name}.conf", "timeout 3", "console-mode max", "editor no"]


def prev_entry_text(main_text, lay, ver):
    """Polozka "LuxOS (previous kernel)" odvozena z hlavni (stejne options, jine jadro)."""
    kernel = lay["kernel"]
    rel = lay.get("rel", "")
    out = []
    for line in main_text.splitlines():
        s = line.strip()
        key = s.split(None, 1)[0] if s else ""
        if key == "title":
            title = "LuxOS (previous kernel)"
            if sb_unsigned(P(lay["prev_vmlinuz"])):
                title = "LuxOS (previous kernel" + SB_SUFFIX + ")"
            out.append(f"title   {title}")
        elif key == "linux":
            out.append(f"linux   {rel}/vmlinuz-{kernel}-prev")
        elif key == "initrd" and os.path.basename(s.split(None, 1)[1]) in (f"initramfs-{kernel}.img",
                                                                            f"initramfs-{kernel}-fallback.img"):
            out.append(f"initrd  {rel}/initramfs-{kernel}-prev.img")
        elif key in ("version", "sort-key"):
            continue
        else:
            out.append(line.rstrip())
    while out and not out[-1]:
        out.pop()
    out.insert(1, f"version {ver}")
    if lay.get("loader_owned"):
        out.insert(2, "sort-key luxos-prev")
    return "# LuxOS Care - previous kernel (fallback), managed automatically\n" + "\n".join(out) + "\n"


def ensure_main_sort_key(lay):
    """Na vlastnim loader.conf: hlavni polozka pred zalozni (sort-key), default jako vzor.
    systemd-boot pak pri vzoru vybere prvni NEvadnou polozku - po 3 neuspesnych startech zalozni."""
    if lay["kind"] != "sdboot" or not lay.get("loader_owned") or not lay.get("main"):
        return
    path = P(f"{lay['entries']}/{lay['main']}")
    with open(path) as f:
        text = f.read()
    if not re.search(r"^\s*sort-key\s", text, re.M):
        lines = text.rstrip("\n").splitlines()
        lines.insert(1 if lines else 0, "sort-key luxos")
        atomic_write(path, "\n".join(lines) + "\n")
    lpath = P(f"{lay['esp']}/loader/loader.conf")
    with open(lpath) as f:
        ltext = f.read()
    want = f"default {lay['name']}*"
    if CARE_MARK not in ltext or not re.search(r"^\s*default\s+" + re.escape(lay["name"]) + r"\*\s*$", ltext, re.M):
        lines = [ln for ln in ltext.splitlines() if not ln.strip().startswith(CARE_MARK)]
        lines = [want if re.match(r"^\s*default\s", ln) else ln for ln in lines]
        if want not in lines:
            lines.insert(0, want)
        lines.insert(0, f"{CARE_MARK} default = newest working LuxOS entry (automatic boot assessment)")
        atomic_write(lpath, "\n".join(lines) + "\n")


ESP_OWN_DIRS = {"boot", "luxos", "systemd", "linux"}


def hide_auto_entries(lay):
    """systemd-boot ukazuje "EFI Default Loader" pro EFI/BOOT/BOOTX64.EFI - u LuxOS je to zalozni shim
    (luxos-secureboot, kvuli firmwaru jako Acer), tedy jen druha polozka LuxOS. Na vlastnim loader.conf
    (instalace na cely disk) bez jinych systemu na ESP: auto-entries no. Soubor BOOTX64.EFI zustava,
    firmware ho dal pouzije. Polozka "Reboot Into Firmware Interface" (auto-firmware) zustava.
    -> True, kdyz se loader.conf zmenil."""
    if lay.get("kind") != "sdboot" or lay.get("name") != "luxos" or not lay.get("loader_owned"):
        return False
    try:
        others = [d for d in os.listdir(P(f"{lay['esp']}/EFI")) if d.lower() not in ESP_OWN_DIRS]
    except OSError:
        return False
    if others:                                  # Windows apod.: jejich automaticke polozky nechat
        return False
    path = P(f"{lay['esp']}/loader/loader.conf")
    try:
        with open(path) as f:
            text = f.read()
    except OSError:
        return False
    if re.search(r"^\s*auto-entries\s", text, re.M):
        return False
    lines = text.rstrip("\n").splitlines()
    lines += [f"{CARE_MARK} no duplicate \"EFI Default Loader\" entry (EFI/BOOT/BOOTX64.EFI is the LuxOS shim)",
              "auto-entries no"]
    atomic_write(path, "\n".join(lines) + "\n")
    return True


def free_bytes(path):
    try:
        s = os.statvfs(path)
        return s.f_bavail * s.f_frsize
    except OSError:
        return 0


def build_prev_initramfs(ver, out):
    """Initramfs pro zalozni jadro (stejna konfigurace mkinitcpio jako hlavni)."""
    if not have("mkinitcpio"):
        return False
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rc, o = run(["mkinitcpio", "-k", ver, "-g", out], timeout=900)
    if rc != 0:
        log(f"mkinitcpio for {ver} failed: {o[-800:]}")
        try:
            os.unlink(out)
        except OSError:
            pass
        return False
    return True


def install_prev_boot(lay, ver, rebuild=False, src=None, clean=True):
    """Zalozni jadro na misto, odkud ho zavadec nacte, + polozka. -> (ok, duvod).
    src=(vmlinuz, initramfs): soubory z jineho korene (navrat ke snimku); clean=False bez uklidu ESP
    (volajici uz drzi zamek snimku)."""
    if lay["kind"] == "none":
        return False, "no_bootloader"
    if src:
        vml_src, img = src
        if not os.path.isfile(vml_src):
            return False, "no_vmlinuz"
        if not os.path.isfile(img):
            return False, "initramfs"
    else:
        vml_src = P(f"{MODULES}/{ver}/vmlinuz")
        if not os.path.isfile(vml_src):
            return False, "no_vmlinuz"
        img = P(f"{KSTATE}/initramfs-{ver}.img")
        if rebuild or not os.path.isfile(img):
            if not build_prev_initramfs(ver, img):
                return False, "initramfs"
    kdir = P(lay["kdir"])
    if lay["kind"] == "sdboot" and not os.path.isdir(P(lay["esp"] + "/loader")):
        return False, "esp_missing"
    os.makedirs(kdir, exist_ok=True)
    dst_v, dst_i = P(lay["prev_vmlinuz"]), P(lay["prev_initrd"])
    todo = [(s, d) for s, d in ((vml_src, dst_v), (img, dst_i)) if not (os.path.isfile(d) and _same_file(s, d))]
    # Novy soubor se pise vedle stareho (.new + prejmenovani): potreba je cela velikost, stare soubory
    # se nepocitaji (driv ano - na plnem ESP pak zustal neuplny initramfs-...-prev.img.new)
    need = sum(os.path.getsize(s) for s, _d in todo) + 4 * 1024 * 1024
    if todo and clean and free_bytes(kdir) < need:
        try:
            import luxos_snapshots
            luxos_snapshots.esp_clean(need=need, reserve=0, lay=lay)
        except Exception as e:  # noqa: BLE001 - uklid je jen pokus
            log(f"freeing space for the previous kernel failed: {e}")
    if todo and free_bytes(kdir) < need:
        old = sum(os.path.getsize(d) for _s, d in todo if os.path.isfile(d))
        if free_bytes(kdir) + old < need:
            return False, "esp_full"
        # Misto jen bez starych souboru: nejdriv polozku a stare jadro pryc (zadna polozka na pul zapsany
        # soubor), pak nove
        remove_prev_boot(lay)
    for src, dst in todo:
        try:
            safe_copy(src, dst)
        except OSError as e:
            log(f"copying the previous kernel to {dst} failed: {e}")
            remove_prev_boot(lay)
            return False, "esp_full"
    if lay["kind"] == "sdboot":
        with open(P(f"{lay['entries']}/{lay['main']}")) as f:
            main_text = f.read()
        atomic_write(P(f"{lay['entries']}/{lay['prev_entry']}"), prev_entry_text(main_text, lay, ver))
        ensure_main_sort_key(lay)
    elif lay["kind"] == "grub":
        update_grub(force=False)
    return True, ""


def remove_prev_boot(lay):
    """Odstrani jen vlastni soubory zalozniho jadra (presne nazvy)."""
    if lay["kind"] == "none":
        return
    for f in (lay.get("prev_vmlinuz"), lay.get("prev_initrd")):
        if f:
            try:
                os.unlink(P(f))
            except OSError:
                pass
    if lay["kind"] == "sdboot":
        try:
            os.unlink(P(f"{lay['entries']}/{lay['prev_entry']}"))
        except OSError:
            pass
    elif lay["kind"] == "grub":
        update_grub(force=True)


def update_grub(force):
    cfg = P("/boot/grub/grub.cfg")
    try:
        with open(cfg) as f:
            present = "luxos-previous" in f.read()
    except OSError:
        return False
    if present and not force:
        return True
    if not have("grub-mkconfig"):
        return False
    rc, out = run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"], timeout=300)
    if rc != 0:
        log(f"grub-mkconfig failed: {out[-500:]}")
    return rc == 0


# -- casovac procesoru (TSC) --
TSC_PARAM = "tsc=nowatchdog"
TSC_UNSTABLE_RE = re.compile(r"Marking clocksource '?tsc(?:-early)?'? (?:as )?unstable")


def tsc_false_alarm(kernel_log, cpuinfo, cmdline, clocksource):
    """Jadro pri startu oznacilo TSC za nestabilni (kontrola proti HPET), i kdyz procesor ma
    invariantni TSC (constant_tsc + nonstop_tsc) - znamy plany poplach napr. u notebooku s Ryzen
    5000. Cas pak cte pomaly HPET (systemove volani misto vDSO) a zpomaluje vse, co se casto pta na cas."""
    if "tsc=" in cmdline or clocksource.strip() == "tsc":
        return False
    flags = set()
    for line in cpuinfo.splitlines():
        if line.startswith("flags"):
            flags = set(line.split(":", 1)[1].split())
            break
    if not {"constant_tsc", "nonstop_tsc"} <= flags:
        return False
    return bool(TSC_UNSTABLE_RE.search(kernel_log))


def with_kernel_params(options, params):
    """Add defaults before -- without overriding an option in the boot entry."""
    kernel, init = split_boot_options(options)
    keys = {word.partition("=")[0] for word in kernel}
    missing = [param for param in params if param.partition("=")[0] not in keys]
    return " ".join(kernel + missing + init) if missing else options


def add_boot_params(params):
    """Doplnit parametry jadra do polozek LuxOS (systemd-boot) nebo GRUB_CMDLINE_LINUX_DEFAULT
    (kazdy jen jednou; plati od dalsiho startu). -> seznam zmenenych polozek."""
    lay = detect_layout()
    changed = []
    if lay["kind"] == "sdboot" and lay.get("main"):
        entries = P(lay["entries"])
        for f in sorted(os.listdir(entries)):
            if not (f.startswith(lay["name"]) and f.endswith(".conf")):
                continue
            path = os.path.join(entries, f)
            with open(path) as fh:
                text = fh.read()
            new = re.sub(r"^([ \t]*options[ \t]+)([^\n]*)",
                         lambda m: m[1] + with_kernel_params(m[2], params), text, flags=re.M)
            if new != text:
                atomic_write(path, new)
                changed.append(f)
    elif lay["kind"] == "grub":
        path = P(GRUB_DEFAULTS)
        try:
            with open(path) as fh:
                text = fh.read()
        except OSError:
            return []

        common = re.search(r"""^GRUB_CMDLINE_LINUX=(["'])(.*?)\1""", text, flags=re.M)
        if common:
            kernel, _init = split_boot_options(common[2])
            keys = {word.partition("=")[0] for word in kernel}
            params = [param for param in params if param.partition("=")[0] not in keys]

        def extend(m):
            return f'{m[1]}{with_kernel_params(m[2], params)}"'
        new = re.sub(r'^(GRUB_CMDLINE_LINUX_DEFAULT=")([^"]*)"', extend, text, flags=re.M)
        if new != text:
            atomic_write(path, new)
            if not update_grub(force=True):
                atomic_write(path, text)
                raise OSError("Could not regenerate GRUB with the boot workarounds")
            changed.append("grub")
    return changed


def tsc_fix():
    """Po startu: pri planem poplachu TSC jednou doplnit tsc=nowatchdog do polozek LuxOS
    (plati od dalsiho startu, puvodni hodnota v historii). -> True, kdyz se neco zmenilo."""
    try:
        with open(P("/proc/cpuinfo")) as f:
            cpuinfo = f.read()
        with open(P("/proc/cmdline")) as f:
            cmdline = f.read()
        with open(P("/sys/devices/system/clocksource/clocksource0/current_clocksource")) as f:
            clocksource = f.read()
    except OSError:
        return False
    rc, klog = run(["journalctl", "-k", "-b", "0", "-o", "cat", "--no-pager", "-g", "clocksource"], timeout=60)
    if rc != 0 or not tsc_false_alarm(klog, cpuinfo, cmdline, clocksource):
        return False
    changed = add_boot_params([TSC_PARAM])
    if changed:
        log(f"TSC falsely marked unstable (clocksource {clocksource.strip()}): added {TSC_PARAM} to {' '.join(changed)}")
        history("tsc_fix", ok=True, entries=changed, clocksource=clocksource.strip())
    return bool(changed)


# -- Intel Gemini Lake + zaznam kernel panicu --
# Gemini Lake (Celeron/Pentium N4000, N4020, N4100, N5000, J4105 ...; Intel rodina 6, model 122):
# uzivatele hlasi tvrde zamrznuti (MCE bank 0, "Not all CPUs entered broadcast exception handler").
# i915.enable_dc=0 vypina usporne stavy displeje (DC states), znamou pricinu zamrznuti grafiky
# Goldmont/Gemini Lake; planovac sched_ext tam nespousti luxos-scheduler (balik luxos-tweaks).
GLK_PARAMS = ("i915.enable_dc=0",)
GLK_IDLE_PARAMS = {"intel_idle.max_cstate": "0", "processor.max_cstate": "1"}
ASUS_IDLE_DONE = STATE_DIR + "/asus-x515ma-idle-applied"
# EFI pstore: pri panicu jadro ulozi konec zaznamu do promenne UEFI, systemd-pstore ho po startu
# presune do /var/lib/systemd/pstore a promennou smaze. Jadro Arch/LuxOS ma ukladani vypnute
# (EFI_VARS_PSTORE_DEFAULT_DISABLE) -> bez toho se pricina zamrznuti nikdy nedozvime.
PSTORE_PARAM = "efi_pstore.pstore_disable=0"


def gemini_lake(cpuinfo):
    """Prvni procesor v /proc/cpuinfo je Intel rodina 6, model 122 (Gemini Lake)."""
    info = {}
    for line in cpuinfo.splitlines():
        if not line.strip():
            if info:
                break
            continue
        k, _sep, v = line.partition(":")
        info.setdefault(k.strip(), v.strip())
    return (info.get("vendor_id") == "GenuineIntel" and info.get("cpu family") == "6"
            and info.get("model") == "122")


def crash_safety_params(cpuinfo, cmdline, uefi):
    """Parametry jadra, ktere tomuto pocitaci chybi (uzivatelova vlastni hodnota ma prednost)."""
    kernel, _init = split_boot_options(cmdline)
    have = {w.partition("=")[0] for w in kernel}
    want = []
    if uefi:
        want.append(PSTORE_PARAM)
    if gemini_lake(cpuinfo):
        want.extend(GLK_PARAMS)
    return [p for p in want if p.split("=", 1)[0] not in have]


def crash_safety_fix(*, after_update=False):
    """Prepare crash safety parameters for the next boot."""
    try:
        with open(P("/proc/cpuinfo")) as f:
            cpuinfo = f.read()
        with open(P("/proc/cmdline")) as f:
            cmdline = f.read()
    except OSError:
        return False
    # The current boot can have different options from the entry the update just wrote.
    params = crash_safety_params(cpuinfo, "" if after_update else cmdline, os.path.isdir(P("/sys/firmware/efi")))
    changed = add_boot_params(params) if params else []
    if changed:
        log(f"kernel parameters for crash safety: added {' '.join(params)} to {' '.join(changed)}")
        history("crash_safety", ok=True, entries=changed, params=params)
    if after_update:
        return bool(changed)
    idle_changed = undo_unbooted_idle_workaround(cmdline)
    return bool(changed) or idle_changed


def split_boot_options(options):
    """Keep kernel parameters separate from arguments passed to init."""
    words = re.findall(r'(?:"[^"]*"|[^\s"])+', options)
    separator = words.index("--") if "--" in words else len(words)
    return words[:separator], words[separator:]


def undo_unbooted_idle_workaround(cmdline):
    """Restore the known settings if the automatic ASUS change has yet to boot."""
    marker = Path(P(ASUS_IDLE_DONE))
    if not marker.is_file():
        return False
    layout = detect_layout()
    if layout["kind"] != "sdboot" or not layout.get("main"):
        return False
    main = layout["main"]
    if entry_id(marker.read_text().strip()) != entry_id(main):
        return False
    selected = Path(P(f"{EFIVARS}/LoaderEntrySelected-{LOADER_GUID}"))
    try:
        selected_id = selected.read_bytes()[4:].decode("utf-16-le").rstrip("\0")
    except (OSError, UnicodeError):
        return False
    if entry_id(selected_id) != entry_id(main):
        return False

    path = Path(P(f"{layout['entries']}/{main}"))
    old = path.read_text()
    options = parse_entry(old).get("options", [])
    if len(options) != 1:
        return False
    booted, _ = split_boot_options(cmdline)
    kernel, init = split_boot_options(options[0])
    idle_keys = set(GLK_IDLE_PARAMS)
    automatic = [f"{key}={value}" for key, value in GLK_IDLE_PARAMS.items()]
    recorded = [word for word in kernel if word.split("=", 1)[0] in idle_keys]
    original = [word for word in booted if word.split("=", 1)[0] in idle_keys]
    if recorded != automatic or any(word not in ("intel_idle.max_cstate=1", "processor.max_cstate=1")
                                    for word in original):
        return False
    kernel = [word for word in kernel if word.split("=", 1)[0] not in idle_keys]
    new_options = " ".join(kernel + original + init)
    new = re.sub(r"^([ \t]*options[ \t]+)[^\n]*", lambda match: match[1] + new_options, old, flags=re.M)
    atomic_write(path, new)
    marker.unlink()
    history("crash_safety", ok=True, entries=[main], params=original)
    return True


def arm_gemini_idle_test():
    """Boot the regular LuxOS kernel once with acpi_idle limited to C1."""
    if not gemini_lake(Path(P("/proc/cpuinfo")).read_text()):
        raise ValueError("This CPU idle test is for Intel Gemini Lake processors.")
    lay = detect_layout()
    if lay["kind"] != "sdboot" or not lay.get("main") or not rescue_menu_supported(lay):
        raise ValueError("The CPU idle test needs an installed LuxOS entry in systemd-boot.")
    if entry_tries(lay["main"])[0] == 0:
        raise ValueError("The normal LuxOS boot entry has no attempts left.")

    entry = f"0-{lay['name']}-gemini-idle-test.conf"
    oneshot = Path(P(f"{EFIVARS}/LoaderEntryOneShot-{LOADER_GUID}"))
    if oneshot.exists():
        pending = oneshot.read_bytes()[4:].decode("utf-16-le", "replace").rstrip("\0")
        if pending and pending != entry:
            raise ValueError("Another boot entry is already scheduled for the next start.")

    entries = Path(P(lay["entries"]))
    source = (entries / lay["main"]).read_text()
    fields = parse_entry(source)
    if len(fields.get("options", [])) != 1 or not fields.get("linux") or not fields.get("initrd"):
        raise ValueError("The normal LuxOS entry is missing its kernel, initramfs or boot options.")
    if not all(path.startswith("/") and Path(P(lay["esp"] + path)).is_file()
               for path in fields["linux"] + fields["initrd"]):
        raise ValueError("The kernel or initramfs from the normal LuxOS entry is missing.")

    kernel, init = split_boot_options(fields["options"][0])
    if any(word.split("=", 1)[0] in ("idle", "cpuidle.off") for word in kernel):
        raise ValueError("The normal boot entry already has a custom CPU idle mode.")
    kernel = [word for word in kernel if word.split("=", 1)[0] not in GLK_IDLE_PARAMS]
    options = " ".join(kernel + [f"{key}={value}" for key, value in GLK_IDLE_PARAMS.items()] + init)
    lines = [line for line in source.splitlines()
             if line.split(None, 1)[0:1] not in (["title"], ["options"], ["sort-key"])]
    marker = "# Generated by luxos-care gemini-idle-test\n"
    path = entries / entry
    old = path.read_text() if path.exists() else None
    if old is not None and not old.startswith(marker):
        raise ValueError("A different boot entry already uses the CPU idle test filename.")
    text = marker + "\n".join(["title LuxOS (Gemini Lake CPU idle test)", "options " + options, *lines]) + "\n"
    atomic_write(path, text)
    rc, out = run(["bootctl", "set-oneshot", entry], timeout=30)
    if rc:
        if old is not None:
            atomic_write(path, old)
        else:
            path.unlink()
        raise ValueError(out.strip() or "Could not select the CPU idle test for the next start.")


def arm_trial(lay):
    """Nove jadro: 3 pokusy o start, pak zavadec sam pouzije zalozni (automatic boot assessment)."""
    if lay["kind"] == "sdboot" and lay.get("main"):
        main = lay["main"]
        new = entry_id(main).replace(".conf", "+3.conf")
        if main != new:
            os.replace(P(f"{lay['entries']}/{main}"), P(f"{lay['entries']}/{new}"))
            lay["main"] = new
        return True
    if lay["kind"] == "grub" and have("grub-editenv"):
        rc, _o = run(["grub-editenv", GRUBENV, "set", "luxos_tries=3"], timeout=30)
        return rc == 0
    return False


def main_entry_bad(lay=None):
    """Hlavni polozka vycerpala pokusy (nove jadro opakovane nenabehlo)."""
    lay = lay or detect_layout()
    if lay["kind"] == "sdboot" and lay.get("main"):
        left, _done = entry_tries(lay["main"])
        return left == 0
    if lay["kind"] == "grub" and have("grub-editenv"):
        rc, out = run(["grub-editenv", GRUBENV, "list"], timeout=30)
        return rc == 0 and "luxos_tries=0" in out.split()
    return False


def reset_trial(lay=None):
    """Znovu zkusit nove jadro (po oprave): pocitadlo zpet na 3."""
    lay = lay or detect_layout()
    return arm_trial(lay)


def kernel_post(targets):
    """PostTransaction: obnovit odlozene jadro, drzet jedno zalozni, polozka zavadece, pokusy."""
    kernel_changed = any(re.match(r"^/?usr/lib/modules/[^/]+/vmlinuz$", t.strip()) for t in targets)
    dkms_changed = any(re.match(r"^/?usr/src/[^/]+/dkms\.conf$", t.strip()) for t in targets)
    restored = restore_staged()
    prev = kread("prev")
    if restored:
        prev = sorted(restored, key=_verkey)[-1]
        kwrite("prev", prev)
        kept = kept_list()
        if prev not in kept:
            kwrite("kept", " ".join(kept + [prev]))
    if prev and not os.path.isfile(P(f"{MODULES}/{prev}/vmlinuz")):
        prev = ""
        kwrite("prev", "")
    # Zalozni jadro nesmi byt shodne s nainstalovanym (napr. downgrade na stejnou verzi)
    kernel = config()["KERNEL"]
    if prev and owned_by_package(f"{MODULES}/{prev}/vmlinuz"):
        prev = ""
        kwrite("prev", "")
    cleanup_kept(prev)
    if prev and (restored or dkms_changed):
        run(["depmod", prev], timeout=300)
    lay = detect_layout()
    if not prev:
        remove_prev_boot(lay)
        return 0
    rebuild = dkms_changed and not restored
    ok, why = install_prev_boot(lay, prev, rebuild=rebuild)
    st = load_state()
    st["prev_kernel"] = prev
    st["prev_kernel_ok"] = ok
    st["prev_kernel_error"] = why
    st["boot_layout"] = lay["kind"]
    st["auto_fallback"] = bool(lay["kind"] == "grub" or (lay["kind"] == "sdboot" and lay.get("loader_owned")))
    save_state(st)
    if not ok:
        log(f"previous kernel {prev} is not bootable: {why}")
        if lay["kind"] != "none":
            history("kernel", ok=False, prev=prev, error=why)
        return 0
    switched = bool(kread("switch_from")) and restored
    if switched:
        kwrite("switch_from", "")
    if (kernel_changed or switched) and installed_version(kernel):
        arm_trial(lay)
        history("kernel", ok=True, prev=prev, new=installed_version(kernel), layout=lay["kind"])
    return 0


# ---- prechod na jadro LuxOS ----------------------------------------------------------------
LUXOS_KERNEL = "linux-luxos"


def set_conf_key(path, key, value):
    """KEY=hodnota v jednoduchem konfiguracnim souboru (ostatni radky beze zmeny)."""
    lines, found = [], False
    try:
        with open(P(path)) as f:
            for line in f:
                if line.strip().startswith(key + "="):
                    if not found:
                        lines.append(f"{key}={value}\n")
                    found = True
                else:
                    lines.append(line)
    except OSError:
        pass
    if not found:
        lines.append(f"{key}={value}\n")
    atomic_write(P(path), "".join(lines), 0o644)


def rename_kernel_paths(text, old, new):
    """linux/initrd radky polozky zavadece: vmlinuz-OLD -> vmlinuz-NEW, initramfs-OLD* -> initramfs-NEW*."""
    out = []
    for line in text.splitlines():
        key = line.strip().split(None, 1)[0] if line.strip() else ""
        if key in ("linux", "initrd"):
            line = re.sub(r"(vmlinuz-)" + re.escape(old) + r"(?=$|[^A-Za-z0-9_.-])", r"\g<1>" + new, line)
            line = re.sub(r"(initramfs-)" + re.escape(old) + r"((?:-fallback)?\.img)", r"\g<1>" + new + r"\2", line)
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def dkms_ready(new_ver):
    """Moduly DKMS (napr. NVIDIA) jsou sestavene i pro nove jadro - jinak by po prechodu chybel ovladac."""
    try:
        srcs = [d for d in os.listdir(P("/usr/src")) if os.path.isfile(P(f"/usr/src/{d}/dkms.conf"))]
    except OSError:
        srcs = []
    if not srcs:
        return True, []
    if not have("dkms"):
        return False, srcs
    rc, out = run(["dkms", "status", "-k", new_ver], timeout=60)
    missing = []
    for d in srcs:
        name = d.rsplit("-", 1)[0]
        if not re.search(r"^" + re.escape(name) + r"[/,].*installed", out, re.M):
            missing.append(d)
    return not missing, missing


def kernel_switch(target=LUXOS_KERNEL, install=True):
    """Prechod nainstalovaneho systemu na jine jadro (linux-zen -> linux-luxos) bez rizika:
    1. doinstaluje jadro (a hlavicky, kdyz se pouzivaji moduly DKMS), 2. overi initramfs a DKMS,
    3. prepise polozky zavadece a KERNEL, 4. odebere puvodni jadro - hook kernel_pre si ho necha
    jako zalozni ("LuxOS (previous kernel)") a nove jadro dostane 3 pokusy o start.
    -> (ok, duvod). Pri chybe pred krokem 3 zustava system beze zmeny na puvodnim jadru."""
    old = config()["KERNEL"]
    if old == target:
        return True, "already"
    want = [target]
    if installed_version(f"{old}-headers"):
        want.append(f"{target}-headers")
    missing = [p for p in want if not installed_version(p)]
    if missing:
        if not install:
            return False, "not_installed"
        # spusteno po aktualizaci (luxos-care.install): pockat, az transakce skonci
        for _i in range(360):
            if not os.path.exists(P(DB_LOCK)):
                break
            time.sleep(5)
        else:
            return False, "locked"
        log(f"switching to the LuxOS kernel: installing {' '.join(missing)}")
        rc, out = run([ENGINE, "-S", "--needed", "--noconfirm", *missing], timeout=3600, env=engine_env(LC_ALL="C"))
        if rc != 0:
            log(f"installing {' '.join(missing)} failed: {out[-800:]}")
            return False, "install_failed"
    new_ver = installed_kernels_of(target)
    if not new_ver or not os.path.isfile(P(f"/boot/vmlinuz-{target}")) or \
            not os.path.isfile(P(f"/boot/initramfs-{target}.img")):
        return False, "no_initramfs"
    ok, why = dkms_ready(new_ver)
    if not ok:
        log(f"DKMS modules not built for {new_ver}: {' '.join(why)}")
        return False, "dkms"

    lay = detect_layout()
    esp = read_kv(ESP_CONF)
    # stary "previous kernel" (verze puvodniho jadra) - jeho misto zaujme puvodni jadro samo
    remove_prev_boot(lay)
    for f in ("prev", "kept"):
        kwrite(f, "")
    if lay["kind"] == "sdboot" and lay.get("main"):
        entries = P(lay["entries"])
        for f in os.listdir(entries):
            if f == lay["main"] or (f.startswith(lay["name"] + "-fallback") and f.endswith(".conf")):
                path = os.path.join(entries, f)
                with open(path) as fh:
                    text = fh.read()
                atomic_write(path, rename_kernel_paths(text, old, target))
    if esp.get("ESP_DIR"):
        # sdileny ESP: jen vychozi initramfs (jako u puvodniho jadra) a kopie noveho jadra na ESP
        preset = P(f"/etc/mkinitcpio.d/{target}.preset")
        if os.path.isfile(preset):
            with open(preset) as f:
                ptext = f.read()
            atomic_write(preset, re.sub(r"^PRESETS=.*$", "PRESETS=('default')", ptext, flags=re.M))
            try:
                os.unlink(P(f"/boot/initramfs-{target}-fallback.img"))
            except OSError:
                pass
        set_conf_key(ESP_CONF, "KERNEL", target)
        if os.access(P("/usr/local/sbin/luxos-esp-sync"), os.X_OK):
            run(["/usr/local/sbin/luxos-esp-sync"], timeout=300)
    set_conf_key(CONF, "KERNEL", target)
    kwrite("switch_from", old)
    history("kernel_switch", ok=True, old=old, new=target, layout=lay["kind"])

    log(f"boot entries now use {target}; removing {old} (kept as the previous kernel)")
    # puvodni jadro pryc: kernel_pre (switch_from) ho odlozi jako zalozni, kernel_post udela polozku
    remove = [p for p in (old, f"{old}-headers") if installed_version(p)]
    rc, out = run([ENGINE, "-R", "--noconfirm", *remove], timeout=1800, env=engine_env(LC_ALL="C"))
    if rc != 0:
        log(f"removing {' '.join(remove)} failed (the old kernel stays installed): {out[-800:]}")
    if esp.get("ESP_DIR"):
        for f in (f"vmlinuz-{old}", f"initramfs-{old}.img"):
            try:
                os.unlink(P(f"{esp['ESP_DIR']}/{f}"))
            except OSError:
                pass
    if lay["kind"] == "grub":
        update_grub(force=True)
    update_state(needs_reboot=True)
    add_event("updated", count=0, reboot=True)
    return True, ""


def installed_kernels_of(pkg):
    """Verze (adresar v /usr/lib/modules) nainstalovaneho jadra daneho pkgbase."""
    try:
        for v in sorted(os.listdir(P(MODULES)), key=_verkey, reverse=True):
            if pkgbase(v) == pkg and os.path.isfile(P(f"{MODULES}/{v}/vmlinuz")):
                return v
    except OSError:
        pass
    return ""


def kernel_migrate():
    """Automaticky prechod na jadro LuxOS (po aktualizaci systemu): jen kdyz je v repozitari."""
    if config()["KERNEL"] == LUXOS_KERNEL:
        return 0
    rc, _o = run([ENGINE, "-Si", LUXOS_KERNEL], timeout=60)
    if rc != 0:
        return 0
    ok, why = kernel_switch()
    if not ok:
        log(f"switch to {LUXOS_KERNEL} postponed: {why}")
        update_state(kernel_switch_error=why)
        return 1
    update_state(kernel_switch_error="")
    return 0


# ---- kontrola po startu (pred boot-complete.target) --------------------------------------
def unit_props(unit):
    """{vlastnost: hodnota} pro LoadState/ActiveState/UnitFileState (bez --value: poradi vystupu
    neurcuje poradi -p a prazdna hodnota by posunula ostatni)."""
    rc, out = run(["systemctl", "show", "-p", "LoadState", "-p", "ActiveState", "-p", "UnitFileState", unit],
                  timeout=20)
    return dict(ln.split("=", 1) for ln in (out or "").splitlines() if "=" in ln)


def unit_state(unit):
    p = unit_props(unit)
    return p.get("ActiveState", ""), p.get("UnitFileState", "")


def dm_expected():
    """Ma se pri startu cekat na display-manager.service? Neexistujici jednotka hlasi ActiveState
    "inactive" (neprazdny retezec), proto rozhoduje LoadState: jen nactena a zapnuta nebo spustena."""
    p = unit_props("display-manager.service")
    if p.get("LoadState") != "loaded":
        return False
    return p.get("UnitFileState") in ("enabled", "enabled-runtime", "static", "alias", "indirect", "generated") \
        or p.get("ActiveState") in ("active", "activating", "reloading", "failed")


def boot_check(wait=True):
    """Start je v poradku? Pri uspechu zaznamena overene jadro (pro zalozni) a GRUB pocitadlo.
    Neuspech -> boot-complete.target selze, systemd-bless-boot polozku neoznaci za dobrou."""
    problems = []
    if dm_expected():
        dm_active = ""
        for _i in range(30 if wait else 1):
            dm_active, _e = unit_state("display-manager.service")
            if dm_active == "active":
                break
            if wait:
                time.sleep(2)
        if dm_active != "active":
            problems.append("display-manager")
    for t in ("local-fs.target", "sysinit.target", "basic.target"):
        a, _e = unit_state(t)
        if a and a != "active":
            problems.append(t)
    ver = running_kernel()
    if problems:
        history("boot", ok=False, kernel=ver, problems=problems)
        return 1
    if os.path.isfile(P(f"{MODULES}/{ver}/vmlinuz")):
        kwrite("good", ver)
    lay = detect_layout()
    inst = installed_version(lay["kernel"])
    if lay["kind"] == "grub" and have("grub-editenv") and not is_prev_running():
        run(["grub-editenv", GRUBENV, "unset", "luxos_tries"], timeout=30)
    update_state(last_boot_ok=now(), booted_kernel=ver, installed_kernel=inst)
    return 0


# ---- nabidka zavadece po nepovedenem startu ------------------------------------------------
# systemd-boot ma u LuxOS timeout 0 (nabidka jen pri drzeni mezerniku). Po zmene systemu (aktualizace,
# instalace, navrat, preinstalace) se zapise znacka VERIFY_BOOT; prvni start po ni hned na zacatku
# zapne nabidku na RESCUE_MENU_SECONDS (promenna UEFI LoaderConfigTimeout, bootctl set-timeout)
# a az uspesny start (boot-check) ji zase vypne. Kdyz start selze (system nenabehne, nenabehne
# prihlaseni, vypadek proudu), dalsi start ukaze nabidku s "LuxOS Recovery" a snimky sam.
# Bezne starty i prvni start po aktualizaci jsou stejne rychle; do NVRAM se pise jen po zmene systemu.
# Promenna s jinou hodnotou (uzivatel si timeout nastavil sam, klavesa t v nabidce) se nemeni.
VERIFY_BOOT = STATE_DIR + "/verify-boot"
RESCUE_MENU_SECONDS = 10
LOADER_GUID = "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
EFIVARS = "/sys/firmware/efi/efivars"
TIMEOUT_VAR = f"{EFIVARS}/LoaderConfigTimeout-{LOADER_GUID}"


def loader_timeout_var():
    """Hodnota LoaderConfigTimeout (retezec UTF-16 po 4 bajtech atributu) nebo None."""
    try:
        with open(P(TIMEOUT_VAR), "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data[4:].decode("utf-16-le", "replace").rstrip("\0").strip()


# GRUB (BIOS): promenna luxos_menu=1 v grubenv; luxos-snapshots.cfg (nacita ho grub.cfg) pak nastavi
# timeout_style=menu a timeout 10 s. Promennou nastavuje a maze jen Linux (GRUB na btrfs nezapisuje).
GRUB_MENU_VAR = "luxos_menu"


def grub_env():
    """{promenna: hodnota} z grubenv (grub-editenv list) nebo None (neni GRUB / chyba)."""
    if not (os.path.isfile(P(GRUBENV)) and have("grub-editenv")):
        return None
    rc, out = run(["grub-editenv", GRUBENV, "list"], timeout=30)
    if rc != 0:
        return None
    return dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)


def rescue_menu_supported(lay=None):
    lay = lay or detect_layout()
    if lay["kind"] == "grub":
        return grub_env() is not None
    return lay["kind"] == "sdboot" and os.path.isdir(P(EFIVARS)) and have("bootctl")


def mark_verify_boot():
    """Po zmene systemu: prvni start se ma overit (jen znacka na disku, NVRAM az pri startu)."""
    try:
        atomic_write(P(VERIFY_BOOT), f"{now()}\n", 0o644)
    except OSError as e:
        log(f"could not mark the next start for checking: {e}")


def rescue_menu_arm(lay=None):
    """Nabidka zavadece pri pristim startu (dokud tento start neskonci uspechem). -> True = zapsano."""
    lay = lay or detect_layout()
    if not rescue_menu_supported(lay):
        return False
    if lay["kind"] == "grub":
        if grub_env().get(GRUB_MENU_VAR) == "1":
            return False
        rc, out = run(["grub-editenv", GRUBENV, "set", f"{GRUB_MENU_VAR}=1"], timeout=30)
        if rc != 0:
            log(f"boot menu after a failed start not armed: {out.strip()[-300:]}")
        return rc == 0
    cur = loader_timeout_var()
    if cur is not None:
        return False            # uz zapnuto (nami nebo uzivatelem) - nic nepsat
    rc, out = run(["bootctl", "set-timeout", str(RESCUE_MENU_SECONDS)], timeout=30)
    if rc != 0:
        log(f"boot menu after a failed start not armed: {out.strip()[-300:]}")
        return False
    return True


def rescue_menu_disarm():
    """Start se povedl: zase bez nabidky. Jen nase hodnota; znacka VERIFY_BOOT pryc."""
    try:
        os.unlink(P(VERIFY_BOOT))
    except OSError:
        pass
    env = grub_env()
    if env is not None and GRUB_MENU_VAR in env:
        rc, out = run(["grub-editenv", GRUBENV, "unset", GRUB_MENU_VAR], timeout=30)
        if rc != 0:
            log(f"boot menu after a failed start not reset: {out.strip()[-300:]}")
        return rc == 0
    if loader_timeout_var() != str(RESCUE_MENU_SECONDS) or not have("bootctl"):
        return False
    rc, out = run(["bootctl", "set-timeout", ""], timeout=30)
    if rc != 0:
        log(f"boot menu timeout not reset: {out.strip()[-300:]}")
        return False
    return True


def is_prev_running():
    prev = kread("prev")
    return bool(prev) and prev == running_kernel()


# ---- redakce diagnostiky -----------------------------------------------------------------
def _local_names():
    names = set()
    try:
        with open("/etc/passwd") as f:
            for line in f:
                p = line.split(":")
                if len(p) > 5 and p[2].isdigit() and int(p[2]) >= 1000 and p[0] != "nobody":
                    names.add(p[0])
                    if p[4].split(",")[0].strip():
                        names.add(p[4].split(",")[0].strip())
    except OSError:
        pass
    h = socket.gethostname()
    return names, h


REDACT_RULES = [
    (re.compile(r"(?i)\b(password|passwd|pass|token|secret|key|cookie|session|auth[a-z_]*)\s*[=:]\s*\S+"), r"\1=<redacted>"),
    (re.compile(r"(?i)authorization:\s*\S+(\s+\S+)?"), "Authorization: <redacted>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    (re.compile(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b"), "<mac>"),
    (re.compile(r"\b[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){4,7}\b"), "<ip6>"),
    (re.compile(r"\b[A-Za-z0-9_\-+/=]{32,}\b"), "<redacted>"),
    (re.compile(r"/home/[^/\s]+"), "/home/USER"),
    (re.compile(r"/safe/[^/\s]+"), "/safe/USER"),
    (re.compile(r"/run/media/[^/\s]+"), "/run/media/USER"),
    (re.compile(r"\b(SSID|ssid)[ =:]+\S+"), r"\1=<redacted>"),
]


def redact(text, names=None, host=None):
    """Diagnostika pro AI: bez tokenu, hesel, e-mailu, IP/MAC, jmen uzivatelu a domovskych cest."""
    if names is None or host is None:
        n, h = _local_names()
        names = n if names is None else names
        host = h if host is None else host
    out = text or ""
    for rx, rep in REDACT_RULES:
        out = rx.sub(rep, out)
    for n in sorted(names or (), key=len, reverse=True):
        if len(n) >= 2:
            out = re.sub(r"\b" + re.escape(n) + r"\b", "USER", out)
    if host and host not in ("localhost", "archlinux"):
        out = re.sub(r"\b" + re.escape(host) + r"\b", "HOST", out)
    return out


# ---- katalog bezpecnych oprav ------------------------------------------------------------
UNIT_RE = re.compile(r"^[A-Za-z0-9:_.\\@-]{1,200}\.(service|socket|mount|timer|target|path)$")
PKG_RE = re.compile(r"^[a-z0-9@._+][a-z0-9@._+-]{0,120}$")
KVER_RE = re.compile(r"^[A-Za-z0-9._+-]{1,100}$")

# id: (popis, typ cile) - jine akce nez tyto se nikdy neprovedou (ani na pokyn AI)
CATALOG = {
    "none": ("Do nothing and only report the problem", None),
    "remove_db_lock": ("Remove a stale package manager lock", None),
    "complete_upgrade": ("Finish an interrupted system update (lux update)", None),
    "refresh_keyring": ("Refresh the package signing keys", None),
    "rebuild_initramfs": ("Rebuild the initramfs of installed kernels", None),
    "dkms_autoinstall": ("Rebuild DKMS kernel modules (e.g. NVIDIA) for a kernel", "kernel"),
    "reinstall_package": ("Reinstall a package (from cache when possible)", "package"),
    "restart_unit": ("Restart a failed system service", "unit"),
    "clean_cache": ("Free disk space (package cache, old logs)", None),
    "retry_new_kernel": ("Try the newest kernel again on next boot", None),
    "use_previous_kernel": ("Start the previous kernel on next boot", None),
    "clean_esp": ("Free space on the boot partition (older snapshot kernels, leftovers)", None),
    "repair_boot_loader": ("Repair the boot loader files on the EFI partition", None),
}


def valid_action(action, target=None):
    """Akce je v katalogu a cil ma spravny tvar (dalsi kontrola je v execute_action)."""
    if action not in CATALOG:
        return False
    kind = CATALOG[action][1]
    if kind is None:
        return target in (None, "")
    if not isinstance(target, str):
        return False
    return bool({"unit": UNIT_RE, "package": PKG_RE, "kernel": KVER_RE}[kind].match(target))


def execute_action(action, target=None):
    """Provede akci z katalogu (jako root). Vraci (ok, vystup). Nikdy nespousti libovolny prikaz."""
    if not valid_action(action, target):
        return False, "invalid action"
    if action == "none":
        return True, ""
    if action == "remove_db_lock":
        return remove_stale_lock(), ""
    if action == "complete_upgrade":
        if engine_running():
            return False, "busy"
        rc, out = run(pm(["-Syu"]), timeout=7200)
        if rc != 0 and release_kept_conflicts(out):
            rc, out = run(pm(["-Su"]), timeout=7200)
        return rc == 0, out[-3000:]
    if action == "refresh_keyring":
        rc1, o1 = run(["lux-engine-key", "--populate"], timeout=600)
        rc2, o2 = run(pm(["-Sy", "--needed", "archlinux-keyring"]), timeout=1200)
        return rc1 == 0 and rc2 == 0, (o1 + o2)[-3000:]
    if action == "rebuild_initramfs":
        # mkinitcpio pise na plny oddil primo do stareho obrazu: nejdriv misto na novy vedle nej
        esp_make_room(1.25)
        rc, out = run(["mkinitcpio", "-P"], timeout=1800)
        if os.path.exists("/usr/local/sbin/luxos-esp-sync"):
            run(["/usr/local/sbin/luxos-esp-sync"], timeout=300)
        prev = kread("prev")
        if prev:
            install_prev_boot(detect_layout(), prev, rebuild=True)
        return rc == 0, out[-3000:]
    if action == "dkms_autoinstall":
        if not os.path.isdir(P(f"{MODULES}/{target}/build")):
            return False, "no headers for kernel"
        with system_writable():
            rc, out = run(["dkms", "autoinstall", "-k", target], timeout=3600)
        return rc == 0, out[-3000:]
    if action == "reinstall_package":
        rc, _o = run([ENGINE, "-Q", target], timeout=30)
        if rc != 0:
            return False, "not installed"
        ver = installed_version(target)
        cached = [f for f in os.listdir(PKG_CACHE)
                  if f.startswith(f"{target}-{ver}-") and f.endswith((".pkg.tar.zst", ".pkg.tar.xz"))] \
            if os.path.isdir(PKG_CACHE) else []
        cached = [f for f in cached if re.fullmatch(re.escape(f"{target}-{ver}-") + r"[a-z0-9_]+\.pkg\.tar\.(zst|xz)", f)]
        if cached:
            rc, out = run(pm(["-U", os.path.join(PKG_CACHE, cached[0])]), timeout=1800)
        else:
            rc, out = run(pm(["-S", target]), timeout=1800)
        return rc == 0, out[-3000:]
    if action == "restart_unit":
        rc, out = run(["systemctl", "restart", target], timeout=180)
        if rc == 0:
            time.sleep(3)
            a, _e = unit_state(target)
            return a in ("active", "activating", "inactive"), out
        return False, out
    if action == "clean_cache":
        clean_cache(keep=1)
        run(["journalctl", "--vacuum-size=200M"], timeout=300)
        return True, ""
    if action == "clean_esp":
        import luxos_snapshots as snap
        lay = detect_layout()
        free, removed = snap.esp_clean(need=snap.kernel_set_size(lay), lay=lay)
        if free is None:
            return False, "no boot partition"
        return free >= snap.ESP_LOW, f"{free // 1024 ** 2} MiB free" + (f", removed {' '.join(removed)}" if removed else "")
    if action == "repair_boot_loader":
        if not have("luxos-secureboot"):
            return False, "luxos-secureboot missing"
        esp_make_room(0)
        rc, out = run(["luxos-secureboot", "sync", "--quiet"], timeout=300)
        return rc == 0, out[-3000:]
    if action == "retry_new_kernel":
        return reset_trial(), ""
    if action == "use_previous_kernel":
        return use_previous_kernel()
    return False, "unknown"


def use_previous_kernel():
    lay = detect_layout()
    prev = kread("prev")
    if not prev or lay["kind"] == "none":
        return False, "no previous kernel"
    if lay["kind"] == "sdboot":
        if lay.get("loader_owned") and lay.get("main"):
            main = lay["main"]
            left, done = entry_tries(main)
            bad = entry_id(main).replace(".conf", f"+0-{max(done or 0, 3)}.conf")
            os.replace(P(f"{lay['entries']}/{main}"), P(f"{lay['entries']}/{bad}"))
            return True, ""
        # Cizi loader.conf: jen jednorazove (promenna EFI, zadny soubor jineho systemu)
        if have("bootctl"):
            rc, out = run(["bootctl", "set-oneshot", lay["prev_entry"]], timeout=30)
            return rc == 0, out
        return False, "bootctl missing"
    if lay["kind"] == "grub" and have("grub-editenv"):
        rc, out = run(["grub-editenv", GRUBENV, "set", "luxos_tries=0"], timeout=30)
        return rc == 0, out
    return False, "unsupported"


# ---- detekce vaznych problemu ------------------------------------------------------------
# Jen sluzby, jejichz selhani uzivatel pozna; ostatni selhani jsou sum.
CRITICAL_UNITS = {
    "display-manager.service", "lightdm.service", "NetworkManager.service", "dbus.service",
    "dbus-broker.service", "polkit.service", "systemd-logind.service", "systemd-journald.service",
    "systemd-udevd.service", "systemd-resolved.service", "bluetooth.service", "power-profiles-daemon.service",
    "upower.service", "udisks2.service", "accounts-daemon.service", "wpa_supplicant.service",
    "systemd-timesyncd.service", "systemd-oomd.service", "cups.service", "avahi-daemon.service",
}
IGNORED_UNITS_RE = re.compile(r"^(luxos-care.*|systemd-fsck@.*|user@.*|session-.*|.*\.scope)$")


def make_problem(pid, title, severity="serious", rules=(), options=(), detail="", **extra):
    p = {"id": pid, "title": title, "severity": severity, "rules": list(rules), "options": list(options),
         "detail": detail}
    p.update(extra)
    return p


def failed_units():
    rc, out = run(["systemctl", "list-units", "--failed", "--plain", "--no-legend", "--no-pager"], timeout=30)
    res = []
    for line in out.splitlines() if rc == 0 else []:
        u = line.split()[0] if line.split() else ""
        if u.startswith("●"):
            u = line.split()[1]
        if u:
            res.append(u)
    return res


def unit_package(unit):
    rc, out = run(["systemctl", "show", "-p", "FragmentPath", "--value", unit], timeout=20)
    path = out.strip()
    if rc != 0 or not path.startswith("/usr/"):
        return ""
    rc, out = run([ENGINE, "-Qoq", path], timeout=30)
    return out.strip() if rc == 0 and PKG_RE.match(out.strip()) else ""


def interrupted_transaction(log_tail):
    """Posledni transakce v logu jadra (lux.log) zacala, ale neskoncila."""
    started = completed = -1
    for i, line in enumerate(log_tail):
        if "[ALPM] transaction started" in line:
            started = i
        elif "[ALPM] transaction completed" in line or "[ALPM] transaction failed" in line:
            completed = i
    return started > completed


def interrupted_update():
    """The log does not know about hooks that did not run after the last package, the list from lux does."""
    return os.path.exists(P(UNFINISHED)) or interrupted_transaction(tail(ENGINE_LOG))


def tail(path, n=400):
    try:
        with open(P(path), errors="replace") as f:
            return f.readlines()[-n:]
    except OSError:
        return []


def dkms_missing():
    """[(modul/verze, jadro)] DKMS moduly, ktere pro nainstalovana jadra nejsou nainstalovane."""
    if not have("dkms"):
        return []
    rc, out = run(["dkms", "status"], timeout=120)
    if rc != 0:
        return []
    mods = set()
    installed = set()
    for line in out.splitlines():
        m = re.match(r"^([^/,]+/[^,]+),\s*([^,]+),\s*[^:]+:\s*(\w+)", line)
        if m:
            mods.add(m.group(1))
            if m.group(3) == "installed":
                installed.add((m.group(1), m.group(2)))
        else:
            m = re.match(r"^([^/,]+/[^,:]+):\s*(\w+)", line)
            if m:
                mods.add(m.group(1))
    # jen nejnovejsi verze kazdeho modulu
    latest = {}
    for mv in mods:
        name, ver = mv.split("/", 1)
        if name not in latest or _verkey(ver) > _verkey(latest[name]):
            latest[name] = ver
    res = []
    for ver in installed_kernels():
        if not os.path.isdir(P(f"{MODULES}/{ver}/build/include")):
            continue
        for name, mver in latest.items():
            if (f"{name}/{mver}", ver) not in installed:
                res.append((f"{name}/{mver}", ver))
    return res


def installed_kernels():
    """Verze jader z balicku (ne zachovane zalozni)."""
    res = []
    try:
        names = os.listdir(P(MODULES))
    except OSError:
        return res
    for v in names:
        if os.path.isfile(P(f"{MODULES}/{v}/pkgbase")) and os.path.isfile(P(f"{MODULES}/{v}/vmlinuz")):
            res.append(v)
    return res


def old_kernel_in_boot(kernel):
    """The kernel in /boot is missing or is not the installed one."""
    installed = P(f"{MODULES}/{installed_kernels_of(kernel)}/vmlinuz")
    boot = P(f"/boot/vmlinuz-{kernel}")
    return os.path.isfile(installed) and not _same_file(installed, boot)


def detect_problems():
    """Seznam vaznych problemu (sum se ignoruje). Kazdy ma pravidla (rules) a moznosti pro AI (options)."""
    probs = []
    kernel = config()["KERNEL"]

    # 1. Opusteny zamek databaze balicku
    try:
        age = time.time() - os.stat(P(DB_LOCK)).st_mtime
        if stale_lock(True, engine_running(), age, min_age=600):
            probs.append(make_problem("stale_lock", "The package manager was left locked",
                                      rules=["remove_db_lock"], options=[("remove_db_lock", None)]))
    except OSError:
        pass

    # 2. Prerusena aktualizace (napr. vypnuti uprostred)
    if not engine_running() and interrupted_update():
        probs.append(make_problem("interrupted_update", "A system update was interrupted",
                                  rules=["remove_db_lock", "complete_upgrade"],
                                  options=[("complete_upgrade", None), ("refresh_keyring", None)]))

    # 3. Chybejici initramfs nebo jadro v /boot pro nainstalovane jadro
    lay = detect_layout()
    if lay["kind"] != "none" and installed_version(kernel):
        bootdir = "/boot"
        missing = [f for f in (f"vmlinuz-{kernel}", f"initramfs-{kernel}.img") if not os.path.isfile(P(f"{bootdir}/{f}"))]
        if missing:
            probs.append(make_problem("initramfs_missing", "The kernel boot files are missing",
                                      rules=["rebuild_initramfs"], options=[("rebuild_initramfs", None)],
                                      detail=", ".join(missing)))

    # 3b. The update was interrupted before it copied the new kernel to /boot
    if not engine_running() and lay["kind"] != "none" and old_kernel_in_boot(kernel):
        probs.append(make_problem("old_kernel_in_boot", "A system update was interrupted",
                                  rules=[("reinstall_package", kernel)], options=[("reinstall_package", kernel)],
                                  detail=f"/boot/vmlinuz-{kernel}"))

    # 4. DKMS (NVIDIA apod.) se pro jadro nesestavilo
    miss = dkms_missing()
    if miss:
        kvers = sorted({k for _m, k in miss})
        probs.append(make_problem("dkms_failed", "A driver module (DKMS) is not built for the kernel",
                                  rules=[("dkms_autoinstall", k) for k in kvers] + ["rebuild_initramfs"],
                                  options=[("dkms_autoinstall", k) for k in kvers] + [("rebuild_initramfs", None)],
                                  detail="; ".join(f"{m} {k}" for m, k in miss)))

    # 5. System nabehl se zalozni jadrem, protoze nove opakovane selhalo
    if is_prev_running() and installed_version(kernel) and main_entry_bad(lay):
        inst = [v for v in installed_kernels() if pkgbase(v) == kernel]
        rules = [("dkms_autoinstall", v) for v in inst if os.path.isdir(P(f"{MODULES}/{v}/build"))]
        probs.append(make_problem("fallback_kernel", "The newest kernel did not start, LuxOS used the previous one",
                                  rules=rules + ["rebuild_initramfs", "retry_new_kernel"],
                                  options=[("rebuild_initramfs", None), ("retry_new_kernel", None)]
                                  + [("dkms_autoinstall", v) for v in inst],
                                  once_per=installed_version(kernel)))

    # 6. Selhane dulezite sluzby
    for u in failed_units():
        if IGNORED_UNITS_RE.match(u) or u not in CRITICAL_UNITS:
            continue
        pkg = unit_package(u)
        opts = [("restart_unit", u)] + ([("reinstall_package", pkg)] if pkg else [])
        probs.append(make_problem(f"unit:{u}", "A system service failed: %s", rules=[("restart_unit", u)],
                                  options=opts, unit=u, args=[u]))

    # 7. Plny disk
    for mnt, limit in (("/", 2 * 1024 ** 3), (PKG_CACHE, 1024 ** 3)):
        try:
            s = os.statvfs(P(mnt))
        except OSError:
            continue
        free = s.f_bavail * s.f_frsize
        total = s.f_blocks * s.f_frsize
        if total and (free < limit and free / total < 0.05):
            probs.append(make_problem("disk_full", "The disk is almost full", rules=["clean_cache"],
                                      options=[("clean_cache", None)], detail=f"{mnt}: {free // 1024 ** 2} MiB free"))
            break

    # 7b. EFI/boot oddil: malo mista, poskozeny initramfs nebo zavadec (napr. po zapisu na plny oddil)
    try:
        probs.extend(esp_problems(lay))
    except Exception as e:  # noqa: BLE001 - kontrola nesmi spadnout
        log(f"boot partition check failed: {e}")

    # 8. Chyby souboroveho systemu (jen hlaseni - automaticka oprava neni bezpecna)
    fs = fs_errors()
    if fs:
        probs.append(make_problem("fs_errors", "The file system reported errors - back up your data",
                                  severity="report", detail=fs))

    # 9. Aktualizace opakovane selhava
    st = load_state()
    if int(st.get("failures", 0) or 0) >= NOTIFY_FAIL_AFTER:
        err = st.get("last_error", "unknown")
        rules = {"locked": ["remove_db_lock"], "keyring": ["refresh_keyring"], "disk": ["clean_cache"]}.get(err, [])
        probs.append(make_problem(f"update_failing:{err}", "System updates keep failing", rules=rules,
                                  options=[("refresh_keyring", None), ("clean_cache", None), ("complete_upgrade", None)],
                                  detail=err, once_per=str(st.get("failures"))))
    return probs


def boot_images(lay):
    """Initramfs, se kterymi system startuje (hlavni v /boot a na ESP, zalozni) -> [cesta] (existujici)."""
    k = lay.get("kernel", "")
    out = []
    cands = [P(f"/boot/initramfs-{k}.img")]
    if lay.get("kind") == "sdboot" and lay.get("kdir"):
        cands.append(P(f"{lay['kdir']}/initramfs-{k}.img"))
    if lay.get("prev_initrd"):
        cands.append(P(lay["prev_initrd"]))
    for c in cands:
        if os.path.isfile(c) and c not in out:
            out.append(c)
    return out


def image_ok(path):
    """Initramfs jde cely precist (lsinitcpio projde vsechny casti) - useknuty po plnem oddilu ne."""
    try:
        if os.path.getsize(path) < 1024:
            return False
    except OSError:
        return False
    if not have("lsinitcpio"):
        return True
    rc, _o = run(["lsinitcpio", path], timeout=300)
    return rc == 0


def damaged_images(lay):
    return [p for p in boot_images(lay) if not image_ok(p)]


def loader_damaged():
    """Poskozene soubory zavadece Secure Boot (luxos-secureboot status, root) -> "seznam" nebo ""."""
    if not have("luxos-secureboot"):
        return ""
    rc, out = run(["luxos-secureboot", "status"], timeout=120)
    vals = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if vals.get("loader") != "broken":
        return ""
    return vals.get("loader_damaged") or "EFI/LuxOS"


def esp_problems(lay):
    import luxos_snapshots as snap
    d = snap.esp_dir(lay)
    if not d:
        return []
    probs = []
    free = free_bytes(d)
    if free < snap.ESP_LOW:
        probs.append(make_problem("esp_low_space", "The boot partition is almost full", rules=["clean_esp"],
                                  options=[("clean_esp", None)], detail=f"{free // 1024 ** 2} MiB free"))
    bad = damaged_images(lay)
    if bad:
        probs.append(make_problem("initramfs_damaged", "The boot image of the kernel is damaged",
                                  rules=["clean_esp", "rebuild_initramfs"],
                                  options=[("rebuild_initramfs", None), ("clean_esp", None)],
                                  detail=", ".join(bad)))
    broken = loader_damaged()
    if broken:
        probs.append(make_problem("boot_loader_damaged", "Boot loader files on the EFI partition are damaged",
                                  rules=["clean_esp", "repair_boot_loader"],
                                  options=[("repair_boot_loader", None), ("clean_esp", None)], detail=broken))
    return probs


def esp_make_room(factor):
    """Pred zapisem na EFI/boot oddil: volno na novy initramfs (factor x soucasny) + rezerva."""
    try:
        import luxos_snapshots as snap
        lay = detect_layout()
        imgs = boot_images(lay)
        need = int(max([os.path.getsize(p) for p in imgs] or [0]) * factor)
        snap.esp_clean(need=need, lay=lay)
    except Exception as e:  # noqa: BLE001 - uklid je jen pokus
        log(f"freeing space on the boot partition failed: {e}")


def esp_check():
    """luxos-care esp-check (hook 96-luxos-care-esp-check po kazde transakci): zbytky pryc, initramfs
    po mkinitcpio cely? Useknuty (plny oddil) -> misto + nove sestaveni, jinak hlasita chyba (kod 1)."""
    import luxos_snapshots as snap
    lay = detect_layout()
    if lay["kind"] == "none":
        return 0, []
    for p in snap.clean_stale(lay):
        log(f"removed leftover {p}")
    bad = damaged_images(lay)
    if not bad:
        return 0, []
    log(f"damaged boot image after the transaction: {', '.join(bad)} - rebuilding")
    esp_make_room(1.25)
    rc, out = run(["mkinitcpio", "-P"], timeout=1800)
    if os.path.exists("/usr/local/sbin/luxos-esp-sync") and not ROOT:
        run(["/usr/local/sbin/luxos-esp-sync"], timeout=300)
    prev = kread("prev")
    if prev and any(p == P(lay.get("prev_initrd") or "-") for p in bad):
        install_prev_boot(lay, prev, rebuild=True)
    snap.clean_stale(lay)
    bad = damaged_images(lay)
    if bad:
        log(f"boot image still damaged after rebuilding: {', '.join(bad)}; mkinitcpio: {out[-500:]}")
        history("repair", problem="initramfs_damaged", title="The boot image of the kernel is damaged", args=[],
                action="rebuild_initramfs", target="", source="rule", ok=False, output=redact(out[-600:]))
        return 1, bad
    history("repair", problem="initramfs_damaged", title="The boot image of the kernel is damaged", args=[],
            action="rebuild_initramfs", target="", source="rule", ok=True, output="")
    add_event("repaired", title="The boot image of the kernel is damaged", args=[])
    return 0, []


def disk_of(device):
    """sdd1 -> "sdd (WDC WD5000BPVT)"."""
    path = os.path.realpath(P(f"/sys/class/block/{device}"))
    if os.path.exists(path + "/partition"):
        path = os.path.dirname(path)
    name = os.path.basename(path)
    try:
        return f"{name} ({Path(path, 'device/model').read_text().strip()})"
    except OSError:
        return name


def errors_by_disk(text):
    """Kernel messages -> "sdd (WDC WD5000BPVT): 23, sda: 1"."""
    names = re.findall(r"(?:\bdev |\bdevice |-fs \()([\w-]+)", text)
    counts = collections.Counter(disk_of(name) for name in names)
    return ", ".join(f"{disk}: {count}" for disk, count in counts.most_common())


def fs_errors():
    out = []
    rc, txt = run(["journalctl", "-b", "-k", "-p", "err", "--no-pager", "-q", "-o", "cat",
                   "--grep", "(EXT4-fs error|Remounting filesystem read-only|BTRFS (error|critical)|I/O error|FAT-fs.*error)"], timeout=60)
    if rc == 0 and txt.strip():
        out.append(f"{len(txt.splitlines())} kernel file system errors in this boot ({errors_by_disk(txt)})")
    for u in failed_units():
        if u.startswith("systemd-fsck@"):
            out.append(f"file system check failed ({u})")
    if have("btrfs"):
        rc, txt = run(["btrfs", "device", "stats", "-c", "/"], timeout=30)
        if rc not in (0, 127) and "corruption_errs" in txt:
            bad = [ln.strip() for ln in txt.splitlines() if re.search(r"(corruption|generation|read_io|write_io)_errs\s+[1-9]", ln)]
            if bad:
                out.append("btrfs: " + "; ".join(bad[:4]))
    return "; ".join(out)


def diagnosis(problem):
    """Kratka diagnostika pro LuxAI (redigovana, max ~6 kB, zadne osobni soubory)."""
    parts = [f"Problem: {problem['title']}", f"Detail: {problem.get('detail', '')}",
             f"Kernel running: {running_kernel()}, installed: {installed_version(config()['KERNEL'])}, "
             f"previous kept: {kread('prev') or '-'}"]
    pid = problem["id"]
    if pid.startswith("unit:"):
        u = problem.get("unit", "")
        _rc, o = run(["journalctl", "-b", "-u", u, "-n", "40", "--no-pager", "-q", "-o", "short-monotonic",
                      "--no-hostname"], timeout=30)
        parts.append(f"journal of {u}:\n{o}")
    elif pid in ("interrupted_update",) or pid.startswith("update_failing"):
        parts.append("lux.log (package manager log):\n" + "".join(tail(ENGINE_LOG, 40)))
        parts.append("last error output:\n" + str(load_state().get("last_error_output", ""))[-1500:])
    elif pid in ("fallback_kernel", "dkms_failed", "initramfs_missing"):
        _rc, o = run(["dkms", "status"], timeout=60) if have("dkms") else (0, "")
        parts.append(f"dkms status:\n{o}")
        _rc, o = run(["journalctl", "-b", "-1", "-p", "err", "-n", "40", "--no-pager", "-q", "-o", "cat"], timeout=30)
        parts.append(f"errors from the previous boot:\n{o}")
    text = redact("\n".join(parts))
    return text[:6000]


# ---- samooprava --------------------------------------------------------------------------
def repair_attempts_today(st):
    day = time.strftime("%Y-%m-%d")
    return st.get("attempts", {}).get(day, {})


def do_check(after_update=False, boot=False):
    """Telo luxos-care-check.service: najde vazne problemy, v carefree je opravi pravidly
    a pro neopravene pripravi dotaz pro LuxAI (vybere relace uzivatele)."""
    m = mode()
    st = load_state()
    probs = detect_problems()
    known = {p["id"]: p for p in st.get("problems", [])}
    day = time.strftime("%Y-%m-%d")
    attempts = st.get("attempts", {})
    attempts = {day: attempts.get(day, {})}
    today = attempts[day]
    done_once = list(st.get("rules_done_once", []))[-200:]
    result = []
    for p in probs:
        old = known.get(p["id"], {})
        tag = p["id"] + "@" + str(p.get("once_per", ""))
        p["first_seen"] = old.get("first_seen", now())
        fixed = False
        # Pravidla jednou denne; problemy s once_per (napr. verze jadra) jen jednou vubec - zadne smycky
        once = "once_per" in p
        allowed = (tag not in done_once) if once else today.get(tag, 0) < 1
        if m == "carefree" and p["rules"] and allowed:
            today[tag] = today.get(tag, 0) + 1
            if once:
                done_once.append(tag)
            for rule in p["rules"]:
                action, target = (rule if isinstance(rule, (list, tuple)) else (rule, None))
                log_start = engine_log_size()
                ok, out = execute_action(action, target)
                history("repair", problem=p["id"], title=p["title"], args=p.get("args", []), action=action, target=target or "",
                        source="rule", ok=ok, output=redact(out[-600:]) if out else "",
                        changes=engine_changes_since(log_start))
                if ok and not _still_present(p):
                    fixed = True
                    add_event("repaired", title=p["title"], args=p.get("args", []))
                    break
        if fixed:
            continue
        p["status"] = "open"
        if p["severity"] == "serious" and p["options"]:
            if m == "carefree":
                req = old.get("ai") if old.get("ai", {}).get("tag") == tag else None
                if req is not None and req.get("status") == "running":
                    # prvni proces po padu: rozpracovana volba se vrati mezi cekajici
                    req["status"] = "pending"
                if req is None and today.get("ai:" + tag, 0) < 1:
                    req = {"request_id": secrets.token_hex(6), "tag": tag, "status": "pending",
                           "diagnosis": diagnosis(p),
                           "options": [{"n": i + 1, "action": a, "target": t or "",
                                        "label": CATALOG[a][0] + (f": {t}" if t else "")}
                                       for i, (a, t) in enumerate(p["options"])] +
                                      [{"n": 0, "action": "none", "target": "", "label": CATALOG["none"][0]}],
                           "created": now()}
                    today["ai:" + tag] = 1
                if req:
                    p["ai"] = req
        if p["id"] not in known:
            add_event("problem", title=p["title"], args=p.get("args", []), id=p["id"])
        result.append(p)
    st = load_state()
    st["problems"] = result
    st["attempts"] = attempts
    st["rules_done_once"] = done_once
    st["last_check"] = now()
    st["new_configs"] = find_new_configs()
    st.pop("pacnew", None)
    st["needs_reboot"] = needs_reboot()
    st["mode"] = m
    save_state(st)
    return 0


def _still_present(p):
    try:
        return any(q["id"] == p["id"] for q in detect_problems())
    except Exception:  # noqa: BLE001
        return True


def safe_check(after_update=False):
    try:
        do_check(after_update=after_update)
    except Exception as e:  # noqa: BLE001
        log(f"check failed: {e}")


def apply_ai_choice(request_id, n):
    """Volba LuxAI z relace uzivatele (luxos-care-apply@ID-N.service). Overi se proti stavu:
    pozadavek existuje a ceka, N je jedna z moznosti, ktere pripravil root, rezim carefree, limit."""
    if mode() != "carefree":
        return False, "classic mode"
    if not re.fullmatch(r"[0-9a-f]{12}", request_id or "") or not (0 <= int(n) <= 20):
        return False, "invalid request"
    st = load_state()
    for p in st.get("problems", []):
        req = p.get("ai")
        if not req or req.get("request_id") != request_id:
            continue
        if req.get("status") != "pending":
            return False, "already handled"
        opt = next((o for o in req.get("options", []) if int(o.get("n", -1)) == int(n)), None)
        if opt is None or not valid_action(opt["action"], opt["target"] or None):
            return False, "option not offered"
        day = time.strftime("%Y-%m-%d")
        used = sum(1 for h in read_history(500) if h.get("source") == "ai" and h.get("action") != "none"
                   and time.strftime("%Y-%m-%d", time.localtime(h.get("time", 0))) == day)
        if used >= AI_ACTIONS_PER_DAY and opt["action"] != "none":
            return False, "daily limit"
        req["status"] = "running"
        save_state(st)
        log_start = engine_log_size()
        try:
            ok, out = execute_action(opt["action"], opt["target"] or None)
        except BaseException:
            st = load_state()
            for q in st.get("problems", []):
                if q.get("ai", {}).get("request_id") == request_id:
                    q["ai"]["status"] = "failed"
                    q["ai"]["chosen"] = int(n)
            save_state(st)
            raise
        history("repair", problem=p["id"], title=p["title"], args=p.get("args", []), action=opt["action"], target=opt["target"],
                source="ai", model="LuxAI Flash", ok=ok, output=redact(out[-600:]) if out else "",
                changes=engine_changes_since(log_start))
        st = load_state()
        for q in st.get("problems", []):
            if q.get("ai", {}).get("request_id") == request_id:
                q["ai"]["status"] = "done" if ok else "failed"
                q["ai"]["chosen"] = int(n)
        save_state(st)
        if ok and opt["action"] != "none":
            if not _still_present(p) or opt["action"] in ("retry_new_kernel", "use_previous_kernel"):
                add_event("repaired", title=p["title"], args=p.get("args", []), ai=True)
        safe_check()
        return ok, out
    return False, "unknown request"
