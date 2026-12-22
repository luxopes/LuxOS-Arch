# LuxOS Studio - hodnoty vzhledu, ktere Studio meni, hotove vzhledy a vlastni profily.
#
# Kazda volba zije ve svem souboru: ~/.config/luxos/appearance.conf (lista, pruhlednost Docku, tlacitka oken),
# ~/.config/luxos/dock.conf (Dock) a ~/.config/luxwm/luxwm.conf (stiny, animace, rozmazani). Lista, Dock
# a luxwm soubory sleduji nebo je po zapisu nacitaji, zmena je hned videt na skutecne plose.
#
#   model.read() -> {klic: hodnota}          vsechny volby (chybejici = vychozi), hodnoty jako text
#   model.write({klic: hodnota})              zapise zmenene klice (i vychozi hodnotu vyslovne)
#   model.raw(), model.restore({klic: text nebo None})   presny obsah souboru pro Vratit (None = radek smazat)
#   model.PRESETS, model.preset(id)          hotove vzhledy: kompletni sada stylovych voleb
#   model.matches(values, preset)            vzhled odpovida hotovemu vzhledu
#   model.profiles(), model.save_profile(nazev, hodnoty), model.delete_profile(nazev)
#   model.patch(obsah, zmeny)                KLIC=hodnota v souboru bez zasahu do ostatnich radku
load luxos_glib, glib as glib
load json
load luxos_text as text
load luxos_bar_items as bar
load luxos_dock_model as dock
load luxos_look as look
load luxos_wm_config as wmconf
load luxos_icon_sets as sets

DIR = glib.user_config_dir() + "/luxos"
APPEARANCE = DIR + "/appearance.conf"
DOCK = DIR + "/dock.conf"
PROFILES = DIR + "/studio-profiles.json"

# Stylove volby: [soubor, klic, vychozi hodnota]
STYLE = [
    ["appearance", "BAR_OPACITY", "62"],
    ["appearance", "BAR_COVER", "wallpaper"],
    ["appearance", "BAR_STYLE", "rounded"],
    ["appearance", "BAR_HEIGHT", String(bar.HEIGHT)],
    ["appearance", "BAR_CLOCK", "center"],
    ["appearance", "BAR_SECONDS", "no"],
    ["appearance", "BAR_DATE", "yes"],
    ["appearance", "BAR_POSITION", "top"],
    ["appearance", "BAR_START", "menu"],
    ["appearance", "DOCK_OPACITY", "75"],
    ["appearance", "WM_BUTTONS", "auto"],
    ["appearance", "WM_BUTTON_SIDE", "left"],
    ["appearance", "WM_BUTTON_STYLE", "lights"],
    ["dock", "ICON_SIZE", "48"],
    ["dock", "ZOOM", "150"],
    ["dock", "SPACING", "100"],
    ["dock", "HIDE", "dodge"],
    ["dock", "INDICATOR", "windows"],
    ["dock", "MOVE_MS", "200"],
    ["dock", "POSITION", "bottom"],
    ["wm", "window_shadow", "100"],
    ["wm", "window_animations", "100"],
    ["wm", "slide_ms", "420"],
    ["wm", "blur", "yes"],
    ["wm", "blur_radius", "32"]
]
# Kept in the settings of GTK, not in a file of LuxOS. Built-in looks leave them as they are.
LOOK = ["ICONS", "POINTER"]
LOOK_FILE_LIMIT = 65536
# Ciselne volby: rozsah, mimo nej plati vychozi hodnota
RANGES = {"BAR_OPACITY": [0, 100], "BAR_HEIGHT": [bar.HEIGHT_MIN, bar.HEIGHT_MAX], "DOCK_OPACITY": [0, 100], "ICON_SIZE": [24, 128], "ZOOM": [100, 200],
    "SPACING": [50, 180], "MOVE_MS": [0, 400], "window_shadow": [0, 200], "window_animations": [0, 300],
    "slide_ms": [0, 2000], "blur_radius": [8, 64]}
# BAR_COVER: clear = bez pozadi (vychozi LuxOS, skel), wallpaper = sklo, material = plocha jako panel Windows
CHOICES = {"BAR_COVER": ["wallpaper", "clear", "material"], "BAR_STYLE": ["rounded", "classic"], "BAR_CLOCK": ["center", "right"], "BAR_SECONDS": ["yes", "no"],
    "BAR_DATE": ["yes", "no"], "WM_BUTTONS": ["auto", "standard", "large", "larger"],
    "WM_BUTTON_SIDE": ["left", "right"], "WM_BUTTON_STYLE": ["lights", "icons"], "HIDE": dock.HIDE_MODES,
    "INDICATOR": dock.INDICATORS, "blur": ["yes", "no"], "BAR_POSITION": ["top", "bottom"], "BAR_START": ["menu", "launchpad"],
    "POSITION": dock.POSITIONS}

# gtk-decoration-layout podle strany tlacitek (vychozi LuxOS v xdg/gtk-3.0/settings.ini)
BUTTON_LAYOUTS = {"left": "close,minimize,maximize:", "right": ":minimize,maximize,close"}

# Polozky listy, ktere nektery vzhled schovava nebo pridava: kazdy vzhled je nejdriv vrati na vychozi, jinak by po
# Minimal nebo Windows zustaly v dalsim vzhledu chybet. Ostatni (CPU, pamet..) a poradi zustanou, jak je clovek
# nastavil; vychozi vzhled LuxOS ("items": "default") vrati celou listu.
PRESET_ITEMS = ["BAR_SHOW_APP", "BAR_SHOW_TASKS", "BAR_SHOW_WORKSPACES", "BAR_SHOW_KEYBOARD", "BAR_SHOW_SEARCH"]

# Hotove vzhledy: jen odchylky od vychozich hodnot. LuxOS = lista jako v /etc/skel (bez pozadi, se sekundami).
PRESETS = [
    {"id": "luxos", "title": "LuxOS", "hint": "The default look.", "items": "default",
     "values": {"BAR_COVER": "clear", "BAR_SECONDS": "yes"}},
    {"id": "glass", "title": "Glass", "hint": "See-through menu bar and Dock, stronger blur and shadows.",
     "values": {"BAR_SECONDS": "yes", "BAR_OPACITY": "15", "DOCK_OPACITY": "35", "blur_radius": "48", "window_shadow": "140"}},
    {"id": "minimal", "title": "Minimal", "hint": "Fewer items in the menu bar, the Dock appears at the bottom edge.",
     "values": {"BAR_COVER": "clear", "BAR_OPACITY": "0", "BAR_DATE": "no", "HIDE": "autohide", "ICON_SIZE": "44", "ZOOM": "100",
                "INDICATOR": "running", "BAR_SHOW_WORKSPACES": "0", "BAR_SHOW_KEYBOARD": "0", "BAR_SHOW_SEARCH": "0"}},
    {"id": "compact", "title": "Compact", "hint": "Smaller Dock and lighter shadows for small screens.",
     "values": {"BAR_COVER": "clear", "BAR_SECONDS": "yes", "BAR_STYLE": "classic", "ICON_SIZE": "36", "ZOOM": "130", "SPACING": "70", "window_shadow": "60"}},
    {"id": "touch", "title": "Large Controls", "hint": "Larger menu bar, Dock icons and window buttons. Easier to read and to touch.",
     "values": {"BAR_COVER": "clear", "BAR_SECONDS": "yes", "BAR_HEIGHT": "40", "ICON_SIZE": "72", "ZOOM": "100", "SPACING": "120", "WM_BUTTONS": "large"}},
    {"id": "windows", "title": "Windows Style", "hint": "Taskbar at the bottom with Start, open windows, tray and clock. Window buttons on the right.",
     "values": {"BAR_COVER": "material", "BAR_POSITION": "bottom", "BAR_HEIGHT": "40", "BAR_START": "launchpad", "BAR_STYLE": "classic", "BAR_CLOCK": "right",
                "BAR_OPACITY": "90", "BAR_SHOW_APP": "0", "BAR_SHOW_TASKS": "1", "HIDE": "off",
                "WM_BUTTON_SIDE": "right", "WM_BUTTON_STYLE": "icons"}},
    {"id": "saver", "title": "Performance", "hint": "No blur and animations. Best for older and slower computers, saves battery and helps in games.",
     "values": {"blur": "no", "window_animations": "0", "slide_ms": "0", "MOVE_MS": "0", "ZOOM": "100",
                "window_shadow": "50", "BAR_OPACITY": "100", "DOCK_OPACITY": "100"}}
]

function file_of(key):
    for entry in STYLE:
        if entry[1] == key:
            return entry[0]
        end
    end
    if key == "BAR_ORDER" or key.startswith("BAR_SHOW_"):
        return "appearance"
    end
    if key == "ITEMS":
        return "dock"
    end
    if key in LOOK:
        return "look"
    end
    return ""
end

function default_of(key):
    for entry in STYLE:
        if entry[1] == key:
            return entry[2]
        end
    end
    for item in bar.ITEMS:
        if item[1] == key:
            return "1" if item[3] else "0"
        end
    end
    if key == "BAR_ORDER":
        return ",".join(bar.RIGHT_ORDER)
    end
    return ""
end

function item_keys():
    return [item[1] for item in bar.ITEMS] + ["BAR_ORDER"]
end

function style_keys():
    return [entry[1] for entry in STYLE]
end

function all_keys():
    return style_keys() + item_keys() + LOOK
end

# Hodnota ze souboru, nebo vychozi, kdyz je mimo rozsah nebo volby
function clean(key, value):
    value = dock.unquote(value.strip())
    if key in RANGES:
        r = RANGES[key]
        if not text.is_digits(value) or Int(value) < r[0] or Int(value) > r[1]:
            return default_of(key)
        end
        return String(Int(value))
    end
    if key in CHOICES:
        return value if value in CHOICES[key] else default_of(key)
    end
    if key == "BAR_ORDER":
        return ",".join(bar.right_order(value))
    end
    if key.startswith("BAR_SHOW_"):
        for item in bar.ITEMS:
            if item[1] == key:
                return "1" if bar.enabled({key: value}, item) else "0"
            end
        end
    end
    return value
end

function read():
    files = {"appearance": text.parse_kv(glib.read_text(APPEARANCE)), "dock": text.parse_kv(glib.read_text(DOCK)),
             "wm": look.wm_conf()}
    out = {}
    for key in style_keys() + item_keys():
        raw = files[file_of(key)].get(key, None)
        out[key] = default_of(key) if raw == None else clean(key, raw)
    end
    # lista bere datum jako zapnute, dokud neni "no"; sekundy jen "yes"
    out["BAR_DATE"] = "no" if out["BAR_DATE"] == "no" else "yes"
    out["ITEMS"] = " ".join(dock.parse_conf(glib.read_text(DOCK))["items"])
    out["ICONS"] = sets.current()
    out["POINTER"] = look.cursor()[0]
    return out
end

function pins(values):
    return [entry for entry in values["ITEMS"].split(" ") if entry != ""]
end

# Zmeneny klic zustane na svem radku, novy se prida na konec, None radek smaze
function patch(content, changes):
    lines = []
    done = []
    for line in content.split("\n"):
        key = text.partition(line, "=")[0].strip()
        if key in changes and not line.strip().startswith("#"):
            if changes[key] != None and not (key in done):
                lines.append(key + "=" + changes[key])
            end
            done.append(key)
        else:
            lines.append(line)
        end
    end
    while len(lines) > 0 and lines[-1] == "":
        call lines.pop()
    end
    for key in changes:
        if changes[key] != None and not (key in done):
            lines.append(key + "=" + changes[key])
        end
    end
    return "\n".join(lines) + "\n" if len(lines) > 0 else ""
end

# Zapis do souboru podle klicu. Dock bere pripnute aplikace v uvozovkach; exact = hodnoty z raw() beze zmeny.
function write(changes):
    return write_values(changes, False)
end

function restore(changes):
    return write_values(changes, True)
end

function write_values(changes, exact):
    groups = {"appearance": {}, "dock": {}, "wm": {}, "look": {}}
    for key in changes:
        where = file_of(key)
        if where != "":
            value = changes[key]
            if key == "ITEMS" and value != None and not exact:
                value = "\"" + value + "\""
            end
            groups[where][key] = value
        end
    end
    ok = True
    call glib.mkdir_p(DIR)
    for pair in [["appearance", APPEARANCE], ["dock", DOCK]]:
        if len(groups[pair[0]]) > 0:
            if not glib.write_atomic(pair[1], patch(glib.read_text(pair[1]), groups[pair[0]])):
                ok = False
            end
        end
    end
    if len(groups["wm"]) > 0 and not look.wm_save(groups["wm"]):
        ok = False
    end
    if "ICONS" in groups["look"]:
        call sets.set_icons(groups["look"]["ICONS"])
    end
    if "POINTER" in groups["look"]:
        call look.set_cursor(groups["look"]["POINTER"], look.cursor()[1])
    end
    # Tlacitka oken kresli luxwm (appearance.conf nesleduje: nacte ho znovu), aplikace s vlastnim zahlavim
    # (GTK) je maji podle rozlozeni tlacitek v xsettings a GSettings
    wm_keys = [key for key in groups["appearance"] if key.startswith("WM_")]
    if len(wm_keys) > 0:
        call look.wm_request({"cmd": "reload"})
        if "WM_BUTTON_SIDE" in wm_keys:
            side = groups["appearance"]["WM_BUTTON_SIDE"]
            call look.set_button_layout(BUTTON_LAYOUTS["right"] if side == "right" else BUTTON_LAYOUTS["left"])
        end
    end
    return ok
end

# Rozdil mezi hodnotami: {klic: nova hodnota}. I vychozi hodnota se zapise vyslovne: appearance.conf cte
# i relace X11, ktera ma jine vychozi hodnoty (hodiny vpravo, ostre rohy), smazany radek by ji zmenil.
function changes(now, wanted):
    out = {}
    for key in wanted:
        if key in now and now[key] != wanted[key]:
            out[key] = wanted[key]
        end
    end
    return out
end

# Hodnoty presne jak jsou v uzivatelskych souborech (None = radek chybi): Vratit obnovi soubory do puvodni podoby
function raw():
    files = {"appearance": text.parse_kv(glib.read_text(APPEARANCE)), "dock": text.parse_kv(glib.read_text(DOCK)),
             "wm": wmconf.user_conf()["general"], "look": {"ICONS": sets.current(), "POINTER": look.cursor()[0]}}
    out = {}
    for key in all_keys() + ["ITEMS"]:
        out[key] = files[file_of(key)].get(key, None)
    end
    return out
end

function preset(id):
    for p in PRESETS:
        if p["id"] == id:
            return p
        end
    end
    return None
end

# Kompletni hodnoty hotoveho vzhledu nad aktualnimi (polozky listy podle PRESET_ITEMS)
function preset_values(p, now):
    out = {}
    for key in style_keys():
        out[key] = default_of(key)
    end
    for key in item_keys():
        out[key] = default_of(key) if key in PRESET_ITEMS or p.get("items", "") == "default" else now[key]
    end
    for key in LOOK:
        out[key] = now[key]
    end
    for key in p["values"]:
        out[key] = p["values"][key]
    end
    return out
end

function matches(values, p):
    wanted = preset_values(p, values)
    for key in wanted:
        if values.get(key, "") != wanted[key]:
            return False
        end
    end
    return True
end

# ---- vlastni profily: {nazev: {klic: hodnota}} v studio-profiles.json (bez pripnutych aplikaci) ----

function clean_profile(values):
    out = {}
    for key in all_keys():
        if type(values.get(key, None)) == "String":
            out[key] = clean(key, values[key])
        end
    end
    return out
end

function profiles():
    out = {}
    data = None
    safe:
        data = json.decode(glib.read_text(PROFILES))
    end
    if type(data) != "Dictionary":
        return out
    end
    for name in data:
        values = data[name]
        if type(name) == "String" and name.strip() != "" and type(values) == "Dictionary":
            out[name] = clean_profile(values)
        end
    end
    return out
end

function store(all):
    call glib.mkdir_p(DIR)
    return glib.write_atomic(PROFILES, json.encode(all) + "\n")
end

function save_profile(name, values):
    all = profiles()
    keep = {}
    for key in all_keys():
        keep[key] = values[key]
    end
    all[name] = keep
    return store(all)
end

function delete_profile(name):
    all = profiles()
    if name in all:
        call all.pop(name)
    end
    return store(all)
end

# Profil nad aktualnimi hodnotami (starsi profil nemusi mit vsechny klice, sada ikon nemusi byt nainstalovana)
function profile_values(profile, now):
    out = {}
    for key in all_keys():
        out[key] = profile.get(key, now[key])
    end
    for key in LOOK:
        if not sets.is_installed(out[key], key == "POINTER"):
            out[key] = now[key]
        end
    end
    return out
end

# ---- a look as a file for other people: {"luxos_look": 1, "name": .., "values": {..}} ----

function free_name(name, taken):
    n = 1
    out = name
    while out in taken:
        n = n + 1
        out = name + " " + String(n)
    end
    return out
end

# Path of the new file, "" on an error
function export_profile(name, folder):
    base = name.replace("/", "-")
    file = free_name(base, [f[:-8] for f in glib.list_dir(folder) if f.endswith(".luxlook")])
    path = folder + "/" + file + ".luxlook"
    content = json.encode({"luxos_look": 1, "name": name, "values": profiles()[name]}) + "\n"
    return path if glib.write_atomic(path, content) else ""
end

# Name of the added look, "" when the file is not a look
function import_profile(path):
    data = None
    safe:
        if glib.stat(path)[0] <= LOOK_FILE_LIMIT:
            data = json.decode(glib.read_text(path))
        end
    end
    if type(data) != "Dictionary" or type(data.get("name", None)) != "String" or type(data.get("values", None)) != "Dictionary":
        return ""
    end
    values = clean_profile(data["values"])
    name = data["name"].replace("\n", " ").strip()[:40]
    if name == "" or len(values) == 0:
        return ""
    end
    all = profiles()
    name = free_name(name, all)
    all[name] = values
    return name if store(all) else ""
end
