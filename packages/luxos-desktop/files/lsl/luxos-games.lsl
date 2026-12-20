# LuxOS - Herni rezim (aplikace): seznam her, u kazde Hrat a jestli se Herni rezim zapne automaticky, a volby
# behem hry. Samotnou praci dela sluzba luxos-game-mode (root, luxos-tweaks): kdyz bezi hra, programy na pozadi
# zpomali, tezke ulohy systemu pocka, pamet programu na pozadi zkomprimuje do zram a zapne profil Vykon.
#
# Hry: ~/.config/luxos/games.json [{"name", "desktop" (id .desktop) nebo "exec" (vybrany program), "match",
# "auto"}]. match = nazev procesu (Exec bez obalu) nebo id aplikace z Flatpaku (sluzba ho porovna s FLATPAK_ID).
#   auto  match je v GAMES= v ~/.config/luxos/game-mode.conf: Herni rezim se zapne, at hru spustite odkudkoli,
#   rucne jen tlacitko Hrat: hra bezi s LUXOS_GAME=1 (jako `luxos-game run`).
# Ostatni GAMES= (z Nastaveni > Herni rezim nebo rucne) zustanou. Volby ENABLED, PERFORMANCE, QUIET, RECLAIM
# a RECLAIM_TARGET jsou v tomtez souboru; sluzba je cte pri kazde kontrole (2 s), heslo neni potreba.
#
# Testy: LUXOS_UI_TEST (luxos_settings_ui), LUXOS_GAMES_LAUNCH=soubor (Hrat jen zapise prikaz),
# LUXOS_GAME_MODE_STATE (stav sluzby).
load env, json
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_apps as apps
load luxos_settings_ui as ui
load luxos_text as text

CONF = glib.user_config_dir() + "/luxos/game-mode.conf"
GAMES = glib.user_config_dir() + "/luxos/games.json"
STATE = env.get("LUXOS_GAME_MODE_STATE", "/run/luxos/game-mode.json")
LAUNCH_LOG = env.get("LUXOS_GAMES_LAUNCH", "")
MAX_TARGET = 70
NORMAL_TARGET = 50

CSS = (".games-hero {"
        + " padding: 18px 20px;"
        + " border-radius: 16px;"
        + " background-image: linear-gradient(120deg, #3d6bff, #7b4dff 60%, #b14dff);"
    + " }\n"
    + ".games-hero label {"
        + " color: white;"
    + " }\n"
    + ".games-title {"
        + " font-size: 24px;"
        + " font-weight: 800;"
    + " }\n"
    + ".games-status {"
        + " font-size: 14px;"
        + " color: rgba(255, 255, 255, 0.88);"
    + " }\n"
    + ".games-hero switch {"
        + " border-color: rgba(255, 255, 255, 0.6);"
    + " }\n"
    + ".game-name {"
        + " font-weight: 600;"
    + " }\n"
    + "button.play {"
        + " border-radius: 10px;"
        + " padding: 4px 16px;"
        + " font-weight: 700;"
        + " border: none;"
        + " box-shadow: none;"
        + " background-image: none;"
        + " background-color: #3d7bff;"
        + " color: white;"
        + " -gtk-outline-radius: 11px;"
    + " }\n"
    + "button.play label {"
        + " color: white;"
    + " }\n"
    + "button.games-add {"
        + " border-radius: 10px;"
        + " padding: 6px 14px;"
        + " -gtk-outline-radius: 11px;"
    + " }\n"
    + ".games-empty {"
        + " padding: 18px 16px;"
    + " }\n")

S = {"window": 0, "status": 0, "list": 0, "service": "", "timer": 0, "picker": 0, "dark": False, "picker_rows": [],
     "picker_names": []}

# ---- data --------------------------------------------------------------------------------------------------

function conf():
    return ui.read_kv(CONF)
end

function conf_yes(key):
    return conf().get(key, "yes").strip().lower() in ["yes", "1", "true", "on"]
end

function set_conf(key, value):
    return ui.write_kv(CONF, key, value)
end

function load_games():
    value = None
    safe:
        value = json.decode(glib.read_text(GAMES))
    end
    if type(value) != "List":
        return []
    end
    out = []
    for g in value:
        if type(g) == "Dictionary" and g.get("name", "") != "" and g.get("match", "") != "":
            out.append(g)
        end
    end
    return out
end

function save_games(items):
    call glib.mkdir_p(ui.dirname(GAMES))
    call glib.write_atomic(GAMES, json.encode(items) + "\n")
    return sync_auto(items)
end

# GAMES= v game-mode.conf: automaticke hry z aplikace + ostatni polozky, ktere aplikace nespravuje
function sync_auto(items):
    managed = [g["match"] for g in items]
    keep = [x for x in conf().get("GAMES", "").split(" ") if x != "" and not (x in managed)]
    auto = [g["match"] for g in items if g.get("auto", True)]
    return set_conf("GAMES", " ".join(keep + auto))
end

# id aplikace z Flatpaku, jinak program z Exec (stejne jako sluzba: nazev procesu)
function match_for(info):
    flatpak = apps.string(info, "X-Flatpak")
    if flatpak != "":
        return flatpak.lower()
    end
    return apps.program(info).lower()
end

function add_app(info):
    m = match_for(info)
    if m == "" or " " in m:
        return False
    end
    items = load_games()
    for g in items:
        if g["match"] == m:
            return False
        end
    end
    items.append({"name": apps.name(info), "desktop": apps.id(info), "match": m, "auto": True})
    call save_games(items)
    return True
end

function add_program(path):
    cut = text.rfind(path, "/")
    name = path[cut + 1:] if cut >= 0 else path
    if name == "" or " " in name:
        return False
    end
    items = load_games()
    for g in items:
        if g["match"] == name.lower():
            return False
        end
    end
    items.append({"name": name, "exec": path, "match": name.lower(), "auto": True})
    call save_games(items)
    return True
end

function set_auto(match, on):
    items = load_games()
    for g in items:
        if g["match"] == match:
            g["auto"] = on
        end
    end
    return save_games(items)
end

function remove_game(match):
    return save_games([g for g in load_games() if g["match"] != match])
end

# ---- Hrat ----------------------------------------------------------------------------------------------------

# Hra ve vlastnim scope (jako z Launchpadu) s LUXOS_GAME=1: Herni rezim se zapne i u rucnich her
function play(match):
    game = None
    for g in load_games():
        if g["match"] == match:
            game = g
        end
    end
    if game == None:
        return False
    end
    argv = []
    if game.get("desktop", "") != "":
        info = apps.find(game["desktop"])
        if info == 0:
            return False
        end
        argv = ["env", "LUXOS_GAME=1", "gio", "launch", apps.path(info)]
    else:
        argv = ["env", "LUXOS_GAME=1", game.get("exec", "")]
    end
    if LAUNCH_LOG != "":
        call glib.write_atomic(LAUNCH_LOG, " ".join(argv) + "\n")
        return True
    end
    return apps.launch_command(glib.app_scope(game["match"]) + argv)
end


# ---- stav sluzby ---------------------------------------------------------------------------------------------

function state():
    value = None
    safe:
        value = json.decode(glib.read_text(STATE))
    end
    return value if type(value) == "Dictionary" else {}
end

function status_text():
    if S["service"] != "active":
        return i18n.T("Game Mode is not running.")
    end
    if not conf_yes("ENABLED"):
        return i18n.T("Off - games run like other apps.")
    end
    s = state()
    if s.get("active", False) == True:
        names = []
        for g in s.get("games", []):
            name = g.get("name", "") if type(g) == "Dictionary" else ""
            if name != "" and not (name in names):
                names.append(name)
            end
        end
        freed = s.get("reclaimed", 0) // 1048576
        line = i18n.TF("On for %s", [", ".join(names)])
        if freed > 0:
            line = line + " · " + i18n.TF("%s MB of memory freed for the game", [String(freed)])
        end
        return line
    end
    return i18n.T("Ready. It turns on by itself when a game starts.")
end

function refresh_status():
    if S["status"] == 0:
        return False
    end
    call glib.spawn_capture(["systemctl", "is-active", "luxos-game-mode.service"], on_active, 0)
    return True
end

function on_active(unused, output, status):
    S["service"] = output.strip()
    call gtk.label_set_text(S["status"], status_text())
    return 0
end

# ---- seznam her ----------------------------------------------------------------------------------------------

# Ikona aplikace v dane velikosti: jmeno z motivu nebo soubor (Icon=/cesta/obrazek.png, v puvodni velikosti
# by byl obri)
function icon_image(icon, size):
    if icon.startswith("/"):
        pixbuf = gtk.pixbuf_new_from_file_at_scale(icon, size, size, True)
        if pixbuf != 0:
            return gtk.image_new_from_pixbuf(pixbuf)
        end
        icon = ""
    end
    image = gtk.image_new_from_icon_name(icon if icon != "" else "application-x-executable", 6)
    call gtk.image_set_pixel_size(image, size)
    return image
end

function game_icon(game):
    name = "applications-games"
    if game.get("desktop", "") != "":
        info = apps.find(game["desktop"])
        if info != 0:
            icon = apps.string(info, "Icon")
            if icon != "":
                name = icon
            end
        end
    end
    return icon_image(name, 40)
end

function on_mode(match, mode):
    call set_auto(match, mode == "auto")
    return fill_games()
end

function on_play(match, button):
    call play(match)
    return 0
end

function on_remove(match, button):
    call remove_game(match)
    return fill_games()
end

function fill_games():
    box = S["list"]
    for child in gtk.container_get_children(box):
        call gtk.widget_destroy(child)
    end
    items = load_games()
    g = ui.group(box, i18n.T("My Games"))
    if len(items) == 0:
        empty = ui.label(i18n.T("No games yet. Add the games you play and choose how Game Mode starts for each."), "hint")
        call gtk.widget_add_class(empty, "games-empty")
        call gtk.box_pack_start(g["box"], empty, False, False, 0)
    end
    for game in items:
        row = gtk.box_new(gtk.HORIZONTAL, 12)
        call gtk.widget_add_class(row, "row")
        if g["rows"] > 0:
            call gtk.widget_add_class(row, "row-sep")
        end
        g["rows"] = g["rows"] + 1
        call gtk.box_pack_start(row, game_icon(game), False, False, 0)
        texts = gtk.box_new(gtk.VERTICAL, 2)
        call gtk.widget_set_valign(texts, gtk.ALIGN_CENTER)
        name = ui.label(game["name"], "game-name")
        call gtk.box_pack_start(texts, name, False, False, 0)
        hint = i18n.T("Game Mode turns on whenever the game starts.") if game.get("auto", True) else i18n.T("Game Mode turns on only when you start the game with Play.")
        call gtk.box_pack_start(texts, ui.label(hint, "hint"), False, False, 0)
        call gtk.box_pack_start(row, texts, True, True, 0)
        mode = ui.combo([["auto", i18n.T("Automatically")], ["manual", i18n.T("Only with Play")]],
                        "auto" if game.get("auto", True) else "manual", "", on_mode, game["match"])
        call gtk.widget_set_valign(mode, gtk.ALIGN_CENTER)
        call gtk.box_pack_start(row, mode, False, False, 0)
        playb = gtk.button_new(i18n.T("Play"))
        call gtk.widget_add_class(playb, "play")
        call gtk.widget_set_valign(playb, gtk.ALIGN_CENTER)
        call glib.connect_data(playb, "clicked", 0, on_play, game["match"])
        call gtk.box_pack_start(row, playb, False, False, 0)
        rm = gtk.button_new_from_icon_name("user-trash-symbolic", 1)
        call gtk.button_set_relief(rm, 2)
        call gtk.widget_set_valign(rm, gtk.ALIGN_CENTER)
        call glib.connect_data(rm, "clicked", 0, on_remove, game["match"])
        call gtk.box_pack_start(row, rm, False, False, 0)
        call gtk.box_pack_start(g["box"], row, False, False, 0)
        # testy: "combo NAZEV manual", "click Play"
        ui.state["rows"][game["name"]] = mode
    end
    buttons = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_set_margins(buttons, 0, 0, 12, 0)
    add = gtk.button_new(i18n.T("Add Game…"))
    call gtk.widget_add_class(add, "games-add")
    call glib.connect_data(add, "clicked", 0, on_add, 0)
    call gtk.box_pack_start(buttons, add, False, False, 0)
    other = gtk.button_new(i18n.T("Choose Program…"))
    call gtk.widget_add_class(other, "games-add")
    call glib.connect_data(other, "clicked", 0, on_choose, 0)
    call gtk.box_pack_start(buttons, other, False, False, 0)
    call gtk.box_pack_start(box, buttons, False, False, 0)
    call gtk.widget_show_all(box)
    return 0
end

# ---- pridani hry: nainstalovane aplikace (hry nahore) -------------------------------------------------------

function is_game_app(info):
    return "Game" in apps.categories(info)
end

# Spoustece her (Steam pozna Herni rezim sam podle SteamAppId; jako "hra" by ho zapnul na celou dobu, co Steam bezi)
# a tahle aplikace do vyberu nepatri
NOT_GAMES = ["steam", "com.valvesoftware.steam", "luxos-games"]

function close_picker():
    if S["picker"] != 0:
        call gtk.widget_destroy(S["picker"])
        S["picker"] = 0
    end
    return 0
end

function on_pick_row(row, lb):
    for item in S["picker_rows"]:
        if item["row"] == row:
            call add_app(item["info"])
        end
    end
    call close_picker()
    return fill_games()
end

function on_pick_search(entry):
    query = gtk.entry_get_text(entry).strip().lower()
    for item in S["picker_rows"]:
        if query == "" or query in item["hay"]:
            call gtk.widget_show(item["row"])
        else:
            call gtk.widget_hide(item["row"])
        end
    end
    return 0
end

function picker_row(lb, info, section):
    box = gtk.box_new(gtk.HORIZONTAL, 12)
    call gtk.widget_set_margins(box, 14, 14, 7, 7)
    call gtk.box_pack_start(box, icon_image(apps.string(info, "Icon"), 32), False, False, 0)
    name = ui.label(apps.name(info), "game-name")
    call gtk.widget_set_valign(name, gtk.ALIGN_CENTER)
    call gtk.box_pack_start(box, name, True, True, 0)
    if section != "":
        tag = ui.label(section, "hint")
        call gtk.widget_set_valign(tag, gtk.ALIGN_CENTER)
        call gtk.box_pack_end(box, tag, False, False, 0)
    end
    call gtk.list_box_insert(lb, box, -1)
    S["picker_rows"].append({"row": gtk.widget_get_parent(box), "info": info,
                             "hay": (apps.name(info) + " " + apps.id(info)).lower()})
    S["picker_names"].append((section if section != "" else i18n.T("Other Apps")) + ": " + apps.name(info))
    return 0
end

# Vyber hry: vyhledavani nahore, seznam s ikonami (hry nahore, oznacene), klik na radek ji prida
function on_add(unused, button):
    call close_picker()
    dialog = gtk.window_new(i18n.T("Add Game"))
    S["picker"] = dialog
    S["picker_names"] = []
    S["picker_rows"] = []
    call ui.header_bar(dialog, i18n.T("Add Game"))
    call gtk.window_set_transient_for(dialog, S["window"])
    call gtk.window_set_modal(dialog, True)
    call gtk.window_set_default_size(dialog, 440, 540)
    page = gtk.box_new(gtk.VERTICAL, 10)
    call gtk.widget_add_class(page, "content")
    call gtk.widget_set_margins(page, 14, 14, 12, 14)
    search = gtk.search_entry_new()
    call gtk.box_pack_start(page, search, False, False, 0)
    lb = gtk.list_box_new()
    call gtk.widget_add_class(lb, "group")
    call gtk.list_box_set_selection_mode(lb, 0)
    taken = [g["match"] for g in load_games()]
    games = {}
    others = {}
    for info in apps.all():
        m = match_for(info)
        if not apps.shown_here(info) or m == "" or m in taken or m in NOT_GAMES or apps.id(info) == "luxos-games.desktop":
            continue
        end
        key = apps.name(info).lower() + "\t" + apps.id(info)
        if is_game_app(info):
            games[key] = info
        else:
            others[key] = info
        end
    end
    for key in sorted(games.keys()):
        call picker_row(lb, games[key], i18n.T("Game"))
    end
    for key in sorted(others.keys()):
        call picker_row(lb, others[key], "")
    end
    scroll = gtk.scrolled_window_new()
    call gtk.scrolled_window_set_policy(scroll, 2, 1)
    call gtk.widget_set_vexpand(scroll, True)
    call gtk.container_add(scroll, lb)
    call gtk.box_pack_start(page, scroll, True, True, 0)
    call gtk.container_add(dialog, page)
    call gtk.connect(search, "search-changed", on_pick_search)
    call gtk.connect(lb, "row-activated", on_pick_row)
    call gtk.widget_show_all(dialog)
    return 0
end

function on_choose(unused, button):
    path = ui.choose_file(S["window"], i18n.T("Add Game"), i18n.T("Programs"), ["*"])
    if path != "":
        call add_program(path)
        call fill_games()
    end
    return 0
end

# ---- volby ---------------------------------------------------------------------------------------------------

function on_option(key, on):
    call set_conf(key, "yes" if on else "no")
    call gtk.label_set_text(S["status"], status_text())
    return 0
end

function on_target(unused, on):
    return set_conf("RECLAIM_TARGET", String(MAX_TARGET if on else NORMAL_TARGET))
end

function build():
    w = ui.window(i18n.T("Game Mode"), "applications-games", 760, 680, 560, 480)
    S["window"] = w
    call gtk.connect(w, "destroy", on_quit)
    scroll = gtk.scrolled_window_new()
    page = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.widget_add_class(page, "content")
    call gtk.widget_set_margins(page, 24, 24, 20, 24)

    hero = gtk.box_new(gtk.HORIZONTAL, 16)
    call gtk.widget_add_class(hero, "games-hero")
    icon = gtk.image_new_from_icon_name("applications-games", 6)
    call gtk.image_set_pixel_size(icon, 56)
    call gtk.box_pack_start(hero, icon, False, False, 0)
    texts = gtk.box_new(gtk.VERTICAL, 4)
    call gtk.widget_set_valign(texts, gtk.ALIGN_CENTER)
    call gtk.box_pack_start(texts, ui.label(i18n.T("Game Mode"), "games-title"), False, False, 0)
    S["status"] = ui.label("", "games-status")
    call gtk.box_pack_start(texts, S["status"], False, False, 0)
    call gtk.box_pack_start(hero, texts, True, True, 0)
    on = ui.switch(conf_yes("ENABLED"), on_option, "ENABLED")
    call gtk.widget_set_valign(on, gtk.ALIGN_CENTER)
    call gtk.box_pack_end(hero, on, False, False, 0)
    ui.state["rows"]["Game Mode"] = on
    call gtk.box_pack_start(page, hero, False, False, 0)

    S["list"] = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(page, S["list"], False, False, 0)
    call fill_games()

    g = ui.group(page, i18n.T("While Playing"))
    call ui.row(g, i18n.T("Maximum performance"),
                i18n.T("Performance power mode, and apps in the background run on one CPU core. Not while Battery Saver is on."),
                ui.switch(conf_yes("PERFORMANCE"), on_option, "PERFORMANCE"))
    call ui.row(g, i18n.T("Free memory for the game"),
                i18n.T("Memory of apps in the background is compressed when a game starts."),
                ui.switch(conf_yes("RECLAIM"), on_option, "RECLAIM"))
    target = conf().get("RECLAIM_TARGET", String(NORMAL_TARGET)).strip()
    call ui.row(g, i18n.T("As much memory as possible"),
                i18n.T("Compresses background apps even more, so the game gets as much memory as possible. Switching back to them then takes a moment longer."),
                ui.switch(target == String(MAX_TARGET), on_target, 0))
    call ui.row(g, i18n.T("Do Not Disturb"), i18n.T("Notifications wait until the game ends."),
                ui.switch(conf_yes("QUIET"), on_option, "QUIET"))
    note = ui.label(i18n.T("Games from Steam, Wine and Proton and games started with gamescope are recognized automatically, even when they are not in the list."), "hint")
    call gtk.widget_set_margins(note, 4, 4, 14, 0)
    call gtk.box_pack_start(page, note, False, False, 0)

    call gtk.container_add(scroll, page)
    call gtk.container_add(w, scroll)
    return w
end

# Testy (LUXOS_UI_TEST): "pick ID.desktop" = vyber v okne Pridat hru, "program CESTA", "play MATCH", "state"
function on_test(command, rest):
    if command == "pick":
        info = apps.find(rest.strip())
        if info != 0:
            call add_app(info)
        end
        call fill_games()
    elif command == "program":
        call add_program(rest.strip())
        call fill_games()
    elif command == "play":
        call play(rest.strip())
    elif command == "picker":
        call on_add(0, 0)
        print "picker " + json.encode(S["picker_names"])
        call close_picker()
    elif command == "state":
        print "state " + json.encode({"games": load_games(), "conf": conf(), "status": gtk.label_get_text(S["status"])})
    end
    return 0
end

function on_quit(unused):
    call gtk.main_quit()
    return 0
end

call glib.set_prgname("luxos-games")
call gtk.init()
S["dark"] = ui.dark_mode()
call gtk.css_load(ui.css(S["dark"]) + CSS)
call build()
ui.state["on_test"] = on_test
call gtk.widget_show_all(S["window"])
call refresh_status()
S["timer"] = glib.timeout_add_seconds(2, refresh_status)
call gtk.main()
