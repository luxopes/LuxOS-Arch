#!/usr/bin/env python3
"""LuxOS Store - GUI: sekce Aplikace LuxOS (katalog) a kolecko pri kontrole aktualizaci.

Jen pod virtualnim displejem, se soukromym XDG_RUNTIME_DIR a docasnym HOME (test si je nastavi sam):
    env -u DISPLAY xvfb-run -a dbus-run-session python3 packages/luxos-store/tests/test_store_gui.py -v
Zadna skutecna databaze balicku ani instalace: lux, lux-engine a AppStream jsou nahrazene.
STORE_SHOTS=SLOZKA ulozi snimky stranek ve svetlem a tmavem vzhledu.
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
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import source_catalog  # noqa: E402

FILES = os.path.join(source_catalog.PACKAGES, "luxos-store", "files")
I18N = os.path.join(source_catalog.PACKAGES, "luxos-i18n", "files")

TMP = tempfile.mkdtemp(prefix="luxos-store-gui-")
os.environ["HOME"] = os.path.join(TMP, "home")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(TMP, "run")
os.environ["XDG_CACHE_HOME"] = os.path.join(TMP, "cache")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "config")
os.makedirs(os.environ["HOME"])
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o700)
# .desktop "nainstalovanych" aplikaci jen z docasne slozky; ikony a motivy ze systemu (jen cteni)
DATA = os.path.join(TMP, "data")
os.makedirs(os.path.join(DATA, "applications"))
for d in ("icons", "themes", "mime"):
    if os.path.isdir(f"/usr/share/{d}"):
        os.symlink(f"/usr/share/{d}", os.path.join(DATA, d))
os.environ["XDG_DATA_DIRS"] = DATA
os.environ.pop("XDG_DATA_HOME", None)
os.environ.update({"LUXOS_I18N_DIR": I18N, "LANG": "en_US.UTF-8", "LC_ALL": "", "LC_MESSAGES": "",
                   "LANGUAGE": "en", "GTK_THEME": "", "NO_AT_BRIDGE": "1"})
REPO = os.path.join(TMP, "repo")
os.makedirs(os.path.join(REPO, "app-icons"))
os.environ["LUXOS_STORE_CATALOG_URL"] = "file://" + os.path.join(REPO, "apps.json")
SHOTS = os.environ.get("STORE_SHOTS")

HAVE_DISPLAY = bool(os.environ.get("DISPLAY"))
if HAVE_DISPLAY:
    # moduly z pracovni kopie maji prednost pred nainstalovanymi (/usr/lib/luxos/python)
    sys.path.insert(0, FILES)
    sys.path.insert(0, I18N)
    import luxos_app_catalog  # noqa: E402,F401
    import luxos_i18n  # noqa: E402,F401
    import gi  # noqa: E402
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("AppStream", "1.0")
    from gi.repository import AppStream, Gdk, Gtk  # noqa: E402

    loader = importlib.machinery.SourceFileLoader("luxos_store", os.path.join(FILES, "luxos-store"))
    spec = importlib.util.spec_from_loader("luxos_store", loader)
    store = importlib.util.module_from_spec(spec)
    loader.exec_module(store)
    store.APPLICATIONS_DIR = os.path.join(DATA, "applications") + "/"
    store.LOCAL_CATALOGS = ()

# ---- nahrazena data -------------------------------------------------------------
CATALOG = source_catalog.source_catalog() if HAVE_DISPLAY else {"apps": []}
SYNC_EXTRA = [("luxos", "vte3-utils", "0.84.1-1.1", "VTE utilities"),
              ("luxos-apps", "lsl", "0.10.8-1", "Lux Simple Lang - self-hosted programming language"),
              ("luxos-apps", "luxos-docs", "1.0.0-34", "Offline LuxOS and LSL reference library"),
              ("extra", "firefox", "140.0-1", "Fast, private and safe web browser"),
              ("extra", "chromium", "143.0-1", "A web browser built for speed, simplicity, and security"),
              # ovladace bez .desktop a AppStream (kategorie Ovladace)
              ("extra", "spice-vdagent", "0.23.0-1", "Spice agent for Linux guests"),
              ("extra", "virtualbox-guest-utils", "7.2.4-1", "VirtualBox Guest userspace utilities"),
              ("extra", "hplip", "3.25.8-1", "Drivers for HP DeskJet, OfficeJet, Photosmart, Business Inkjet")]
NOT_INSTALLED = {"luxos-mail", "luxai", "lsl-ide", "lux-code", "luxos-safe", "luxos-sandbox", "firefox", "chromium", "lsl",
                 "luxos-docs", "vte3-utils", "spice-vdagent", "virtualbox-guest-utils"}
# luxos-hwdetect --packages: QEMU/KVM (qemu-guest-agent v repozitarich testu neni - v Obchode nebude)
HW_PACKAGES = "amd-ucode\nqemu-guest-agent\nspice-vdagent\n"
# aplikace prisla az v novejsi verzi luxos-desktop: balik je nainstalovany, jeji .desktop jeste ne
NEW_IN_UPDATE = "luxos-whats-new"


def sync_packages():
    pkgs = {a["package"]: ("luxos-apps" if a["package"] in ("luxai", "lsl-ide", "lux-code", "luxos-mail")
                           else "luxos") for a in CATALOG["apps"]}
    pkgs["luxos-desktop"] = "luxos"
    rows = [(repo, name, "1.0.0-1", "LuxOS package") for name, repo in sorted(pkgs.items())]
    return rows + SYNC_EXTRA


INSTALLED = sorted({r[1] for r in sync_packages()} - NOT_INSTALLED)
CALLS = []


def fake_run(*cmd, timeout=60):
    CALLS.append(cmd)
    if cmd[0] == store.LUX_ALPM and "list" in cmd:
        return "".join(f"{repo}\t{name}\t{ver}\t1048576\t{desc}\n" for repo, name, ver, desc in sync_packages())
    if cmd[0] == store.ENGINE and cmd[1] == "-Qq":
        return "\n".join(INSTALLED) + "\n"
    if cmd[0] == store.ENGINE and cmd[1] == "-Ql":
        out = []
        for a in CATALOG["apps"]:
            if a["package"] in cmd[2:]:
                out.append(f"{a['package']} {store.APPLICATIONS_DIR}{a['id']}.desktop")
        return "\n".join(out) + "\n"
    if cmd[0] == "curl":                # file:// z docasne slozky (zadna sit)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    if cmd[0] == store.HWDETECT and cmd[1:] == ("--packages",):
        return HW_PACKAGES
    if cmd[0] == "lux" and cmd[1:] == ("__index",):
        return "{}"
    if cmd[0] == store.LUX_COMMUNITY and cmd[1] == "flathub-search":
        return ("org.chromium.Chromium\tChromium Web Browser\tThe web browser from Chromium project\t\n"
                "org.example.Sketch\tSketch Pad\tDraw quick sketches\t\n")
    return ""                           # flatpak, ostatni


# Ikony AppStream Archu jsou JPEG XL (gdk-pixbuf LuxOS je neumi): ikona Chromia jako .jxl (cjxl z libjxl)
JXL_ICON = os.path.join(TMP, "swcatalog", "64x64", "chromium_chromium.jxl")
CHROMIUM_FLATHUB_TEXT = ("Chromium is an open-source browser project that aims to build a safer, faster, and more "
                         "stable way for all users to experience the web. This is the full description from Flathub, "
                         "much longer than the single sentence that Arch Linux ships.")


def flathub_component(app_id, name, summary, homepage, description="", shot=None):
    c = AppStream.Component()
    c.set_kind(AppStream.ComponentKind.DESKTOP_APP)
    c.set_id(app_id)
    c.set_name(name, "C")
    c.set_summary(summary, "C")
    c.set_origin("flathub")
    c.add_url(AppStream.UrlKind.HOMEPAGE, homepage)
    b = AppStream.Bundle()
    b.set_kind(AppStream.BundleKind.FLATPAK)
    b.set_id(f"app/{app_id}/x86_64/stable")
    c.add_bundle(b)
    if description:
        c.set_description(description, "C")
    if shot:
        sc = AppStream.Screenshot()
        im = AppStream.Image()
        im.set_kind(AppStream.ImageKind.SOURCE)
        im.set_url(shot)
        sc.add_image(im)
        c.add_screenshot(sc)
    return c


class FakePool:
    """AppStream: firefox a chromium z Archu, knihovna vte3 (balik z repozitare LuxOS) - ta se nesmi zobrazit -
    a data Flathubu (Chromium, Sketch Pad, Firefox Nightly se stejnym webem jako Firefox, ale jinym nazvem)."""

    def load(self):
        pass

    def get_components_by_kind(self, _kind):
        comps = []
        # Chromium z Archu: jedna veta popisu, nevyplneny zastupny text misto adresy snimku, ikona JPEG XL
        c = AppStream.Component()
        c.set_kind(AppStream.ComponentKind.DESKTOP_APP)
        c.set_pkgnames(["chromium"])
        c.set_id("chromium.desktop")
        c.set_name("Chromium Web Browser", "C")
        c.set_summary("The web browser from Chromium project", "C")
        c.add_category("Network")
        c.add_url(AppStream.UrlKind.HOMEPAGE, "https://www.chromium.org/Home")
        c.set_description("<p>Chromium is a browser.</p>", "C")
        sc = AppStream.Screenshot()
        im = AppStream.Image()
        im.set_kind(AppStream.ImageKind.SOURCE)
        im.set_url("${}appstream_screenshot_url")
        sc.add_image(im)
        c.add_screenshot(sc)
        ic = AppStream.Icon()
        ic.set_kind(AppStream.IconKind.CACHED)
        ic.set_name("chromium_chromium.jxl")
        ic.set_filename(JXL_ICON)
        ic.set_width(64)
        ic.set_height(64)
        c.add_icon(ic)
        comps.append(c)
        comps.append(flathub_component("org.chromium.Chromium", "Chromium Web Browser",
                                       "The web browser from Chromium project", "https://chromium.org/Home/",
                                       f"<p>{CHROMIUM_FLATHUB_TEXT}</p>",
                                       "file://" + os.path.join(REPO, "appstream-firefox.png")))
        comps.append(flathub_component("org.example.Sketch", "Sketch Pad", "Draw quick sketches",
                                       "https://sketch.example.org", "<p>Sketch Pad draws.</p>"))
        comps.append(flathub_component("org.mozilla.FirefoxNightly", "Firefox Nightly", "Nightly builds",
                                       "https://www.mozilla.org/firefox", "<p>" + "Nightly. " * 60 + "</p>",
                                       "file://" + os.path.join(REPO, "appstream-firefox.png")))
        for pkg, name, summary in (("firefox", "Firefox", "Browse the web"),
                                   ("vte3-utils", "VTE Terminal for GTK3", "Test application for the VTE widget")):
            c = AppStream.Component()
            c.set_kind(AppStream.ComponentKind.DESKTOP_APP)
            c.set_pkgnames([pkg])
            c.set_id(pkg + ".desktop")
            c.set_name(name, "C")
            c.set_summary(summary, "C")
            c.add_category("Utility")
            if pkg == "firefox":
                c.add_url(AppStream.UrlKind.HOMEPAGE, "https://www.mozilla.org/firefox/")
                c.set_description("<p>Firefox is a <em>fast</em> browser.</p><ul><li>Private browsing</li>"
                                  "<li>Extensions</li></ul>", "C")
                # snimek AppStream bez rozmeru (jako v archlinux-appstream-data)
                sc = AppStream.Screenshot()
                im = AppStream.Image()
                im.set_kind(AppStream.ImageKind.SOURCE)
                im.set_url("file://" + os.path.join(REPO, "appstream-firefox.png"))
                sc.add_image(im)
                c.add_screenshot(sc)
            comps.append(c)

        class Box:
            def as_array(self):
                return comps
        return Box()


DEMO_DESCRIPTION = {
    "en": [{"p": "Current weather and a forecast for every place you care about."},
           {"p": "Works offline with the last forecast."},
           {"ul": ["Hourly and 10-day forecast", "Several places", "Rain radar"]}],
    "cs": [{"p": "Aktuální počasí a předpověď pro všechna místa, na kterých vám záleží."},
           {"p": "Bez internetu ukáže poslední předpověď."},
           {"ul": ["Předpověď po hodinách i na 10 dní", "Více míst", "Srážkový radar"]}],
}
# snimky na "serveru": tri pro Pocasi (prvni i tmavy), Mapy maji snimky v katalogu, ale soubory chybi (offline)
DEMO_SHOTS = [("1.webp", 1000, 660, (61, 123, 255)), ("2.webp", 900, 700, (47, 180, 87)),
              ("3.png", 1200, 760, (255, 149, 0))]


def write_screens():
    from gi.repository import GdkPixbuf
    d = os.path.join(REPO, "app-screens", "luxos-weather")
    os.makedirs(d, exist_ok=True)
    refs = []
    for name, w, h, (r, g, b) in DEMO_SHOTS + [("1-dark.webp", 1000, 660, (20, 20, 40))]:
        pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
        pix.fill((r << 24) | (g << 16) | (b << 8) | 0xFF)
        pix.savev(os.path.join(d, name), "webp" if name.endswith(".webp") else "png", [], [])
        if "dark" not in name:
            refs.append({"url": f"app-screens/luxos-weather/{name}", "width": w, "height": h})
    refs[0]["dark"] = "app-screens/luxos-weather/1-dark.webp"
    os.makedirs(os.path.dirname(JXL_ICON), exist_ok=True)
    icon = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 64)
    icon.fill(0x4285F4FF)
    icon.savev(JXL_ICON + ".png", "png", [], [])
    subprocess.run(["cjxl", "--quiet", JXL_ICON + ".png", JXL_ICON], check=True, capture_output=True)
    pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 800, 400)      # 2:1
    pix.fill(0xE66000FF)
    pix.savev(os.path.join(REPO, "appstream-firefox.png"), "png", [], [])
    # neplatne odkazy se ignoruji (cizi adresa, spatne rozmery)
    refs.append({"url": "https://evil.example/x.webp", "width": 10, "height": 10})
    refs.append({"url": "app-screens/luxos-weather/1.webp", "width": 0, "height": 10})
    return refs


def write_fixture():
    """Katalog na "serveru" (file://) a .desktop nainstalovanych aplikaci."""
    for a in CATALOG["apps"]:
        if a["id"] == "luxos-weather":
            a["description"] = DEMO_DESCRIPTION
            a["screenshots"] = write_screens()
        elif a["id"] == "luxos-maps":
            a["screenshots"] = [{"url": "app-screens/luxos-maps/1.webp", "width": 1000, "height": 700}]
    for a in CATALOG["apps"]:
        if a["package"] in INSTALLED and a["id"] != NEW_IN_UPDATE:
            with open(os.path.join(DATA, "applications", a["id"] + ".desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName={a['name']}\nExec=true\nIcon={a['icon']}\n")
    # ikona nenainstalovane aplikace jen na serveru (app-icons/)
    for a in CATALOG["apps"]:
        if a["id"] == "luxos-mail":
            svg = next((os.path.join(r, f) for r, _d, fs in os.walk(source_catalog.PACKAGES) for f in fs
                        if f == "luxos-mail.svg" and "/tests/" not in r), None)
            if svg:
                shutil.copy(svg, os.path.join(REPO, "app-icons", "luxos-mail.svg"))
                a["icon_file"] = "luxos-mail.svg"
    with open(os.path.join(REPO, "apps.json"), "w", encoding="utf-8") as f:
        json.dump(CATALOG, f, ensure_ascii=False)


def pump(cond=lambda: False, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def widgets(w):
    out = [w]
    if isinstance(w, Gtk.Container):
        for c in w.get_children():
            out += widgets(c)
    return out


def cards(win):
    return [c for c in widgets(win.scroll) if isinstance(c, store.AppCard)]


def card(win, name):
    found = [c for c in cards(win) if c.app.name == name]
    return found[0] if found else None


def set_theme(dark):
    s = Gtk.Settings.get_default()
    names = ("WhiteSur-Dark", "WhiteSur-dark") if dark else ("WhiteSur-Light", "WhiteSur-light")
    if os.path.isdir(f"/usr/share/themes/{names[0]}"):
        s.set_property("gtk-theme-name", names[0])
        s.set_property("gtk-icon-theme-name", names[1])
    else:
        s.set_property("gtk-theme-name", "Adwaita")
        s.set_property("gtk-application-prefer-dark-theme", dark)


def shot(win, name):
    if not SHOTS:
        return
    os.makedirs(SHOTS, exist_ok=True)
    # ukazatel mysi mimo okno (tooltip nahledu by na snimku byl cerny obdelnik)
    pointer = Gdk.Display.get_default().get_default_seat().get_pointer()
    pointer.warp(Gdk.Screen.get_default(), 1279, 899)
    pump(timeout=0.6)
    gw = win.get_window()
    pix = Gdk.pixbuf_get_from_window(gw, 0, 0, gw.get_width(), gw.get_height())
    pix.savev(os.path.join(SHOTS, name + ".png"), "png", [], [])


@unittest.skipUnless(HAVE_DISPLAY, "needs a virtual display (xvfb-run)")
class StoreGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        write_fixture()
        store.run = fake_run
        store.HWDETECT = shutil.which("true")         # spustitelny soubor; vystup dodava fake_run
        store.AppStream.Pool = FakePool
        cls.check_release = threading.Event()
        cls.checks = 0

        def slow_check(catalog):
            cls.checks += 1
            cls.check_release.wait(30)
            catalog.update_info, catalog.updates = {}, []
            return True
        store.Catalog.check_updates = slow_check
        provider = Gtk.CssProvider()
        provider.load_from_data(store.CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        set_theme(False)
        cls.win = store.Store()
        cls.win.show_all()
        assert pump(lambda: cls.win.catalog.apps and cls.win.current == ("discover", None) and cards(cls.win), 30)

    @classmethod
    def tearDownClass(cls):
        cls.check_release.set()
        cls.win.destroy()
        pump(timeout=0.2)
        shutil.rmtree(TMP, ignore_errors=True)

    # ---- kolecko na strance Aktualizace ----
    def assert_spinning(self, view):
        self.assertEqual(view.icon_stack.get_visible_child_name(), "spin")
        self.assertIs(view.icon_stack.get_visible_child(), view.spinner)
        self.assertTrue(view.spinner.get_mapped(), "spinner is not on screen")
        self.assertTrue(view.spinner.get_property("active"))
        self.assertEqual(view.headline.get_text(), "Checking for updates…")

    def test_1_updates_spinner_first_open(self):
        """Prvni otevreni stranky po spusteni: kontrola bezi a kolecko se toci (driv chybelo)."""
        self.check_release.clear()
        self.win.open_updates()
        view = self.win.update_view
        self.assertTrue(pump(lambda: view.spinner.get_mapped(), 3))
        self.assert_spinning(view)
        set_theme(False)
        shot(self.win, "updates-spinner-light")
        set_theme(True)
        shot(self.win, "updates-spinner-dark")
        set_theme(False)
        # hotova kontrola: misto kolecka ikona vysledku
        self.check_release.set()
        self.assertTrue(pump(lambda: view.icon_stack.get_visible_child_name() == "icon", 5))
        self.assertFalse(view.spinner.get_property("active"))
        self.assertEqual(view.headline.get_text(), "Your computer is up to date")
        # znovu otevrena stranka (nova kontrola) a Zkontrolovat znovu: kolecko zase je
        self.check_release.clear()
        self.win.show_page("discover")
        self.win.open_updates()
        view = self.win.update_view
        self.assertTrue(pump(lambda: view.spinner.get_mapped(), 3))
        self.assert_spinning(view)
        self.check_release.set()
        self.assertTrue(pump(lambda: view.icon_stack.get_visible_child_name() == "icon", 5))

    # ---- sekce Aplikace LuxOS ----
    def luxos_names(self):
        self.win.show_page("luxos")
        pump(timeout=0.3)
        return [c.app.name for c in cards(self.win)]

    def test_2_luxos_page_lists_real_apps(self):
        names = self.luxos_names()
        for want in ("LuxAI", "Terminal", "Text Editor", "Maps", "Weather", "Mail", "Calculator", "Backups", "Safe",
                     "LuxDrop", "Connect to Computer", "Router", "Wi-Fi QR Code", "Phone", "Screenshot",
                     "Emoji & Symbols", "Printers & Scanners", "Scanner", "LuxAI Account", "Profile Picture",
                     "What's New", "LuxOS Tour", "Firewall", "Lux Guard", "Sandbox", "Drivers", "LSL IDE",
                     "Lux Code"):
            self.assertIn(want, names)
        for never in ("VTE Terminal for GTK3", "VTE Terminal for GTK4", "luxos-docs", "Lux Simple Lang", "lsl",
                      "Bluetooth", "Displays", "LuxOS Store", "Install LuxOS", "Launchpad", "Firefox",
                      "Keyboard Layouts", "Welcome to LuxOS"):
            self.assertNotIn(never, names)
        self.assertEqual(names[:6], ["LuxAI", "Terminal", "Text Editor", "Maps", "Weather", "Mail"])
        self.assertEqual(len(names), len(set(names)))
        rest = names[len([a for a in CATALOG["apps"] if a.get("featured")]):]
        self.assertEqual(rest, sorted(rest, key=str.lower))
        # karta: badge LuxOS a popis z .desktop
        c = card(self.win, "Safe")
        texts = [w.get_text() for w in widgets(c) if isinstance(w, Gtk.Label)]
        self.assertIn("✦ LuxOS", texts)
        self.assertIn("Encrypted folder for sensitive files", texts)
        for dark in (False, True):
            set_theme(dark)
            shot(self.win, "luxos-apps-" + ("dark" if dark else "light"))
        set_theme(False)

    def test_3_open_get_update_states(self):
        self.luxos_names()
        self.assertEqual(card(self.win, "Terminal").button.get_label(), "Open")
        self.assertEqual(card(self.win, "Calculator").button.get_label(), "Open")
        self.assertEqual(card(self.win, "Mail").button.get_label(), "Get")
        self.assertEqual(card(self.win, "LuxAI").button.get_label(), "Get")
        self.assertEqual(card(self.win, "What's New").button.get_label(), "Update")
        # znama aktualizace balicku: Aktualizovat i u nainstalovane aplikace
        self.win.catalog.update_info = {"luxos-backup": ("1.0.0-1", "1.0.0-2")}
        try:
            self.luxos_names()
            self.assertEqual(card(self.win, "Backups").button.get_label(), "Update")
            self.assertEqual(card(self.win, "LuxDrop").button.get_label(), "Open")
        finally:
            self.win.catalog.update_info = {}
        # Aktualizovat vede na stranku Aktualizace (zadna instalace)
        self.check_release.set()
        self.luxos_names()
        card(self.win, "What's New").button.clicked()
        self.assertEqual(self.win.current, ("updates", "check"))
        self.assertFalse([c for c in CALLS if c and c[0] == "pkexec"])

    def test_4_detail_never_offers_removing_the_desktop(self):
        for name, removable in (("Calculator", False), ("Terminal", False), ("LuxDrop", True)):
            self.luxos_names()
            self.win.show_detail(card(self.win, name).app)
            pump(timeout=0.2)
            labels = [w.get_label() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)]
            self.assertIn("Open", labels)
            self.assertEqual("Remove" in labels, removable, name)

    def test_5_discover_and_categories(self):
        self.win.show_page("discover")
        pump(timeout=0.3)
        names = [c.app.name for c in cards(self.win)]
        self.assertEqual(names[:store.DISCOVER_LUXOS], ["LuxAI", "Terminal", "Text Editor", "Maps", "Weather", "Mail"])
        self.assertIn("Firefox", names)                  # oblibene aplikace z Archu dal
        self.assertNotIn("VTE Terminal for GTK3", names)
        self.win.show_page("utilities")
        pump(timeout=0.3)
        util = [c.app.name for c in cards(self.win)]
        for want in ("Calculator", "Weather", "Maps", "Safe", "Firefox"):
            self.assertIn(want, util)
        self.assertNotIn("VTE Terminal for GTK3", util)
        self.win.show_page("system")
        pump(timeout=0.3)
        self.assertIn("Terminal", [c.app.name for c in cards(self.win)])
        self.win.show_page("search", "terminal")
        pump(timeout=0.3)
        found = [c.app.name for c in cards(self.win)]
        self.assertIn("Terminal", found)
        self.assertNotIn("VTE Terminal for GTK3", found)

    def test_6_icon_of_not_installed_app_from_server(self):
        self.luxos_names()
        mail = card(self.win, "Mail").app
        if not any(a.get("icon_file") for a in CATALOG["apps"] if a["id"] == "luxos-mail"):
            self.skipTest("no luxos-mail.svg in the source tree")
        self.assertTrue(pump(lambda: mail.icon_file and os.path.exists(mail.icon_file), 10))
        self.assertTrue(mail.icon_file.startswith(store.ICON_CACHE))

    def test_7_czech(self):
        """Nazvy a popisy v jazyce uzivatele: z .desktop (Name[cs]), jinak z luxos-i18n."""
        tr = {}
        with open(os.path.join(I18N, "cs.tsv"), encoding="utf-8") as f:
            for line in f:
                if "\t" in line and not line.startswith("#"):
                    k, v = line.rstrip("\n").split("\t", 1)
                    tr[k] = v
        old = store.LANG, store._
        store.LANG, store._ = "cs", lambda t: tr.get(t, t)
        try:
            cat = store.Catalog()
            cat.load()
            by_id = {a.desktop: a for a in cat.apps.values() if a.luxos}
        finally:
            store.LANG, store._ = old
        self.assertEqual(by_id["luxos-terminal"].name, "Terminál")
        self.assertEqual(by_id["luxos-weather"].name, "Počasí")
        self.assertEqual(by_id["luxos-calculator"].name, "Kalkulačka")
        self.assertEqual(by_id["luxos-safe"].summary, "Šifrovaná složka pro citlivá data")
        self.assertEqual(by_id["luxai"].name, "LuxAI")
        # dlouhy popis v jazyce uzivatele z katalogu
        self.assertEqual(by_id["luxos-weather"].description_blocks(), DEMO_DESCRIPTION["cs"])

    def test_8_offline_first_start_uses_installed_apps(self):
        """Bez katalogu (offline, prazdna mezipamet): stejny vyber z nainstalovanych baliku LuxOS."""
        url, cache = store.CATALOG_URL, store.CATALOG_CACHE
        store.CATALOG_URL = "file://" + os.path.join(TMP, "missing.json")
        store.CATALOG_CACHE = os.path.join(TMP, "cache", "offline-apps.json")
        # .desktop "nainstalovanych" aplikaci s plnym obsahem (jako v /usr/share/applications)
        full = {did: text for p in source_catalog.source_packages() for did, text in p["desktop"].items()}
        saved = {}
        for did, text in full.items():
            path = os.path.join(DATA, "applications", did + ".desktop")
            if os.path.exists(path):
                with open(path) as f:
                    saved[path] = f.read()
                with open(path, "w") as f:
                    f.write(text)
        try:
            cat = store.Catalog()
            cat.load()
        finally:
            store.CATALOG_URL, store.CATALOG_CACHE = url, cache
            for path, text in saved.items():
                with open(path, "w") as f:
                    f.write(text)
        lux = {a.desktop for a in cat.apps.values() if a.luxos}
        self.assertIn("luxos-terminal", lux)
        self.assertIn("luxos-calculator", lux)
        self.assertNotIn("luxos-mail", lux)                  # nenainstalovana: bez katalogu neznama
        self.assertNotIn("luxos-bluetooth", lux)
        self.assertFalse(any("Vte" in (a.desktop or a.pkg) or a.pkg == "vte3-utils" for a in cat.apps.values()))

    # ---- stranka aplikace: popis a snimky ----
    def open_detail(self, name, page="luxos"):
        self.win.show_page(page)
        pump(timeout=0.3)
        self.win.show_detail(card(self.win, name).app)
        pump(timeout=0.3)

    def labels(self, w):
        return [x.get_text() for x in widgets(w) if isinstance(x, Gtk.Label) and x.get_visible()]

    def test_9_detail_description_and_carousel(self):
        set_theme(False)
        self.open_detail("Weather")
        page = self.win.scroll
        [desc] = [w for w in widgets(page) if isinstance(w, store.DescriptionView)]
        texts = self.labels(desc)
        for t in ("Current weather and a forecast for every place you care about.",
                  "Works offline with the last forecast.", "Hourly and 10-day forecast", "Rain radar"):
            self.assertIn(t, texts)
        self.assertEqual(texts.count("•"), 3)
        self.assertIn("About", self.labels(page))
        car = self.win.carousel
        self.assertIsInstance(car, store.ScreenshotCarousel)
        self.assertEqual(len(car.thumbs), 3)                     # neplatne odkazy pryc
        self.assertTrue(car.shots[0]["show"].endswith("/app-screens/luxos-weather/1.webp"))   # svetly vzhled
        self.assertTrue(pump(lambda: all(t[1].get_visible_child_name() == "image" for t in car.thumbs), 10))
        # nahledy maji pomer stran snimku a jsou v mezipameti
        for (btn, _stack, img, w), (_n, sw, sh, _c) in zip(car.thumbs, DEMO_SHOTS):
            self.assertEqual(w, round(store.SCREEN_THUMB_HEIGHT * sw / sh))
            self.assertTrue(btn.get_tooltip_text().startswith("Screenshot "))
        for s in car.shots:
            self.assertTrue(os.path.getsize(store.screen_cache_path(s["show"])) > 0)
            self.assertTrue(store.screen_cache_path(s["show"]).startswith(store.SCREEN_CACHE + "/"))
        self.assertFalse([f for f in os.listdir(store.SCREEN_CACHE) if f.endswith(".part")])
        self.assertEqual(car.thumbs[1][0].get_tooltip_text(), "Screenshot 2 of 3")
        # popis je pod snimky
        kids = car.get_parent().get_children()
        self.assertLess(kids.index(car), kids.index(desc))
        shot(self.win, "detail-light")
        set_theme(True)
        self.open_detail("Weather")
        car = self.win.carousel
        self.assertTrue(car.shots[0]["show"].endswith("/1-dark.webp"))        # tmava varianta snimku
        self.assertTrue(car.shots[1]["show"].endswith("/2.webp"))             # bez tmave varianty svetly
        self.assertTrue(pump(lambda: all(t[1].get_visible_child_name() == "image" for t in car.thumbs), 10))
        shot(self.win, "detail-dark")
        set_theme(False)

    def test_10_viewer_keyboard(self):
        self.open_detail("Weather")
        car = self.win.carousel
        self.assertTrue(pump(lambda: all(car.paths), 10))
        # klavesnice: fokus na prvni nahled, sipka vpravo na druhy, Enter otevre zvetseni
        car.thumbs[0][0].grab_focus()
        pump(timeout=0.2)
        ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev.keyval = Gdk.KEY_Right
        self.assertTrue(car.on_key(car, ev))
        self.assertIs(self.win.get_focus(), car.thumbs[1][0])
        car.thumbs[1][0].clicked()
        pump(timeout=0.5)
        viewers = [w for w in Gtk.Window.list_toplevels() if isinstance(w, store.ScreenshotViewer) and w.get_visible()]
        self.assertEqual(len(viewers), 1)
        v = viewers[0]
        self.assertEqual(v.index, 1)
        self.assertEqual(v.count.get_text(), "2 / 3")
        self.assertTrue(v.get_modal())
        for key, want in ((Gdk.KEY_Right, 2), (Gdk.KEY_Right, 2), (Gdk.KEY_Left, 1), (Gdk.KEY_Home, 0),
                          (Gdk.KEY_End, 2)):
            ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            ev.keyval = key
            v.on_key(v, ev)
            self.assertEqual(v.index, want)
        self.assertFalse(v.next.get_sensitive())
        pix = v.stack.get_visible_child().pix
        self.assertEqual((pix.get_width(), pix.get_height()), DEMO_SHOTS[2][1:3])
        self.assertTrue(v.stack.get_transition_running())
        self.assertTrue(pump(lambda: not v.stack.get_transition_running(), 2))
        self.assertEqual(len(v.stack.get_children()), 1)
        if SHOTS:
            gw = v.get_window()
            pix = Gdk.pixbuf_get_from_window(gw, 0, 0, gw.get_width(), gw.get_height())
            pix.savev(os.path.join(SHOTS, "detail-viewer.png"), "png", [], [])
        ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev.keyval = Gdk.KEY_Escape
        v.on_key(v, ev)
        pump(timeout=0.3)
        self.assertFalse([w for w in Gtk.Window.list_toplevels() if isinstance(w, store.ScreenshotViewer)
                          and w.get_visible()])

    def test_carousel_animates_arrows_and_keyboard_focus(self):
        self.open_detail("Weather")
        car = self.win.carousel
        self.assertTrue(pump(lambda: all(car.paths), 10))
        adj = car.scroller.get_hadjustment()
        last = adj.get_upper() - adj.get_page_size()
        self.assertGreater(last, 0)
        car.next.clicked()
        self.assertEqual(adj.get_value(), 0)
        self.assertTrue(pump(lambda: 0 < adj.get_value() < last, 2))
        self.assertTrue(pump(lambda: abs(adj.get_value() - last) < 1, 2))
        self.assertTrue(pump(lambda: not car.next.get_visible(), 2))

        car.thumbs[0][0].grab_focus()
        self.assertGreater(adj.get_value(), 0)
        self.assertTrue(pump(lambda: 0 < adj.get_value() < last, 2))
        self.assertTrue(pump(lambda: adj.get_value() == 0, 2))

        settings = Gtk.Settings.get_default()
        animations = settings.get_property("gtk-enable-animations")
        settings.set_property("gtk-enable-animations", False)
        try:
            car.next.clicked()
            self.assertEqual(adj.get_value(), last)
        finally:
            settings.set_property("gtk-enable-animations", animations)

    def test_10b_window_shortcuts(self):
        # Ctrl+F hleda; Ctrl+W zavre okno jako krizek (delete-event, zablokovany - okno zustane testum)
        ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev.keyval = Gdk.KEY_f
        ev.state = Gdk.ModifierType.CONTROL_MASK
        self.assertTrue(self.win.on_window_key(self.win, ev))
        pump(timeout=0.2)
        self.assertIs(self.win.get_focus(), self.win.search)
        closed = []
        hid = self.win.connect("delete-event", lambda *_a: closed.append(1) or True)
        try:
            for key in (Gdk.KEY_w, Gdk.KEY_Q):
                ev.keyval = key
                self.assertTrue(self.win.on_window_key(self.win, ev))
                pump(timeout=0.2)
        finally:
            self.win.disconnect(hid)
        self.assertEqual(len(closed), 2)
        ev.state = 0
        ev.keyval = Gdk.KEY_w
        self.assertFalse(self.win.on_window_key(self.win, ev))   # samotne "w" se pise do hledani

    def test_11_offline_screenshots_and_no_screenshots(self):
        # Mapy: snimky v katalogu, soubor na serveru neni (404, chybejici soubor) -> poznamka misto prazdnych
        # nahledu, ale ne "offline" (FreeCAD: snimky presunute na GitHubu se hlasily jako offline, 2026-12-03)
        self.open_detail("Maps")
        car = self.win.carousel
        self.assertTrue(pump(lambda: car.note.get_visible(), 10))
        self.assertEqual(car.note.get_text(), "Screenshots are not available.")
        self.assertFalse(any(t[0].get_visible() for t in car.thumbs))
        # bez site (chyba spojeni) -> "offline"
        old = store.fetch_screenshot_status
        store.fetch_screenshot_status = lambda url: (None, True)
        try:
            self.win.carousel = None
            self.open_detail("Maps")
            car = self.win.carousel
            self.assertTrue(pump(lambda: car.note.get_visible(), 10))
            self.assertEqual(car.note.get_text(), "Screenshots are not available offline.")
        finally:
            store.fetch_screenshot_status = old
        # aplikace bez snimku: zadny pas
        self.win.carousel = None
        self.open_detail("Calculator")
        self.assertIsNone(self.win.carousel)
        self.assertFalse([w for w in widgets(self.win.scroll) if isinstance(w, store.ScreenshotCarousel)])

    def test_12_data_saver_loads_on_request(self):
        shutil.rmtree(store.SCREEN_CACHE, ignore_errors=True)
        os.makedirs(os.path.dirname(store.DATASAVER), exist_ok=True)
        open(store.DATASAVER, "w").close()
        try:
            self.open_detail("Weather")
            car = self.win.carousel
            pump(timeout=0.5)
            self.assertFalse(any(car.paths))
            self.assertFalse(os.path.isdir(store.SCREEN_CACHE) and os.listdir(store.SCREEN_CACHE))
            self.assertEqual(car.more.get_label(), "Show screenshots")
            car.more.clicked()
            self.assertTrue(pump(lambda: all(car.paths), 10))
        finally:
            os.unlink(store.DATASAVER)

    def test_outdated_install_can_update_while_browsing(self):
        release = threading.Event()
        calls = []

        def fake_updates(catalog):
            catalog.update_info = {"protobuf": ("36.1-1", "36.2-1")}
            catalog.updates = list(catalog.update_info)
            return True

        class FakeHelper:
            def __init__(self, cmd, **_kw):
                calls.append(tuple(cmd[2:]))
                self.upgrade = cmd[2] == "upgrade"
                self.stdout = self.output()

            def output(self):
                if self.upgrade:
                    yield "@@PROGRESS download 60\n"
                    release.wait(5)
                    yield "upgrading protobuf...\n"
                    yield "@@PROGRESS hooks 100\n"
                else:
                    yield "@@ERROR outdated\n"

            def wait(self):
                return 0 if self.upgrade else 1

        win = store.Store()
        self.addCleanup(win.destroy)
        self.addCleanup(release.set)
        win.show_all()
        real_popen = subprocess.Popen

        def fake_popen(cmd, **kwargs):
            if cmd[:2] == ["pkexec", store.HELPER]:
                return FakeHelper(cmd, **kwargs)
            return real_popen(cmd, **kwargs)

        with patch.object(store.subprocess, "Popen", fake_popen), patch.object(store.Catalog, "check_updates", fake_updates):
            win.run_helper("install", ["kicad"], "Installing KiCad…")
            self.assertTrue(pump(lambda: "out of date" in win.status.get_text(), 5))
            action = next(b for b in win.status_bar.get_children() if isinstance(b, Gtk.Button) and b.get_mapped())
            action.clicked()
            self.assertTrue(pump(lambda: win.update_view and "protobuf" in win.update_view.rows, 5))
            view = win.update_view
            update = next(b for b in view.buttons.get_children() if b.get_label() == "Update All")
            update.clicked()
            self.assertTrue(pump(lambda: win.progress.get_fraction() > 0, 5))
            parent = view.widget.get_parent()
            win.show_page("discover")
            self.assertTrue(pump(win.progress.get_mapped, 5))
            self.assertGreater(win.progress.get_fraction(), 0)
            win.run_helper("install", ["another"], "Installing…")
            win.open_updates()
            self.assertIs(win.update_view, view)
            self.assertIs(view.widget.get_parent(), parent)
            win.show_page("discover")
            release.set()
            self.assertTrue(pump(lambda: view.finished, 5))
            self.assertEqual(win.current, ("discover", None))
            self.assertTrue(win.status_bar.get_mapped())
            self.assertFalse(win.progress.get_mapped())
            self.assertEqual(win.status.get_text(), "Done.")
            self.assertEqual(calls, [("install", "kicad"), ("upgrade",)])
            self.assertFalse(win.catalog.updates)

    def test_pkexec_failure_is_not_reported_as_cancelled(self):
        """pkexec konci 126/127 i kdyz okno pro heslo vubec neprislo: Store pak psal jen "Zruseno."
        (hlaseni 16. 12. 2026). Zrusene je jen zavrene okno, jinak se ukaze duvod od pkexec.
        Texty a kody jsou presne ty, ktere pkexec (polkit 126) vypisuje."""
        cases = [
            (126, ["Error executing command as another user: Request dismissed\n"], "Cancelled."),
            (127, [], "Cancelled."),
            (127, ["The value for the SHELL variable was not found in the /etc/shells file\n", "\n",
                   "This incident has been reported.\n"],
             "Failed: Administrator access failed: The value for the SHELL variable was not found in the /etc/shells file"),
            (127, ["Error executing command as another user: No authentication agent found.\n"],
             "Failed: Administrator access failed: No authentication agent found."),
            (127, ["Error executing command as another user: Not authorized\n", "\n",
                   "This incident has been reported.\n"],
             "Failed: The password was not accepted or this account is not an administrator."),
            # chyba samotne instalace s kodem 127 se nezmeni na pkexec
            (1, ["error: target not found: nothing\n"], "Failed: target not found: nothing"),
        ]
        win = store.Store()
        self.addCleanup(win.destroy)
        win.show_all()
        real_popen = subprocess.Popen
        for rc, output, expected in cases:
            class FakeHelper:
                def __init__(self, cmd, **_kw):
                    self.stdout = iter(output)

                def wait(self):
                    return rc

            def fake_popen(cmd, **kwargs):
                if cmd[:2] == ["pkexec", store.HELPER]:
                    return FakeHelper(cmd, **kwargs)
                return real_popen(cmd, **kwargs)
            with self.subTest(rc=rc, output=output[:1]), patch.object(store.subprocess, "Popen", fake_popen):
                win.status.set_text("")
                win.run_helper("install", ["geany"], "Installing Geany…")
                self.assertTrue(pump(lambda: win.status.get_text() not in ("", "Installing Geany…"), 5))
                self.assertEqual(win.status.get_text(), expected)
                self.assertFalse(win.progress.get_mapped())

    def test_12b_install_updates_card_in_list(self):
        """Instalace z karty v seznamu: tlacitko ukazuje prubeh a po dokonceni Otevrit (driv se seznam
        karet stranky vymazal hned po vytvoreni a karta zustala na Ziskat). Zadna skutecna instalace:
        pkexec je nahrazeny."""
        lines, calls = threading.Event(), []

        class FakeHelper:
            def __init__(self, cmd, **_kw):
                calls.append(tuple(cmd))
                self.stdout = self.out()

            @staticmethod
            def out():
                yield "@@PROGRESS download 50 luxos-mail\n"
                lines.wait(10)
                yield "@@PROGRESS install 100 1/1 luxos-mail\n"

            def wait(self):
                return 0
        old_popen, old_query = store.subprocess.Popen, store.Catalog.query_installed
        desktop = os.path.join(DATA, "applications", "luxos-mail.desktop")
        store.subprocess.Popen = FakeHelper
        try:
            self.luxos_names()
            self.assertEqual(len(self.win.cards), len(cards(self.win)))
            mail = card(self.win, "Mail")
            self.assertEqual(mail.button.get_label(), "Get")
            mail.button.clicked()
            self.assertTrue(pump(lambda: mail.button.get_label().endswith("%") and
                                 not mail.button.get_sensitive(), 5))
            self.assertTrue(mail.button.spinner.get_mapped())
            # Another app cannot be installed now, but an installed one can be opened
            other = card(self.win, "LuxAI").button
            self.assertFalse(other.get_sensitive())
            self.assertIn("Another app", other.get_tooltip_text())
            self.assertTrue(card(self.win, "Terminal").button.get_sensitive())
            shot(self.win, "installing-list")
            # The page of the app shows the same (the button there stayed on Get, report 29 Dec 2026)
            self.win.show_detail(mail.app)
            main = next(b for b in widgets(self.win) if isinstance(b, store.ActionButton) and b.get_mapped())
            self.assertTrue(pump(lambda: main.spinner.get_mapped(), 5))
            self.assertTrue(main.get_label().endswith("%"))
            self.assertFalse(main.get_sensitive())
            shot(self.win, "installing-detail")
            self.win.go_back()
            self.assertTrue(pump(mail.button.get_mapped, 5))
            store.Catalog.query_installed = lambda cat: old_query(cat) | {"luxos-mail"}
            with open(desktop, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Mail\nExec=true\n")
            lines.set()
            self.assertTrue(pump(lambda: mail.button.get_label() == "Open", 5))
            self.assertTrue(mail.button.get_sensitive())
            self.assertFalse(mail.button.spinner.get_mapped())
            self.assertTrue(other.get_sensitive())
            self.assertIsNone(other.get_tooltip_text())
            self.assertEqual(calls, [("pkexec", store.HELPER, "install", "luxos-mail")])
        finally:
            lines.set()
            store.subprocess.Popen, store.Catalog.query_installed = old_popen, old_query
            if os.path.exists(desktop):
                os.unlink(desktop)
            self.win.catalog.refresh_installed()
            self.win.status_bar.hide()

    def test_12c_flathub_install_shows_percent(self):
        """A Flathub install showed only a pulsing bar (report 18 Dec 2026). lux reports the percent when the
        Store asks for it with LUX_PROGRESS=1. No real install: lux is replaced."""
        lines, runs = threading.Event(), []

        class FakeLux:
            def __init__(self, cmd, env=None, **_kw):
                runs.append((tuple(cmd), env.get("LUX_PROGRESS")))
                self.stdout = self.out()

            @staticmethod
            def out():
                yield "org.example.Sketch is installed from Flathub (isolated Flatpak app)\n"
                yield "@@PROGRESS download 40\n"
                lines.wait(10)
                yield "Installation complete.\n"

            def wait(self):
                return 0

        real_popen = subprocess.Popen

        def fake_popen(cmd, **kwargs):
            if cmd[0] == "lux":
                return FakeLux(cmd, **kwargs)
            return real_popen(cmd, **kwargs)

        app = store.App("org.example.Sketch", "Sketch Pad", "", "flathub")
        win = store.Store()
        self.addCleanup(win.destroy)
        self.addCleanup(lines.set)
        win.show_all()
        with patch.object(store.subprocess, "Popen", fake_popen):
            win.run_lux("install", app, "Installing Sketch Pad from Flathub…")
            self.assertTrue(pump(lambda: win.progress_pct.get_text() == "40 %", 5))
            self.assertTrue(win.progress_pct.get_mapped())
            self.assertAlmostEqual(win.progress.get_fraction(), 0.4)
            self.assertEqual(win.busy.get(app.pkg), "40 %")
            lines.set()
            self.assertTrue(pump(lambda: win.status.get_text() == "Done.", 5))
            self.assertFalse(win.progress.get_mapped())
            self.assertFalse(win.progress_pct.get_mapped())
        self.assertEqual(runs, [(("lux", "-y", "install", "org.example.Sketch"), "1")])

    def test_20_open_deb_install_open_remove(self):
        """Dvojklik na .deb: stranka s pripravou, pak aplikace z balicku (nazev a ikona z .desktop, upozorneni),
        Instalovat = pkexec luxos-deb-helper s kontrolnim souctem pripraveneho balicku, pak Otevrit a Odebrat.
        Skutecny lux_deb.py, falesny lux_alpm (repozitar) a pkexec; zadna instalace."""
        sys.path.insert(0, os.path.join(source_catalog.PACKAGES, "lux", "tests"))
        import test_lux_deb
        work = tempfile.mkdtemp(prefix="deb-", dir=TMP)
        deb = test_lux_deb.make_deb(os.path.join(work, "example_2.0_amd64.deb"), test_lux_deb.standard_data())
        alpm = os.path.join(work, "lux_alpm.py")
        with open(alpm, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(alpm, 0o755)
        local = os.path.join(work, "local")
        os.makedirs(local)
        calls, finish = [], threading.Event()

        class FakeHelper:
            def __init__(self, cmd, **_kw):
                calls.append(tuple(cmd))
                self.stdout = self.out()

            @staticmethod
            def out():
                yield "@@PROGRESS install 50 1/1 example-deb\n"
                finish.wait(10)
                yield "@@PROGRESS install 100 1/1 example-deb\n"

            def wait(self):
                return 0
        old = (store.LUX_DEB, store.LUX_LOCAL_DB, store.subprocess.Popen, os.environ.get("LUX_ALPM"))
        store.LUX_DEB = os.path.join(source_catalog.PACKAGES, "lux", "lux_deb.py")
        store.LUX_LOCAL_DB = local
        os.environ["LUX_ALPM"] = alpm
        before = self.win.current
        try:
            self.win.open_deb(deb)
            texts = lambda: [w.get_text() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Label)]  # noqa: E731
            self.assertEqual(self.win.current[0], "deb")
            self.assertIn("Preparing example_2.0_amd64.deb…", texts())
            self.assertTrue(pump(lambda: self.win.current[0] == "detail", 60), texts())
            app = self.win.current[1]
            self.assertEqual((app.pkg, app.name, app.desktop), ("example-deb", "Example", "example"))
            page = texts()
            for want in ("Example", "Example app for tests", "Downloaded package (.deb)", "1:2.0~beta-3ubuntu1",
                         "example-deb"):
                self.assertIn(want, page)
            joined = "\n".join(page)
            self.assertIn("not checked by LuxOS", joined)
            self.assertIn("setup scripts are not run", joined)
            self.assertIn("/opt/Example/chrome-sandbox", joined)
            self.assertIn("libmissing.so.7", joined)
            self.assertIsNotNone(self.win.detail_image.get_pixbuf() if self.win.detail_image else None)
            shot(self.win, "deb-detail")
            buttons = {w.get_label(): w for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)}
            self.assertNotIn("Remove", buttons)
            store.subprocess.Popen = FakeHelper
            buttons["Get"].clicked()
            self.assertTrue(pump(lambda: calls, 5))
            self.assertEqual(calls, [("pkexec", store.DEB_HELPER, app.deb["sha256"], app.deb["package"])])
            self.assertTrue(os.path.exists(app.deb["package"]))
            buttons["Get"].clicked()                  # druhe kliknuti behem instalace nic nespusti
            pump(timeout=0.3)
            self.assertEqual(len(calls), 1)
            os.makedirs(os.path.join(local, "example-deb-1:2.0_beta_3ubuntu1-1"))
            finish.set()
            self.assertTrue(pump(lambda: "Open" in [w.get_label() for w in widgets(self.win.scroll)
                                                    if isinstance(w, Gtk.Button)], 5))
            self.assertIn("Remove", [w.get_label() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)])
            # jina verze nainstalovana = Aktualizovat (novejsi .deb nainstaluje jako aktualizaci)
            os.rename(os.path.join(local, "example-deb-1:2.0_beta_3ubuntu1-1"), os.path.join(local, "example-deb-1.0-1"))
            self.win.show_detail(app, push=False)
            self.assertIn("Update", [w.get_label() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)])
            # Zpet: predchozi stranka
            self.win.go_back()
            pump(timeout=0.3)
            self.assertEqual(self.win.current, before)
        finally:
            finish.set()
            store.LUX_DEB, store.LUX_LOCAL_DB, store.subprocess.Popen = old[:3]
            if old[3] is None:
                os.environ.pop("LUX_ALPM", None)
            else:
                os.environ["LUX_ALPM"] = old[3]
            self.win.status_bar.hide()

    def test_21_damaged_deb_and_installed_list(self):
        """Poskozeny .deb: stranka s duvodem, nic se neinstaluje. Nainstalovany balik z .deb (skupina luxos-deb)
        je na strance Nainstalovane a jde odebrat."""
        work = tempfile.mkdtemp(prefix="deb-", dir=TMP)
        bad = os.path.join(work, "broken.deb")
        with open(bad, "wb") as f:
            f.write(b"!<arch>\nbroken")
        old = (store.LUX_DEB, store.LUX_LOCAL_DB)
        store.LUX_DEB = os.path.join(source_catalog.PACKAGES, "lux", "lux_deb.py")
        try:
            self.win.open_deb(bad)
            texts = lambda: [w.get_text() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Label)]  # noqa: E731
            self.assertTrue(pump(lambda: "broken.deb cannot be installed" in texts(), 30), texts())
            self.assertIn("The .deb package is damaged.", texts())
            self.assertFalse([w for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)])
            self.win.go_back()
            pump(timeout=0.2)
            # mistni databaze s balikem z .deb a jednim beznym balikem
            local = os.path.join(work, "local")
            for d, group in (("freebuff-deb-0.0.212-1", "luxos-deb"), ("htop-3.3.0-1", None)):
                os.makedirs(os.path.join(local, d))
                name, ver = d.rsplit("-", 2)[0], "-".join(d.rsplit("-", 2)[1:])
                with open(os.path.join(local, d, "desc"), "w") as f:
                    f.write(f"%NAME%\n{name}\n\n%VERSION%\n{ver}\n\n%DESC%\nAn AI coding app\n\n%SIZE%\n614700000\n\n"
                            + (f"%GROUPS%\n{group}\n\n" if group else ""))
                with open(os.path.join(local, d, "files"), "w") as f:
                    f.write("%FILES%\nopt/\nusr/share/applications/missing.desktop\n\n")
            store.LUX_LOCAL_DB = local
            debs = store.installed_debs()
            self.assertEqual([(a.pkg, a.name, a.version, a.size, a.is_deb) for a in debs],
                             [("freebuff-deb", "freebuff-deb", "0.0.212-1", 614700000, True)])
            self.assertEqual(debs[0].source_label(), "Downloaded package (.deb)")
            self.assertEqual(self.win.app_state(debs[0]), "open")
            self.win.catalog.debs = debs
            self.win.show_page("installed")
            pump(timeout=0.3)
            self.assertIn("freebuff-deb", [c.app.pkg for c in cards(self.win)])
            self.win.show_detail(debs[0])
            pump(timeout=0.2)
            self.assertIn("Remove", [w.get_label() for w in widgets(self.win.scroll) if isinstance(w, Gtk.Button)])
            self.win.go_back()
            self.win.catalog.debs = []
        finally:
            store.LUX_DEB, store.LUX_LOCAL_DB = old

    def test_13_appstream_description(self):
        """Aplikace z Archu: popis AppStream jako odstavce a seznam (driv prosty text s tecnami)."""
        self.open_detail("Firefox", page="discover")
        [desc] = [w for w in widgets(self.win.scroll) if isinstance(w, store.DescriptionView)]
        texts = self.labels(desc)
        self.assertIn("Firefox is a fast browser.", texts)
        self.assertIn("Private browsing", texts)
        self.assertEqual(texts.count("•"), 2)
        # snimek AppStream: rozmery az ze stazeneho obrazku (sirka nahledu podle pomeru stran)
        car = self.win.carousel
        self.assertEqual(len(car.thumbs), 1)
        self.assertTrue(pump(lambda: car.thumbs[0][1].get_visible_child_name() == "image", 10))
        self.assertEqual(car.thumbs[0][3], 2 * store.SCREEN_THUMB_HEIGHT)

    def test_15_flathub_metadata_jxl_icon_and_merged_search(self):
        """Hlaseni 2026-11-29 (Store bez popisu a snimku): ikona JPEG XL z AppStream Archu se zobrazi (driv obecna
        ikona), Chromium z Archu s jednou vetou a neplatnym snimkem dostane popis a snimek tehoz Chromia z Flathubu
        (instaluje se dal z Archu), vysledky Flathubu jsou mezi ostatnimi a maji popis z dat Flathubu."""
        cat = self.win.catalog
        chromium = cat.apps["chromium"]
        pix = store.ICONS._decode([chromium.appstream_icon(64)[1]], 64)
        self.assertIsNotNone(pix, "ikona .jxl se nenacetla")
        self.assertLessEqual(max(abs(a - b) for a, b in zip(pix.get_pixels()[:3], (0x42, 0x85, 0xF4))), 8)
        self.assertEqual(chromium.repo, "extra")
        self.assertIsNotNone(chromium.alt)
        self.assertIn(CHROMIUM_FLATHUB_TEXT, [b.get("p") for b in chromium.description_blocks()])
        self.assertEqual([x["url"] for x in chromium.screenshot_list()],
                         ["file://" + os.path.join(REPO, "appstream-firefox.png")])
        # stejny web, jiny nazev (Firefox Nightly): neni tataz aplikace; Firefox ma i vlastni snimek
        firefox = cat.apps["firefox"]
        self.assertIsNone(firefox.alt)
        self.assertIn("Firefox is a fast browser.", [b.get("p") for b in firefox.description_blocks()])
        # hledani: Chromium z Archu i z Flathubu v jedne mrizce, Flathub se znackou a popisem z dat Flathubu
        old = store.LUX_COMMUNITY
        store.LUX_COMMUNITY = shutil.which("true")
        try:
            self.win.show_page("search", "chromium")
            self.assertTrue(pump(lambda: len([c for c in cards(self.win) if c.app.name == "Chromium Web Browser"]) == 2,
                                 10), [c.app.name for c in cards(self.win)])
            both = [c for c in cards(self.win) if c.app.name == "Chromium Web Browser"]
            self.assertEqual({c.app.repo for c in both}, {"extra", "flathub"})
            self.assertIs(both[0].get_parent().get_parent(), both[1].get_parent().get_parent(), "ruzne mrizky")
            flat = [c for c in both if c.app.is_flatpak][0]
            self.assertIn("Flathub", self.labels(flat))
            self.assertNotIn("From Flathub", self.labels(self.win.scroll))
            self.assertIsNotNone(flat.app.component)
            self.assertIn(CHROMIUM_FLATHUB_TEXT, [b.get("p") for b in flat.app.description_blocks()])
            self.win.show_detail(flat.app)
            pump(timeout=0.3)
            self.assertIn(CHROMIUM_FLATHUB_TEXT, self.labels(self.win.scroll))
            # jen na Flathubu: vlastni karta v teze mrizce
            self.win.show_page("search", "sketch")
            self.assertTrue(pump(lambda: any(c.app.name == "Sketch Pad" for c in cards(self.win)), 10))
        finally:
            store.LUX_COMMUNITY = old

    def test_16_back_keeps_search_and_inflight_flathub(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def search(query):
            calls.append(query)
            started.set()
            release.wait(5)
            return [store.App("org.example.Sketch", "Sketch Pad", "", "flathub")]

        old_command, store.LUX_COMMUNITY = store.LUX_COMMUNITY, shutil.which("true")
        cat = self.win.catalog
        cat.flathub_search = search
        try:
            self.win.show_page("search", "chromium")
            page = self.win.scroll.get_child()
            chromium = card(self.win, "Chromium Web Browser")
            self.assertTrue(pump(started.is_set, 3))
            self.win.show_detail(chromium.app)
            release.set()
            self.assertTrue(pump(lambda: any(a.name == "Sketch Pad" for a in cat.flathub_apps), 5))
            self.win.go_back()
            self.assertIs(self.win.scroll.get_child(), page)
            self.assertIs(card(self.win, "Chromium Web Browser"), chromium)
            sketch = card(self.win, "Sketch Pad")
            self.win.show_detail(sketch.app)
            self.win.go_back()
            self.assertIs(card(self.win, "Sketch Pad"), sketch)
            self.assertEqual(calls, ["chromium"])
        finally:
            release.set()
            del cat.flathub_search
            store.LUX_COMMUNITY = old_command

    def test_17_back_restores_list_scroll(self):
        self.win.show_page("luxos")
        adj = self.win.scroll.get_vadjustment()
        self.assertTrue(pump(lambda: adj.get_upper() - adj.get_page_size() >= 100, 5))
        adj.set_value(100)
        self.win.show_detail(self.win.cards[0].app)
        self.assertTrue(pump(lambda: adj.get_value() == 0, 3))
        self.win.go_back()
        self.assertTrue(pump(lambda: adj.get_value() == 100, 3))

    def test_14_drivers_category(self):
        """Kategorie Ovladace: baliky bez AppStream (spice-vdagent - hlaseni z GNOME Boxes: v Obchode nebyl),
        doporucene pro tento pocitac nahore, nainstalovany ovladac bez tlacitka Otevrit, hledani podle baliku."""
        self.win.show_page("drivers")
        pump(timeout=0.3)
        sections = self.win.page_sections("drivers", None)
        grids = [[a.pkg for a in v] for k, v in sections if k == "grid"]
        heads = [v for k, v in sections if k == "section"]
        self.assertEqual(heads, ["Recommended for this computer", "All drivers"])
        self.assertEqual(grids[0], ["spice-vdagent"])
        self.assertEqual(grids[1][0], "luxos-drivers")          # aplikace Ovladace (grafika, Wi-Fi) prvni
        self.assertEqual(sorted(grids[1][1:]), ["hplip", "virtualbox-guest-utils"])
        names = [c.app.name for c in cards(self.win)]
        for want in ("SPICE guest agent", "VirtualBox Guest Additions", "HP printers and scanners", "Drivers"):
            self.assertIn(want, names)
        self.assertEqual(card(self.win, "SPICE guest agent").button.get_label(), "Get")
        self.assertEqual(card(self.win, "HP printers and scanners").button.get_label(), "Installed")
        # v ostatnich kategoriich ovladace nejsou, hledani je najde i podle nazvu baliku
        self.win.show_page("system")
        pump(timeout=0.3)
        self.assertNotIn("SPICE guest agent", [c.app.name for c in cards(self.win)])
        self.win.show_page("search", "spice")
        pump(timeout=0.3)
        self.assertIn("SPICE guest agent", [c.app.name for c in cards(self.win)])
        # Ziskat spusti instalaci balicku pres pomocny skript
        runs = []
        old = self.win.run_helper
        self.win.run_helper = lambda action, pkgs, *_a: runs.append((action, pkgs))
        try:
            self.win.primary_action(self.win.catalog.apps["spice-vdagent"])
        finally:
            self.win.run_helper = old
        self.assertEqual(runs, [("install", ["spice-vdagent"])])
        # druhe kliknuti, kdyz uz instalace bezi (okno pro heslo jeste neprislo): nic dalsiho se nespusti -
        # druha instalace by skoncila "Failed: konflikt souboru", i kdyz se aplikace nainstalovala (2026-12-03)
        self.win.busy["spice-vdagent"] = "0 %"
        self.win.run_helper = lambda action, pkgs, *_a: runs.append((action, pkgs))
        try:
            self.win.primary_action(self.win.catalog.apps["spice-vdagent"])
            self.win.confirm_remove(self.win.catalog.apps["spice-vdagent"])
        finally:
            self.win.run_helper = old
            self.win.busy.pop("spice-vdagent", None)
        self.assertEqual(runs, [("install", ["spice-vdagent"])])
        set_theme(False)
        self.win.show_page("drivers")
        shot(self.win, "drivers-light")
        set_theme(True)
        shot(self.win, "drivers-dark")
        set_theme(False)


if __name__ == "__main__":
    unittest.main()
