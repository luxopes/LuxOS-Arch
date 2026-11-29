# LuxOS - Nastaveni > Herni rezim: zapnuti, stav (ceka na hru / bezi pro ...), volby behem hry a dalsi hry.
# Volby hrace jsou v ~/.config/luxos/game-mode.conf (bez hesla); sluzba luxos-game-mode (root) je cte pri kazde
# kontrole (2 s) podle casu zmeny a prepisuji /etc/luxos/game-mode.conf (GAMES se pridavaji). Kdyz sluzba nebezi,
# tlacitko Spustit ji spusti (polkit: 50-luxos-game-mode.rules, bez hesla).
load env, json
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_text as text
load luxos_settings_ui as ui

CONF = glib.user_config_dir() + "/luxos/game-mode.conf"
STATE = env.get("LUXOS_GAME_MODE_STATE", "/run/luxos/game-mode.json")

app = {"window": 0, "box": 0, "status": 0, "start": 0, "timer": 0, "service": "", "games": 0}

function conf():
    return ui.read_kv(CONF)
end

function conf_yes(key):
    value = conf().get(key, "yes").strip().lower()
    return value in ["yes", "1", "true", "on"]
end

function set_conf(key, on):
    return ui.write_kv(CONF, key, "yes" if on else "no")
end

function games():
    return [g for g in conf().get("GAMES", "").split(" ") if g != ""]
end

function set_games(items):
    return ui.write_kv(CONF, "GAMES", " ".join(items))
end

# ---- stav sluzby ----------------------------------------------------------------------------------------------

function refresh_status():
    if app["status"] == 0:
        return False
    end
    call glib.spawn_capture(["systemctl", "is-active", "luxos-game-mode.service"], on_active, 0)
    return True
end

function on_active(unused, output, status):
    app["service"] = output.strip()
    call show_status()
    return 0
end

function state():
    value = None
    safe:
        value = json.decode(glib.read_text(STATE))
    end
    if value == None or type(value) != "Dictionary":
        return {}
    end
    return value
end

function status_text():
    if app["service"] != "active":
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
        return i18n.TF("On for %s", [", ".join(names)])
    end
    return i18n.T("Waiting for a game. It turns on by itself when a game starts.")
end

function show_status():
    if app["status"] == 0:
        return 0
    end
    call gtk.label_set_text(app["status"], status_text())
    call gtk.widget_set_visible(app["start"], app["service"] != "active" and app["service"] != "")
    return 0
end

function on_start(unused, button):
    call glib.spawn_capture(["systemctl", "start", "luxos-game-mode.service"], on_started, 0)
    return 0
end

function on_started(unused, output, status):
    return refresh_status()
end

# ---- volby ----------------------------------------------------------------------------------------------------

function on_option(key, on):
    call set_conf(key, on)
    call show_status()
    return 0
end

function fill_games():
    box = app["games"]
    for child in gtk.container_get_children(box):
        call gtk.widget_destroy(child)
    end
    g = ui.group(box, i18n.T("Other Games"))
    items = games()
    if len(items) == 0:
        call ui.row(g, i18n.T("No other games"),
                    i18n.T("Add a game that Game Mode does not recognize by itself, for example a game you downloaded."), 0)
    end
    for name in items:
        remove = gtk.button_new(i18n.T("Remove"))
        call glib.connect_data(remove, "clicked", 0, on_remove, name)
        call ui.row(g, name, "", remove)
    end
    add = gtk.button_new(i18n.T("Add Game…"))
    call glib.connect_data(add, "clicked", 0, on_add, 0)
    call gtk.widget_set_halign(add, gtk.ALIGN_START)
    call gtk.widget_set_margins(add, 0, 0, 10, 0)
    call gtk.box_pack_start(box, add, False, False, 0)
    call gtk.widget_show_all(box)
    return 0
end

# Program hry -> nazev (sluzba ho porovnava s nazvem procesu, jako GAMES= v /etc)
function game_name(path):
    cut = text.rfind(path, "/")
    return path[cut + 1:] if cut >= 0 else path
end

function add_game(path):
    name = game_name(path.strip())
    if name == "" or " " in name:
        return False
    end
    items = games()
    if not (name in items):
        items.append(name)
        call set_games(items)
    end
    return True
end

function remove_game(name):
    call set_games([g for g in games() if g != name])
    return 0
end

function on_add(unused, button):
    path = ui.choose_file(app["window"], i18n.T("Add Game"), i18n.T("Programs"), ["*"])
    if path != "":
        call add_game(path)
        call fill_games()
    end
    return 0
end

function on_remove(name, button):
    call remove_game(name)
    return fill_games()
end

# ---- stranka --------------------------------------------------------------------------------------------------

function build(host):
    app["window"] = host["window"]
    page = ui.page_box()
    g = ui.group(page, i18n.T("Game Mode"))
    call ui.row(g, i18n.T("Game Mode"),
                i18n.T("While a game runs, it gets almost the whole computer: apps in the background slow down and heavy system tasks wait until you stop playing."),
                ui.switch(conf_yes("ENABLED"), on_option, "ENABLED"))
    status = gtk.box_new(gtk.HORIZONTAL, 8)
    app["status"] = ui.label("", "dim")
    call gtk.box_pack_start(status, app["status"], True, True, 0)
    app["start"] = gtk.button_new(i18n.T("Start"))
    call glib.connect_data(app["start"], "clicked", 0, on_start, 0)
    call gtk.box_pack_end(status, app["start"], False, False, 0)
    call gtk.widget_set_margins(status, 0, 0, 8, 4)
    call gtk.box_pack_start(page, status, False, False, 0)

    g = ui.group(page, i18n.T("While Playing"))
    call ui.row(g, i18n.T("Performance power mode"), i18n.T("Not while Battery Saver is on."),
                ui.switch(conf_yes("PERFORMANCE"), on_option, "PERFORMANCE"))
    call ui.row(g, i18n.T("Do Not Disturb"), i18n.T("Notifications wait until the game ends."),
                ui.switch(conf_yes("QUIET"), on_option, "QUIET"))
    call ui.row(g, i18n.T("Free memory for the game"),
                i18n.T("Memory of apps in the background is compressed when a game starts."),
                ui.switch(conf_yes("RECLAIM"), on_option, "RECLAIM"))

    call gtk.box_pack_start(page, ui.label(i18n.T("Games from Steam, Wine and Proton and games started with gamescope are recognized automatically."), "dim"), False, False, 6)
    app["games"] = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(page, app["games"], False, False, 0)
    call fill_games()
    call gtk.widget_set_no_show_all(app["start"], True)
    return page
end

function show(host):
    call refresh_status()
    if app["timer"] == 0:
        app["timer"] = glib.timeout_add_seconds(2, refresh_status)
    end
    return 0
end

function leave(host):
    if app["timer"] != 0:
        call glib.source_remove(app["timer"])
        app["timer"] = 0
    end
    return 0
end

# Testy: "add CESTA", "remove NAZEV", "set KLIC 0|1", "page-state"
function test(command, rest):
    if command == "add":
        call add_game(rest)
        call fill_games()
        return True
    elif command == "remove":
        call remove_game(rest.strip())
        call fill_games()
        return True
    elif command == "set":
        p = rest.split(" ")
        call set_conf(p[0], p[1] == "1")
        return True
    elif command == "page-state":
        print "page-state " + json.encode({"games": games(), "status": status_text(), "service": app["service"],
                                           "start": gtk.widget_get_visible(app["start"])})
        return True
    end
    return False
end
