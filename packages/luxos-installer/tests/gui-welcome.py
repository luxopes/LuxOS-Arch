#!/usr/bin/env python3
"""LuxOS installer - uvitaci obrazovka a stranka Klavesnice a cas v GUI bez instalace (virtualni displej):

    env -u DISPLAY xvfb-run -a dbus-run-session -- python3 packages/luxos-installer/tests/gui-welcome.py

1) uvitaci obrazovka pres cele okno (bez postranniho panelu a spodni listy), kontrola pocitace
   (internet, disk, pamet vcetne cekani a problemu), vyber jazyka, Nainstalovat / Nejdriv vyzkouset,
   Pokrocile moznosti (OEM, firemni sit),
2) klavesnice a casove pasmo na jedne strance, Zmenit… odkryje seznam, nezjistene pasmo ma seznam otevreny,
3) kroky v postrannim panelu (bez uvitaci obrazovky, bez Firemni site bez vyzadani).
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
import os
import sys
import time
from importlib.machinery import SourceFileLoader

if "xvfb-run" not in os.environ.get("XAUTHORITY", "") and os.environ.get("LUXOS_TEST_X") != "1":
    sys.exit("Run under xvfb-run (or LUXOS_TEST_X=1 in a VM) - never on a real display.")

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(HERE, "..", "files")
I18N = os.path.join(HERE, "..", "..", "luxos-i18n", "files")
os.environ.update({"LUXOS_INSTALL_FAKE": "1", "LANG": "en_US.UTF-8"})
os.environ.setdefault("LUXOS_I18N_DIR", I18N)
sys.path.insert(0, I18N)
sys.path.insert(0, FILES)
gui = SourceFileLoader("luxos_install_gui", os.path.join(FILES, "luxos-install-gui")).load_module()
Gtk, GLib = gui.Gtk, gui.GLib

FAILS = []


def check(desc, cond, extra=""):
    print(("ok    " if cond else "FAIL  ") + desc + (f"\n      {extra}" if extra and not cond else ""))
    if not cond:
        FAILS.append(desc)


def pump(sec=0.0):
    end = time.monotonic() + sec
    while True:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if time.monotonic() >= end:
            break
        time.sleep(0.02)


def walk(w):
    yield w
    if isinstance(w, Gtk.Container):
        for c in w.get_children():
            yield from walk(c)


def labels(w):
    return " | ".join(c.get_text() for c in walk(w) if isinstance(c, Gtk.Label) and c.get_mapped())


def button(win, text):
    return next((b for b in walk(win.scroll) if isinstance(b, Gtk.Button) and b.get_label() == text), None)


def welcome():
    print("## Uvitaci obrazovka")
    gui.Installer.background_checks = lambda self: None     # kontroly ridi test
    win = gui.Installer()
    pump(0.2)
    check("zacina uvitaci obrazovkou", win.current() == "welcome")
    check("pres cele okno (bez kroku a karty pruvodce)", win.root_stack.get_visible_child_name() == "hero")
    page = win.scroll.get_child().get_child()
    check("pozadi uvitaci obrazovky (styl hero)", page.get_style_context().has_class("hero"))
    text = labels(win.scroll)
    check("nadpis a co se stane", "Welcome to LuxOS" in text and "about 10 minutes" in text, text)
    check("uklidneni: disk se zatim nemeni", "Nothing is written to your disk until you confirm it at the end." in text)
    check("kontrola: ceka na internet a disky", "Checking the internet connection…" in text
          and "Looking for disks…" in text, text)

    win.load_disks = lambda: None           # disky nastavuje test
    win.disks = []
    win.checked((False, False), None)       # bez internetu
    win.render()
    pump(0.1)
    text = labels(win.scroll)
    check("bez internetu: upozorneni a kde se pripojit", "You can connect in the next step." in text, text)
    check("bez internetu: krok Sit hned po uvitani", win.steps[1] == "network", str(win.steps))
    check("bez disku: chyba s minimalni velikosti", "No disk with at least 20 GB was found." in text, text)

    win.online = True
    win.disks = gui.fake_disks()
    real_ram = gui.ram_bytes
    gui.ram_bytes = lambda: 1024 ** 3
    win.render()
    pump(0.1)
    text = labels(win.scroll)
    big = max(win.disks, key=lambda d: d["size"])
    check("disk: nejvetsi nalezeny", ("Disk for LuxOS: " + gui.disk_title(big)) in text, text)
    check("malo pameti: varovani", "LuxOS will work, but more slowly." in text, text)
    gui.ram_bytes = lambda: 8 * 1024 ** 3
    win.render()
    pump(0.1)
    check("dost pameti: bez varovani", "Memory: 8.6 GB" in labels(win.scroll), labels(win.scroll))
    gui.ram_bytes = real_ram

    combo = next(c for c in walk(win.scroll) if isinstance(c, Gtk.ComboBoxText))
    check("jazyk: kratky vyber se vsemi jazyky", combo.get_model().iter_n_children(None) == len(gui.LANGS))
    combo.set_active_id("cs_CZ.UTF-8")
    pump(0.2)
    check("jazyk: zmena prepne pruvodce", win.s["locale"] == "cs_CZ.UTF-8"
          and "Vítejte v LuxOS" in labels(win.scroll), labels(win.scroll))
    check("jazyk: cestina prida ceskou klavesnici", ("cz", "") in win.s["xkb"])
    check("cesky: tlacitka", button(win, "Nainstalovat LuxOS") is not None
          and button(win, "Nejdřív vyzkoušet") is not None)
    win.choose_lang("en_US.UTF-8")
    pump(0.2)

    # Pokrocile moznosti: OEM a firemni sit
    adv = win.adv_ui
    check("pokrocile moznosti zavrene", not adv["revealer"].get_reveal_child())
    adv["button"].clicked()
    pump(0.1)
    check("pokrocile moznosti: plynule vysunuti", adv["revealer"].get_reveal_child()
          and adv["revealer"].get_transition_type() == Gtk.RevealerTransitionType.SLIDE_DOWN
          and adv["revealer"].get_transition_duration() > 0)
    checks = {c.get_label(): c for c in walk(win.scroll) if isinstance(c, Gtk.CheckButton)}
    org = checks["Join a company or school network (Active Directory)"]
    org.set_active(True)
    pump(0.1)
    check("firemni sit: krok za Uctem", win.steps.index("organization") == win.steps.index("account") + 1,
          str(win.steps))
    org.set_active(False)
    pump(0.1)
    check("firemni sit vypnuta: krok pryc", "organization" not in win.steps)
    checks["Prepare for another person (OEM)"].set_active(True)
    pump(0.2)
    checks = {c.get_label(): c for c in walk(win.scroll) if isinstance(c, Gtk.CheckButton)}
    check("OEM: pokrocile zustanou otevrene", win.adv_ui["revealer"].get_reveal_child())
    check("OEM: firemni sit nejde (nastavi majitel)",
          not checks["Join a company or school network (Active Directory)"].get_sensitive())
    check("OEM: bez kroku LuxAI", "luxai" not in win.steps)
    checks["Prepare for another person (OEM)"].set_active(False)
    pump(0.2)

    # Nejdriv vyzkouset = zavrit instalator (na uvitaci obrazovce bez dotazu)
    quits = []
    real_quit = Gtk.main_quit
    Gtk.main_quit = lambda: quits.append(1)
    button(win, "Try LuxOS First").clicked()
    Gtk.main_quit = real_quit
    check("Nejdriv vyzkouset: instalator se zavre", quits == [1])

    button(win, "Install LuxOS").clicked()
    pump(0.2)
    check("Nainstalovat: dalsi krok", win.current() in ("network", "region"), win.current())
    check("dalsi krok: pruvodce s kroky a kartou", win.root_stack.get_visible_child_name() == "wizard")
    head = [c.get_text() for c in walk(win.sidebar) if isinstance(c, Gtk.Label) and c.get_text()]
    check("hlavicka: Krok 1 z N a nazev kroku (bez uvitaci obrazovky)",
          head[:1] == ["Step 1 of %d" % (len(win.steps) - 1)] and head[1] in ("Keyboard & Time", "Network"), str(head))
    segs = [c for c in walk(win.sidebar) if c.get_style_context().has_class("progress-seg")]
    check("pruh: dilek za kazdy krok, prvni aktualni", len(segs) == len(win.steps) - 1
          and segs[0].get_style_context().has_class("current"))
    win.go_back()
    pump(0.1)
    check("Zpet: znovu uvitaci obrazovka pres cele okno", win.current() == "welcome"
          and win.root_stack.get_visible_child_name() == "hero")
    win.destroy()


def region():
    print("## Klavesnice a cas na jedne strance")
    win = gui.Installer()
    win.s["timezone"] = win.s["tz_detected"] = "Europe/Prague"
    win.idx = win.steps.index("region")
    win.render()
    pump(0.2)
    check("bez samostatnych kroku Klavesnice a Casove pasmo",
          "keyboard" not in win.steps and "timezone" not in win.steps and "region" in win.steps, str(win.steps))
    text = labels(win.scroll)
    check("nadpis a obe casti", "Keyboard and time" in text and "Keyboard" in text and "Time Zone" in text, text)
    check("zvolene pasmo videt", "Europe / Prague" in text, text)
    check("klavesnice: stitky rozlozeni", hasattr(win, "kbd_ui") and len(win.kbd_ui["chips"].get_children()) >= 1)
    revs = [r for r in walk(win.scroll) if isinstance(r, Gtk.Revealer)]
    check("dva seznamy k vyberu, oba schovane", len(revs) == 2 and not any(r.get_reveal_child() for r in revs))
    add = [b for b in walk(win.scroll) if isinstance(b, Gtk.Button) and b.get_label() == "Add Layout"]
    check("klavesnice: Pridat rozlozeni vedle stitku", len(add) == 1
          and add[0].get_parent() is win.kbd_ui["chips"].get_parent())
    changes = [b for b in walk(win.scroll) if isinstance(b, Gtk.Button) and b.get_label() == "Change…"]
    changes[0].clicked()
    pump(0.1)
    check("Zmenit: odkryje seznam pasem", revs[1].get_reveal_child() and changes[0].get_label() == "Done")
    rows = [r for r in walk(revs[1]) if isinstance(r, Gtk.ListBoxRow)]
    rows[0].activate()
    pump(0.1)
    check("vyber ze seznamu zmeni pasmo", win.s["timezone"] != "Europe/Prague", win.s["timezone"])
    win.destroy()

    win = gui.Installer()
    win.s["timezone"], win.s["tz_detected"] = "UTC", ""
    win.idx = win.steps.index("region")
    win.render()
    pump(0.2)
    revs = [r for r in walk(win.scroll) if isinstance(r, Gtk.Revealer)]
    check("nezjistene pasmo: seznam rovnou otevreny", revs[1].get_reveal_child())
    win.destroy()

    original = staticmethod(gui.Installer.detect_timezone)
    detected = []
    gui.Installer.detect_timezone = staticmethod(lambda: detected[-1])
    detected.append("")
    win = gui.Installer()
    pump(0.3)
    check("offline at the start: no time zone detected", win.s["timezone"] == "UTC" and not win.s["tz_detected"])
    detected.append("Europe/Prague")
    win.online = False
    if "network" not in win.steps:
        win.steps.insert(1, "network")
    win.idx = win.steps.index("network")
    win.render()
    pump(0.3)
    next(row for row in walk(win.scroll) if isinstance(row, Gtk.ListBoxRow)).activate()
    connect = [b for b in walk(win.scroll) if isinstance(b, Gtk.Button) and b.get_label() == "Connect"][0]
    connect.set_sensitive(True)
    connect.clicked()
    pump(1.5)
    check("connected to Wi-Fi: the time zone is detected again", win.s["timezone"] == "Europe/Prague",
          win.s["timezone"])
    win.destroy()
    gui.Installer.detect_timezone = original

    fake, output, urlopen = gui.FAKE, gui.cmd_out, gui.urllib.request.urlopen
    gui.FAKE = False
    gui.urllib.request.urlopen = lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline"))
    gui.cmd_out = lambda *_a: "UTC\n"
    check("UTC of the live system is not a detected time zone", gui.Installer.detect_timezone() == "")
    gui.cmd_out = lambda *_a: "Europe/Prague\n"
    check("time zone set in the live system is used", gui.Installer.detect_timezone() == "Europe/Prague")
    gui.FAKE, gui.cmd_out, gui.urllib.request.urlopen = fake, output, urlopen

    os.environ["LUXOS_INSTALL_FAKE_STEP"] = "keyboard"
    win = gui.Installer()
    del os.environ["LUXOS_INSTALL_FAKE_STEP"]
    check("FAKE krok keyboard = Klavesnice a cas", win.current() == "region")
    win.destroy()


def long_install():
    print("## Dlouha instalace")
    win = gui.Installer()
    win.idx = win.steps.index("install")
    win.render()
    pump(0.1)
    names = [win.slide_stack.get_children()[i] for i in range(len(gui.SLIDES))]
    check("prezentace vcetne slajdu pro lidi z Windows", len(names) == len(gui.SLIDES)
          and any(x[1] == "Coming from Windows?" for x in gui.SLIDES))
    win.installing = True
    win.install_t0 = time.monotonic()
    check("kratka instalace: prezentace pokracuje", win.next_slide() is True
          and win.slide_stack.get_visible_child_name() != "long")
    win.install_t0 = time.monotonic() - gui.LONG_WAIT - 1
    check("po 20 minutach: zprava, ze instalace bezi, a dal se neprepina", win.next_slide() is False
          and win.slide_stack.get_visible_child_name() == "long")
    win.installing = False
    win.destroy()


def main():
    provider = gui.Gtk.CssProvider()
    provider.load_from_data(gui.CSS)
    gui.Gtk.StyleContext.add_provider_for_screen(gui.Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    welcome()
    region()
    long_install()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)}")
        return 1
    print("All welcome GUI tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
