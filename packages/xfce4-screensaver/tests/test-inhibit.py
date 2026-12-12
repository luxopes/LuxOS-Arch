#!/usr/bin/env python3
"""LuxOS - org.freedesktop.ScreenSaver v xfce4-screensaver (luxos-freedesktop-screensaver.patch).

    python3 packages/xfce4-screensaver/tests/test-inhibit.py --daemon ROOT/usr/bin/xfce4-screensaver

Vlastni Xvfb, vlastni session D-Bus (bez aktivace sluzeb), docasny HOME, vlastni systemova sbernice
s napodobenym logind.
xfce4-power-manager je napodobeny: eviduje Inhibit/UnInhibit a hned vola zpet Inhibit na org.xfce.ScreenSaver
jako ten skutecny, takze se overi i to, ze nevznikne smycka.
"""
import argparse
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from gi.repository import Gio, GLib

FDO, XFCE, PM = "org.freedesktop.ScreenSaver", "org.xfce.ScreenSaver", "org.freedesktop.PowerManagement"
PM_XML = """<node><interface name="org.freedesktop.PowerManagement.Inhibit">
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="out"/></method>
<method name="UnInhibit"><arg type="u" direction="in"/></method></interface></node>"""
fail = 0


def check(cond, what):
    global fail
    print(("ok    " if cond else "FAIL  ") + what, flush=True)
    fail += not cond


def spin(cond, limit=6.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        while GLib.MainContext.default().iteration(False):
            pass
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


class Power:
    """Napodobeny spravce napajeni."""

    def __init__(self, address):
        self.bus = connect(address)
        self.held, self.calls, self.cookie, self.saver = {}, 0, 100, 0
        node = Gio.DBusNodeInfo.new_for_xml(PM_XML)
        self.bus.register_object("/org/freedesktop/PowerManagement/Inhibit", node.interfaces[0], self.on_call, None, None)
        self.name()

    def name(self, method="RequestName", args=GLib.Variant("(su)", (PM, 0))):
        self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method, args, None, 0, 5000)

    def on_call(self, _bus, _sender, _path, _iface, method, params, inv):
        if method == "Inhibit":
            self.calls += 1
            self.cookie += 1
            self.held[self.cookie] = params.unpack()[0]
            # skutecny xfce4-power-manager synchronne vola sporic zpet
            self.saver = self.bus.call_sync(XFCE, "/org/xfce/ScreenSaver", XFCE, "Inhibit",
                                            GLib.Variant("(ss)", ("libxfce4ui", "Inhibit requested")), None, 0, 5000).unpack()[0]
            inv.return_value(GLib.Variant("(u)", (self.cookie,)))
        else:
            self.held.pop(params.unpack()[0], None)
            if not self.held and self.saver:
                self.bus.call_sync(XFCE, "/org/xfce/ScreenSaver", XFCE, "UnInhibit", GLib.Variant("(u)", (self.saver,)), None, 0, 5000)
                self.saver = 0
            inv.return_value(None)


class Logind:
    """Napodobeny logind: Inhibit vrati konec roury, otevrene inhibitory se poznaji podle druheho konce.

    Vlastni vlakno: sporic na nej ceka a napodobeny spravce napajeni mezitim ceka na sporic."""

    def __init__(self, address):
        self.pipes = []
        ready = threading.Event()
        threading.Thread(target=self.run, args=(address, ready), daemon=True).start()
        ready.wait(10)

    def run(self, address, ready):
        context = GLib.MainContext.new()
        context.push_thread_default()
        self.bus = connect(address)
        node = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.freedesktop.login1.Manager"><method name="Inhibit">
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="h" direction="out"/></method></interface></node>""")
        self.bus.register_object("/org/freedesktop/login1", node.interfaces[0], self.on_call, None, None)
        self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                           GLib.Variant("(su)", ("org.freedesktop.login1", 0)), None, 0, 5000)
        ready.set()
        GLib.MainLoop.new(context, False).run()

    def on_call(self, _bus, _sender, _path, _iface, _method, params, inv):
        r, w = os.pipe()
        self.pipes.append((params.unpack()[0], r))
        inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), Gio.UnixFDList.new_from_array([w]))
        del inv

    def idle(self):
        """Kolik inhibitoru "idle" jeste drzi sporic."""
        return sum(1 for what, r in self.pipes if what == "idle" and not select.select([r], [], [], 0)[0])


def start_bus(conf, procs):
    proc = subprocess.Popen(["dbus-daemon", "--config-file", str(conf), "--nofork", "--print-address"],
                            stdout=subprocess.PIPE, text=True)
    procs.append(proc)
    return proc.stdout.readline().strip()


def connect(address):
    return Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


def call(bus, method, args=None, name=FDO, path="/org/freedesktop/ScreenSaver", iface=None):
    """Volani bez zablokovani: napodobeny spravce napajeni bezi ve stejne smycce."""
    out = []
    bus.call(name, path, iface or name, method, args, None, 0, 5000, None, lambda b, r: out.append(finish(b, r)))
    spin(lambda: out)
    return out[0] if out else "timeout"


def finish(bus, result):
    try:
        return bus.call_finish(result).unpack()
    except GLib.Error as e:
        return e.message


def inhibitors(bus):
    reply = call(bus, "GetInhibitors", name=XFCE, path="/org/xfce/ScreenSaver")
    return reply[0] if isinstance(reply, tuple) else reply


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daemon", required=True)
    daemon = ap.parse_args().daemon
    tmp = Path(tempfile.mkdtemp(prefix="saver-"))
    procs = []
    try:
        r, w = os.pipe()
        procs.append(subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "800x600x24", "-nolisten", "tcp"],
                                      pass_fds=(w,), stderr=subprocess.DEVNULL))
        os.close(w)
        display = ":" + os.read(r, 16).decode().strip()
        conf = tmp / "bus.conf"
        conf.write_text('<busconfig><type>session</type><listen>unix:dir=%s</listen><policy context="default">'
                        '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>' % tmp)
        address, system = start_bus(conf, procs), start_bus(conf, procs)
        logind = Logind(system)
        env = {"PATH": "/usr/bin", "HOME": str(tmp), "DISPLAY": display, "GDK_BACKEND": "x11", "LANG": "C.UTF-8",
               "DBUS_SESSION_BUS_ADDRESS": address, "DBUS_SYSTEM_BUS_ADDRESS": system,
               "XDG_RUNTIME_DIR": str(tmp), "GSETTINGS_BACKEND": "memory"}
        log = open(tmp / "log", "w")
        power = Power(address)
        app = connect(address)
        saver = subprocess.Popen([daemon], env=env, stdout=log, stderr=log)
        procs.append(saver)

        def owned():
            return call(app, "NameHasOwner", GLib.Variant("(s)", (FDO,)), "org.freedesktop.DBus", "/org/freedesktop/DBus") == (True,)
        check(spin(owned, 10), "org.freedesktop.ScreenSaver ma vlastnika")
        if saver.poll() is not None or not owned():
            print((tmp / "log").read_text()[-2000:])
            return 1
        args = GLib.Variant("(ss)", ("player", "video"))
        check(call(app, "GetActive") == (False,), "GetActive")
        check("freedesktop.ScreenSaver" in str(call(app, "Introspect", iface="org.freedesktop.DBus.Introspectable")), "introspekce")

        cookie = call(app, "Inhibit", args)
        check(isinstance(cookie, tuple) and cookie[0] > 0, "Inhibit vrati cookie")
        check(spin(lambda: list(power.held.values()) == ["player"]), "zadost dostal i spravce napajeni")
        check(len(inhibitors(app)) == 2, "v seznamu aplikace a spravce napajeni")
        spin(lambda: False, 1)
        check(power.calls == 1, "bez smycky (jedna zadost)")
        call(app, "UnInhibit", GLib.Variant("(u)", cookie))
        check(spin(lambda: not power.held) and spin(lambda: inhibitors(app) == []), "UnInhibit uvolni vse")
        check(spin(lambda: logind.pipes and logind.idle() == 0), "UnInhibit uvolni i inhibitor logind")

        first, second = connect(address), connect(address)
        a = call(first, "Inhibit", args, path="/ScreenSaver")
        check(isinstance(a, tuple), "Inhibit na ceste /ScreenSaver")
        call(second, "Inhibit", args)
        spin(lambda: power.held)
        first.close_sync()
        spin(lambda: False, 0.5)
        check(len(power.held) == 1 and len(inhibitors(app)) == 2, "odpojeni jednoho ze dvou klientu drzi dal")
        second.close_sync()
        check(spin(lambda: not power.held) and spin(lambda: inhibitors(app) == []), "odpojeni klienta bez UnInhibit uvolni vse")
        check(spin(lambda: logind.idle() == 0), "odpojeni klienta uvolni i inhibitor logind")

        cookie = call(app, "Inhibit", args)
        spin(lambda: power.held)
        power.held.clear()
        power.name("ReleaseName", GLib.Variant("(s)", (PM,)))
        spin(lambda: False, 0.3)
        power.name()
        check(spin(lambda: len(power.held) == 1), "po restartu spravce napajeni se zadost obnovi")
        call(app, "UnInhibit", GLib.Variant("(u)", cookie))
        check(spin(lambda: not power.held), "a uvolni")

        for _ in range(20):
            c = call(app, "Inhibit", args)
            call(app, "UnInhibit", GLib.Variant("(u)", c))
        spin(lambda: False, 0.5)
        check(not power.held and inhibitors(app) == [], "rychle stridani nic nenecha viset")
        check(not isinstance(call(app, "Quit"), tuple), "Quit pres standardni jmeno neni")
        check(call(app, "GetActive", name=XFCE, path="/org/xfce/ScreenSaver") == (False,), "puvodni org.xfce.ScreenSaver funguje dal")
        check(saver.poll() is None, "sporic bezi")
        return 1 if fail else 0
    finally:
        for p in reversed(procs):
            p.terminate()
            p.wait(5)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
