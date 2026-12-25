#!/usr/bin/env python3
"""Horni lista na Waylandu (files/lsl/luxos-bar.lsl) proti beznemu labwc headless (pixman) z harnessu WP-1.

    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u XAUTHORITY DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \\
      systemd-run --user --scope -p TasksMax=300 -- timeout 900 \\
      python3 -m unittest packages/luxos-desktop/tests/test_luxos_bar_wl.py -v

Kazdy test ma vlastni relaci `scripts/wl-test/wlt start` (soukrome XDG_RUNTIME_DIR, HOME, XDG_CONFIG_HOME).
Lista bezi s LUXOS_BAR_TRACE=1 (udalosti na stdout) a zastavenymi hodinami (LUXOS_BAR_NOW). Sluzby D-Bus
(NetworkManager, UPower, locale1, historie oznameni, polozka oznamovaci oblasti) jsou nahradni na soukromych
sbernicich (fake_bar_services.py), skutecna sbernice ani obrazovka se nepouziva.

Snimky: tests/wl-bar-goldens/*.png, porovnani s toleranci (pismo a ikony z hostitele). Novy vzor:
LUXOS_BAR_UPDATE_GOLDENS=1. Sysroot s labwc/grim: WLT_SYSROOT (vychozi out/wl-test/sysroot, fetch-sysroot.sh).
"""
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import zlib

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
REPO = PKG.parent.parent
WLT = REPO / "scripts/wl-test/wlt"
LSLC = os.environ.get("LUXOS_LSLC") or shutil.which("lslc")
GOLDENS = HERE / "wl-bar-goldens"
UPDATE = os.environ.get("LUXOS_BAR_UPDATE_GOLDENS") == "1"
NOW = "2026-11-20 09:41"
BAR = 28
SOUND_X = 1178
SYSROOT = Path(os.environ.get("WLT_SYSROOT") or Path(os.environ.get("WLT_OUT") or REPO / "out/wl-test") / "sysroot")
HAVE_LABWC = (SYSROOT / "usr/bin/labwc").exists() or shutil.which("labwc")
TOOLS = all(shutil.which(t) for t in ("make", "gcc", "wayland-scanner", "pkg-config"))


# ---- obrazky -----------------------------------------------------------------------------------------

def png_write(path, width, height, rgb):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    rows = b"".join(b"\0" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def png_read(path):
    """8bit RGB/RGBA bez prokladani (vzory zapisuje png_write) -> (sirka, vyska, RGB)."""
    data = Path(path).read_bytes()
    pos, idat = 8, b""
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    bpp = 4 if ctype == 6 else 3
    raw = zlib.decompress(idat)
    stride = width * bpp
    out, prev = bytearray(), bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        out += line if bpp == 3 else bytes(v for i, v in enumerate(line) if i % 4 != 3)
    return width, height, bytes(out)


def ppm_read(path):
    data = Path(path).read_bytes()
    magic, size, depth, pixels = data.split(b"\n", 3)
    width, height = map(int, size.split())
    return width, height, pixels


def crop(image, x, y, w, h):
    width, _, pixels = image
    return w, h, b"".join(pixels[((y + r) * width + x) * 3:((y + r) * width + x + w) * 3] for r in range(h))


def pixel(image, x, y):
    width, _, pixels = image
    return pixels[(y * width + x) * 3:(y * width + x) * 3 + 3].hex()


def gradient(width, height, top, bottom):
    rows = []
    for y in range(height):
        t = y / max(1, height - 1)
        c = bytes(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        rows.append(c * width)
    return b"".join(rows)


def white_contrast(v):
    """Kontrast bileho pisma na sede tapete v (0-255) podle WCAG (luxos-bar.lsl decide_look)."""
    c = v / 255
    lin = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 1.05 / (lin + 0.05)


# ---- relace ---------------------------------------------------------------------------------------------

class Bar:
    """Bezici lista: radky stdout s casem prijeti."""

    def __init__(self, proc):
        self.proc = proc
        self.lines = []
        self.cond = threading.Condition()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for raw in self.proc.stdout:
            with self.cond:
                self.lines.append(raw.decode(errors="replace").rstrip("\n"))
                self.cond.notify_all()
        with self.cond:
            self.cond.notify_all()

    def wait(self, pattern, timeout=10, start=0):
        """Prvni radek od indexu start odpovidajici regularnimu vyrazu -> (index, match)."""
        rx = re.compile(pattern)
        deadline = time.monotonic() + timeout
        with self.cond:
            while True:
                for i in range(start, len(self.lines)):
                    m = rx.search(self.lines[i])
                    if m:
                        return i, m
                left = deadline - time.monotonic()
                if left <= 0 or (self.proc.poll() is not None and not self.lines[start:]):
                    raise AssertionError(f"{pattern!r} se neobjevilo:\n" + "\n".join(self.lines[-40:]))
                self.cond.wait(min(left, 0.2))

    def mark(self):
        with self.cond:
            return len(self.lines)


@unittest.skipUnless(LSLC and HAVE_LABWC and TOOLS and WLT.exists(), "chybi lslc, labwc (WLT_SYSROOT) nebo nastroje sestaveni")
class WaylandBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(os.environ.get("WLT_OUT") or REPO / "out/wl-test")
        base.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="luxos-bar-wl-", dir=base))
        r = subprocess.run(["make", "-s", "-C", str(PKG / "files/src/luxos-wl"), f"OUT={cls.tmp}"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("libluxos-wl: " + r.stdout + r.stderr)
        cls.lib = cls.tmp / "libluxos-wl.so.0"
        src = cls.tmp / "lsl"
        src.mkdir()
        for f in (PKG / "files/lsl").glob("*.lsl"):
            shutil.copy(f, src)
        shutil.copy(HERE / "lsl/luxos-wl-window.lsl", src)
        for name in ("luxos-bar", "luxos-wl-window"):
            r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", str(src), str(src / f"{name}.lsl"),
                                str(cls.tmp / name)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"{name}: " + r.stdout + r.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self.procs = []
        self.session = None

    def tearDown(self):
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            if p.stdout:
                p.stdout.close()
            if p.stdin:
                p.stdin.close()
        if self.session:
            subprocess.run([str(WLT), "stop", str(self.session)], capture_output=True)
            shutil.rmtree(self.session, True)

    # ---- pomucky ----

    def wlt(self, *args, check=True):
        r = subprocess.run([str(WLT), *args], capture_output=True, text=True, timeout=120)
        if check and r.returncode != 0:
            self.fail(f"wlt {args[0]}: " + r.stdout + r.stderr)
        return r.stdout

    def start(self, outputs=1, dark=False, wallpaper="light", size="1280x800"):
        # kratky nazev: cesta soketu Waylandu ma nejvys 108 znaku
        name = f"b{os.getpid()}-{sorted(n for n in dir(self) if n.startswith('test_')).index(self._testMethodName)}"
        size_args = ["--size", size] if size else []
        self.session = Path(self.wlt("start", "--mode", "headless", "--outputs", str(outputs), *size_args,
                                     "--timeout", "900", "--name", name).strip())
        env = {}
        for line in self.wlt("env", str(self.session)).splitlines():
            key, _, value = line.removeprefix("export ").partition("=")
            env[key] = value
        # GTK hostitele, ne knihovny sysrootu kompozitoru
        env.pop("LD_LIBRARY_PATH", None)
        env.update(GDK_BACKEND="wayland", NO_AT_BRIDGE="1", LUXOS_WL_LIB=str(self.lib), LUXOS_BAR_TRACE="1",
                   LUXOS_BAR_NOW=NOW, GTK_A11Y="none")
        self.env = env
        conf = self.session / "config"
        (conf / "luxos").mkdir(parents=True, exist_ok=True)
        (conf / "gtk-3.0").mkdir(parents=True, exist_ok=True)
        theme = "WhiteSur" if Path("/usr/share/icons/WhiteSur").exists() else "Adwaita"
        (conf / "gtk-3.0/settings.ini").write_text(f"[Settings]\ngtk-icon-theme-name={theme}\ngtk-font-name=Inter 10\n"
                                                   "gtk-enable-animations=false\n")
        self.set_look(dark, wallpaper)
        return self.session

    def wallpaper(self, kind):
        path = self.session / f"wall-{kind}.png"
        if kind == "light":
            png_write(path, 320, 200, gradient(320, 200, (246, 241, 232), (226, 232, 246)))
        elif kind == "dark":
            png_write(path, 320, 200, gradient(320, 200, (24, 30, 62), (46, 28, 60)))
        else:
            v = int(kind.removeprefix("gray"))
            png_write(path, 64, 40, bytes([v, v, v]) * (64 * 40))
        return path

    def set_look(self, dark, wallpaper):
        conf = self.session / "config/luxos"
        (conf / "appearance").write_text("dark\n" if dark else "light\n")
        tmp = conf / "appearance.conf.new"
        tmp.write_text(f"WALLPAPER={self.wallpaper(wallpaper)}\n")
        tmp.rename(conf / "appearance.conf")

    def bar(self, env=None):
        p = subprocess.Popen([str(self.tmp / "luxos-bar")], env=env or self.env, stdout=subprocess.PIPE)
        self.procs.append(p)
        bar = Bar(p)
        bar.wait(r"^ready$")
        return bar

    def spawn(self, *cmd, env=None):
        p = subprocess.Popen(list(cmd), env=env or self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def client(self, app_id, title, size="300x200", color="3a6ea5"):
        client = Path(os.environ.get("WLT_OUT") or REPO / "out/wl-test") / "bin/wlt-client"
        return self.spawn(str(client), "--app-id", app_id, "--title", title, "--size", size, "--color", color)

    def input(self, *cmds):
        self.wlt("input", str(self.session), *cmds)

    def shot(self):
        path = self.session / "shot.ppm"
        self.wlt("shot", str(self.session), str(path))
        return ppm_read(path)

    def compare_golden(self, name, image):
        golden = GOLDENS / f"{name}.png"
        out = self.session / f"{name}.png"
        png_write(out, *image)
        keep = Path(os.environ.get("LUXOS_BAR_SHOTS") or self.tmp.parent / "bar-shots")
        keep.mkdir(parents=True, exist_ok=True)
        shutil.copy(out, keep / f"{name}.png")
        if UPDATE or not golden.exists():
            GOLDENS.mkdir(exist_ok=True)
            shutil.copy(out, golden)
            if not UPDATE:
                self.skipTest(f"vzor {golden} vytvoren")
        want = png_read(golden)
        self.assertEqual(want[:2], image[:2], "jina velikost nez vzor")
        a, b = want[2], image[2]
        diff = [abs(a[i] - b[i]) for i in range(len(a))]
        bad = sum(1 for i in range(0, len(diff), 3) if max(diff[i:i + 3]) > 48) / (len(diff) // 3)
        mean = sum(diff) / len(diff)
        print(f"\n  {name}: prumerny rozdil {mean:.2f}, odlisne pixely {bad * 100:.2f} %")
        self.assertLess(mean, 4.0, f"snimek {out} se lisi od {golden}")
        self.assertLess(bad, 0.02, f"snimek {out} se lisi od {golden}")

    # ---- vzhled ----

    def golden_case(self, dark, wallpaper, ink, name):
        self.start(dark=dark, wallpaper=wallpaper)
        bar = self.bar()
        _, m = bar.wait(r"^look HEADLESS-1 ink=(\w+) scrim=(\d+)")
        self.assertEqual(m.group(1), ink)
        self.assertEqual(m.group(2), "0")
        bar.wait(r"^drawn HEADLESS-1 1280x28")
        time.sleep(0.5)
        image = self.shot()
        self.assertEqual(image[:2], (1280, 800))
        self.compare_golden(name, crop(image, 0, 0, 1280, BAR))
        # pod listou nic (zadna plocha zavoje, okno listy presne 28 px)
        self.assertEqual(pixel(image, 640, BAR + 2), "000000")

    def test_no_internet_icon_waits_for_rechecks(self):
        # po probuzeni hlasi NetworkManager chvili "bez internetu" (dalsi kontrola az za desitky sekund): lista si
        # o kontrolu rika sama a "!" ukaze, az kdyz internet nejde NET_GRACE s
        self.start()
        addrs = self.private_buses()
        fake = subprocess.Popen(["python3", "-I", str(HERE / "fake_bar_services.py"), addrs["system"], addrs["session"]],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.procs.append(fake)
        services = Bar(fake)
        services.wait(r"^ready$")
        bar = self.bar(dict(self.env, DBUS_SYSTEM_BUS_ADDRESS=addrs["system"], DBUS_SESSION_BUS_ADDRESS=addrs["session"],
                            LUXOS_BAR_NET_GRACE="5"))
        bar.wait(r"^status network network-wireless-signal-excellent-symbolic$")

        def send(line):
            fake.stdin.write(line.encode() + b"\n")
            fake.stdin.flush()
        warning = r"^status network luxos-network-no-internet-symbolic$"
        # kratky vypadek: zadny "!", ale lista o kontrolu pozadala
        mark = bar.mark()
        send("connectivity 3")
        services.wait(r"^check-connectivity$", timeout=4)
        send("connectivity 4")
        time.sleep(6)
        self.assertFalse([x for x in bar.lines[mark:] if re.search(warning, x)], "! during a short outage")
        # internet opravdu nejde: "!" az po cekani, po navratu hned pryc
        mark = bar.mark()
        started = time.monotonic()
        send("connectivity 3")
        bar.wait(warning, start=mark, timeout=12)
        self.assertGreater(time.monotonic() - started, 4)
        mark = bar.mark()
        send("connectivity 4")
        bar.wait(r"^status network network-wireless-signal-excellent-symbolic$", start=mark, timeout=3)
        # prihlaseni do site (portal) bez cekani
        mark = bar.mark()
        send("connectivity 2")
        bar.wait(warning, start=mark, timeout=3)

    def test_exits_after_update_replaced_binary(self):
        # aktualizace baliku nahradi /usr/bin/luxos-bar (/proc/self/exe "(deleted)"): lista skonci a systemd
        # spusti novou verzi; dokud soubor existuje, bezi dal
        self.start()
        exe = self.session / "luxos-bar"
        shutil.copy(self.tmp / "luxos-bar", exe)
        p = subprocess.Popen([str(exe)], env={**self.env, "LUXOS_BAR_UPDATE_CHECK": "1"}, stdout=subprocess.PIPE)
        self.procs.append(p)
        bar = Bar(p)
        bar.wait(r"^ready$")
        time.sleep(3)
        self.assertIsNone(p.poll(), "beze zmeny programu lista bezi")
        exe.unlink()
        bar.wait(r"^new version installed, restarting$", timeout=8)
        self.assertEqual(p.wait(timeout=10), 0)

    def test_golden_light(self):
        self.golden_case(False, "light", "dark", "bar-light")

    def test_golden_dark(self):
        self.golden_case(True, "dark", "white", "bar-dark")

    def test_ink_hysteresis_and_live_reload(self):
        # seda tapeta s kontrastem bileho pisma mezi prahy (2,0 tmave / 2,3 zpet bile)
        middle = next(v for v in range(150, 256) if 2.05 < white_contrast(v) < 2.25)
        self.start(wallpaper="light")
        bar = self.bar()
        bar.wait(r"^look HEADLESS-1 ink=dark scrim=0")
        steps = [(f"gray{middle}", "dark"), ("dark", "white"), (f"gray{middle}", "white"), ("light", "dark")]
        for wall, ink in steps:
            mark = bar.mark()
            self.set_look(False, wall)
            if wall == f"gray{middle}":
                # stejne pismo jako dosud: zadna zmena (hystereze); lista jen znovu nacte tapetu
                time.sleep(1.0)
                changes = [l for l in bar.lines[mark:] if l.startswith("look ")]
                self.assertTrue(all(f"ink={ink}" in l for l in changes), changes)
            else:
                bar.wait(rf"^look HEADLESS-1 ink={ink}", start=mark)
        # tmavy rezim: vzdy bile pismo, na svetle tapete zavoj
        mark = bar.mark()
        self.set_look(True, "gray250")
        _, m = bar.wait(r"^look HEADLESS-1 ink=white scrim=(\d+)", start=mark)
        self.assertGreater(int(m.group(1)), 50)

    # ---- okna ----

    def test_app_name_follows_activation(self):
        self.start()
        apps = self.session / "home/.local/share/applications"
        apps.mkdir(parents=True)
        (apps / "org.example.Foo.desktop").write_text("[Desktop Entry]\nType=Application\nName=Foo Example\n"
                                                      "Name[cs]=Foo priklad\nExec=foo\n[Desktop Action x]\nName=Other\n")
        bar = self.bar()
        bar.wait(r"^app Desktop$")
        self.client("luxos-terminal", "One", "400x300")
        bar.wait(r"^app Terminal$")
        mark = bar.mark()
        # sirsi a nizsi nez prvni okno: po zvednuti prvniho z nej vlevo a vpravo vycniva
        self.client("org.example.Foo", "Two", "600x100", "20a040")
        bar.wait(r"^app Foo Example$", start=mark)
        # klik do prvniho okna (vetsi, presahuje druhe) ho aktivuje
        mark = bar.mark()
        self.input("move 450 300", "click")
        bar.wait(r"^app Terminal$", start=mark)
        mark = bar.mark()
        self.input("move 360 400", "click")
        bar.wait(r"^app Foo Example$", start=mark)
        # bez .desktop titulek okna, nikdy syrovy app_id programu; koren Xwayland ze sandboxu ani ten ne
        mark = bar.mark()
        self.client("luxos-displays-settings", "Monitory", "300x200", "a04020")
        bar.wait(r"^app Monitory$", start=mark)
        mark = bar.mark()
        self.client("org.example.NoDesktop", "Xwayland on :0", "300x200", "4020a0")
        bar.wait(r"^app Desktop$", start=mark)
        self.assertFalse([line for line in bar.lines if re.match(r"^app (luxos-displays-settings|org\.example|Xwayland)", line)])
        # zadne aktivni okno: Plocha (posledni okno bez .desktop uz Plochu ukazuje, takze novy radek prijit
        # nemusi - plati posledni hlaseni, az vsechna okna skonci)
        for p in self.procs[1:]:
            p.terminate()
        for p in self.procs[1:]:
            p.wait(10)
        time.sleep(1.0)
        with bar.cond:
            apps = [line for line in bar.lines if line.startswith("app ")]
        self.assertEqual(apps[-1], "app Desktop", apps)

    def test_exclusive_zone_under_maximized_window(self):
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        win = subprocess.Popen([str(self.tmp / "luxos-wl-window"), "luxos.test.max", "Max", "#0000ff", "--maximize"],
                               env=self.env, stdout=subprocess.PIPE)
        self.procs.append(win)
        Bar(win).wait(r"^shown$")
        time.sleep(0.5)
        image = self.shot()
        column = [pixel(image, 640, y) for y in range(200)]
        first_blue = column.index("0000ff")
        # lista zustava nahore, okno (titulek labwc, pak obsah) zacina az pod vyhradnou zonou
        self.assertNotIn("0000ff", column[:BAR])
        self.assertGreater(first_blue, BAR)
        self.assertLess(first_blue, BAR + 60)
        self.assertEqual(pixel(image, 640, 799), "0000ff")

    def test_two_outputs_and_unplug(self):
        self.start(outputs=2, size=None)
        bar = self.bar()
        bar.wait(r"^bar added HEADLESS-1 1280x720")
        bar.wait(r"^bar added HEADLESS-2 1280x720")
        bar.wait(r"^drawn HEADLESS-2")
        time.sleep(0.5)
        image = self.shot()
        self.assertEqual(image[:2], (2560, 720))
        # na obou vystupech lista (sklo, ne cerne pozadi), pod ni cerno
        for x in (20, 1280 + 20, 640, 1280 + 640):
            self.assertNotEqual(pixel(image, x, 16), "000000")
            self.assertEqual(pixel(image, x, BAR + 2), "000000")
        mark = bar.mark()
        self.wlt("run", str(self.session), "wlr-randr", "--output", "HEADLESS-2", "--off")
        bar.wait(r"^bar removed HEADLESS-2", start=mark)
        time.sleep(0.5)
        self.assertIsNone(bar.proc.poll(), "lista po odpojeni vystupu skoncila")
        self.assertEqual(sum(1 for l in bar.lines if l.startswith("bar added")) -
                         sum(1 for l in bar.lines if l.startswith("bar removed")), 1)
        # Opetovne zapnuti nejde overit: labwc 0.20.3/wlroots 0.20.2 pak spadne na assert v head_send_state
        # (wlr_output_management_v1.c:777), kdyz nejaky klient drzi zwlr_output_manager (tady lista pres libluxos-wl);
        # bez takoveho klienta zapnuti projde. Headless vystup nema seznam rezimu. Hlaseno pro WP-2.

    # ---- vyskakovaci okna ----

    def test_popup_open_time_and_close(self):
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        # Oznameni vpravo, hodiny uprostred (otevrou Kalendar hubu, test_luxos_hub_wl)
        bell = "move 1262 14"
        # prvni otevreni stavi okno (studene), pak teple
        mark = bar.mark()
        self.input(bell, "click")
        _, m = bar.wait(r"^popup notifications shown event_ms=(-?\d+) handler_ms=(\d+)", start=mark)
        cold = int(m.group(1))
        time.sleep(0.3)
        image = self.shot()
        # okno ze skla pod zvonkem, pod vyhradnou zonou listy
        self.assertNotEqual(pixel(image, 1240, BAR + 30), "000000")
        self.assertEqual(pixel(image, 1150, BAR + 2), "000000")
        mark = bar.mark()
        self.input("key Escape")
        bar.wait(r"^popup notifications hidden", start=mark)
        warm = []
        for _ in range(8):
            mark = bar.mark()
            self.input(bell, "click")
            _, m = bar.wait(r"^popup notifications shown event_ms=(-?\d+) handler_ms=(\d+)", start=mark)
            warm.append(int(m.group(1)))
            mark = bar.mark()
            self.input(bell, "click")
            bar.wait(r"^popup notifications hidden", start=mark)
        warm.sort()
        print(f"\n  oznameni: studene {cold} ms, teple median {warm[len(warm) // 2]} ms, max {warm[-1]} ms (klik -> snimek)")
        self.assertTrue(all(v >= 0 for v in warm), "cas udalosti neni CLOCK_MONOTONIC")
        self.assertLessEqual(warm[len(warm) // 2], 120)
        self.assertLessEqual(warm[-1], 120)
        # klik mimo okno ho zavre (ztrata fokusu)
        mark = bar.mark()
        self.input(bell, "click")
        bar.wait(r"^popup notifications shown", start=mark)
        mark = bar.mark()
        self.input("move 640 600", "click")
        bar.wait(r"^popup notifications hidden", start=mark)
        time.sleep(0.3)
        self.assertEqual(pixel(self.shot(), 1240, BAR + 30), "000000")

    def test_clock_center_and_rounded_corners(self):
        # jako lista verze 1.0.5: hodiny uprostred a zaoblene spodni rohy; BAR_CLOCK=right a BAR_STYLE=classic vrati
        # hodiny vpravo a rovne rohy bez restartu
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        time.sleep(0.4)

        def ink(image, x0, x1):
            # tmave pismo listy na svetle tapete
            return sum(1 for x in range(x0, x1) for y in range(8, 20) if int(pixel(image, x, y)[:2], 16) < 110)

        image = self.shot()
        self.assertGreater(ink(image, 590, 690), 40, "hodiny uprostred")
        # roh: pod zaoblenim nic (cerny vystup bez tapety), kousek dal uz sklo listy
        self.assertEqual(pixel(image, 0, BAR - 1), "000000")
        self.assertEqual(pixel(image, 1279, BAR - 1), "000000")
        self.assertNotEqual(pixel(image, 12, BAR - 1), "000000")
        self.assertNotEqual(pixel(image, 0, 2), "000000")
        conf = self.session / "config/luxos/appearance.conf"
        tmp = conf.with_suffix(".new")
        tmp.write_text(conf.read_text() + "BAR_CLOCK=right\nBAR_STYLE=classic\n")
        tmp.rename(conf)
        time.sleep(0.8)
        image = self.shot()
        self.assertLess(ink(image, 590, 690), 5, "hodiny vpravo")
        self.assertGreater(ink(image, 1180, 1276), 40, "hodiny vpravo")
        self.assertNotEqual(pixel(image, 0, BAR - 1), "000000")
        self.assertNotEqual(pixel(image, 1279, BAR - 1), "000000")

    def test_bar_at_bottom_and_popups_above(self):
        """BAR_POSITION=bottom (LuxOS Studio, styl Windows): lista se za behu presune dolu, horni rohy zaoblene,
        nabidka systemu se otevre nad listou; zpet nahoru bez restartu."""
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        conf = self.session / "config/luxos/appearance.conf"
        original = conf.read_text()
        mark = bar.mark()
        tmp = conf.with_suffix(".new")
        tmp.write_text(original + "BAR_POSITION=bottom\n")
        tmp.rename(conf)
        bar.wait(r"^bar added ", start=mark)
        bar.wait(r"^drawn ", start=mark)
        time.sleep(0.5)
        image = self.shot()
        bottom = 800 - BAR
        self.assertEqual(pixel(image, 640, 4), "000000", "nothing left at the top")
        self.assertNotEqual(pixel(image, 640, 799 - 4), "000000", "bar at the bottom")
        # zaoblene rohy nahore (u plochy), dole az k okraji
        self.assertEqual(pixel(image, 0, bottom), "000000")
        self.assertEqual(pixel(image, 1279, bottom), "000000")
        self.assertNotEqual(pixel(image, 0, 797), "000000")
        mark = bar.mark()
        self.input("move 14 %d" % (800 - 14), "click")
        bar.wait(r"^popup system shown", start=mark)
        time.sleep(0.3)
        image = self.shot()
        # nabidka ze skla nad listou, mezera nad vyhradnou zonou
        self.assertNotEqual(pixel(image, 60, bottom - 40), "000000")
        self.assertEqual(pixel(image, 60, bottom - 2), "000000")
        self.assertEqual(pixel(image, 60, 40), "000000", "the menu does not open at the top")
        mark = bar.mark()
        self.input("key Escape")
        bar.wait(r"^popup system hidden", start=mark)
        # zpet nahoru
        mark = bar.mark()
        tmp.write_text(original)
        tmp.rename(conf)
        bar.wait(r"^bar added ", start=mark)
        time.sleep(0.5)
        image = self.shot()
        self.assertNotEqual(pixel(image, 640, 4), "000000")
        self.assertEqual(pixel(image, 640, 799 - 4), "000000")

    def test_bar_height_setting_grows_bar_and_text(self):
        """BAR_HEIGHT: lista se za behu zvetsi i s vyhradnou zonou, ikony a pismo s ni; nabidka se otevre pod ni,
        neplatna hodnota = vychozi vyska."""
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn \S+ 1280x28")
        conf = self.session / "config/luxos/appearance.conf"
        original = conf.read_text()
        tmp = conf.with_suffix(".new")

        def ink(height):
            # svisly rozsah pisma hodin uprostred (bile pismo s kontrastem)
            image = self.shot()
            column = [max(int(pixel(image, x, y)[:2], 16) for x in range(590, 690)) for y in range(2, height - 2)]
            lit = [y for y, v in enumerate(column) if v > 230]
            return (lit[-1] - lit[0] + 1 if lit else 0), image

        def use(text, height):
            mark = bar.mark()
            tmp.write_text(original + text)
            tmp.rename(conf)
            bar.wait(r"^drawn \S+ 1280x%d" % height, start=mark)
            time.sleep(0.6)

        use("BAR_TEXT=white\nBAR_STYLE=classic\nBAR_HEIGHT=48\n", 48)
        big, image = ink(48)
        self.assertNotEqual(pixel(image, 300, 45), "000000", "bar reaches 48 px")
        self.assertEqual(pixel(image, 300, 50), "000000", "and not further")
        mark = bar.mark()
        self.input("move 18 24", "click")
        bar.wait(r"^popup system shown", start=mark)
        time.sleep(0.3)
        image = self.shot()
        self.assertEqual(pixel(image, 60, 50), "000000", "gap under the bar")
        self.assertNotEqual(pixel(image, 60, 48 + 40), "000000")
        mark = bar.mark()
        self.input("key Escape")
        bar.wait(r"^popup system hidden", start=mark)
        use("BAR_TEXT=white\nBAR_STYLE=classic\nBAR_HEIGHT=500\n", 28)
        small, image = ink(28)
        self.assertEqual(pixel(image, 300, 30), "000000")
        self.assertGreater(small, 5)
        self.assertGreater(big, small * 1.2, (big, small))

    def test_status_icons_grow_with_bar_height(self):
        """Status icons (notifications, network, sound, battery) grow with BAR_HEIGHT like search does.
        Regression: a new icon name reset the image to the small menu size."""
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn \S+ 1280x28")
        conf = self.session / "config/luxos/appearance.conf"
        original = conf.read_text()
        tmp = conf.with_suffix(".new")

        def icon_heights(height):
            # right side of the bar: search, control centre, bell (dark ink, the rounded corner excluded)
            time.sleep(1)
            image = self.shot()
            dark = [[y for y in range(1, height - 1) if int(pixel(image, x, y)[:2], 16) < 110] for x in range(1100, 1274)]
            groups = []
            for x, rows in enumerate(dark):
                if not rows:
                    continue
                if groups and x - groups[-1][0] <= 2:
                    groups[-1][0] = x
                    groups[-1][1] += rows
                else:
                    groups.append([x, list(rows)])
            return [max(rows) - min(rows) + 1 for _, rows in groups]

        def use(height):
            mark = bar.mark()
            tmp.write_text(original + f"BAR_HEIGHT={height}\n")
            tmp.rename(conf)
            bar.wait(r"^drawn \S+ 1280x%d" % height, start=mark)

        small = icon_heights(28)
        use(48)
        big = icon_heights(48)
        self.assertEqual(len(small), 3, small)
        self.assertEqual(len(big), 3, big)
        for name, a, b in zip(["search", "control centre", "notifications"], small, big):
            self.assertGreater(b, a * 1.3, (name, small, big))

    def test_windows_look_is_a_light_solid_bar(self):
        """Styl Windows nad vychozim uctem (BAR_COVER=clear, BAR_TEXT=white ze skel): ve svetlem rezimu bila, jen
        mirne pruhledna lista s tmavym pismem i nad tmavou tapetou, v tmavem rezimu tmava."""
        self.start(wallpaper="dark")
        bar = self.bar()
        bar.wait(r"^drawn ")
        conf = self.session / "config/luxos/appearance.conf"
        mark = bar.mark()
        tmp = conf.with_suffix(".new")
        tmp.write_text(conf.read_text() + "BAR_TEXT=white\nBAR_COVER=material\nBAR_POSITION=bottom\nBAR_STYLE=classic\n"
                       "BAR_OPACITY=90\nBAR_CLOCK=right\n")
        tmp.rename(conf)
        bar.wait(r"^look \S+ ink=dark material$", start=mark)
        bar.wait(r"^drawn ", start=mark)
        time.sleep(0.5)
        image = self.shot()
        color = pixel(image, 640, 800 - BAR // 2)
        self.assertGreater(min(int(color[i:i + 2], 16) for i in (0, 2, 4)), 215, color)
        mark = bar.mark()
        (conf.parent / "appearance").write_text("dark\n")
        bar.wait(r"^look \S+ ink=white material$", start=mark)
        time.sleep(0.5)
        color = pixel(self.shot(), 640, 800 - BAR // 2)
        self.assertLess(max(int(color[i:i + 2], 16) for i in (0, 2, 4)), 70, color)

    def test_tasks_list_and_start_button(self):
        """Styl Windows: BAR_SHOW_TASKS=1 = tlacitka otevrenych oken (klik na aktivni minimalizuje, jinak aktivuje),
        BAR_START=launchpad = logo jako Start (Launchpad), prave tlacitko na nem = nabidka systemu."""
        self.start()
        conf = self.session / "config/luxos/appearance.conf"
        conf.write_text(conf.read_text() + "BAR_SHOW_TASKS=1\nBAR_SHOW_APP=0\nBAR_START=launchpad\n")
        fake = self.session / "fakebin"
        fake.mkdir()
        started = self.session / "launchpad-started"
        (fake / "luxos-launchpad").write_text(f"#!/bin/sh\ntouch {started}\n")
        (fake / "luxos-launchpad").chmod(0o755)
        bar = self.bar(dict(self.env, PATH=f"{fake}:{self.env['PATH']}"))
        bar.wait(r"^drawn ")
        wins = {}
        for app, title, color in (("one", "First Window", "#ff0000"), ("two", "Second Window", "#00ff00")):
            p = subprocess.Popen([str(self.tmp / "luxos-wl-window"), f"luxos.test.{app}", title, color],
                                 env=self.env, stdout=subprocess.PIPE)
            self.procs.append(p)
            Bar(p).wait(r"^shown$")
            wins[app] = p
        _, m1 = bar.wait(r"^task at luxos\.test\.one (\d+) (\d+)")
        _, m2 = bar.wait(r"^task at luxos\.test\.two (\d+) (\d+)")
        x1, w1, x2, w2 = int(m1.group(1)), int(m1.group(2)), int(m2.group(1)), int(m2.group(2))
        self.assertLess(x1 + w1, x2 + 1, "windows in the order they were opened")
        self.assertGreater(w1, 60, "icon and title")
        time.sleep(0.4)
        self.shot()
        # druhe okno je aktivni: klik ho minimalizuje, dalsi klik ho vrati
        mark = bar.mark()
        self.input(f"move {x2 + w2 // 2} 14", "click")
        bar.wait(r"^task minimize luxos\.test\.two", start=mark)
        time.sleep(0.4)
        mark = bar.mark()
        self.input("click")
        bar.wait(r"^task activate luxos\.test\.two", start=mark)
        # neaktivni prvni okno: aktivovat
        mark = bar.mark()
        self.input(f"move {x1 + w1 // 2} 14", "click")
        bar.wait(r"^task activate luxos\.test\.one", start=mark)
        # Start: Launchpad; prave tlacitko: nabidka systemu
        mark = bar.mark()
        self.input("move 14 14", "click")
        bar.wait(r"^start launchpad", start=mark)
        for _ in range(50):
            if started.exists():
                break
            time.sleep(0.1)
        self.assertTrue(started.exists())
        mark = bar.mark()
        self.input("click right")
        bar.wait(r"^popup system shown", start=mark)
        # zavrene okno zmizi ze seznamu
        mark = bar.mark()
        wins["one"].terminate()
        wins["one"].wait(5)
        time.sleep(0.6)
        self.input(f"move {x1 + w1 // 2} 14", "key Escape")
        self.assertIsNone(bar.proc.poll())

    def test_clock_seconds_and_date_options(self):
        # prave tlacitko na hodinach / Nastaveni > Datum a cas: BAR_SECONDS=yes prida sekundy, BAR_DATE=no skryje
        # datum; lista je prekresli bez restartu (appearance.conf sleduje)
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        time.sleep(0.4)
        conf = self.session / "config/luxos/appearance.conf"
        base = conf.read_text()

        def width(extra):
            tmp = conf.with_suffix(".new")
            tmp.write_text(base + extra)
            tmp.rename(conf)
            time.sleep(0.9)
            image = self.shot()
            cols = [x for x in range(380, 900) if any(int(pixel(image, x, y)[:2], 16) < 110 for y in range(8, 20))]
            return (max(cols) - min(cols)) if cols else 0

        full = width("")
        no_date = width("BAR_DATE=no\n")
        seconds = width("BAR_DATE=no\nBAR_SECONDS=yes\n")
        self.assertGreater(full, 0)
        self.assertLess(no_date, full * 0.6, (full, no_date))
        self.assertGreater(seconds, no_date + 10, (no_date, seconds))

    def test_seconds_with_bar_rebuild(self):
        # vzhled Vykon -> LuxOS ve Studiu: BAR_COVER=clear a BAR_SECONDS=yes najednou - lista se postavi znovu
        # a hodiny se sekundami musi prijit hned (driv az s dalsim minutovym tikem)
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        conf = self.session / "config/luxos/appearance.conf"
        base = conf.read_text()
        mark = bar.mark()
        tmp = conf.with_suffix(".new")
        tmp.write_text(base + "BAR_COVER=clear\nBAR_DATE=no\nBAR_SECONDS=yes\n")
        tmp.rename(conf)
        bar.wait(r"^drawn HEADLESS-1 .* clear$", start=mark)
        bar.wait(r"^clock \d{1,2}:\d\d:\d\d", timeout=5, start=mark)

    def test_clear_cover_sharp_wallpaper_and_shade(self):
        # lista bez pozadi (BAR_COVER=clear, verze 1.1.1): ostra tapeta pod listou misto skla, bile pismo, ztmaveni
        # shora podle BAR_SHADE; prepnuti zpet na sklo bez restartu
        self.start()
        stripes = bytearray()
        for y in range(200):
            for x in range(320):
                stripes += bytes([255, 255, 255]) if (x // 4) % 2 else bytes([0, 0, 0])
        wall = self.session / "wall-stripes.png"
        png_write(wall, 320, 200, bytes(stripes))
        conf = self.session / "config/luxos/appearance.conf"

        def write(extra):
            tmp = conf.with_suffix(".new")
            tmp.write_text(f"WALLPAPER={wall}\n" + extra)
            tmp.rename(conf)

        write("BAR_COVER=clear\nBAR_SHADE=0\n")
        bar = self.bar()
        bar.wait(r"^look HEADLESS-1 ink=white clear shade=0$")
        bar.wait(r"^drawn HEADLESS-1 1280x28 clear$")
        time.sleep(0.5)
        image = self.shot()
        keep = Path(os.environ.get("LUXOS_BAR_SHOTS") or self.tmp.parent / "bar-shots")
        keep.mkdir(parents=True, exist_ok=True)
        png_write(keep / "bar-clear-shade0.png", *crop(image, 0, 0, 1280, BAR + 14))
        # pruhy tapety 4x zvetsene (16 px) ostre v prazdne casti listy: cerna a bila, ne seda rozmazaneho skla
        for x in (328, 344, 360, 376):
            self.assertEqual(pixel(image, x, 6), "000000" if (x // 16) % 2 == 0 else "ffffff", x)
        mark = bar.mark()
        write("BAR_COVER=clear\nBAR_SHADE=100\n")
        bar.wait(r"^look HEADLESS-1 ink=white clear shade=100$", start=mark)
        time.sleep(0.5)
        image = self.shot()
        png_write(keep / "bar-clear-shade100.png", *crop(image, 0, 0, 1280, BAR + 14))
        # bila: nahore 75 % cerne, k dolnimu okraji listy slabne
        top = int(pixel(image, 344, 4)[:2], 16)
        bottom = int(pixel(image, 344, BAR - 2)[:2], 16)
        self.assertLess(abs(top - 64), 6, top)
        self.assertGreater(bottom, top + 60, (top, bottom))
        # zpet na sklo: nova lista (s materialem), tapeta pod ni rozmazana
        mark = bar.mark()
        write("")
        bar.wait(r"^bar added HEADLESS-1", start=mark)
        bar.wait(r"^drawn HEADLESS-1 1280x28$", start=mark)
        time.sleep(0.5)
        image = self.shot()
        v = [int(pixel(image, x, 6)[:2], 16) for x in (328, 344)]
        self.assertLess(abs(v[0] - v[1]), 60, v)

    def test_account_row_opens_luxos_account(self):
        # radek s fotkou a jmenem v nabidce systemu otevre ucet LuxAI jako jmeno uzivatele v nabidce na X11
        self.start()
        fake = self.session / "fakebin"
        fake.mkdir()
        opened = self.session / "account-opened"
        (fake / "luxos-account").write_text(f"#!/bin/sh\necho \"$@\" > {opened}\n")
        (fake / "luxos-account").chmod(0o755)
        bar = self.bar(dict(self.env, PATH=f"{fake}:{self.env['PATH']}"))
        bar.wait(r"^drawn ")
        mark = bar.mark()
        self.input("move 14 14", "click")
        bar.wait(r"^popup system shown", start=mark)
        time.sleep(0.3)
        mark = bar.mark()
        # jmeno vpravo od fotky na prvnim radku karty (okraj 8, karta 6 px pod listou)
        self.input("move 120 66", "click")
        bar.wait(r"^popup system hidden", start=mark)
        for _ in range(50):
            if opened.exists():
                break
            time.sleep(0.1)
        self.assertTrue(opened.exists(), "luxos-account se nespustil")
        self.assertEqual(opened.read_text().strip(), "")

    def test_logo_opens_system_menu_and_signal_opens_wifi(self):
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        mark = bar.mark()
        self.input("move 14 14", "click")
        bar.wait(r"^popup system shown", start=mark)
        time.sleep(0.3)
        image = self.shot()
        # nabidka systemu ze skla vlevo pod logem, pod vyhradnou zonou listy
        self.assertNotEqual(pixel(image, 60, BAR + 40), "000000")
        self.assertEqual(pixel(image, 60, BAR + 2), "000000")
        mark = bar.mark()
        self.input("move 14 14", "click")
        bar.wait(r"^popup system hidden", start=mark)
        # SIGUSR1 (zbytek dlazdice Wi-Fi v Ovladacim centru): okno Wi-Fi; PID v $XDG_RUNTIME_DIR/luxos-bar.pid
        pid = int((Path(self.env["XDG_RUNTIME_DIR"]) / "luxos-bar.pid").read_text())
        self.assertEqual(pid, bar.proc.pid)
        mark = bar.mark()
        os.kill(pid, signal.SIGUSR1)
        bar.wait(r"^signal wifi$", start=mark)
        bar.wait(r"^popup wifi shown", start=mark)
        # SIGUSR2 (tlacitko napajeni v Ovladacim centru): nabidka LuxOS pod logem misto okna Wi-Fi
        mark = bar.mark()
        os.kill(pid, signal.SIGUSR2)
        bar.wait(r"^signal system$", start=mark)
        bar.wait(r"^popup system shown", start=mark)
        self.assertIsNone(bar.proc.poll())

    def test_scrolling_over_sound_shows_the_new_volume(self):
        self.start()
        tools = self.session / "fake-sound"
        tools.mkdir()
        # The volume never changes for the bar: the overlay must not wait for it
        (tools / "pactl").write_text(f"""#!/bin/sh
case $1 in
subscribe) exec sleep 60 ;;
get-sink-volume) echo "Volume: front-left: 26214 /  40% / -23.88 dB" ;;
get-sink-mute) echo "Mute: no" ;;
set-sink-volume) echo "$3" >>"{tools}/log" ;;
esac
""")
        (tools / "pactl").chmod(0o755)
        bar = self.bar(dict(self.env, PATH=f"{tools}:{self.env['PATH']}"))
        bar.wait(r"^status sound audio-volume-medium-symbolic")
        time.sleep(0.3)
        self.input(f"move {SOUND_X} 14", "scroll -1")
        bar.wait(r"^osd volume 45$")
        self.input("scroll -1")
        bar.wait(r"^osd volume 50$")
        mark = bar.mark()
        self.input("scroll 1")
        bar.wait(r"^osd volume 45$", start=mark)
        time.sleep(0.3)
        self.assertEqual((tools / "log").read_text().split(), ["45%", "50%", "45%"])

    # ---- stav systemu (soukrome sbernice) ----

    def private_buses(self):
        bus_dir = self.session / "dbus"
        bus_dir.mkdir()
        addrs = {}
        for name in ("system", "session"):
            p = subprocess.Popen(["dbus-daemon", "--session", f"--address=unix:path={bus_dir / name}", "--nofork",
                                  "--nopidfile"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.procs.append(p)
            addrs[name] = f"unix:path={bus_dir / name}"
        for name in ("system", "session"):
            for _ in range(100):
                if (bus_dir / name).exists():
                    break
                time.sleep(0.05)
        return addrs

    @unittest.skipUnless(shutil.which("dbus-daemon"), "chybi dbus-daemon")
    def test_wifi_popup_discards_old_scan_and_portal_after_resume(self):
        self.start()
        addrs = self.private_buses()
        fake = subprocess.Popen(["python3", "-I", str(HERE / "fake_bar_services.py"), addrs["system"], addrs["session"]],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.procs.append(fake)
        services = Bar(fake)
        services.wait(r"^ready$")
        tools = self.session / "fake-nm"
        tools.mkdir()
        (tools / "nets").write_text("*:Train Wi-Fi:85:--\n")
        nmcli = tools / "nmcli"
        nmcli.write_text('''#!/bin/sh
case "$*" in
  *"wifi list"*)
    data=$(cat "$FAKE_NM/nets")
    if mv "$FAKE_NM/delay" "$FAKE_NM/pending" 2>/dev/null; then
        while [ ! -e "$FAKE_NM/release" ]; do sleep .05; done
        printf '%s\\n' "$data"
        touch "$FAKE_NM/finished"
    else
        printf '%s\\n' "$data"
    fi ;;
  *"WIFI general") echo enabled ;;
  *"DEVICE,TYPE,STATE device") echo wlan0:wifi:connected ;;
  *"connectivity check"|*"CONNECTIVITY general") echo portal ;;
esac
''')
        nmcli.chmod(0o755)
        env = dict(self.env, DBUS_SYSTEM_BUS_ADDRESS=addrs["system"], DBUS_SESSION_BUS_ADDRESS=addrs["session"],
                   FAKE_NM=str(tools), PATH=f"{tools}:{self.env['PATH']}")

        def send(command):
            mark = services.mark()
            fake.stdin.write(command.encode() + b"\n")
            fake.stdin.flush()
            services.wait(r"^done " + command.split()[0] + "$", start=mark)

        bar = self.bar(env)
        bar.wait(r"^status network network-wireless-signal-excellent-symbolic$")
        send("connectivity 2")
        bar.wait(r"^status network luxos-network-no-internet-symbolic$")
        bar.proc.send_signal(signal.SIGUSR1)
        bar.wait(r"^wifi active Train Wi-Fi$")
        bar.wait(r"^wifi portal shown$")
        (tools / "delay").touch()
        try:
            deadline = time.monotonic() + 6
            while not (tools / "pending").exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue((tools / "pending").exists(), "an old Wi-Fi list request should still be running")
            mark = bar.mark()
            send("sleep true")
            bar.wait(r"^wifi portal hidden$", start=mark)
            (tools / "nets").write_text("*:Home Wi-Fi:75:WPA2\n")
            send("network 2 4")
            mark = bar.mark()
            send("sleep false")
            home, _ = bar.wait(r"^wifi active Home Wi-Fi$", start=mark, timeout=2)
        finally:
            (tools / "release").touch()
        deadline = time.monotonic() + 4
        while not (tools / "finished").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue((tools / "finished").exists())
        time.sleep(.45)
        self.assertFalse(any(line in ("wifi active Train Wi-Fi", "wifi portal shown", "popup wifi hidden")
                             for line in bar.lines[home:]))
        self.assertIsNone(bar.proc.poll())

    def test_wifi_refresh_shows_spinner_until_new_list(self):
        """Obnovit v okne Wi-Fi: misto tlacitka se toci kolecko, dokud nedorazi seznam po hledani."""
        self.start()
        tools = self.session / "fake-nm"
        tools.mkdir()
        nmcli = tools / "nmcli"
        nmcli.write_text('''#!/bin/sh
case "$*" in
  *"wifi rescan"*) echo x >> "$FAKE_NM/rescans"; sleep 1 ;;
  *"wifi list"*) echo "*:Home Wi-Fi:75:WPA2" ;;
  *"WIFI general") echo enabled ;;
  *"DEVICE,TYPE,STATE device") echo wlan0:wifi:connected ;;
esac
''')
        nmcli.chmod(0o755)
        env = dict(self.env, FAKE_NM=str(tools), PATH=f"{tools}:{self.env['PATH']}")
        bar = self.bar(env)
        bar.wait(r"^drawn ")
        mark = bar.mark()
        bar.proc.send_signal(signal.SIGUSR1)
        bar.wait(r"^popup wifi shown", start=mark)
        # otevreni okna hleda site samo: kolecko od zacatku hledani do seznamu po nem
        on, _ = bar.wait(r"^wifi scanning on$", start=mark)
        off, _ = bar.wait(r"^wifi scanning off$", start=on, timeout=6)
        self.assertTrue(any(line == "wifi active Home Wi-Fi" for line in bar.lines[on:off]))
        self.assertTrue((tools / "rescans").exists())
        self.assertIsNone(bar.proc.poll())

    def test_wired_switch_turns_the_cable_connection_off(self):
        """With a cable plugged in the network window has an Ethernet switch, without it only Wi-Fi."""
        self.start(size="800x600")
        tools = self.session / "fake-nm"
        tools.mkdir()
        (tools / "wired").write_text("unavailable")
        nmcli = tools / "nmcli"
        nmcli.write_text('''#!/bin/sh
case "$*" in
  "device disconnect "*) echo "$*" >> "$FAKE_NM/calls"; printf disconnected > "$FAKE_NM/wired" ;;
  *"WIFI general") echo disabled ;;
  *"DEVICE,TYPE,STATE device") echo "wlan0:wifi:unavailable"; echo "eth0:ethernet:$(cat "$FAKE_NM/wired")" ;;
esac
''')
        nmcli.chmod(0o755)
        bar = self.bar(dict(self.env, FAKE_NM=str(tools), PATH=f"{tools}:{self.env['PATH']}"))
        bar.wait(r"^drawn ")
        bar.proc.send_signal(signal.SIGUSR1)
        bar.wait(r"^wired  $")
        bar.wait(r"^popup wifi shown")
        self.input("key Escape", "key Escape")
        bar.wait(r"^popup wifi hidden")
        (tools / "wired").write_text("connected")
        mark = bar.mark()
        bar.proc.send_signal(signal.SIGUSR1)
        bar.wait(r"^wired eth0 connected$", start=mark)
        time.sleep(1)
        width, height, pixels = self.shot()
        blue = [(x, y) for y in range(40, height) for x in range(width // 2, width)
                if pixels[(y * width + x) * 3] < 90 and pixels[(y * width + x) * 3 + 2] > 200]
        self.assertTrue(blue, "the Ethernet switch should be on")
        x, y = blue[len(blue) // 2]
        self.input(f"move {x} {y}", "click")
        bar.wait(r"^wired eth0 disconnected$", start=mark)
        self.assertEqual((tools / "calls").read_text(), "device disconnect eth0\n")

    @unittest.skipUnless(shutil.which("dbus-daemon"), "chybi dbus-daemon")
    def test_status_items_from_dbus(self):
        # tmave sklo s bilym pismem: ikona oznamovaci oblasti se na snimku najde podle svetlych pixelu
        self.start(dark=True, wallpaper="dark")
        addrs = self.private_buses()
        fake = subprocess.Popen(["python3", "-I", str(HERE / "fake_bar_services.py"), addrs["system"], addrs["session"]],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=dict(os.environ, PYTHONUNBUFFERED="1"))
        self.procs.append(fake)
        services = Bar(fake)
        services.wait(r"^ready$")
        # vlajka rozlozeni jako panel xkb na X11 (vlastni adresar: snimek nezavisi na hostiteli)
        flags = self.session / "flags"
        flags.mkdir()
        (flags / "cz.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20" height="15">'
                                      '<rect width="20" height="15" fill="#d7141a"/><rect width="20" height="7.5" fill="#fff"/>'
                                      '<path d="M0 0L10 7.5L0 15Z" fill="#11457e"/></svg>')
        # Sporic baterie pri 20 %: falesny luxos-powersaver jen zapisuje, cim ho lista zavolala
        tools = self.session / "fake-saver"
        tools.mkdir()
        saver_log = tools / "log"
        for name in ("luxos-powersaver", "notify-send"):
            (tools / name).write_text(f'#!/bin/sh\necho "{name} $1" >> "{saver_log}"\n')
            (tools / name).chmod(0o755)
        saver_calls = lambda: [x for x in (saver_log.read_text() if saver_log.exists() else "").splitlines()  # noqa: E731
                               if x.startswith("luxos-powersaver")]
        auto = self.session / "config/luxos/powersaver-auto"
        env = dict(self.env, DBUS_SYSTEM_BUS_ADDRESS=addrs["system"], DBUS_SESSION_BUS_ADDRESS=addrs["session"],
                   LUXOS_XKB_FLAGS=str(flags), LUXOS_BAR_NET_GRACE="1", PATH=f"{tools}:{self.env['PATH']}")
        bar = self.bar(env)
        bar.wait(r"^status network network-wireless-signal-excellent-symbolic$")
        bar.wait(r"^status battery battery-level-80-symbolic 76 %$")
        bar.wait(r"^status keyboard CZ$")
        # rozlozeni: tucny kod bez ramecku jako luxos-xkb.c verze 1.1.1, vlajka jen s BAR_KEYBOARD=flag
        time.sleep(0.5)
        widths = [int(line.split()[3]) for line in bar.lines if line.startswith("badge keyboard ")]
        self.assertTrue(widths and abs(widths[-1] - 35) <= 6, "keyboard item widths %s" % widths)
        # klik na kod: hned dalsi rozlozeni (luxwm IPC, tady bez luxwm jen pozadavek), bez modreho zablesku
        x = [int(line.split()[2]) + int(line.split()[3]) // 2 for line in bar.lines if line.startswith("badge keyboard ")][-1]
        mark = bar.mark()
        self.input(f"move {x} 14", "click", "move 640 400")
        bar.wait(r"^layout next 1$", start=mark)
        for _ in range(4):
            image = self.shot()
            self.assertEqual([x2 for x2 in range(x - 14, x + 14) for y in (5, 14) if pixel(image, x2, y) == "3d7bff"], [],
                             "zablesk po prepnuti rozlozeni")
            time.sleep(0.15)
        self.assertFalse(any(line.startswith("layout menu") for line in bar.lines[mark:]), "klik neotevira nabidku")
        bar.wait(r"^status notifications notification-new-symbolic$")
        bar.wait(r"^tray watcher own=True$")
        bar.wait(r"^tray \S+ audio-volume-high-symbolic Active$")
        services.wait(r"^registered$")

        def send(line):
            fake.stdin.write(line.encode() + b"\n")
            fake.stdin.flush()
        # bez volby se Sporic sam nezapne; s volbou jednou pri 20 %, po pripojeni nabijecky se vypne
        for percent, code, on, want in ((19, 2, False, []), (18, 2, True, ["luxos-powersaver on"]),
                                        (17, 2, True, ["luxos-powersaver on"]),
                                        (17, 1, True, ["luxos-powersaver on", "luxos-powersaver off"]),
                                        (60, 2, True, ["luxos-powersaver on", "luxos-powersaver off"])):
            if on:
                auto.touch()
            send(f"battery {percent} {code}")
            time.sleep(0.6)
            self.assertEqual(saver_calls(), want, (percent, code))
        auto.unlink()
        mark = bar.mark()
        send("battery 15 1")
        bar.wait(r"^status battery battery-level-20-charging-symbolic 15 %$", start=mark)
        send("strength 30")
        bar.wait(r"^status network network-wireless-signal-ok-symbolic$", start=mark)
        send("connectivity 3")
        bar.wait(r"^status network luxos-network-no-internet-symbolic$", start=mark)
        time.sleep(0.5)
        image = self.shot()
        # prava cast listy: oznamovaci oblast, CZ, Wi-Fi, baterie, Hledani, Ovladaci centrum, zvonek, hodiny
        right = crop(image, 900, 0, 380, BAR)
        self.compare_golden("bar-status", right)
        blue = lambda img: [x for x in range(900, 1280) for y in range(6, 22) if pixel(img, x, y) == "11457e"]  # noqa: E731
        self.assertEqual(blue(image), [], "flag shown although BAR_KEYBOARD is not flag")
        # vlajka na prani: modry klin vlajky misto textu CZ
        mark = bar.mark()
        conf = self.session / "config/luxos/appearance.conf"
        tmp = conf.with_suffix(".new")
        tmp.write_text(conf.read_text() + "BAR_KEYBOARD=flag\n")
        tmp.rename(conf)
        bar.wait(r"^flag cz " + re.escape(str(flags / "cz.svg")) + "$", start=mark)
        time.sleep(0.5)
        self.assertGreater(len(blue(self.shot())), 10, "no flag in the bar")
        conf.write_text(conf.read_text().replace("BAR_KEYBOARD=flag\n", ""))
        time.sleep(0.5)
        # zvonek: historie oznameni; bubliny luxos-notify skryte, dokud je okno otevrene; zavreni = precteno
        mark = bar.mark()
        self.input("move 1262 14", "click")   # zvonek vpravo (hodiny uprostred)
        bar.wait(r"^popup notifications shown", start=mark)
        services.wait(r"^popups-hidden True$")
        time.sleep(0.4)
        self.compare_golden("popup-notifications", crop(self.shot(), 1280 - 340, BAR, 340, 260))
        self.input("key Escape")
        bar.wait(r"^popup notifications hidden", start=mark)
        services.wait(r"^popups-hidden False$")
        services.wait(r"^mark-all-read$")
        bar.wait(r"^status notifications notification-symbolic$", start=mark)
        # ikona oznamovaci oblasti = Activate polozky (nejlevejsi ikona vpravo)
        tray_x = self.find_tray_icon(image)
        self.input(f"move {tray_x} 16", "click")
        services.wait(r"^activate 0 0$")
        # ikona jen jako velka pixmapa (Teams posila 96 px): v liste ma velikost ostatnich ikon (driv obri)
        mark = bar.mark()
        send("pixmap 96")
        bar.wait(r"^tray \S+  Active$", start=mark)
        time.sleep(0.5)
        image = self.shot()
        red = [(x, y) for x in range(700, 1280) for y in range(0, 140)
               if (lambda v: v[0] > 200 and v[1] < 80 and v[2] < 80)(bytes.fromhex(pixel(image, x, y)))]
        self.assertTrue(red, "pixmapa v liste neni")
        xs, ys = [p[0] for p in red], [p[1] for p in red]
        self.assertLessEqual(max(xs) - min(xs) + 1, 18, "ikona z pixmapy sirsi nez ikona listy")
        self.assertLessEqual(max(ys) + 1, BAR, "ikona z pixmapy presahuje listu")
        self.assertNotIn("LSL callback error", "\n".join(bar.lines))

    def find_tray_icon(self, image):
        """Nejlevejsi svetly pixel ikony v prave casti listy (pismo listy je v tmavem skle bile)."""
        for x in range(900, 1280):
            for y in range(8, 24):
                if all(int(pixel(image, x, y)[i:i + 2], 16) > 200 for i in (0, 2, 4)):
                    return x + 8
        self.fail("ikona oznamovaci oblasti nenalezena")

    # ---- pamet a probouzeni ----

    def test_idle_memory_and_wakeups(self):
        seconds = int(os.environ.get("LUXOS_BAR_IDLE_SECONDS", "60"))
        self.start()
        bar = self.bar()
        bar.wait(r"^drawn ")
        time.sleep(3)
        pid = bar.proc.pid

        def switches():
            """Prepnuti kontextu po vlaknech (vlakno, ktere mezitim skonci, by soucet snizilo)."""
            counts = {}
            for task in Path(f"/proc/{pid}/task").iterdir():
                counts[task.name] = sum(int(line.split()[1]) for line in (task / "status").read_text().splitlines()
                                        if line.startswith(("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")))
            return counts

        def rollup():
            fields = {}
            for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]:
                key, value = line.split(":")
                fields[key] = int(value.split()[0])
            return fields
        before = switches()
        cpu_before = sum(map(int, Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13]))
        time.sleep(seconds)
        after = switches()
        wakeups = sum(max(0, n - before.get(tid, 0)) for tid, n in after.items())
        cpu = sum(map(int, Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13])) - cpu_before
        mem = rollup()
        threads = len(list(Path(f"/proc/{pid}/task").iterdir()))
        print(f"\n  necinna lista: PSS {mem['Pss'] / 1024:.1f} MB, RSS {mem['Rss'] / 1024:.1f} MB, privatni "
              f"{(mem['Private_Clean'] + mem['Private_Dirty']) / 1024:.1f} MB, vlaken {threads}; za {seconds} s "
              f"{wakeups} probuzeni ({wakeups / seconds:.2f}/s), CPU {cpu} tiku")
        self.assertLess(mem["Pss"], 40 * 1024)
        # jediny casovac jsou hodiny (1x za minutu); GDK/GLib vlakna obcas, ale ne trvale
        self.assertLess(wakeups / seconds, 1.0)
        self.assertLessEqual(cpu, max(2, seconds // 30))

    # ---- systemd ----

    def unit_text(self):
        return (PKG / "files/systemd-user/luxos-bar.service").read_text()

    @unittest.skipUnless(shutil.which("systemd-analyze"), "chybi systemd-analyze")
    def test_unit_file_lint(self):
        unit = self.tmp / "luxos-bar.service"
        unit.write_text(self.unit_text().replace("/usr/bin/luxos-bar", str(self.tmp / "luxos-bar")))
        r = subprocess.run(["systemd-analyze", "--user", "verify", str(unit)], capture_output=True, text=True)
        problems = [l for l in (r.stdout + r.stderr).splitlines() if "luxos-bar" in l]
        self.assertEqual(problems, [], r.stdout + r.stderr)
        self.assertIn("Restart=always", self.unit_text())
        self.assertIn("RestartPreventExitStatus=2", self.unit_text())

    @unittest.skipUnless(shutil.which("systemd-run") and os.environ.get("XDG_RUNTIME_DIR"), "chybi uzivatelsky systemd")
    def test_crash_restart_keeps_exclusive_zone(self):
        """Prechodna sluzba se stejnymi Restart*/StartLimit* jako luxos-bar.service, v headless relaci testu."""
        props = []
        for line in self.unit_text().splitlines():
            if re.match(r"^(Restart|RestartSec|RestartPreventExitStatus|StartLimitIntervalSec|StartLimitBurst|Type)=", line):
                props += ["-p", line]
        self.start()
        win = subprocess.Popen([str(self.tmp / "luxos-wl-window"), "luxos.test.max", "Max", "#0000ff", "--maximize"],
                               env=self.env, stdout=subprocess.PIPE)
        self.procs.append(win)
        Bar(win).wait(r"^shown$")
        log = self.session / "bar-unit.log"
        unit = f"luxos-bar-test-{os.getpid()}"
        envs = []
        for k, v in self.env.items():
            envs += ["-E", f"{k}={v}"]
        subprocess.run(["systemd-run", "--user", "--quiet", f"--unit={unit}", "-p", "TasksMax=300", "-p", "RuntimeMaxSec=300",
                        "-p", f"StandardOutput=append:{log}", "-p", "StandardError=journal", *props, *envs, "--",
                        str(self.tmp / "luxos-bar")], check=True)
        try:
            def main_pid():
                out = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit],
                                     capture_output=True, text=True).stdout.strip()
                return int(out or 0)

            def wait_ready(count, timeout=10):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if log.exists() and log.read_text().splitlines().count("ready") >= count:
                        return time.monotonic()
                    time.sleep(0.01)
                self.fail("lista se nespustila: " + (log.read_text() if log.exists() else ""))
            wait_ready(1)
            time.sleep(0.5)
            self.assertNotIn("0000ff", [pixel(self.shot(), 640, y) for y in range(BAR)])
            pid = main_pid()
            killed = time.monotonic()
            os.kill(pid, signal.SIGKILL)
            # pada: okno se roztahne nahoru; po restartu je vyhradna zona zpet
            ready = wait_ready(2)
            restart = ready - killed
            self.assertNotEqual(main_pid(), pid)
            time.sleep(0.5)
            image = self.shot()
            column = [pixel(image, 640, y) for y in range(200)]
            print(f"\n  restart po SIGKILL: {restart * 1000:.0f} ms do 'ready'")
            self.assertLess(restart, 1.0)
            self.assertNotIn("0000ff", column[:BAR])
            self.assertGreater(column.index("0000ff"), BAR)
        finally:
            subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
            subprocess.run(["systemctl", "--user", "reset-failed", unit], capture_output=True)


if __name__ == "__main__":
    unittest.main()
