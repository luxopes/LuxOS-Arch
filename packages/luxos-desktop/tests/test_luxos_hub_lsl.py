"""Testy luxos-hub v LSL (files/lsl/luxos-hub.lsl): okna Ovladaciho centra a Kalendare na signaly,
"!" pro sit bez internetu, upozorneni earlyoom, Trezor, neuspavani pri prehravani, agent BlueZ,
LuxOS Care, Ovladace a upozorneni na zmenu casu. Vse na soukrome sbernici D-Bus (Gio.TestDBus slouzi jako session i system bus)
s falesnymi sluzbami a falesnymi programy v PATH; okna pod Xvfb.

Spusteni: env -u DISPLAY xvfb-run -a python3 -m unittest packages/luxos-desktop/tests/test_luxos_hub_lsl.py -v
LUXOS_LSLC: prekladac lslc (LSL >= 0.10.6, jinak se testy preskoci). Nikdy ne na skutecne obrazovce.
"""
# LuxOS: testy GUI nikdy na skutecne obrazovce a v relaci uzivatele (scripts/luxos_testguard.py)
import os as _tg_os, sys as _tg_sys  # noqa: E401
_tg_d = _tg_os.path.dirname(_tg_os.path.abspath(__file__))
while _tg_d != "/" and not _tg_os.path.exists(_tg_os.path.join(_tg_d, "scripts", "luxos_testguard.py")):
    _tg_d = _tg_os.path.dirname(_tg_d)
if _tg_d != "/":
    _tg_sys.path.insert(0, _tg_os.path.join(_tg_d, "scripts"))
    import luxos_testguard  # noqa: E402,F401
else:
    _tg_os.environ.pop("DISPLAY", None)
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LSL = os.path.join(HERE, "..", "files", "lsl")
I18N_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "luxos-i18n", "files"))
TMP = tempfile.mkdtemp(prefix="luxos-lslhub-")   # bez "luxos-hub" v ceste: podle ni se pozna bezici hub
LSLC = os.environ.get("LUXOS_LSLC") or shutil.which("lslc")
sys.path.insert(0, HERE)
sys.path.insert(0, I18N_DIR)

import gi  # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from test_luxos_awake import PLAYER_XML, FakePlayer, FakeXfconf, ServiceThread  # noqa: E402,F401


def translation(key):
    with open(os.path.join(I18N_DIR, "cs.tsv"), encoding="utf-8") as f:
        for line in f:
            k, _, v = line.rstrip("\n").partition("\t")
            if k == key:
                return v
    raise KeyError(key)


def build():
    """Prelozi luxos-hub (a jeho dve jmena) z files/lsl; None bez vhodneho prekladace."""
    if not LSLC or not os.environ.get("DISPLAY"):
        return None
    src = os.path.join(TMP, "src")
    os.makedirs(src, exist_ok=True)
    for f in glob.glob(os.path.join(LSL, "*.lsl")):
        shutil.copy(f, src)
    out = os.path.join(TMP, "bin")
    os.makedirs(out, exist_ok=True)
    r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", src, os.path.join(src, "luxos-hub.lsl"), os.path.join(out, "luxos-hub")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return None
    for name in ("luxos-control-center", "luxos-calendar"):
        os.symlink("luxos-hub", os.path.join(out, name))
    # maly klient Snimku obrazovky (pozadavky na hub pres socket)
    r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", src, os.path.join(src, "luxos-screenshot.lsl"), os.path.join(out, "luxos-screenshot")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return None
    # maly klient Emoji a symbolu (pozadavky na hub pres socket)
    r = subprocess.run([LSLC, "--target", "linux-x86_64-gnu", "--system-bindings", src, os.path.join(src, "luxos-emoji.lsl"), os.path.join(out, "luxos-emoji")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return None
    return out


BIN = build()
DISPLAY = os.environ.get("DISPLAY")
# Snimek cele (virtualni) obrazovky pro LUXOS_TEST_SHOTS
SHOT = ("import sys, gi\ngi.require_version('Gdk', '3.0')\nfrom gi.repository import Gdk\n"
        "r = Gdk.get_default_root_window()\n"
        "Gdk.pixbuf_get_from_window(r, 0, 0, r.get_width(), r.get_height()).savev(sys.argv[1], 'png', [], [])\n")

# Okno v roli hry: prikazy na stdin
GAME = r"""
import sys, gi
gi.require_version('Gdk', '3.0')
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, GLib, Gtk
w = Gtk.Window(title='hra')
w.set_default_size(300, 200)
w.show_all()
seat = Gdk.Display.get_default().get_default_seat()
def command(*_a):
    c = sys.stdin.readline().strip()
    ok = True
    if c == 'full':
        w.fullscreen()
    elif c == 'unfull':
        w.unfullscreen()
    elif c == 'grab':
        ok = seat.grab(w.get_window(), Gdk.SeatCapabilities.ALL_POINTING, True, None, None, None) == Gdk.GrabStatus.SUCCESS
    elif c == 'ungrab':
        seat.ungrab()
    else:
        Gtk.main_quit()
    Gdk.Display.get_default().sync()
    print('ok' if ok else 'chyba', flush=True)
    return True
GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, command)
Gtk.main()
"""

NM_XML = """<node><interface name="org.freedesktop.NetworkManager">
  <property name="State" type="u" access="read"/><property name="Connectivity" type="u" access="read"/>
  <property name="PrimaryConnection" type="o" access="read"/>
</interface></node>"""
PANEL_XML = """<node><interface name="org.xfce.Panel">
  <method name="PluginEvent"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/></method>
</interface></node>"""
XFCONF_SIGNAL_XML = """<node><interface name="org.xfce.Xfconf">
  <signal name="PropertyChanged"><arg type="s"/><arg type="s"/><arg type="v"/></signal>
</interface></node>"""
NOTIFY_XML = """<node><interface name="org.freedesktop.Notifications">
  <method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/>
    <arg type="i" direction="in"/><arg type="u" direction="out"/></method>
  <method name="CloseNotification"><arg type="u" direction="in"/></method>
  <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""
LOGIN_XML = """<node><interface name="org.freedesktop.login1.Manager">
  <method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="in"/><arg type="h" direction="out"/></method>
  <signal name="PrepareForSleep"><arg type="b"/></signal>
</interface></node>"""
HISTORY_XML = """<node><interface name="cz.luxos.NotificationHistory">
  <method name="GetDoNotDisturb"><arg type="b" direction="out"/></method>
  <method name="SetDoNotDisturb"><arg type="b" direction="in"/></method>
</interface></node>"""
BLUEZ_XML = """<node><interface name="org.bluez.AgentManager1">
  <method name="RegisterAgent"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="RequestDefaultAgent"><arg type="o" direction="in"/></method>
</interface></node>"""
DEVICE_XML = """<node><interface name="org.freedesktop.DBus.Properties">
  <method name="GetAll"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
</interface></node>"""


class FakeService:
    """Falesna sluzba na soukrome sbernici: jmeno, objekty s XML a obsluhou volani; zaznam volani."""

    def __init__(self, svc, address, name, objects, properties=None):
        self.svc, self.calls, self.properties = svc, [], properties or {}
        svc.run(self._init, address, name, objects)

    def _init(self, address, name, objects):
        self.conn = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        for path, xml in objects:
            node = Gio.DBusNodeInfo.new_for_xml(xml)
            self.conn.register_object(path, node.interfaces[0], self.on_call, self.on_get, None)
        self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                            GLib.Variant("(su)", (name, 4)), None, 0, 2000, None)

    def on_get(self, _c, _s, path, iface, prop):
        return self.properties.get(prop, GLib.Variant("o", "/") if prop == "PrimaryConnection" else None)

    def on_call(self, _c, _s, path, iface, method, params, inv):
        args = params.unpack()
        self.calls.append((method, args))
        if method == "Notify":
            inv.return_value(GLib.Variant("(u)", (len(self.calls) + 40,)))
        elif method == "Inhibit":
            fds = Gio.UnixFDList.new()
            r, w = os.pipe()
            os.close(w)
            idx = fds.append(r)
            os.close(r)
            inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (idx,)), fds)
        elif method == "GetDoNotDisturb":
            inv.return_value(GLib.Variant("(b)", (True,)))
        elif method == "GetAll":
            inv.return_value(GLib.Variant("(a{sv})", ({k: v for k, v in self.properties.items()},)))
        else:
            inv.return_value(None)

    def emit(self, path, iface, name, variant):
        self.svc.run(self.conn.emit_signal, None, path, iface, name, variant)

    def close(self):
        self.svc.run(self.conn.close_sync, None)


def last_state(lines):
    """Posledni shown/hidden okna - asynchronni hlaseni (nmcli, xrandr) se mohou zapsat az po skryti."""
    states = [line for line in lines if line in ("shown", "hidden")]
    return states[-1] if states else None


@unittest.skipUnless(BIN, "chybi lslc (LSL >= 0.10.6, LUXOS_LSLC) nebo DISPLAY (spustit pod xvfb-run)")
class Hub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tdbus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        cls.tdbus.up()
        cls.address = cls.tdbus.get_bus_address()
        cls.svc = ServiceThread()
        cls.fake = os.path.join(TMP, "fake")
        os.makedirs(cls.fake, exist_ok=True)
        for name in ("notify-send", "luxos-datasaver", "luxos-appearance", "luxos-safe", "luxos-powersaver", "brightnessctl",
                     "luxos-displays", "xfce4-panel", "luxos-update", "luxos-drivers", "xfce4-session-logout", "nmcli", "pactl",
                     "pkexec", "luxos-firewall-settings", "luxos-news"):
            with open(os.path.join(cls.fake, name), "w") as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "$(basename "$0") $*" >>"$FAKE_LOG"\n')
            os.chmod(os.path.join(cls.fake, name), 0o755)
        # xfconf-query: panel s pluginem luxos-netcheck (id 5), jinak nic
        with open(os.path.join(cls.fake, "xfconf-query"), "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "xfconf-query $*" >>"$FAKE_LOG"\n'
                    'case "$*" in\n  "-c xfce4-panel -l -p /plugins") printf "/plugins/plugin-1\\n/plugins/plugin-5\\n/plugins/plugin-5/command\\n";;\n'
                    '  "-c xfce4-panel -p /plugins/plugin-5/command") echo luxos-netcheck;;\n  *) echo false;;\nesac\n')
        os.chmod(os.path.join(cls.fake, "xfconf-query"), 0o755)
        # okno prihlaseni do site: zapise se a ceka, dokud ho hub neukonci
        with open(os.path.join(cls.fake, "luxos-network-login"), "w") as f:
            f.write('#!/bin/sh\necho "luxos-network-login $$ $*" >>"$FAKE_LOG"\nexec sleep 60\n')
        os.chmod(os.path.join(cls.fake, "luxos-network-login"), 0o755)
        # vlastni kontrola portalu (DNS site): odpoved z FAKE_PORTAL, jinak "none"
        with open(os.path.join(cls.fake, "luxos-portal-check"), "w") as f:
            f.write('#!/bin/sh\necho "luxos-portal-check" >>"$FAKE_LOG"\necho "${FAKE_PORTAL:-none}"\n')
        os.chmod(os.path.join(cls.fake, "luxos-portal-check"), 0o755)
        # pomocne programy Care a Ovladacu (misto Pythonu s HTTPS / luxos-hwdetect)
        cls.care_helper = os.path.join(TMP, "care_helper.py")
        with open(cls.care_helper, "w") as f:
            f.write('import json, os, sys\nopen(os.environ["FAKE_LOG"], "a").write("care-ask " + sys.argv[2] + "\\n")\n'
                    'print(json.dumps({"option": None, "info": "signed_out", "started": False}))\n')
        # luxos-hwdetect --json: grafika bez ovladace, procesor s nainstalovanym intel-ucode (viz drivers_root)
        cls.hwdetect = os.path.join(TMP, "luxos-hwdetect")
        devices = {"devices": [{"id": "gpu-1", "title": "Grafika NVIDIA", "packages": ["nvidia-utils", "nvidia-open-dkms"]},
                               {"id": "cpu", "title": "Procesor", "packages": ["intel-ucode"]},
                               {"id": "wifi", "title": "Wi-Fi", "packages": []}]}
        with open(cls.hwdetect, "w") as f:
            f.write("#!/bin/sh\necho \"drivers-check $*\" >>\"$FAKE_LOG\"\ncat <<'EOF'\n%s\nEOF\n" % json.dumps(devices))
        os.chmod(cls.hwdetect, 0o755)

    @classmethod
    def tearDownClass(cls):
        cls.svc.stop()
        cls.tdbus.down()
        # Gio.TestDBus smaze DISPLAY a adresu sbernice jen v prostredi C (os.environ o tom nevi) -
        # podprocesy dalsich modulu spustene bez env= by jinak bezely bez obrazovky
        for k in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
            if k in os.environ:
                os.putenv(k, os.environ[k])

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="home-", dir=TMP)
        self.runtime = os.path.join(self.home, "run")
        self.cfg = os.path.join(self.home, ".config", "luxos")
        self.cache = os.path.join(self.home, ".cache", "luxos")
        for d in (self.runtime, self.cfg, self.cache):
            os.makedirs(d)
        self.log = os.path.join(self.home, "calls.log")
        self.services = []
        self.hub = None

    def tearDown(self):
        if self.hub and self.hub.poll() is None:
            self.hub.send_signal(signal.SIGTERM)
            try:
                self.hub.wait(5)
            except subprocess.TimeoutExpired:
                self.hub.kill()
        for s in self.services:
            s.close()

    def service(self, name, objects, properties=None):
        s = FakeService(self.svc, self.address, name, objects, properties)
        self.services.append(s)
        return s

    def env(self, **extra):
        env = {"PATH": self.fake + ":/usr/bin:/bin", "HOME": self.home, "XDG_RUNTIME_DIR": self.runtime,
               "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
               "LUXOS_I18N_DIR": I18N_DIR, "LANG": "cs_CZ.UTF-8", "FAKE_LOG": self.log, "DISPLAY": DISPLAY,
               "DBUS_SESSION_BUS_ADDRESS": self.address, "DBUS_SYSTEM_BUS_ADDRESS": self.address, "NO_AT_BRIDGE": "1",
               "LUXOS_HUB_PREBUILD_DELAY": "1", "LUXOS_HUB_NETCHECK_DELAY": "1", "LUXOS_HUB_NOINET_DELAY": "1", "LUXOS_HUB_NOINET_GRACE": "0", "LUXOS_PLAYBACK_GRACE": "1",
               "LUXOS_CC_TEST_LOG": os.path.join(self.home, "cc.log"), "LUXOS_CAL_TEST_LOG": os.path.join(self.home, "cal.log"),
               "LUXOS_CALENDAR_DIR": os.path.join(self.home, "calendar"), "LUXOS_POWER_SUPPLY": os.path.join(self.home, "nosupply"),
               "LUXOS_BACKLIGHT": os.path.join(self.home, "nobacklight"), "LUXOS_CARE_HELPER": self.care_helper,
               "LUXOS_HWDETECT": self.hwdetect, "LUXOS_DRIVERS_ROOT": os.path.join(self.home, "root"),
               "LUXOS_CARE_ROOT": os.path.join(self.home, "root"),
               "LUXOS_CARE_DELAY": "1", "LUXOS_DRIVERS_DELAY": "1", "LUXOS_DRM_DIR": os.path.join(self.home, "drm"),
               "LUXOS_MOUNTINFO": os.path.join(self.home, "mountinfo"), "GTK_THEME": "Adwaita:dark",
               "LUXOS_HUB_NO_AUTOHIDE": "1", "LUXOS_GPU": "/nonexistent", "LUXOS_GPU_DELAY": "1",
               "LUXOS_POWERSAVER": "/nonexistent",   # Sporic se zavrenym vikem jen v test_lid_closed_*
               "LUXOS_AUDIO_HELPER": os.path.join(self.home, "no-audio-helper"),
               "LUXOS_HUB_NEWS_DELAY": "600",   # kontrola Novinek jen v test_news_check_after_login
               # horke rohy v testech jen zapisuji akce (pohyb mysi v jinych testech nic nespusti)
               "LUXOS_HOTCORNERS_LOG": os.path.join(self.home, "corners.log"),
               "LUXOS_HUB_NO_WM_REPLACE": "1"}   # skutecny xfwm4 uzivatele se nikdy nevymeni (jen test_wm_replaced_after_update)   # zvuk jen v test_audio_*      # pod Xvfb bez spravce oken by se okno hned zavrelo ztratou fokusu
        if "XAUTHORITY" in os.environ:
            env["XAUTHORITY"] = os.environ["XAUTHORITY"]
        env.update(extra)
        return env

    def start_hub(self, **extra):
        self.err_path = os.path.join(self.home, "hub.err")
        self.err_file = open(self.err_path, "w")
        self.hub = subprocess.Popen([os.path.join(BIN, "luxos-hub")], env=self.env(**extra), stderr=self.err_file, text=True)
        self.assertTrue(self.wait_for(lambda: os.path.exists(os.path.join(self.runtime, "luxos-calendar.pid")), 10), "hub se nespustil")
        time.sleep(1.5)          # start GTK a predpripravena okna (LUXOS_HUB_PREBUILD_DELAY=1)
        return self.hub

    def test_hot_corners(self):
        """Horke rohy: vychozi jen levy horni Launchpad (pravy dolni nic), az po chvili v rohu, jednou za najeti;
        nastaveni ~/.config/luxos/hotcorners plati bez restartu; na tabletu bez klavesnice vypnute."""
        log = os.path.join(self.home, "corners.log")
        self.start_hub(LUXOS_HOTCORNERS_DWELL="3")
        xenv = {"DISPLAY": DISPLAY, "PATH": "/usr/bin:/bin"}
        if "XAUTHORITY" in os.environ:
            xenv["XAUTHORITY"] = os.environ["XAUTHORITY"]
        w, h = (int(v) for v in subprocess.run(["xdotool", "getdisplaygeometry"], env=xenv, capture_output=True,
                                                 text=True).stdout.split())

        def move(x, y):
            subprocess.run(["xdotool", "mousemove", str(x), str(y)], env=xenv)

        def actions():
            return open(log).read().split() if os.path.exists(log) else []

        move(w // 2, h // 2)
        time.sleep(0.5)
        # rychly pruchod rohem (cestou k logu v liste) nic nespusti
        move(0, 0)
        time.sleep(0.12)
        move(40, 12)
        time.sleep(0.6)
        self.assertEqual(actions(), [])
        move(0, 0)
        self.assertTrue(self.wait_for(lambda: actions() == ["launchpad"], 3), actions())
        time.sleep(1.0)
        self.assertEqual(actions(), ["launchpad"], "jednou za najeti, ne opakovane")
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(w - 1, h - 1)
        time.sleep(1.2)
        self.assertEqual(actions(), ["launchpad"], "pravy dolni roh ve vychozim stavu nic nespousti")
        move(w // 2, h // 2)          # (ukazatel z rohu pryc, nez se roh zapne)
        # vlastni nastaveni: pravy horni zamknout, pravy dolni plocha, levy horni nic
        with open(os.path.join(self.cfg, "hotcorners"), "w") as f:
            f.write("tl=none\ntr=lock\nbr=desktop\nbogus=launchpad\nbl=rm -rf\n")
        time.sleep(2.5)
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(0, 0)
        time.sleep(1.0)
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(w - 1, 0)
        self.assertTrue(self.wait_for(lambda: actions()[-1:] == ["lock"], 3), actions())
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(w - 1, h - 1)
        self.assertTrue(self.wait_for(lambda: actions()[-1:] == ["desktop"], 3), actions())
        self.assertEqual(actions(), ["launchpad", "lock", "desktop"])
        # tablet bez klavesnice (luxos-touch): rohy vypnute
        with open(os.path.join(self.cfg, "touch-state"), "w") as f:
            f.write("touchscreen=1 keyboard=0 accel=0\n")
        time.sleep(2.5)
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(w - 1, 0)
        time.sleep(1.2)
        self.assertEqual(actions(), ["launchpad", "lock", "desktop"])

    def test_hot_corner_quiet_in_fullscreen_and_grab(self):
        """Hra pres celou obrazovku nebo program, ktery drzi ukazatel: horky roh nic nespusti (ani hned po skonceni hry,
        dokud ukazatel z rohu neodjede); v obycejnem okne funguje dal."""
        log = os.path.join(self.home, "corners.log")
        xenv = {"DISPLAY": DISPLAY, "PATH": "/usr/bin:/bin", "HOME": self.home, "XDG_RUNTIME_DIR": self.runtime,
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent", "GDK_BACKEND": "x11"}
        if "XAUTHORITY" in os.environ:
            xenv["XAUTHORITY"] = os.environ["XAUTHORITY"]
        # xfwm4 potrebuje xfconf: vlastni sbernice jen pro nej (na sbernici testu je falesny xfconf)
        wm = subprocess.Popen(["dbus-run-session", "--", "xfwm4", "--compositor=off", "--sm-client-disable"], env=xenv,
                              stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: (os.killpg(wm.pid, signal.SIGTERM), wm.wait(5)))
        self.assertTrue(self.wait_for(lambda: "window id" in subprocess.run(
            ["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], env=xenv, capture_output=True, text=True).stdout, 10), "xfwm4")
        w, h = (int(v) for v in subprocess.run(["xdotool", "getdisplaygeometry"], env=xenv, capture_output=True,
                                                 text=True).stdout.split())

        def move(x, y):
            subprocess.run(["xdotool", "mousemove", str(x), str(y)], env=xenv)

        def actions():
            return open(log).read().split() if os.path.exists(log) else []

        # okno: prikazy full / unfull / grab / ungrab / quit na stdin, odpoved "ok"
        game = subprocess.Popen([sys.executable, "-c", GAME], env=xenv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True)
        self.addCleanup(lambda: (game.stdin.close(), game.stdout.close(), game.kill(), game.wait(5)))

        def tell(command):
            game.stdin.write(command + "\n")
            game.stdin.flush()
            self.assertEqual(game.stdout.readline().strip(), "ok", command)
            time.sleep(0.5)

        move(w // 2, h // 2)
        self.start_hub(LUXOS_HOTCORNERS_DWELL="3")
        tell("full")
        move(0, 0)
        time.sleep(1.2)
        self.assertEqual(actions(), [], "okno pres celou obrazovku")
        tell("unfull")
        time.sleep(0.8)
        self.assertEqual(actions(), [], "konec cele obrazovky s ukazatelem v rohu")
        move(w // 2, h // 2)
        time.sleep(0.4)
        tell("grab")
        move(0, 0)
        time.sleep(1.2)
        self.assertEqual(actions(), [], "ukazatel drzi program")
        tell("ungrab")
        move(w // 2, h // 2)
        time.sleep(0.4)
        move(0, 0)
        self.assertTrue(self.wait_for(lambda: actions() == ["launchpad"], 3), actions())

    def hub_err(self):
        with open(self.err_path) as f:
            return f.read()

    def wait_for(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.05)
        return cond()

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def ui_log(self, name):
        path = os.path.join(self.home, name)
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().split()

    def run_prog(self, name, *args, **extra):
        return subprocess.run([os.path.join(BIN, name), *args], env=self.env(**extra), capture_output=True, text=True, timeout=20)

    # ---- vymena spravce oken po aktualizaci xfwm4 -----------------------------------------------------
    def test_wm_replaced_after_update(self):
        # falesny "spravce oken": kopie sleep s vlastnim nazvem procesu, jejiz soubor se pak smaze
        # (jako po aktualizaci baliku: /proc/PID/exe ukazuje "(deleted)"); xfwm4 v PATH jen zapise volani
        wm_bin = os.path.join(self.home, "luxtestwm")
        shutil.copy("/usr/bin/sleep", wm_bin)
        wm = subprocess.Popen([wm_bin, "120"])
        try:
            fake_xfwm4 = os.path.join(self.home, "bin")
            os.makedirs(fake_xfwm4)
            with open(os.path.join(fake_xfwm4, "xfwm4"), "w") as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "xfwm4 $*" >>"$FAKE_LOG"\n')
            os.chmod(os.path.join(fake_xfwm4, "xfwm4"), 0o755)
            path = fake_xfwm4 + ":" + self.fake + ":/usr/bin:/bin"
            self.start_hub(LUXOS_HUB_UPDATE_CHECK="1", LUXOS_HUB_WM_NAME="luxtestwm", LUXOS_HUB_NO_WM_REPLACE="",
                           PATH=path)
            time.sleep(3)
            self.assertNotIn("xfwm4 --replace", self.calls())          # binarka beze zmeny: nic
            os.unlink(wm_bin)
            self.assertTrue(self.wait_for(lambda: "xfwm4 --replace" in self.calls(), 8), (self.calls(), self.hub_err()))
            self.assertIn("replacing the window manager", self.hub_err())
            time.sleep(3)
            self.assertEqual(self.calls().count("xfwm4 --replace"), 1)    # jen jednou
            self.assertIsNone(self.hub.poll())                            # hub bezi dal
        finally:
            wm.kill()
            wm.wait()

    # ---- okna, signaly, pid soubory ------------------------------------------------------------------
    def test_windows_on_signals_and_clean_exit(self):
        hub = self.start_hub()
        pid = str(hub.pid)
        for name in ("luxos-hub.pid", "luxos-control-center.pid", "luxos-calendar.pid"):
            with open(os.path.join(self.runtime, name)) as f:
                self.assertEqual(f.read().strip(), pid)
        hub.send_signal(signal.SIGUSR1)
        self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log") == ["shown"]), (self.ui_log("cc.log"), self.hub_err()))
        hub.send_signal(signal.SIGUSR1)
        self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log") == ["shown", "hidden"]), self.ui_log("cc.log"))
        hub.send_signal(signal.SIGUSR2)
        self.assertTrue(self.wait_for(lambda: "shown" in self.ui_log("cal.log")))
        # stejny program pod jmenem luxos-control-center / luxos-calendar jen posle signal bezicimu hubu
        self.assertEqual(self.run_prog("luxos-control-center").returncode, 0)
        self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log") == ["shown", "hidden", "shown"]))
        self.assertEqual(self.run_prog("luxos-calendar").returncode, 0)
        self.assertTrue(self.wait_for(lambda: self.ui_log("cal.log").count("hidden") == 1))
        out = self.run_prog("luxos-control-center", "--panel")
        self.assertEqual(out.stdout, "<icon>luxos-control-center-symbolic</icon><iconclick>luxos-cc-toggle</iconclick><tool>"
                         + translation("Control Center") + "</tool>\n")
        hub.send_signal(signal.SIGTERM)
        # 143: luxos-session ho po kill spusti znovu (kod 0 by smycku ukoncil); po odhlaseni konci X
        self.assertEqual(hub.wait(5), 143)
        self.assertEqual(sorted(os.listdir(self.runtime)), [])
        err = self.hub_err()
        self.assertNotIn("CRITICAL", err, err)
        self.assertNotIn("LSL callback error", err, err)

    def test_screenshot_served_by_hub(self):
        """luxos-screenshot preda pozadavek bezicimu hubu (okna pripravena predem): snimek vyrezu a lista."""
        hub = self.start_hub()
        out = os.path.join(self.home, "shots")
        nothing = {"LUXOS_SCREENSHOT_UI": "/nonexistent"}            # bez hubu by klient selhal
        r = self.run_prog("luxos-screenshot", "--portion", "--region", "1,2,30,20", "--output", out, "--no-thumbnail", **nothing)
        self.assertEqual(r.returncode, 0, (r.stderr, self.hub_err()))
        files = os.listdir(out)
        self.assertEqual(len(files), 1, files)
        self.assertEqual(r.stdout.strip(), os.path.join(out, files[0]))
        self.assertTrue(files[0].startswith(translation("Screenshot %s at %s").split("%s")[0]))
        with open(os.path.join(out, files[0]), "rb") as f:
            head = f.read(24)
        self.assertEqual((int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")), (30, 20))
        # lista: klient ceka, dalsi spusteni ji zavre
        tb = subprocess.Popen([os.path.join(BIN, "luxos-screenshot")], env=self.env(**nothing), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
        time.sleep(0.5)
        self.assertIsNone(tb.poll())
        self.assertEqual(self.run_prog("luxos-screenshot", "--close", **nothing).returncode, 0)
        self.assertEqual(tb.wait(5), 0)
        hub.send_signal(signal.SIGTERM)
        self.assertEqual(hub.wait(5), 143)     # po SIGTERM: luxos-session ho spusti znovu
        err = self.hub_err()
        self.assertNotIn("LSL callback error", err, err)

    def test_emoji_served_by_hub(self):
        """luxos-emoji preda pozadavek bezicimu hubu, stejna zkratka okno zavre. Okno s daty (~7 MB) hub
        predem nestavi: vznikne az pri prvnim pozadavku a pak zustane (dalsi otevreni bez noveho sestaveni)."""
        data = os.path.join(self.home, "emoji-data")
        os.makedirs(data)
        with open(os.path.join(data, "emoji.tsv"), "w", encoding="utf-8") as f:
            f.write("# luxos-emoji-data 1\n😀\t0\t\n❤️\t0\t\n👋\t1\t👋🏻 👋🏼 👋🏽 👋🏾 👋🏿\n")
        with open(os.path.join(data, "en.tsv"), "w", encoding="utf-8") as f:
            f.write("😀\tgrinning face\t\t|grinning face|smile|\n❤️\tred heart\t\t|red heart|love|\n"
                    "👋\twaving hand\t\t|waving hand|hello|\n")
        log = os.path.join(self.home, "emoji.log")
        extra = {"LUXOS_EMOJI_DATA": data, "LUXOS_EMOJI_TEST_LOG": log, "LUXOS_EMOJI_UI": "/nonexistent"}
        hub = self.start_hub(**extra)
        events = lambda: [l.rsplit(" @", 1)[0] for l in open(log, encoding="utf-8").read().splitlines()] if os.path.exists(log) else []
        time.sleep(1.0)                                     # po LUXOS_HUB_PREBUILD_DELAY=1 (CC, Kalendar, snimek)
        self.assertNotIn("built", events())                 # emoji se predem nestavi
        r = self.run_prog("luxos-emoji", **extra)
        self.assertEqual(r.returncode, 0, (r.stderr, self.hub_err()))
        self.assertTrue(self.wait_for(lambda: "shown" in events()), (events(), self.hub_err()))
        self.assertEqual(events().count("built"), 1, events())
        r = self.run_prog("luxos-emoji", **extra)          # stejna zkratka okno zavre
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.wait_for(lambda: "hidden" in events()), events())
        r = self.run_prog("luxos-emoji", "--search", "heart", **extra)
        self.assertTrue(self.wait_for(lambda: events().count("shown") == 2), events())
        self.assertEqual(self.run_prog("luxos-emoji", "--close", **extra).returncode, 0)
        self.assertTrue(self.wait_for(lambda: events().count("hidden") == 2), events())
        self.assertEqual(events().count("built"), 1, events())   # druhe otevreni pouzilo hotove okno
        hub.send_signal(signal.SIGTERM)
        self.assertEqual(hub.wait(5), 143)
        err = self.hub_err()
        self.assertNotIn("LSL callback error", err, err)
        self.assertNotIn("emoji:", err, err)

    def test_profile_picture_in_control_center(self):
        # ~/.face z Profilove fotky: kolecko profilu ukaze fotku (styl .avatar.photo) misto pismena
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 64)
        pb.fill(0xe03030ff)
        pb.savev(os.path.join(self.home, ".face"), "png", [], [])
        hub = self.start_hub()
        hub.send_signal(signal.SIGUSR1)
        self.assertTrue(self.wait_for(lambda: "shown" in self.ui_log("cc.log")), self.hub_err())
        self.assertIn("photo", self.ui_log("cc.log"))
        hub.send_signal(signal.SIGTERM)
        self.assertEqual(hub.wait(5), 143)
        err = self.hub_err()
        self.assertNotIn("CRITICAL", err, err)
        self.assertNotIn("Theme parsing error", err, err)

    def test_standalone_control_center_and_calendar(self):
        err = open(os.path.join(self.home, "cc.err"), "w")
        cc = subprocess.Popen([os.path.join(BIN, "luxos-control-center"), "--background"], env=self.env(), stderr=err, text=True)
        try:
            self.assertTrue(self.wait_for(lambda: os.path.exists(os.path.join(self.runtime, "luxos-control-center.pid"))))
            time.sleep(1.0)
            self.assertEqual(self.run_prog("luxos-control-center").returncode, 0)        # druhe spusteni = prepnuti
            self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log") == ["shown"]), (self.ui_log("cc.log"), open(os.path.join(self.home, "cc.err")).read()))
            self.assertEqual(self.run_prog("luxos-control-center").returncode, 0)
            self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log") == ["shown", "hidden"]))
        finally:
            cc.send_signal(signal.SIGTERM)
            self.assertEqual(cc.wait(5), 0)
        self.assertFalse(os.path.exists(os.path.join(self.runtime, "luxos-control-center.pid")))
        cal = subprocess.Popen([os.path.join(BIN, "luxos-calendar"), "--background"], env=self.env(), stderr=err, text=True)
        try:
            self.assertTrue(self.wait_for(lambda: os.path.exists(os.path.join(self.runtime, "luxos-calendar.pid"))))
            time.sleep(1.0)
            self.assertEqual(self.run_prog("luxos-calendar").returncode, 0)
            self.assertTrue(self.wait_for(lambda: "shown" in self.ui_log("cal.log")))
        finally:
            cal.send_signal(signal.SIGTERM)
            self.assertEqual(cal.wait(5), 0)

    def test_control_center_wifi_qr_link(self):
        """Pod dlazdicemi odkaz na QR kod Wi-Fi: pripojeno = sdilet, bez site = naskenovat, vypnuto = nic."""
        fake = os.path.join(self.home, "fake-nm")
        os.makedirs(fake)
        state = os.path.join(self.home, "nmstate")
        with open(os.path.join(fake, "nmcli"), "w") as f:
            f.write('#!/bin/sh\nst=$(cat "%s")\ncase "$*" in\n'
                    '  "radio wifi") [ "$st" = off ] && echo disabled || echo enabled;;\n'
                    '  "-t -f ACTIVE,SSID device wifi") case $st in on|portal) printf "no:Soused\\nyes:Domov\\n";;'
                    ' colon) printf "yes:Kavarna\\\\:5G\\n";; *) echo "no:Soused";; esac;;\n'
                    '  "-t -f CONNECTIVITY general") case $st in portal|colon) echo limited;; *) echo full;; esac;;\n'
                    '  "-t -f TYPE,STATE device") echo "wifi:disconnected";;\n'
                    'esac\n' % state)
        os.chmod(os.path.join(fake, "nmcli"), 0o755)
        hub = self.start_hub(PATH=fake + ":" + self.fake + ":/usr/bin:/bin")
        shown = 0
        # portal / omezene pripojeni: "Prihlasit se do site „Domov“…" (i po zavrenem okne prihlaseni)
        for st, expect in (("on", "wifi-qr:share"), ("portal", "wifi-signin:Domov"), ("noconn", "wifi-qr:scan"), ("off", "wifi-qr:"),
                          # nmcli -t escapuje dvojtecku v nazvu site
                          ("colon", "wifi-signin:Kavarna:5G")):
            with open(state, "w") as f:
                f.write(st)
            hub.send_signal(signal.SIGUSR1)
            shown += 1
            self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log").count("shown") == shown))
            self.assertTrue(self.wait_for(lambda: self.ui_log("cc.log")[-1] == expect), (st, self.ui_log("cc.log")))
            if st in ("on", "portal") and os.environ.get("LUXOS_TEST_SHOTS"):
                time.sleep(0.5)
                name = "cc-wifi-qr.png" if st == "on" else "cc-wifi-signin.png"
                subprocess.run([sys.executable, "-c", SHOT, os.path.join(os.environ["LUXOS_TEST_SHOTS"], name)],
                               env=dict(os.environ), timeout=20)
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: last_state(self.ui_log("cc.log")) == "hidden"))
        err = self.hub_err()
        self.assertNotIn("LSL callback error", err, err)

    def test_control_center_slider_coalesced(self):
        """Tazeni posuvnikem Zvuk: vzdy nejvys jeden pactl naraz, mezilehle hodnoty se preskoci a posledni
        nastavena hodnota je konecna poloha posuvniku."""
        fake = os.path.join(self.home, "fake-pa")
        os.makedirs(fake)
        with open(os.path.join(fake, "pactl"), "w") as f:
            f.write('#!/bin/sh\ncase "$1" in set-sink-volume)\n  echo "start $3" >>"$FAKE_LOG"; sleep 0.15;'
                    ' echo "end $3" >>"$FAKE_LOG";;\nesac\n')
        os.chmod(os.path.join(fake, "pactl"), 0o755)
        hub = self.start_hub(PATH=fake + ":" + self.fake + ":/usr/bin:/bin", LUXOS_CC_TEST_SLIDE="40")
        hub.send_signal(signal.SIGUSR1)
        self.assertTrue(self.wait_for(lambda: "end 40.0%" in self.calls(), 10), (self.calls(), self.hub_err()))
        time.sleep(0.5)
        events = [c for c in self.calls() if c.startswith(("start ", "end "))]
        running = 0
        for e in events:
            running += 1 if e.startswith("start") else -1
            self.assertLessEqual(running, 1, events)
        self.assertEqual(events[-1], "end 40.0%")
        self.assertLess(len(events) // 2, 20, events)
        self.assertIsNone(hub.poll())

    def test_control_center_long_tile_titles(self):
        """Dlazdice s dlouhym prekladem (Datensparmodus, Economiseur de batterie, Oszczedzanie danych, ...):
        mensi pismo a dva radky misto zkraceni; Ovladaci centrum se ukaze bez chyby v kazdem jazyce.
        LUXOS_TEST_SHOTS ulozi snimky cc-tiles-<jazyk>.png."""
        for lang in ("de_DE.UTF-8", "fr_FR.UTF-8", "pl_PL.UTF-8", "hu_HU.UTF-8", "uk_UA.UTF-8", "cs_CZ.UTF-8"):
            hub = self.start_hub(LANG=lang)
            try:
                hub.send_signal(signal.SIGUSR1)
                self.assertTrue(self.wait_for(lambda: "shown" in self.ui_log("cc.log")), lang)
                if os.environ.get("LUXOS_TEST_SHOTS"):
                    time.sleep(1.0)
                    subprocess.run([sys.executable, "-c", SHOT, os.path.join(
                        os.environ["LUXOS_TEST_SHOTS"], "cc-tiles-%s.png" % lang[:2])], env=dict(os.environ), timeout=20)
            finally:
                hub.send_signal(signal.SIGTERM)
                hub.wait(5)
            err = self.hub_err()
            self.assertNotIn("LSL callback error", err, (lang, err))
            self.assertNotIn("CRITICAL", err, (lang, err))
            if os.path.exists(os.path.join(self.home, "cc.log")):
                os.unlink(os.path.join(self.home, "cc.log"))

    @unittest.skipUnless(shutil.which("xdotool"), "xdotool neni nainstalovany")
    def test_control_center_screens_mirror_extend(self):
        """Obrazovky v Ovladacim centru: skryte s jednim monitorem, se dvema Zrcadlit / Rozsirit / Jen externi.
        Klik spusti skutecny luxos-displays nad falesnym xrandr (fake-displays), stav se ukaze v Ovladacim centru
        a rezim se ulozi pro sadu monitoru. Svetly i tmavy motiv; LUXOS_TEST_SHOTS ulozi snimky."""
        import test_luxos_displays as td
        import luxos_xrandr_lsl as lx
        from luxos_xrandr_lsl import ld
        fake = os.path.join(self.home, "fake-xr")
        os.makedirs(fake)
        for name in ("xrandr", "wmctrl", "dconf", "luxos-appearance"):
            os.symlink(os.path.join(td.FAKE, name), os.path.join(fake, name))
        # skutecny luxos-displays z repozitare (obal ve fake-displays hleda skript relativne k $0)
        with open(os.path.join(fake, "luxos-displays"), "w") as f:
            f.write('#!/bin/sh\necho "luxos-displays $*" >>"$FAKE_LOG"\nexec bash "%s" "$@"\n'
                    % os.path.normpath(os.path.join(td.BIN, "luxos-displays")))
        os.chmod(os.path.join(fake, "luxos-displays"), 0o755)
        icons = os.path.join(self.home, ".local", "share", "icons", "hicolor", "scalable", "apps")
        os.makedirs(icons)
        for svg in glob.glob(os.path.join(HERE, "..", "files", "icons", "luxos-display-*-symbolic.svg")):
            shutil.copy(svg, icons)
        state = os.path.join(self.home, "xrandr.json")
        two = td.fake_state()
        one = td.fake_state()
        one["outputs"][1].update({"connected": False, "current": None})
        shots = os.environ.get("LUXOS_TEST_SHOTS")

        def write(st):
            with open(state, "w") as f:
                json.dump(st, f)

        def read():
            # falesny xrandr zapisuje stav primo (ne atomicky): rozepsany soubor zkusit znovu
            for _ in range(50):
                try:
                    with open(state) as f:
                        return {o["name"]: o for o in json.load(f)["outputs"]}
                except ValueError:
                    time.sleep(0.02)
            raise AssertionError("stav xrandr nejde precist")

        def shot(name):
            if shots:
                time.sleep(0.6)
                subprocess.run([sys.executable, "-c", SHOT, os.path.join(shots, name)], env=dict(os.environ), timeout=20)

        def log():
            return self.ui_log("cc.log")

        def probe():
            """Snimek obrazovky: (obrys okna = nečerne pixely na cernem pozadi Xvfb, stred modreho kolecka
            zapnuteho rezimu #3d7bff nebo None)."""
            path = os.path.join(self.home, "probe.png")
            subprocess.run([sys.executable, "-c", SHOT, path], env=dict(os.environ), timeout=20)
            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
            px, stride, nch = pb.get_pixels(), pb.get_rowstride(), pb.get_n_channels()
            xs, ys, hits = [], [], []
            for y in range(0, pb.get_height(), 2):
                for x in range(0, pb.get_width(), 2):
                    i = y * stride + x * nch
                    r, g, b = px[i], px[i + 1], px[i + 2]
                    if r + g + b > 60:
                        xs.append(x)
                        ys.append(y)
                    if abs(r - 0x3d) < 14 and abs(g - 0x7b) < 14 and b > 235:
                        hits.append((x, y))
            geo = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)) if xs else None
            bubble = None
            if len(hits) >= 10:
                bubble = (sum(p[0] for p in hits) // len(hits), sum(p[1] for p in hits) // len(hits))
            return geo, bubble

        def click(x, y):
            # jen virtualni X testu (DISPLAY z xvfb-run zachyceny pri importu)
            subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], timeout=10,
                           env=dict(os.environ, DISPLAY=DISPLAY))

        for theme, icon_theme in (("light", "WhiteSur-light"), ("dark", "WhiteSur-dark")):
            gtk_theme = "WhiteSur-Light" if theme == "light" else "WhiteSur-Dark"
            os.makedirs(os.path.join(self.home, ".config", "gtk-3.0"), exist_ok=True)
            with open(os.path.join(self.home, ".config", "gtk-3.0", "settings.ini"), "w") as f:
                f.write(f"[Settings]\ngtk-theme-name={gtk_theme}\ngtk-icon-theme-name={icon_theme}\n")
            for p in (os.path.join(self.home, "cc.log"), os.path.join(self.cfg, "displays.json"),
                      os.path.join(self.cfg, "displays-mode")):
                if os.path.exists(p):
                    os.unlink(p)
            write(one)
            hub = self.start_hub(PATH=fake + ":" + self.fake + ":/usr/bin:/bin", FAKE_XRANDR_STATE=state,
                                 LUXOS_DISPLAYS_HELPER=lx.helper(), GTK_THEME=gtk_theme)
            # 1 monitor: sekce Obrazovky neni
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: log().count("shown") == 1), self.hub_err())
            time.sleep(1.0)
            self.assertFalse([e for e in log() if e.startswith("displays:")], log())
            shot(f"cc-1-monitor-{theme}.png")
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: last_state(log()) == "hidden"))

            # 2 monitory (rozsireno): sekce s rozsvicenym Rozsirit
            write(two)
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: "displays:extend:2" in log()), (log(), self.hub_err()))
            shot(f"cc-2-extend-{theme}.png")
            geo, bubble = probe()
            self.assertIsNotNone(geo)
            self.assertIsNotNone(bubble, "modre kolecko Rozsirit nenalezeno")
            # tri stejne siroke sloupce (Zrcadlit | Rozsirit | Jen externi) v sekci s okraji 12 + 12 px
            step = (geo[2] - 50 - 16) // 3 + 8

            click(bubble[0] - step, bubble[1])
            self.assertTrue(self.wait_for(lambda: "display-set:mirror" in log(), 5), log())
            # tlacitko se rozsviti hned (displays:mirror:2), luxos-displays pak zmeni falesny xrandr
            self.assertTrue(self.wait_for(lambda: "displays:mirror:2" in log(), 5), (log(), self.hub_err()))
            self.assertTrue(self.wait_for(lambda: read()["HDMI-1"]["pos"] == [0, 0], 15), (read(), self.calls()))
            st = read()
            self.assertEqual(st["eDP-1"]["pos"], [0, 0])
            self.assertEqual(st["HDMI-1"]["pos"], [0, 0])
            self.assertEqual(st["eDP-1"]["current"][0], st["HDMI-1"]["current"][0])
            self.assertEqual(ld.load_modes(os.path.join(self.cfg, "displays.json")),
                             {"HDMI-1|%s+eDP-1|" % ld.edid_id(td.EDID_DELL): {"mode": "mirror"}})
            self.assertTrue(self.wait_for(lambda: log().count("display-done") == 1, 15), log())
            self.assertTrue(self.wait_for(lambda: "displays:mirror:2" == [e for e in log() if e.startswith("displays:")][-1]))
            shot(f"cc-2-mirror-{theme}.png")

            # Jen externi, pak zpet Rozsirit (projektor vpravo od notebooku)
            click(bubble[0] + step, bubble[1])
            self.assertTrue(self.wait_for(lambda: "displays:external:2" in log(), 15), (log(), self.hub_err()))
            self.assertTrue(self.wait_for(lambda: read()["eDP-1"]["current"] is None, 15), read())
            self.assertTrue(self.wait_for(lambda: log().count("display-done") == 2, 15), log())
            shot(f"cc-2-external-{theme}.png")
            click(bubble[0], bubble[1])
            self.assertTrue(self.wait_for(lambda: log().count("displays:extend:2") == 2, 15), (log(), self.hub_err()))
            self.assertTrue(self.wait_for(lambda: read()["HDMI-1"]["pos"] == [1920, 0], 15), read())
            st = read()
            self.assertEqual(st["HDMI-1"]["pos"], [1920, 0])
            self.assertTrue(st["eDP-1"]["primary"])
            # Stolni pocitac (bez vestaveneho displeje): jen Zrcadlit a Rozsirit, Jen externi neni
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: last_state(log()) == "hidden"))
            desk = td.fake_state()
            desk["outputs"][0]["name"] = "DP-2"
            write(desk)
            hub.send_signal(signal.SIGUSR1)
            self.assertTrue(self.wait_for(lambda: log().count("shown") == 3))
            time.sleep(1.0)
            shot(f"cc-2-desktop-{theme}.png")
            geo, bubble2 = probe()
            self.assertIsNotNone(bubble2)
            # dva sloupce: modre kolecko Rozsirit je v prave polovine sekce
            self.assertGreater(bubble2[0], geo[0] + geo[2] // 2)
            err = self.hub_err()
            self.assertNotIn("LSL callback error", err, err)
            hub.send_signal(signal.SIGTERM)
            hub.wait(5)

    def test_calendar_weather_line(self):
        """Kalendar ukaze pod dneskem souhrn z aplikace Pocasi, jen kdyz je cerstvy (do 3 h)."""
        wdir = os.path.join(self.cache, "weather")
        os.makedirs(wdir)
        summary = {"name": "Praha", "fetched": int(time.time()) - 600, "units": "metric", "temp": 13, "max": 13,
                   "min": 6, "code": 2, "is_day": True, "condition": "Partly Cloudy", "icon": "partly-cloudy-day"}
        with open(os.path.join(wdir, "summary.json"), "w") as f:
            json.dump(summary, f)
        hub = self.start_hub()
        hub.send_signal(signal.SIGUSR2)
        # "weather-line" pise uz predpripravene okno; druhy signal az po ukazani (dva tesne po sobe GLib spoji)
        self.assertTrue(self.wait_for(lambda: last_state(self.ui_log("cal.log")) == "shown"), (self.ui_log("cal.log"), self.hub_err()))
        self.assertIn("weather-line", self.ui_log("cal.log"))
        if os.environ.get("LUXOS_TEST_SHOTS"):
            time.sleep(0.5)
            subprocess.run([sys.executable, "-c", SHOT, os.path.join(os.environ["LUXOS_TEST_SHOTS"], "calendar-weather.png")],
                           env=dict(os.environ), timeout=20)
        hub.send_signal(signal.SIGUSR2)
        self.assertTrue(self.wait_for(lambda: last_state(self.ui_log("cal.log")) == "hidden"))
        # stary souhrn (4 h) se neukaze
        summary["fetched"] -= 4 * 3600
        with open(os.path.join(wdir, "summary.json"), "w") as f:
            json.dump(summary, f)
        hub.send_signal(signal.SIGUSR2)
        self.assertTrue(self.wait_for(lambda: self.ui_log("cal.log").count("shown") == 2))
        time.sleep(0.5)
        log = self.ui_log("cal.log")
        self.assertNotIn("weather-line", log[len(log) - 1 - log[::-1].index("hidden"):], log)
        err = self.hub_err()
        self.assertNotIn("LSL callback error", err, err)

    # ---- sit bez internetu, Sporic dat ----------------------------------------------------------------
    def test_connectivity_and_networks(self):
        nm = self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                          {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        panel = self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        notifier = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        open(os.path.join(self.cfg, "datasaver"), "w").close()
        self.start_hub()
        # po prihlaseni: obnova pluginu "!" a jedno upozorneni (bez internetu)
        self.assertTrue(self.wait_for(lambda: ("PluginEvent", ("genmon-5", "refresh", True)) in panel.calls, 8))
        self.assertTrue(self.wait_for(lambda: any(c.startswith("notify-send") for c in self.calls())))
        notes = [c for c in self.calls() if c.startswith("notify-send")]
        self.assertEqual(len(notes), 1)
        self.assertIn(translation("No internet connection"), notes[0])
        self.assertIn(translation("You are connected to the network, but the internet is not available."), notes[0])
        # zmena Connectivity -> obnova pluginu, bez dalsiho upozorneni (stav 3 -> 3 neni zmena)
        panel.calls.clear()
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 3)}, [])))
        self.assertTrue(self.wait_for(lambda: panel.calls, 5))
        time.sleep(0.5)
        self.assertEqual(len([c for c in self.calls() if c.startswith("notify-send")]), 1)
        # portal -> druhe upozorneni az po plnem pripojeni a navratu
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        time.sleep(1.5)
        nm.properties["Connectivity"] = GLib.Variant("u", 2)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"State": GLib.Variant("u", 70)}, [])))
        portal_notes = lambda: [c[1] for c in notifier.calls if c[0] == "Notify" and c[1][2].startswith("luxos-network")]  # noqa: E731
        self.assertTrue(self.wait_for(portal_notes, 5))
        self.assertEqual(len(portal_notes()), 1)
        portal_note = portal_notes()[0]
        self.assertEqual(portal_note[3], translation("Sign in to the network"))
        self.assertEqual(portal_note[4], translation("This network requires you to sign in before you can use the internet."))
        self.assertEqual(portal_note[5], ["default", translation("Sign In")])
        self.assertEqual(portal_note[7], 0)          # zustava, dokud ho uzivatel nezavre
        self.assertTrue(os.path.exists(os.path.join(self.runtime, "luxos-portal")))
        # sit s portalem: okno pro prihlaseni se otevre samo, jen jednou
        self.assertTrue(self.wait_for(lambda: any(c.startswith("luxos-network-login") for c in self.calls()), 5))
        login_pid = int([c for c in self.calls() if c.startswith("luxos-network-login")][0].split()[1])
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"State": GLib.Variant("u", 70)}, [])))
        time.sleep(1.5)
        self.assertEqual(len([c for c in self.calls() if c.startswith("luxos-network-login")]), 1)
        # prihlaseno -> okno se zavre, upozorneni "Pripojeno"
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        self.assertTrue(self.wait_for(lambda: not os.path.exists(f"/proc/{login_pid}") or
                                      open(f"/proc/{login_pid}/stat").read().split()[2] == "Z", 5))
        self.assertTrue(self.wait_for(lambda: translation("Connected to the internet") in self.calls()[-1], 5))
        # upozorneni portalu zavrene, stav pro listu smazany
        self.assertTrue(self.wait_for(lambda: any(c[0] == "CloseNotification" for c in notifier.calls), 5), notifier.calls)
        self.assertFalse(os.path.exists(os.path.join(self.runtime, "luxos-portal")))
        # po prihlaseni jednou, nove pripojeni -> Sporic dat znovu (jen s priznakem datasaver)
        reapplied = lambda: self.calls().count("luxos-datasaver reapply")  # noqa: E731
        self.assertTrue(self.wait_for(lambda: reapplied() == 1, 5), self.calls())
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"ActiveConnections": GLib.Variant("ao", [])}, [])))
        self.assertTrue(self.wait_for(lambda: reapplied() == 2, 5))

    def test_portal_behind_vpn_dns(self):
        """NM hlasi jen omezene pripojeni (Tailscale DNS za portalem): portal najde luxos-portal-check."""
        nm = self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                          {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        notes = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        self.start_hub(FAKE_PORTAL="portal http://login.portal.test/guest 10.5.0.2", LUXOS_HUB_NOINET_DELAY="3")
        self.assertTrue(self.wait_for(lambda: any(c.startswith("luxos-network-login") for c in self.calls()), 8))
        login = [c for c in self.calls() if c.startswith("luxos-network-login")]
        self.assertEqual(login[0].split()[2:], ["http://login.portal.test/guest", "10.5.0.2"])
        self.assertTrue(self.wait_for(lambda: any(c[0] == "Notify" and c[1][3] == translation("Sign in to the network") for c in notes.calls), 5))
        # stav pro listu a Ovladaci centrum: adresa a IP portalu
        with open(os.path.join(self.runtime, "luxos-portal")) as f:
            self.assertEqual(f.read().split(), ["http://login.portal.test/guest", "10.5.0.2"])
        time.sleep(4.5)
        # portal: zadne "Bez internetu", okno jen jednou i pres dalsi kontroly
        self.assertFalse(any(translation("No internet connection") in c for c in self.calls()), self.calls())
        self.assertEqual(len([c for c in self.calls() if c.startswith("luxos-network-login")]), 1)
        login_pid = int(login[0].split()[1])
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        self.assertTrue(self.wait_for(lambda: not os.path.exists(f"/proc/{login_pid}") or
                                      open(f"/proc/{login_pid}/stat").read().split()[2] == "Z", 5))
        self.assertTrue(self.wait_for(lambda: translation("Connected to the internet") in self.calls()[-1], 5))

    def test_old_portal_clears_on_resume_and_primary_connection_change(self):
        nm_path = "/org/freedesktop/NetworkManager"
        nm_name = "org.freedesktop.NetworkManager"
        nm = self.service(nm_name, [(nm_path, NM_XML)],
                          {"State": GLib.Variant("u", 60), "Connectivity": GLib.Variant("u", 2),
                           "PrimaryConnection": GLib.Variant("o", nm_path + "/ActiveConnection/1")})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        login = self.service("org.freedesktop.login1", [("/org/freedesktop/login1", LOGIN_XML)])
        self.start_hub()
        state = os.path.join(self.runtime, "luxos-portal")

        def properties(**changes):
            nm.properties.update(changes)
            nm.emit(nm_path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                    GLib.Variant("(sa{sv}as)", (nm_name, changes, [])))

        def sleep(suspended):
            login.emit("/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                       GLib.Variant("(b)", (suspended,)))

        self.assertTrue(self.wait_for(lambda: os.path.exists(state), 5))
        sleep(True)
        self.assertTrue(self.wait_for(lambda: not os.path.exists(state), 4))
        # Connect while asleep without another manager event, then read the current state on wake.
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.properties["PrimaryConnection"] = GLib.Variant("o", nm_path + "/ActiveConnection/2")
        sleep(False)
        time.sleep(1.5)
        self.assertFalse(os.path.exists(state))
        properties(Connectivity=GLib.Variant("u", 2))
        self.assertTrue(self.wait_for(lambda: os.path.exists(state), 5))
        # Full connectivity may be unknown for a while on the next network.
        properties(PrimaryConnection=GLib.Variant("o", nm_path + "/ActiveConnection/3"),
                   Connectivity=GLib.Variant("u", 3))
        self.assertTrue(self.wait_for(lambda: not os.path.exists(state), 4))
        self.assertNotIn("LSL callback error", self.hub_err())

    def test_portal_reopen_after_window_closed(self):
        """Zavrene okno bez prihlaseni: portal trva (lista, stav), pripominka az po LUXOS_HUB_PORTAL_REMIND,
        jedna a bez smycky oken; tlacitko v upozorneni okno otevre znovu; restart hubu okno znovu neotevre."""
        nm = self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                          {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 2)})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        notes = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        state = os.path.join(self.runtime, "luxos-portal")

        def logins():
            return [c for c in self.calls() if c.startswith("luxos-network-login")]

        def portal_notes():
            return [(i, c) for i, c in enumerate(notes.calls) if c[0] == "Notify" and c[1][3] == translation("Sign in to the network")]

        self.start_hub(LUXOS_HUB_PORTAL_REMIND="3")
        self.assertTrue(self.wait_for(lambda: logins() and portal_notes(), 8))
        self.assertTrue(os.path.exists(state))
        nid = 41 + portal_notes()[0][0]
        # uzivatel zavre okno (bez prihlaseni) i upozorneni
        os.kill(int(logins()[0].split()[1]), signal.SIGTERM)
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "NotificationClosed",
                   GLib.Variant("(uu)", (nid, 2)))
        time.sleep(1.5)
        self.assertEqual(len(logins()), 1)                 # zadne nove okno samo od sebe
        self.assertEqual(len(portal_notes()), 1)           # pripominka jeste ne
        self.assertTrue(os.path.exists(state))             # lista porad ukazuje "Prihlasit se"
        # pripominka po limitu: jedno upozorneni, okno se samo neotevre
        self.assertTrue(self.wait_for(lambda: len(portal_notes()) == 2, 6), notes.calls)
        self.assertEqual(portal_notes()[1][1][1][1], 0)    # nove upozorneni (predchozi je zavrene)
        time.sleep(1.0)
        self.assertEqual(len(logins()), 1)
        self.assertEqual(len(portal_notes()), 2)
        # tlacitko "Prihlasit se" otevre okno znovu
        nid = 41 + portal_notes()[1][0]
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (nid, "default")))
        self.assertTrue(self.wait_for(lambda: len(logins()) == 2, 5), self.calls())
        # cizi id upozorneni se ignoruje
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (9999, "default")))
        time.sleep(1.0)
        self.assertEqual(len(logins()), 2)
        # dalsi pripominka az po dvojnasobku (6 s) a jen se zavrenym oknem: okno je otevrene -> nic
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "NotificationClosed",
                   GLib.Variant("(uu)", (nid, 2)))
        time.sleep(7.5)
        self.assertEqual(len(portal_notes()), 2, notes.calls)
        # restart hubu (aktualizace) za portalem: okno se znovu samo neotevre, stav zustava
        os.kill(int(logins()[1].split()[1]), signal.SIGTERM)
        self.hub.send_signal(signal.SIGTERM)
        self.hub.wait(5)
        self.start_hub(LUXOS_HUB_PORTAL_REMIND="2")
        time.sleep(2.0)
        self.assertEqual(len(logins()), 2)
        self.assertTrue(os.path.exists(state))
        self.assertTrue(self.wait_for(lambda: len(portal_notes()) == 3, 6), notes.calls)
        # prihlaseno: upozorneni zavrene, stav smazany, zadna dalsi pripominka
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        self.assertTrue(self.wait_for(lambda: any(c[0] == "CloseNotification" for c in notes.calls), 5), notes.calls)
        self.assertTrue(self.wait_for(lambda: not os.path.exists(state), 5))
        self.assertTrue(self.wait_for(lambda: translation("Connected to the internet") in self.calls()[-1], 5))
        time.sleep(3.0)
        self.assertEqual(len(portal_notes()), 3)
        err = self.hub_err()
        self.assertNotIn("LSL callback error", err, err)

    def test_portal_closes_manually_opened_window(self):
        """Okno spustene rucne (lista, Ovladaci centrum; pid soubor luxos-network-login) zavre hub po pripojeni."""
        nm = self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                          {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        # okno teto relace (stejne prostredi jako hub); okno jine relace hub nezavira
        manual = subprocess.Popen(["/bin/bash", "-c", "exec -a luxos-network-login sleep 60"], env=self.env())
        self.addCleanup(manual.kill)
        pidfile = os.path.join(self.runtime, "luxos-network-login.pid")
        with open(pidfile, "w") as f:
            f.write("%d\n" % manual.pid)
        # cizi proces s cizim jmenem v pid souboru se nezabiji
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.kill)
        self.start_hub(LUXOS_HUB_NOINET_DELAY="30")
        time.sleep(1.5)
        self.assertIsNone(manual.poll())
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        self.assertTrue(self.wait_for(lambda: manual.poll() is not None, 5))
        # ani okno jine relace (jiny displej, stejny XDG_RUNTIME_DIR a pid soubor)
        foreign = subprocess.Popen(["/bin/bash", "-c", "exec -a luxos-network-login sleep 60"], env=self.env(DISPLAY=":77"))
        self.addCleanup(foreign.kill)
        for proc in (other, foreign):
            with open(pidfile, "w") as f:
                f.write("%d\n" % proc.pid)
            for conn in (3, 4):
                nm.properties["Connectivity"] = GLib.Variant("u", conn)
                nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                        GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", conn)}, [])))
                time.sleep(1.5)
            self.assertIsNone(proc.poll())

    def test_limited_without_portal_still_warns(self):
        """Omezene pripojeni bez portalu (kontrola vraci none): po limitu upozorneni Bez internetu."""
        self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                     {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        self.start_hub(LUXOS_HUB_NOINET_DELAY="2")
        self.assertTrue(self.wait_for(lambda: any(translation("No internet connection") in c for c in self.calls()), 8))
        self.assertIn("luxos-portal-check", self.calls())
        self.assertFalse(any(c.startswith("luxos-network-login") for c in self.calls()))

    def test_no_internet_notice_waits_for_lasting_state(self):
        """Po prihlaseni NM chvili hlasi omezene pripojeni: bez upozorneni, kdyz se do limitu pripoji."""
        nm = self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                          {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        self.start_hub(LUXOS_HUB_NOINET_DELAY="4")
        time.sleep(2.0)
        nm.properties["Connectivity"] = GLib.Variant("u", 4)
        nm.emit("/org/freedesktop/NetworkManager", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", ("org.freedesktop.NetworkManager", {"Connectivity": GLib.Variant("u", 4)}, [])))
        time.sleep(5.0)
        self.assertFalse(any(translation("No internet connection") in c for c in self.calls()), self.calls())

    # ---- nedostatek pameti -------------------------------------------------------------------------------
    def test_low_memory_notification(self):
        earlyoom = self.service("net.nuetzlich.Fake", [("/", NM_XML)], {"State": GLib.Variant("u", 0), "Connectivity": GLib.Variant("u", 0)})
        self.start_hub()
        time.sleep(0.5)
        earlyoom.emit("/", "net.nuetzlich.SystemNotifications", "Notify",
                      GLib.Variant("(ss)", ("Low memory! Killing process 4242 firefox. ...", "")))
        self.assertTrue(self.wait_for(lambda: any("firefox" in c for c in self.calls()), 5))
        note = [c for c in self.calls() if c.startswith("notify-send")][0]
        self.assertIn("-u critical", note)
        # text odvozeny od nazvu programu nesmi notify-send brat jako volbu
        self.assertIn("-i dialog-warning -- " + translation("Memory is running low"), note)
        self.assertIn(translation("“%s” used too much memory and was closed so the computer would not freeze.").replace("%s", "firefox"), note)
        # davka stejnych signalu -> jedno upozorneni
        earlyoom.emit("/", "net.nuetzlich.SystemNotifications", "Notify", GLib.Variant("(ss)", ("process 4242 firefox;", "")))
        time.sleep(0.7)
        self.assertEqual(len([c for c in self.calls() if c.startswith("notify-send")]), 1)

    def test_fork_bomb_notification(self):
        """luxos-forkguard zastavil bombu: upozorneni jen pro vlastniho uzivatele."""
        guard = self.service("cz.luxos.FakeForkGuard", [("/cz/luxos/ForkGuard", NM_XML)], {"State": GLib.Variant("u", 0), "Connectivity": GLib.Variant("u", 0)})
        self.start_hub()
        time.sleep(0.5)
        # cizi uzivatel -> nic
        guard.emit("/cz/luxos/ForkGuard", "cz.luxos.ForkGuard", "Stopped", GLib.Variant("(suu)", ("lsh", 3828, os.getuid() + 1)))
        time.sleep(0.7)
        self.assertFalse(any(c.startswith("notify-send") for c in self.calls()), self.calls())
        guard.emit("/cz/luxos/ForkGuard", "cz.luxos.ForkGuard", "Stopped", GLib.Variant("(suu)", ("lsh", 3828, os.getuid())))
        self.assertTrue(self.wait_for(lambda: any(c.startswith("notify-send") for c in self.calls()), 5))
        note = [c for c in self.calls() if c.startswith("notify-send")][0]
        self.assertIn("-u critical", note)
        self.assertIn(translation("Runaway program stopped"), note)
        self.assertIn(translation("“%s” started thousands of processes and was stopped so the computer would not freeze.").replace("%s", "lsh"), note)

    # ---- Trezor --------------------------------------------------------------------------------------------
    def test_safe_locks_on_screen_lock_and_sleep(self):
        login = self.service("org.freedesktop.login1", [("/org/freedesktop/login1", LOGIN_XML)])
        saver = self.service("org.xfce.ScreenSaver", [("/org/xfce/ScreenSaver", NM_XML)], {"State": GLib.Variant("u", 0), "Connectivity": GLib.Variant("u", 0)})
        self.start_hub()
        self.assertTrue(self.wait_for(lambda: ("Inhibit", ("sleep", translation("Safe"), "Lock the Safe before sleep", "delay")) in login.calls, 5))
        saver.emit("/org/xfce/ScreenSaver", "org.xfce.ScreenSaver", "ActiveChanged", GLib.Variant("(b)", (True,)))
        self.assertTrue(self.wait_for(lambda: "luxos-safe lock --force" in self.calls(), 5))
        # volba "zamknout pri zamceni obrazovky" vypnuta -> nic
        with open(os.path.join(self.cfg, "safe.json"), "w") as f:
            json.dump({"lock_on_screen_lock": False}, f)
        saver.emit("/org/xfce/ScreenSaver", "org.xfce.ScreenSaver", "ActiveChanged", GLib.Variant("(b)", (True,)))
        time.sleep(0.7)
        self.assertEqual(self.calls().count("luxos-safe lock --force"), 1)
        # pred uspanim vzdy; po probuzeni novy inhibitor
        login.calls.clear()
        login.emit("/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", GLib.Variant("(b)", (True,)))
        self.assertTrue(self.wait_for(lambda: self.calls().count("luxos-safe lock --force") == 2, 5))
        login.emit("/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", GLib.Variant("(b)", (False,)))
        self.assertTrue(self.wait_for(lambda: any(c[0] == "Inhibit" for c in login.calls), 5))

    # ---- neuspavat pri prehravani ----------------------------------------------------------------------------
    def test_keep_awake_while_playing(self):
        xf = FakeXfconf(self.svc, self.address, {"lid-action-on-battery": 1, "lid-action-on-ac": 3,
                                                 "inactivity-on-battery": 30, "inactivity-on-ac": 14})
        self.services.append(type("S", (), {"close": lambda s: self.svc.run(xf.conn.close_sync, None)})())
        player = FakePlayer(self.svc, self.address, status="Playing")
        self.start_hub()
        override = os.path.join(self.cfg, "sleep-override")
        self.assertTrue(self.wait_for(lambda: os.path.exists(override), 8))
        vals = lambda: {k: (v.unpack() if hasattr(v, "unpack") else v) for k, v in xf.values.items()}  # noqa: E731
        self.assertEqual(vals(), {"lid-action-on-battery": 0, "lid-action-on-ac": 3, "inactivity-on-battery": 14, "inactivity-on-ac": 14})
        with open(override) as f:
            self.assertEqual(sorted(f.read().split()), ["inactivity-on-battery=30", "lid-action-on-battery=1"])
        player.set_status("Paused")
        self.assertTrue(self.wait_for(lambda: not os.path.exists(override), 8))      # po 1 s ticha (LUXOS_PLAYBACK_GRACE)
        self.assertEqual(vals(), {"lid-action-on-battery": 1, "lid-action-on-ac": 3, "inactivity-on-battery": 30, "inactivity-on-ac": 14})
        player.quit()

    def test_keep_awake_config_not_writable(self):
        # plny disk / ~/.config jen pro cteni: zaznam puvodnich hodnot nejde ulozit -> hub nespadne
        # a nastaveni uspavani nemeni (bez zaznamu by je po prehravani nevratil)
        start = {"lid-action-on-battery": 1, "lid-action-on-ac": 3, "inactivity-on-battery": 30, "inactivity-on-ac": 14}
        xf = FakeXfconf(self.svc, self.address, dict(start))
        self.services.append(type("S", (), {"close": lambda s: self.svc.run(xf.conn.close_sync, None)})())
        player = FakePlayer(self.svc, self.address, status="Playing")
        os.chmod(self.cfg, 0o500)
        self.addCleanup(os.chmod, self.cfg, 0o700)
        self.start_hub()
        time.sleep(3)
        self.assertIsNone(self.hub.poll(), self.hub_err())
        vals = {k: (v.unpack() if hasattr(v, "unpack") else v) for k, v in xf.values.items()}
        self.assertEqual(vals, start)
        player.quit()

    # ---- agent BlueZ ---------------------------------------------------------------------------------------------
    def test_bluetooth_agent_registers_and_answers(self):
        bluez = self.service("org.bluez", [("/org/bluez", BLUEZ_XML), ("/org/bluez/hci0/dev_AA", DEVICE_XML)],
                             {"Alias": GLib.Variant("s", "Sluchatka"), "Trusted": GLib.Variant("b", True)})
        self.start_hub()
        self.assertTrue(self.wait_for(lambda: ("RegisterAgent", ("/org/luxos/bluetooth/agent", "KeyboardDisplay")) in bluez.calls
                                      and ("RequestDefaultAgent", ("/org/luxos/bluetooth/agent",)) in bluez.calls, 8))
        # hub ma dve spojeni (session i system na teze sbernici) bez vlastniho jmena: agent je na tom,
        # ktere odpovi; kandidati podle PID
        names = self.svc.run(bluez.conn.call_sync, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "ListNames", None, None, 0, 2000, None).unpack()[0]

        def call_agent(method, params):
            for n in names:
                if not n.startswith(":"):
                    continue
                try:
                    pid = self.svc.run(bluez.conn.call_sync, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                       "GetConnectionUnixProcessID", GLib.Variant("(s)", (n,)), None, 0, 2000, None).unpack()[0]
                except (GLib.Error, AttributeError):
                    continue
                if pid != self.hub.pid:
                    continue
                try:
                    return bluez.conn.call_sync(n, "/org/luxos/bluetooth/agent", "org.bluez.Agent1", method, params, None, 0, 5000, None)
                except GLib.Error as e:
                    if "UnknownMethod" not in e.message and "objekt neexistuje" not in e.message:
                        raise
            self.fail("agent hubu nenalezen na sbernici")
        # duveryhodne zarizeni: AuthorizeService bez dialogu, Release bez odpovedi s hodnotou
        r = call_agent("AuthorizeService", GLib.Variant("(os)", ("/org/bluez/hci0/dev_AA", "0000110b-0000-1000-8000-00805f9b34fb")))
        self.assertEqual(r.unpack(), ())
        # sluzba LuxOS Companion: bez dialogu i u neduveryhodneho zarizeni (schvaluje ji aplikace sama)
        bluez.properties["Trusted"] = GLib.Variant("b", False)
        r = call_agent("AuthorizeService", GLib.Variant("(os)", ("/org/bluez/hci0/dev_AA", "AD9B7C10-6CE5-4F35-9952-728F760FCB70")))
        self.assertEqual(r.unpack(), ())
        # kod pro klavesnici: BlueZ vola DisplayPasskey s kazdou zadanou cislici a ceka na odpoved -
        # odpoved hned, jedno okno (ne vrstvene modalni dialogy), zavre ho Cancel
        for entered in range(3):
            r = call_agent("DisplayPasskey", GLib.Variant("(ouq)", ("/org/bluez/hci0/dev_AA", 123456, entered)))
            self.assertEqual(r.unpack(), ())
        if shutil.which("xdotool"):
            xenv = {"DISPLAY": DISPLAY, **({"XAUTHORITY": os.environ["XAUTHORITY"]} if "XAUTHORITY" in os.environ else {})}

            def windows():
                r = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(self.hub.pid)],
                                   capture_output=True, text=True, env=xenv)
                return r.stdout.split()
            self.assertTrue(self.wait_for(lambda: len(windows()) == 1, 8), windows())
            self.assertEqual(call_agent("Cancel", None).unpack(), ())
            self.assertTrue(self.wait_for(lambda: windows() == [], 8), windows())
        else:
            self.assertEqual(call_agent("Cancel", None).unpack(), ())
        # telefon zacal parovat sam (pocitac viditelny): dialog s kodem, Enter = Sparovat
        if shutil.which("xdotool"):
            import threading
            xenv = {"DISPLAY": DISPLAY, **({"XAUTHORITY": os.environ["XAUTHORITY"]} if "XAUTHORITY" in os.environ else {})}
            for answer, expect in (("Return", "ok"), ("Escape", "Rejected")):
                out = {}

                def run():
                    try:
                        out["r"] = call_agent("RequestConfirmation", GLib.Variant("(ou)", ("/org/bluez/hci0/dev_AA", 42))).unpack()
                    except GLib.Error as e:
                        out["e"] = e.message
                t = threading.Thread(target=run)
                t.start()

                def dialog():
                    r = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(self.hub.pid)],
                                       capture_output=True, text=True, env=xenv)
                    ids = r.stdout.split()
                    return ids[-1] if ids else None
                self.assertTrue(self.wait_for(dialog, 8), "dialog parovani se neukazal")
                subprocess.run(["xdotool", "windowfocus", "--sync", dialog()], env=xenv, capture_output=True)
                subprocess.run(["xdotool", "key", answer], env=xenv, capture_output=True)
                t.join(8)
                if expect == "ok":
                    self.assertEqual(out, {"r": ()})
                else:
                    self.assertIn(expect, out.get("e", ""))
        r = call_agent("Release", None)
        self.assertEqual(r.unpack(), ())

    # ---- Novinky LuxOS -------------------------------------------------------------------------------------------
    def test_news_check_after_login(self):
        """Po prihlaseni (LUXOS_HUB_NEWS_DELAY) jedno `luxos-news --check` v samostatnem procesu, hub bezi dal."""
        self.start_hub(LUXOS_HUB_NEWS_DELAY="1")

        def checks():
            return [c for c in self.calls() if c.startswith("luxos-news")]
        self.assertTrue(self.wait_for(lambda: len(checks()) == 1, 5), self.calls())
        self.assertEqual(checks(), ["luxos-news --check"])
        time.sleep(1.0)
        self.assertEqual(len(checks()), 1, "dalsi kontrola az po 15 min")
        self.assertEqual(self.hub.poll(), None)

    def test_news_check_by_wall_clock(self):
        """Dalsi kontrola Novinek podle stari stazeneho kanalu (skutecny cas, ne casovac GLib, ktery behem
        uspani stoji): cerstvy kanal -> nic, starsi nez 15 min -> luxos-news --check."""
        cache = os.path.join(self.home, ".cache", "luxos", "news.json")
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as f:
            f.write("{}")
        self.start_hub(LUXOS_HUB_NEWS_DELAY="1", LUXOS_HUB_NEWS_TICK="1")

        def checks():
            return [c for c in self.calls() if c.startswith("luxos-news")]
        self.assertTrue(self.wait_for(lambda: len(checks()) == 1, 5), self.calls())
        time.sleep(2.5)
        self.assertEqual(len(checks()), 1, "cerstvy kanal: bez dalsi kontroly")
        old = time.time() - 3700
        os.utime(cache, (old, old))
        self.assertTrue(self.wait_for(lambda: len(checks()) >= 2, 4), self.calls())

    # ---- relace na Waylandu: bez xfconf, xfwm4 a xfce4-panel ------------------------------------------------------
    def test_wayland_session_without_xfce(self):
        """WAYLAND_DISPLAY (soket neexistuje, GTK pak bere Xvfb): Nerusit z luxos-notify, inhibitor logind misto
        nastaveni xfce4-power-manager, zadne xfconf-query / xfce4-panel / xfwm4 ani reakce na signaly Xfconf."""
        start = {"lid-action-on-battery": 1, "lid-action-on-ac": 1, "inactivity-on-battery": 30, "inactivity-on-ac": 30}
        xf = FakeXfconf(self.svc, self.address, dict(start))
        self.services.append(type("S", (), {"close": lambda s: self.svc.run(xf.conn.close_sync, None)})())
        login = self.service("org.freedesktop.login1", [("/org/freedesktop/login1", LOGIN_XML)])
        notify = self.service("org.freedesktop.Notifications", [("/cz/luxos/NotificationHistory", HISTORY_XML)])
        self.service("org.freedesktop.NetworkManager", [("/org/freedesktop/NetworkManager", NM_XML)],
                     {"State": GLib.Variant("u", 70), "Connectivity": GLib.Variant("u", 3)})
        panel = self.service("org.xfce.Panel", [("/org/xfce/Panel", PANEL_XML)])
        player = FakePlayer(self.svc, self.address, status="Playing")
        # "spravce oken" po aktualizaci (jako test_wm_replaced_after_update): na Waylandu se nevymenuje
        wm_bin = os.path.join(self.home, "luxtestwm")
        shutil.copy("/usr/bin/sleep", wm_bin)
        wm = subprocess.Popen([wm_bin, "120"])
        self.addCleanup(wm.wait)
        self.addCleanup(wm.kill)
        fake_x = os.path.join(self.home, "bin")
        os.makedirs(fake_x)
        with open(os.path.join(fake_x, "xfwm4"), "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "xfwm4 $*" >>"$FAKE_LOG"\n')
        os.chmod(os.path.join(fake_x, "xfwm4"), 0o755)
        self.start_hub(WAYLAND_DISPLAY="luxos-test-none", PATH=fake_x + ":" + self.fake + ":/usr/bin:/bin",
                       LUXOS_HUB_UPDATE_CHECK="1", LUXOS_HUB_WM_NAME="luxtestwm", LUXOS_HUB_NO_WM_REPLACE="",
                       LUXOS_HUB_WALLSYNC_DELAY="100")
        os.unlink(wm_bin)
        self.assertTrue(self.wait_for(lambda: ("Inhibit", ("handle-lid-switch:idle", "LuxOS", "Media is playing", "block"))
                                      in login.calls, 8), login.calls)
        self.hub.send_signal(signal.SIGUSR1)
        self.assertTrue(self.wait_for(lambda: ("GetDoNotDisturb", ()) in notify.calls, 5), notify.calls)
        self.assertTrue(self.wait_for(lambda: any(translation("No internet connection") in c for c in self.calls()), 8))
        self.svc.run(xf.conn.emit_signal, None, "/org/xfce/Xfconf", "org.xfce.Xfconf", "PropertyChanged",
                     GLib.Variant("(ssv)", ("xfce4-desktop", "/backdrop/screen0/monitorVirtual-1/workspace0/last-image",
                                            GLib.Variant("s", "/x.jpg"))))
        player.set_status("Paused")
        time.sleep(4)            # ticho (LUXOS_PLAYBACK_GRACE), dve kontroly aktualizace, odklad tapety
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "sleep-override")))
        self.assertEqual({k: (v.unpack() if hasattr(v, "unpack") else v) for k, v in xf.values.items()}, start)
        self.assertEqual(panel.calls, [])
        bad = [c for c in self.calls() if c.split()[0] in ("xfconf-query", "xfce4-panel", "xfwm4")
               or c.startswith("luxos-appearance")]
        self.assertEqual(bad, [])
        self.assertIsNone(self.hub.poll(), self.hub_err())
        player.quit()

    # ---- tapeta prihlasovaci obrazovky ---------------------------------------------------------------------------
    def test_wallpaper_change_syncs_login_screen(self):
        """Zmena tapety plochy (xfconf xfce4-desktop .../last-image) -> jedno luxos-appearance greeter-sync."""
        xfconf = self.service("org.xfce.Xfconf", [("/org/xfce/Xfconf", XFCONF_SIGNAL_XML)])
        self.start_hub(LUXOS_HUB_WALLSYNC_DELAY="300")

        def emit(channel, prop, value):
            xfconf.emit("/org/xfce/Xfconf", "org.xfce.Xfconf", "PropertyChanged",
                        GLib.Variant("(ssv)", (channel, prop, GLib.Variant("s", value))))

        def syncs():
            return [c for c in self.calls() if c == "luxos-appearance greeter-sync"]
        # jine vlastnosti a kanaly nic nespousti
        emit("xfce4-desktop", "/backdrop/screen0/monitoreDP-1/workspace0/image-style", "5")
        emit("xfce4-panel", "/plugins/plugin-1/last-image", "x")
        time.sleep(1.0)
        self.assertEqual(syncs(), [])
        # davka zmen (vsechny monitory a plochy) -> jedno spusteni
        for mon in ("eDP-1", "HDMI-1"):
            for ws in range(4):
                emit("xfce4-desktop", f"/backdrop/screen0/monitor{mon}/workspace{ws}/last-image", "/usr/share/backgrounds/luxos/luxos-dark.jpg")
        self.assertTrue(self.wait_for(lambda: len(syncs()) == 1, 5), self.calls())
        time.sleep(0.8)
        self.assertEqual(len(syncs()), 1)
        # dalsi zmena pozdeji -> dalsi spusteni
        emit("xfce4-desktop", "/backdrop/screen0/monitoreDP-1/workspace0/last-image", "/usr/share/backgrounds/luxos/luxos-light.jpg")
        self.assertTrue(self.wait_for(lambda: len(syncs()) == 2, 5), self.calls())
        self.assertEqual(self.hub.poll(), None)

    def test_window_scaling_syncs_wm_theme(self):
        """Zmena meritka oken (xsettings /Gdk/WindowScalingFactor) -> luxos-appearance wm-theme (ramecky -xhdpi)."""
        xfconf = self.service("org.xfce.Xfconf", [("/org/xfce/Xfconf", XFCONF_SIGNAL_XML)])
        self.start_hub()

        def emit(channel, prop, value):
            xfconf.emit("/org/xfce/Xfconf", "org.xfce.Xfconf", "PropertyChanged",
                        GLib.Variant("(ssv)", (channel, prop, value)))

        def syncs():
            return [c for c in self.calls() if c == "luxos-appearance wm-theme"]
        emit("xsettings", "/Xft/DPI", GLib.Variant("i", 120))
        emit("xfwm4", "/Gdk/WindowScalingFactor", GLib.Variant("i", 2))
        time.sleep(1.0)
        self.assertEqual(syncs(), [])
        emit("xsettings", "/Gdk/WindowScalingFactor", GLib.Variant("i", 2))
        self.assertTrue(self.wait_for(lambda: len(syncs()) == 1, 5), self.calls())
        self.assertEqual(self.hub.poll(), None)

    # ---- LuxOS Care a Ovladace -----------------------------------------------------------------------------------
    def test_gpu_follows_power_profile(self):
        """Grafika podle rezimu napajeni: luxos-gpu apply po startu a po kazde zmene ActiveProfile (signal,
        bez dotazovani); oba objekty power-profiles-daemon hlasi zmenu jen jednim spustenim."""
        fake = os.path.join(self.home, "luxos-gpu")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "luxos-gpu $*" >>"$FAKE_LOG"\n')
        os.chmod(fake, 0o755)
        xml = """<node><interface name="org.freedesktop.UPower.PowerProfiles">
          <property name="ActiveProfile" type="s" access="read"/></interface></node>"""
        ppd = self.service("org.freedesktop.UPower.PowerProfiles", [("/org/freedesktop/UPower/PowerProfiles", xml),
                                                                    ("/net/hadess/PowerProfiles", xml)],
                           {"ActiveProfile": GLib.Variant("s", "balanced")})
        self.start_hub(LUXOS_GPU=fake)
        applies = lambda: [c for c in self.calls() if c.startswith("luxos-gpu")]
        self.assertTrue(self.wait_for(lambda: applies() == ["luxos-gpu apply"], 5), (self.calls(), self.hub_err()))
        changed = GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.PowerProfiles", {"ActiveProfile": GLib.Variant("s", "performance")}, []))
        ppd.emit("/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.DBus.Properties", "PropertiesChanged", changed)
        ppd.emit("/net/hadess/PowerProfiles", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                 GLib.Variant("(sa{sv}as)", ("net.hadess.PowerProfiles", {"ActiveProfile": GLib.Variant("s", "performance")}, [])))
        self.assertTrue(self.wait_for(lambda: len(applies()) == 2, 5), self.calls())
        time.sleep(1)
        self.assertEqual(applies(), ["luxos-gpu apply"] * 2)
        # jina zmena vlastnosti (bez ActiveProfile) nic nespusti
        ppd.emit("/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                 GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.PowerProfiles", {"PerformanceDegraded": GLib.Variant("s", "")}, [])))
        time.sleep(1)
        self.assertEqual(len(applies()), 2)
        self.assertNotIn("LSL callback error", self.hub_err())

    def test_lid_closed_on_battery_turns_on_battery_saver(self):
        """Zavreny vik na baterii a pocitac nespi -> po LUXOS_LID_SAVER_DELAY Sporic baterie; otevreni -> vypnout
        (jen ten zapnuty vikem). Kratke zavreni, napajeni ze site a vypnuta volba nic nezapnou."""
        fake = os.path.join(self.home, "luxos-powersaver")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "luxos-powersaver $*" >>"$FAKE_LOG"\n')
        os.chmod(fake, 0o755)
        xml = """<node><interface name="org.freedesktop.UPower">
          <property name="LidIsClosed" type="b" access="read"/><property name="OnBattery" type="b" access="read"/>
        </interface></node>"""
        up = self.service("org.freedesktop.UPower", [("/org/freedesktop/UPower", xml)],
                          {"LidIsClosed": GLib.Variant("b", False), "OnBattery": GLib.Variant("b", True)})
        mark = os.path.join(self.runtime, "luxos-powersaver-lid-on")

        def set_props(**values):
            changed = {}
            for k, v in values.items():
                up.properties[k] = GLib.Variant("b", v)
                changed[k] = GLib.Variant("b", v)
            up.emit("/org/freedesktop/UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                    GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower", changed, [])))
        saver = lambda: [c for c in self.calls() if c.startswith("luxos-powersaver")]
        self.start_hub(LUXOS_POWERSAVER=fake, LUXOS_LID_SAVER_DELAY="2")
        set_props(LidIsClosed=True)
        self.assertTrue(self.wait_for(lambda: saver() == ["luxos-powersaver on"], 6), (self.calls(), self.hub_err()))
        self.assertTrue(os.path.exists(mark))
        set_props(LidIsClosed=False)
        self.assertTrue(self.wait_for(lambda: saver()[-1:] == ["luxos-powersaver off"], 3), self.calls())
        self.assertFalse(os.path.exists(mark))
        # zavreni na chvili (do uspani / zpet otevreno) nic neprepne
        set_props(LidIsClosed=True)
        time.sleep(0.4)
        set_props(LidIsClosed=False)
        time.sleep(3)
        self.assertEqual(len(saver()), 2)
        # na nabijecce nic; odpojeni se zavrenym vikem -> zapnout, pripojeni -> vypnout
        set_props(OnBattery=False, LidIsClosed=True)
        time.sleep(3)
        self.assertEqual(len(saver()), 2)
        set_props(OnBattery=True)
        self.assertTrue(self.wait_for(lambda: saver()[-1:] == ["luxos-powersaver on"], 6), self.calls())
        set_props(OnBattery=False)
        self.assertTrue(self.wait_for(lambda: saver()[-1:] == ["luxos-powersaver off"], 3), self.calls())
        # Sporic zapnuty uzivatelem se nechava byt (a pak ho vik ani nevypne)
        cfg = os.path.join(self.home, ".config", "luxos")
        os.makedirs(cfg, exist_ok=True)
        open(os.path.join(cfg, "powersaver"), "w").close()
        set_props(OnBattery=True)
        time.sleep(3)
        set_props(LidIsClosed=False)
        time.sleep(0.5)
        self.assertEqual(len(saver()), 4)
        os.unlink(os.path.join(cfg, "powersaver"))
        # vypnuta volba (Baterie a napajeni)
        open(os.path.join(cfg, "powersaver-lid-off"), "w").close()
        set_props(LidIsClosed=True)
        time.sleep(3)
        self.assertEqual(len(saver()), 4)
        self.assertNotIn("LSL callback error", self.hub_err())

    def test_care_restart_notice_after_reboot(self):
        """Prechod/aktualizace jadra pred restartem: po restartu uz "Restartujte" nechodi."""
        notes = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        root = os.path.join(self.home, "root")
        os.makedirs(os.path.join(root, "var", "lib", "luxos-care"))
        os.makedirs(os.path.join(root, "proc"))
        now = int(time.time())
        with open(os.path.join(root, "proc", "stat"), "w") as f:
            f.write(f"cpu  1 2 3\nbtime {now - 30}\nprocesses 5\n")
        with open(os.path.join(root, "var", "lib", "luxos-care", "events.json"), "w") as f:
            json.dump({"seq": 2, "events": [{"seq": 1, "kind": "updated", "count": 0, "reboot": True, "time": now - 120},
                                            {"seq": 2, "kind": "problem", "title": "Disk %s is almost full", "args": ["/"], "time": now}]}, f)
        with open(os.path.join(root, "var", "lib", "luxos-care", "state.json"), "w") as f:
            json.dump({"problems": []}, f)
        self.start_hub()
        self.assertTrue(self.wait_for(lambda: any(c[1][3] == translation("LuxOS found a problem")
                                                  for c in notes.calls if c[0] == "Notify"), 10), notes.calls)
        time.sleep(0.5)
        titles = [c[1][3] for c in notes.calls if c[0] == "Notify"]
        self.assertNotIn(translation("Restart to finish the kernel update"), titles)
        self.assertNotIn(translation("LuxOS was updated"), titles)

    def test_firewall_notifications(self):
        """Zablokovany program (requests.json od luxos-firewall-watch) -> upozorneni; Povolit = pkexec allow --from lan,
        Nechat blokovane = firewall-ignored; uz povolene, ignorovane, stare a Tailscale s duverou se neoznamuji."""
        notes = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        run = os.path.join(self.home, "fwrun")
        os.makedirs(run)
        conf = os.path.join(self.home, "firewall.json")
        with open(conf, "w") as f:
            json.dump({"enable": True, "trust_tailscale": False, "allow": [{"port": "8080", "proto": "tcp", "from": "lan"}]}, f)
        os.makedirs(self.cfg, exist_ok=True)
        with open(os.path.join(self.cfg, "firewall-ignored"), "w") as f:
            f.write("9999/tcp\n")
        now = int(time.time())
        entries = [{"port": 5432, "proto": "tcp", "app": "Podman", "src": "192.168.1.20", "lan": True, "tailscale": False, "time": now},
                   {"port": 8080, "proto": "tcp", "app": "node", "src": "192.168.1.20", "lan": True, "tailscale": False, "time": now},
                   {"port": 9999, "proto": "tcp", "app": "x", "src": "192.168.1.20", "lan": True, "tailscale": False, "time": now},
                   {"port": 7000, "proto": "tcp", "app": "old", "src": "192.168.1.20", "lan": True, "tailscale": False, "time": now - 7200},
                   {"port": 3000, "proto": "tcp", "app": "node", "src": "100.90.1.3", "lan": False, "tailscale": True, "time": now}]
        with open(os.path.join(run, "requests.json"), "w") as f:
            json.dump(entries, f)
        self.start_hub(LUXOS_FIREWALL_RUN_DIR=run, LUXOS_FIREWALL_CONFIG=conf, LUXOS_FIREWALL_DELAY="1")
        self.assertTrue(self.wait_for(lambda: len([c for c in notes.calls if c[0] == "Notify" and c[1][2] == "firewall"]) >= 2, 10), notes.calls)
        time.sleep(1)
        notify = [c[1] for c in notes.calls if c[0] == "Notify" and c[1][2] == "firewall"]
        titles = [n[3] for n in notify]
        podman = translation("%s wants to accept connections from the network").replace("%s", translation("A container (Podman)"))
        self.assertIn(podman, titles)
        self.assertIn(translation("%s wants to accept connections from the network").replace("%s", "node"), titles)
        self.assertEqual(len(notify), 2, titles)                      # 8080 povoleny, 9999 ignorovany, 7000 stary
        ts = [n for n in notify if "100.90.1.3" in n[4]][0]
        self.assertNotIn("allow", ts[5])                               # Tailscale: jen Nastaveni, ne Povolit
        self.assertIn("allow", [n for n in notify if n[3] == podman][0][5])
        allnotes = [c[1] for c in notes.calls if c[0] == "Notify"]
        ids = {n[3]: 41 + i for i, n in enumerate(allnotes)}
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (ids[podman], "allow")))
        self.assertTrue(self.wait_for(lambda: "pkexec /usr/bin/luxos-firewall allow 5432/tcp --from lan --app Podman" in self.calls(), 5),
                        self.calls())
        tsid = [41 + i for i, n in enumerate(allnotes) if "100.90.1.3" in n[4]][0]
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (tsid, "keep")))
        ignored = os.path.join(self.cfg, "firewall-ignored")
        self.assertTrue(self.wait_for(lambda: "3000/tcp" in open(ignored).read(), 5))
        # po Povolit potvrzeni "... muze prijimat spojeni"
        self.assertTrue(self.wait_for(lambda: any(c[1][3] == translation("%s can now accept connections").replace("%s", translation("A container (Podman)"))
                                                  for c in notes.calls if c[0] == "Notify"), 5))
        # nova zadost (atomicky zapis jako root) -> dalsi upozorneni; uz oznamene se neopakuji
        entries.append({"port": 5173, "proto": "tcp", "app": "vite", "src": "fd00::5", "lan": True, "tailscale": False, "time": now})
        with open(os.path.join(run, "requests.json.tmp"), "w") as f:
            json.dump(entries, f)
        os.replace(os.path.join(run, "requests.json.tmp"), os.path.join(run, "requests.json"))
        self.assertTrue(self.wait_for(lambda: any("vite" in c[1][3] for c in notes.calls if c[0] == "Notify"), 8))
        time.sleep(1)
        wants = translation("%s wants to accept connections from the network").replace("%s", "")
        asked = [c[1][3] for c in notes.calls if c[0] == "Notify" and wants.strip() in c[1][3]]
        self.assertEqual(len(asked), 3, asked)
        with open(os.path.join(self.runtime, "luxos-firewall-notified")) as f:
            self.assertEqual(sorted(f.read().split()), ["3000/tcp", "5173/tcp", "5432/tcp"])

    def test_care_and_drivers_notifications(self):
        notes = self.service("org.freedesktop.Notifications", [("/org/freedesktop/Notifications", NOTIFY_XML)])
        root = os.path.join(self.home, "root", "var", "lib", "luxos-care")
        os.makedirs(root)
        now = int(time.time())
        with open(os.path.join(root, "events.json"), "w") as f:
            json.dump({"seq": 2, "events": [{"seq": 1, "kind": "updated", "count": 7, "time": now - 60},
                                            {"seq": 2, "kind": "problem", "title": "Disk %s is almost full", "args": ["/"], "time": now}]}, f)
        with open(os.path.join(root, "state.json"), "w") as f:
            json.dump({"problems": [{"id": "p1", "title": "x", "ai": {"request_id": "0123456789ab", "status": "pending", "options": []}}]}, f)
        os.makedirs(os.path.join(self.home, "root", "var", "lib", "lux", "local", "intel-ucode-20250812-1"))
        os.makedirs(os.path.join(self.home, "root", "proc", "sys", "kernel", "random"))
        with open(os.path.join(self.home, "root", "proc", "sys", "kernel", "random", "boot_id"), "w") as f:
            f.write("boot-1\n")
        self.start_hub()
        self.assertTrue(self.wait_for(lambda: len([c for c in notes.calls if c[0] == "Notify"]) >= 3, 10), notes.calls)
        titles = [c[1][3] for c in notes.calls if c[0] == "Notify"]
        self.assertIn(translation("LuxOS was updated"), titles)
        self.assertIn(translation("LuxOS found a problem"), titles)
        self.assertIn(translation("Additional drivers are available"), titles)
        bodies = [c[1][4] for c in notes.calls if c[0] == "Notify"]
        self.assertIn(translation("%d packages were updated.").replace("%d", "7"), bodies)
        self.assertTrue(any("Grafika NVIDIA" in b for b in bodies))
        self.assertTrue(self.wait_for(lambda: "care-ask 0123456789ab" in self.calls() and "drivers-check --json" in self.calls(), 5))
        drv = [c for c in notes.calls if c[0] == "Notify" and c[1][3] == translation("Additional drivers are available")]
        self.assertEqual(len(drv), 1)
        self.assertTrue(drv[0][1][4].startswith("Grafika NVIDIA\n"), drv[0][1][4])      # jen zarizeni bez ovladace
        with open(os.path.join(self.cache, "drivers-checked")) as f:
            self.assertEqual(f.read().strip(), "boot-1")
        # odpoved "neprihlasen" -> dalsi upozorneni s vyzvou k prihlaseni
        self.assertTrue(self.wait_for(lambda: any(translation("Sign in to LuxAI to let LuxOS fix unknown problems.") in c[1][4]
                                                  for c in notes.calls if c[0] == "Notify"), 5))
        with open(os.path.join(self.cache, "care-seen")) as f:
            self.assertEqual(f.read().strip(), "2")
        with open(os.path.join(self.cache, "care-ai-asked")) as f:
            self.assertEqual(f.read().split(), ["0123456789ab"])
        # akce upozorneni: "open" u Care otevre luxos-update (po aktualizaci s rozbalenym nejnovejsim
        # zaznamem historie, u problemu jen okno), "ignore" u Ovladacu zapise odmitnute baliky
        ids = {c[1][3]: 41 + i for i, c in enumerate(notes.calls) if c[0] == "Notify"}
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (ids[translation("LuxOS was updated")], "open")))
        self.assertTrue(self.wait_for(lambda: "luxos-update --latest update" in self.calls(), 5), self.calls())
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (ids[translation("LuxOS found a problem")], "default")))
        self.assertTrue(self.wait_for(lambda: "luxos-update " in self.calls(), 5), self.calls())
        notes.emit("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                   GLib.Variant("(us)", (ids[translation("Additional drivers are available")], "ignore")))
        ignored = os.path.join(self.cfg, "drivers-ignored")
        self.assertTrue(self.wait_for(lambda: os.path.exists(ignored), 5))
        with open(ignored) as f:
            self.assertEqual(f.read().strip(), "nvidia-open-dkms nvidia-utils")
        # nova udalost v souboru -> dalsi upozorneni (sledovani slozky)
        before = len(notes.calls)
        with open(os.path.join(root, "events.json.tmp"), "w") as f:
            json.dump({"seq": 3, "events": [{"seq": 3, "kind": "updates_available", "count": 4, "time": now}]}, f)
        os.replace(os.path.join(root, "events.json.tmp"), os.path.join(root, "events.json"))
        self.assertTrue(self.wait_for(lambda: len(notes.calls) > before, 8))
        self.assertEqual(notes.calls[-1][1][3], translation("Updates are available"))


    # ---- zvuk: automaticke prepnuti vystupu ------------------------------------------------------------
    def test_audio_switch_runs_helper_on_card_events(self):
        """pactl subscribe: zmena karty (HDMI monitoru) spusti pomocny program, zmena hlasitosti ne."""
        fake = os.path.join(self.home, "audio-bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "pactl"), "w") as f:
            f.write('#!/bin/sh\n[ "$1" = subscribe ] || exit 0\n'
                    'echo "subscribe $LC_ALL" >>"$FAKE_LOG"\n'
                    'sleep 1\necho "Event \'change\' on sink #5"\nsleep 1.5\n'
                    'echo "Event \'change\' on card #47"\necho "Event \'change\' on card #47"\n'
                    'echo "Event \'new\' on sink #80"\nexec sleep 30\n')
        os.chmod(os.path.join(fake, "pactl"), 0o755)
        helper = os.path.join(self.home, "audio-helper")
        with open(helper, "w") as f:
            f.write('#!/bin/sh\necho "audio-$1" >>"$FAKE_LOG"\n')
        os.chmod(helper, 0o755)
        self.start_hub(PATH=fake + ":" + self.fake + ":/usr/bin:/bin", LUXOS_AUDIO_HELPER=helper)
        checks = lambda: [c for c in self.calls() if c == "audio-check"]
        self.assertTrue(self.wait_for(lambda: "subscribe C" in self.calls(), 5), self.calls())
        self.assertTrue(self.wait_for(lambda: len(checks()) >= 1, 5), self.calls())   # stav po prihlaseni
        time.sleep(1.2)                                  # zmena hlasitosti (sink #5) nic nespusti
        self.assertEqual(len(checks()), 1, self.calls())
        self.assertTrue(self.wait_for(lambda: len(checks()) == 2, 5), self.calls())   # davka udalosti -> jedna kontrola
        time.sleep(1.0)
        self.assertEqual(len(checks()), 2, self.calls())

    # ---- zmena casu (letni/zimni) ----------------------------------------------------------------------
    def time_change_hub(self, tz, local, **extra):
        """Hub s "ted" posunutym na mistni cas `local` (rok, mesic, den, hodina, minuta) v pasmu tz."""
        from datetime import datetime
        from zoneinfo import ZoneInfo
        target = datetime(*local, tzinfo=ZoneInfo(tz)).timestamp()
        return self.start_hub(TZ=tz, LUXOS_TIME_OFFSET=str(int(target - time.time())), LUXOS_TIMECHANGE_DELAY="1", **extra)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def time_notes(self):
        return [c for c in self.calls() if c.startswith("notify-send") and "preferences-system-time" in c]

    def test_time_change_evening_before_and_morning_after(self):
        # 25. 10. 2026 ve 3:00 SELC -> 2:00 SEC; vecer predtim upozorneni s tlacitkem Vypnout
        self.time_change_hub("Europe/Prague", (2026, 10, 24, 19, 0))
        self.assertTrue(self.wait_for(lambda: self.time_notes(), 8), self.calls())
        note = self.time_notes()[0]
        self.assertIn(translation("Winter time starts tonight"), note)
        self.assertIn(translation("Clocks go back from %s to %s. Your computer changes the time automatically.")
                      .replace("%s", "03:00", 1).replace("%s", "02:00", 1), note)
        self.assertIn("-A off=" + translation("Turn Off"), note)
        with open(os.path.join(self.cfg, "time-change.state")) as f:
            self.assertEqual(f.read(), "BEFORE=1792890000\n")
        # znovu po probuzeni: uz neupozorni
        self.hub.send_signal(signal.SIGTERM)
        self.hub.wait(5)
        self.time_change_hub("Europe/Prague", (2026, 10, 24, 22, 0))
        time.sleep(2.5)
        self.assertEqual(len(self.time_notes()), 1)
        # rano po zmene
        self.hub.send_signal(signal.SIGTERM)
        self.hub.wait(5)
        self.time_change_hub("Europe/Prague", (2026, 10, 25, 9, 30))
        self.assertTrue(self.wait_for(lambda: len(self.time_notes()) == 2, 8), self.calls())
        self.assertIn(translation("Winter time has started"), self.time_notes()[1])
        self.assertIn(translation("Clocks went back from %s to %s.").replace("%s", "03:00", 1).replace("%s", "02:00", 1),
                      self.time_notes()[1])

    def test_time_change_spring_timer_and_turn_off(self):
        # 10 s pred 18:00 den pred letnim casem: upozorni casovac; tlacitko Vypnout zapise TIME_CHANGE=0
        answer = os.path.join(self.home, "answer")
        os.makedirs(answer)
        with open(os.path.join(answer, "notify-send"), "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "notify-send $*" >>"$FAKE_LOG"\ncase "$*" in *off=*) echo off;; esac\n')
        os.chmod(os.path.join(answer, "notify-send"), 0o755)
        with open(os.path.join(self.cfg, "notifications.conf"), "w") as f:
            f.write("OTHER=1\n")
        self.time_change_hub("America/New_York", (2027, 3, 13, 17, 59, 50), PATH=answer + ":" + self.env()["PATH"])
        time.sleep(1.5)
        self.assertEqual(self.time_notes(), [])
        self.assertTrue(self.wait_for(lambda: self.time_notes(), 15), self.calls())
        note = self.time_notes()[0]
        self.assertIn(translation("Summer time starts tonight"), note)
        self.assertIn(translation("Clocks go forward from %s to %s. Your computer changes the time automatically.")
                      .replace("%s", "02:00", 1).replace("%s", "03:00", 1), note)
        conf = os.path.join(self.cfg, "notifications.conf")
        self.assertTrue(self.wait_for(lambda: "TIME_CHANGE=0" in self.read(conf), 5))
        with open(conf) as f:
            self.assertEqual(f.read(), "OTHER=1\nTIME_CHANGE=0\n")

    def test_time_change_negative_dst_zones(self):
        # Dublin: zimni GMT ma v tzdata priznak DST, letni IST ne - v breznu se nesmi hlasit zimni cas
        self.time_change_hub("Europe/Dublin", (2026, 3, 28, 19, 0))
        self.assertTrue(self.wait_for(lambda: self.time_notes(), 8), self.calls())
        note = self.time_notes()[0]
        self.assertNotIn(translation("Winter time starts tonight"), note)
        self.assertIn(translation("The time changes tonight"), note)
        self.assertIn(translation("Clocks go forward from %s to %s. Your computer changes the time automatically.")
                      .replace("%s", "01:00", 1).replace("%s", "02:00", 1), note)

    def test_time_change_off_and_zones_without_change(self):
        with open(os.path.join(self.cfg, "notifications.conf"), "w") as f:
            f.write("TIME_CHANGE=0\n")
        self.time_change_hub("Europe/Prague", (2026, 10, 24, 19, 0))
        time.sleep(2.5)
        self.assertEqual(self.time_notes(), [])
        self.hub.send_signal(signal.SIGTERM)
        self.hub.wait(5)
        os.unlink(os.path.join(self.cfg, "notifications.conf"))
        self.time_change_hub("Asia/Tokyo", (2026, 10, 24, 19, 0))
        time.sleep(2.5)
        self.assertEqual(self.time_notes(), [])
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "time-change.state")))


if __name__ == "__main__":
    unittest.main()
