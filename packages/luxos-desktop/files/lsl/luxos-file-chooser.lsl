# LuxOS - okno pro vyber souboru (Otevrit, Ulozit, Vybrat slozku) pro vsechny aplikace, ktere pouzivaji portal:
# Firefox (files/firefox/luxos.js), Chromium, aplikace Electron a Flatpak a programy LuxOS. Sluzba portalu
# org.freedesktop.impl.portal.FileChooser misto okna GTK; spusti ji D-Bus pri prvnim pouziti a po minute bez okna
# skonci (necinna nezabira pamet).
#
# Skryte soubory: viditelny prepinac "Show Hidden Files" (i Ctrl+H), volba se pamatuje. Filtr typu (i "All Files"
# z aplikace) skryte soubory nikdy nepridava sam: domovska slozka by zacinala desitkami polozek .cache, .ssh...
#
# Klavesy: Enter otevrit, Esc zrusit, Ctrl+H skryte, Ctrl+L nebo / cesta, Ctrl+F hledat, Alt+Nahoru o slozku vys,
# psani do seznamu rovnou hleda.
#
# Testy: LUXOS_UI_TEST (luxos_settings_ui), navic prikazy "select CISLO...", "activate", "name TEXT", "search TEXT",
# "filter ID", "list". LUXOS_FILE_CHOOSER_IDLE = za kolik sekund bez okna skoncit.
load env, gio
load luxos_files_sys as fs
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_settings_ui as ui
load luxos_text as text
load luxos_tokens as tokens

NAME = "org.freedesktop.impl.portal.desktop.luxos"
PATH = "/org/freedesktop/portal/desktop"
XML = "<node><interface name=\"org.freedesktop.impl.portal.FileChooser\">"
XML = XML + "<method name=\"OpenFile\"><arg type=\"o\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"a{sv}\" direction=\"in\"/><arg type=\"u\" direction=\"out\"/><arg type=\"a{sv}\" direction=\"out\"/></method>"
XML = XML + "<method name=\"SaveFile\"><arg type=\"o\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"a{sv}\" direction=\"in\"/><arg type=\"u\" direction=\"out\"/><arg type=\"a{sv}\" direction=\"out\"/></method>"
XML = XML + "<method name=\"SaveFiles\"><arg type=\"o\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"s\" direction=\"in\"/><arg type=\"a{sv}\" direction=\"in\"/><arg type=\"u\" direction=\"out\"/><arg type=\"a{sv}\" direction=\"out\"/></method>"
XML = XML + "</interface></node>"
REQUEST_XML = "<node><interface name=\"org.freedesktop.impl.portal.Request\"><method name=\"Close\"/></interface></node>"

RECENT = "recent:///"
RECENT_MAX = 60
# od tolika polozek ve slozce se hledani ukaze s tocicim koleckem (filtr a razeni trvaji znatelne)
SEARCH_SLOW = 3000
WIDTH = 860
HEIGHT = 560
PREVIEW = 200
PREVIEW_MAX_BYTES = 40000000
OK = 0
CANCELLED = 1
ENDED = 2
SPECIAL = [["user-home-symbolic", "Home", -1], ["user-desktop-symbolic", "Desktop", 0], ["folder-documents-symbolic", "Documents", 1],
           ["folder-download-symbolic", "Downloads", 2], ["folder-music-symbolic", "Music", 3],
           ["folder-pictures-symbolic", "Pictures", 4], ["folder-videos-symbolic", "Videos", 7]]

S = {"bus": 0, "windows": {}, "idle": 0, "conf": {}, "css": 0}

# ---- nastaveni ----------------------------------------------------------------------------------------------------

function conf_path():
    return glib.user_config_dir() + "/luxos/file-chooser.conf"
end

function remember(key, value):
    S["conf"][key] = value
    call glib.mkdir_p(glib.user_config_dir() + "/luxos")
    call ui.write_private(conf_path(), "\n".join([k + "=" + S["conf"][k] for k in sorted(S["conf"].keys())]) + "\n")
    return 0
end

function home_uri():
    return fs.of_path(glib.home_dir())
end

function special_uri(kind):
    if kind < 0:
        return home_uri()
    end
    folder = glib.user_special_dir(kind)
    if folder == "" or folder == glib.home_dir() or not glib.is_dir(folder):
        return ""
    end
    return fs.of_path(folder)
end

# ---- pozadavky portalu --------------------------------------------------------------------------------------------

function on_method(sender, path, interface, method, values, invocation):
    call idle_stop()
    options = values[4]
    w = {"handle": values[0], "parent": values[2], "title": values[3], "options": options, "invocation": invocation,
         "save": method == "SaveFile", "folder": method == "SaveFiles" or Bool(options.get("directory", False)),
         "multiple": method == "OpenFile" and Bool(options.get("multiple", False)),
         "names": [], "uri": "", "items": [], "shown": [], "job": None, "query": "", "loading_at": 0, "search_at": 0, "rules": [], 
         "request": 0, "window": 0, "choices": [], "filters": [], "filter": 0, "pending": "", "preview": 0, "done": False,
         "quiet": False, "strip_mode": "", "want": ""}
    if method == "SaveFiles":
        # jen jmena bez cesty
        w["names"] = [fs.uri_of_bytes([47] + f) for f in options.get("files", [])]
    end
    try:
        w["request"] = gio.register_object(S["bus"], w["handle"], REQUEST_XML, on_request)
    else:
        call print("luxos-file-chooser: " + String(last_error()))
    end
    S["windows"][w["handle"]] = w
    try:
        call build(w)
    else:
        # aplikace nesmi cekat na odpoved, ktera neprijde
        message = String(last_error())
        call print("luxos-file-chooser: " + message)
        w["done"] = True
        call S["windows"].pop(w["handle"])
        if w["request"] != 0:
            call gio.unregister_object(S["bus"], w["request"])
        end
        if w["window"] != 0:
            call gtk.widget_destroy(w["window"])
        end
        call gio.return_error(invocation, "org.freedesktop.portal.Error.Failed", message)
        call idle_start()
    end
    return 0
end

# Aplikace skoncila nebo vyber zrusila
function on_request(sender, path, interface, method, values, invocation):
    call gio.return_value(invocation, [], "")
    w = S["windows"].get(path, None)
    if w != None:
        call finish(w, ENDED, [])
    end
    return 0
end

function finish(w, response, uris):
    if w["done"]:
        return 0
    end
    w["done"] = True
    results = {}
    if response == OK:
        results["uris"] = ["as", uris]
        results["choices"] = ["a(ss)", [[c["id"], choice_value(c)] for c in w["choices"]]]
        if len(w["filters"]) > 0:
            results["current_filter"] = ["(sa(us))", w["filters"][w["filter"]]]
        end
        if not w["save"]:
            results["writable"] = ["b", True]
        end
        if w["uri"] != RECENT:
            call remember("SAVE_FOLDER" if w["save"] or len(w["names"]) > 0 else "OPEN_FOLDER", w["uri"])
        end
    end
    call gio.return_value(w["invocation"], [response, results], "(ua{sv})")
    if w["request"] != 0:
        call gio.unregister_object(S["bus"], w["request"])
    end
    call S["windows"].pop(w["handle"])
    call fs.cancel(w["job"])
    if w["preview"] != 0:
        call glib.source_remove(w["preview"])
        w["preview"] = 0
    end
    call fs.table_free(w["table"])
    call fs.free_icons(w["items"])
    # az po navratu z obsluhy tlacitka nebo klavesy
    call glib.idle_add_data(destroy_window, w["window"])
    if len(S["windows"]) == 0:
        call idle_start()
    end
    return 0
end

function destroy_window(window):
    call gtk.widget_destroy(window)
    return False
end

function idle_start():
    call idle_stop()
    S["idle"] = glib.timeout_add(1000 * Int(env.get("LUXOS_FILE_CHOOSER_IDLE", "60")), on_idle)
    return 0
end

function idle_stop():
    if S["idle"] != 0:
        call glib.source_remove(S["idle"])
        S["idle"] = 0
    end
    return 0
end

function on_idle():
    S["idle"] = 0
    if len(S["windows"]) == 0:
        call glib.main_quit()
    end
    return False
end

# ---- okno ------------------------------------------------------------------------------------------------------------

function window_css(dark):
    soft = ui.c("fg_soft", dark)
    ink = "rgba(255, 255, 255, 0.08)" if dark else "rgba(0, 0, 0, 0.08)"
    out = ui.css(dark)
    out = (out + ".fc-side {"
            + " background-color: " + ("rgba(255, 255, 255, 0.03)" if dark else "rgba(0, 0, 0, 0.03)") + ";"
            + " border-right: 1px solid " + ink + ";"
        + " }\n")
    out = (out + ".fc-side list {"
            + " background: none;"
            + " padding: 8px;"
        + " }\n")
    out = (out + ".fc-side row {"
            + " border-radius: 8px;"
            + " padding: 5px 8px;"
            + " color: " + ui.c("fg", dark) + ";"
        + " }\n")
    out = (out + ".fc-side row:selected {"
            + " background-color: " + ui.c("accent", dark) + ";"
            + " color: #ffffff;"
        + " }\n")
    out = (out + ".fc-side row:selected label,"
        + " .fc-side row:selected image {"
            + " color: #ffffff;"
        + " }\n")
    out = (out + ".fc-bar {"
            + " padding: 8px 12px;"
            + " border-bottom: 1px solid " + ink + ";"
        + " }\n")
    out = (out + ".fc-foot {"
            + " padding: 10px 12px;"
            + " border-top: 1px solid " + ink + ";"
        + " }\n")
    out = (out + ".fc-strip {"
            + " padding: 8px 12px;"
            + " border-top: 1px solid " + ink + ";"
            + " background-color: " + ("rgba(255, 255, 255, 0.06)" if dark else "rgba(0, 0, 0, 0.04)") + ";"
        + " }\n")
    out = (out + ".fc-list,"
        + " .fc-list treeview.view {"
            + " background-color: " + ("rgba(0, 0, 0, 0.12)" if dark else "#ffffff") + ";"
            + " color: " + ui.c("fg", dark) + ";"
        + " }\n")
    out = (out + ".fc-list treeview.view:selected {"
            + " background-color: " + ui.c("accent", dark) + ";"
            + " color: #ffffff;"
        + " }\n")
    out = (out + ".fc-crumbs button,"
        + " .fc-list header button {"
            + " color: " + ui.c("fg", dark) + ";"
        + " }\n")
    out = (out + ".fc-list header button {"
            + " background: none;"
            + " border-color: " + ink + ";"
        + " }\n")
    out = (out + ".fc-crumbs button {"
            + " padding: 2px 7px;"
            + " border: none;"
            + " background: none;"
            + " box-shadow: none;"
        + " }\n")
    out = (out + ".fc-crumbs button:hover {"
            + " background-color: " + ink + ";"
        + " }\n")
    out = (out + ".fc-empty {"
            + " color: " + soft + ";"
        + " }\n")
    out = (out + ".fc-preview {"
            + " border-left: 1px solid " + ink + ";"
            + " padding: 12px;"
        + " }\n")
    return out
end

function accept_text(w):
    given = w["options"].get("accept_label", "").replace("_", "")
    if given != "":
        return given
    elif w["save"]:
        return i18n.T("Save")
    elif w["folder"]:
        return i18n.T("Choose Folder")
    end
    return i18n.T("Open")
end

function build(w):
    dark = ui.dark_mode()
    if S["css"] != 0:
        call gtk.css_remove(S["css"])
    end
    S["css"] = gtk.css_load(window_css(dark))
    title = w["title"]
    if title == "":
        title = i18n.T("Save As") if w["save"] else (i18n.T("Choose Folder") if w["folder"] else i18n.T("Choose File"))
    end
    win = ui.window(title, "system-file-manager", WIDTH, HEIGHT, 600, 420)
    w["window"] = win
    ui.state["on_test"] = on_test
    ui.state["chooser"] = w
    call gtk.window_set_type_hint(win, 1)
    root = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.widget_add_class(root, "content")
    call gtk.container_add(win, root)
    if w["save"]:
        row = gtk.box_new(gtk.HORIZONTAL, 10)
        call gtk.widget_add_class(row, "fc-bar")
        call gtk.box_pack_start(row, gtk.label_new(i18n.T("Name")), False, False, 0)
        w["name"] = gtk.entry_new()
        call gtk.box_pack_start(row, w["name"], True, True, 0)
        call gtk.connect_data(w["name"], "changed", 0, on_name, w)
        call gtk.connect_data(w["name"], "activate", 0, on_accept, w)
        call gtk.box_pack_start(root, row, False, False, 0)
    end
    middle = gtk.box_new(gtk.HORIZONTAL, 0)
    call gtk.box_pack_start(root, middle, True, True, 0)
    call gtk.box_pack_start(middle, build_places(w), False, False, 0)
    main_box = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(middle, main_box, True, True, 0)
    # cesta po slozkach a hledani
    bar = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_add_class(bar, "fc-bar")
    w["crumbs"] = gtk.box_new(gtk.HORIZONTAL, 0)
    call gtk.widget_add_class(w["crumbs"], "fc-crumbs")
    call gtk.box_pack_start(bar, w["crumbs"], True, True, 0)
    w["search"] = gtk.search_entry_new()
    call gtk.entry_set_placeholder_text(w["search"], i18n.T("Search in This Folder"))
    call gtk.entry_set_width_chars(w["search"], 22)
    call gtk.connect_data(w["search"], "search-changed", 0, on_search, w)
    call gtk.connect_data(w["search"], "activate", 0, on_search_enter, w)
    call gtk.box_pack_end(bar, w["search"], False, False, 0)
    # prace na pozadi (nacitani slozky, hledani ve velke slozce): tocici kolecko vedle hledani
    w["busy"] = gtk.spinner_new()
    call gtk.widget_set_no_show_all(w["busy"], True)
    call gtk.box_pack_end(bar, w["busy"], False, False, 0)
    if w["save"] or w["folder"]:
        call gtk.box_pack_end(bar, button(i18n.T("New Folder"), on_new_folder, w), False, False, 0)
    end
    call gtk.box_pack_start(main_box, bar, False, False, 0)
    # seznam, napis prazdne slozky a nahled obrazku
    w["table"] = fs.table_new([i18n.T("Name"), i18n.T("Size"), i18n.T("Modified")], on_table, w)
    call fs.table_multiple(w["table"], w["multiple"])
    call gtk.accessible_name(w["table"]["view"], i18n.T("Files"))
    scroll = gtk.scrolled_window_new()
    call gtk.widget_add_class(scroll, "fc-list")
    call gtk.container_add(scroll, w["table"]["view"])
    w["empty"] = gtk.label_new("")
    call gtk.widget_add_class(w["empty"], "fc-empty")
    w["stack"] = gtk.stack_new(False)
    call gtk.stack_add_named(w["stack"], scroll, "list")
    call gtk.stack_add_named(w["stack"], w["empty"], "empty")
    # velka nebo pomala slozka (sit, USB): misto prazdneho seznamu "Nacitam..."
    loading = gtk.box_new(gtk.VERTICAL, 10)
    # svisle doprostred: prazdne rozpinave boxy nad a pod
    call gtk.box_pack_start(loading, gtk.box_new(gtk.VERTICAL, 0), True, True, 0)
    w["loading_spinner"] = gtk.spinner_new()
    call gtk.widget_set_size_request(w["loading_spinner"], 32, 32)
    call gtk.box_pack_start(loading, w["loading_spinner"], False, False, 0)
    w["loading_label"] = gtk.label_new(i18n.T("Loading…"))
    call gtk.widget_add_class(w["loading_label"], "fc-empty")
    call gtk.box_pack_start(loading, w["loading_label"], False, False, 0)
    call gtk.box_pack_start(loading, gtk.box_new(gtk.VERTICAL, 0), True, True, 0)
    call gtk.stack_add_named(w["stack"], loading, "loading")
    body = gtk.box_new(gtk.HORIZONTAL, 0)
    call gtk.box_pack_start(body, w["stack"], True, True, 0)
    w["image_box"] = gtk.box_new(gtk.VERTICAL, 8)
    call gtk.widget_add_class(w["image_box"], "fc-preview")
    w["image"] = gtk.image_new()
    call gtk.widget_set_size_request(w["image_box"], PREVIEW + 24, -1)
    w["image_label"] = gtk.label_new("")
    call gtk.widget_add_class(w["image_label"], "hint")
    call gtk.label_set_ellipsize(w["image_label"], 2)
    call gtk.label_set_max_width_chars(w["image_label"], 24)
    call gtk.box_pack_start(w["image_box"], w["image"], False, False, 0)
    call gtk.box_pack_start(w["image_box"], w["image_label"], False, False, 0)
    call gtk.box_pack_end(body, w["image_box"], False, False, 0)
    call gtk.box_pack_start(main_box, body, True, True, 0)
    # pruh pro otazku (prepsat soubor?), chybu a jmeno nove slozky
    strip = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_add_class(strip, "fc-strip")
    w["strip"] = strip
    w["strip_label"] = ui.label("", "")
    call gtk.box_pack_start(strip, w["strip_label"], True, True, 0)
    w["strip_entry"] = gtk.entry_new()
    call gtk.connect_data(w["strip_entry"], "activate", 0, on_strip_ok, w)
    w["strip_ok"] = button("", on_strip_ok, w)
    call gtk.box_pack_end(strip, w["strip_ok"], False, False, 0)
    w["strip_cancel"] = button(i18n.T("Cancel"), on_strip_cancel, w)
    call gtk.box_pack_end(strip, w["strip_cancel"], False, False, 0)
    call gtk.box_pack_end(strip, w["strip_entry"], False, False, 0)
    call gtk.box_pack_start(root, strip, False, False, 0)
    call gtk.box_pack_end(root, build_footer(w), False, False, 0)
    call gtk.connect_data(win, "delete-event", 1, on_delete, w)
    call gtk.connect_data(win, "key-press-event", 1, on_key, w)
    call fs.show_title(win)
    call gtk.widget_show_all(root)
    call gtk.widget_hide(strip)
    call gtk.widget_hide(w["image_box"])
    if w["filter_combo"] != 0 and len(w["filters"]) == 0:
        call gtk.widget_hide(w["filter_combo"])
    end
    call gtk.widget_realize(win)
    if fs.set_foreign_parent(win, w["parent"]) and w["options"].get("modal", True):
        call gtk.window_set_modal(win, True)
    end
    start = start_folder(w)
    call update_accept(w)
    call go(w, start)
    if w["save"]:
        call gtk.widget_grab_focus(w["name"])
        call select_stem(w)
    else:
        call gtk.widget_grab_focus(w["table"]["view"])
    end
    call gtk.window_present(win)
    # GTK can select a sidebar row while assigning the initial focus. Start listening after setup.
    call gtk.connect_data(w["place_list"], "row-selected", 1, on_place, w)
    return 0
end

# Ulozit: vybrane jmeno bez pripony, psani ho prepise
function select_stem(w):
    name = gtk.entry_get_text(w["name"])
    dot = last_dot(name)
    call fs.select_name(w["name"], dot if dot > 0 else len(name))
    return 0
end

# Kde zacina pripona; -1 bez ni
function last_dot(name):
    parts = name.split(".")
    return len(name) - len(parts[len(parts) - 1]) - 1
end

function button(title, handler, bound):
    b = gtk.button_new(title)
    call gtk.connect_data(b, "clicked", 0, handler, bound)
    return b
end

function build_places(w):
    side = gtk.scrolled_window_new()
    call gtk.widget_add_class(side, "fc-side")
    call gtk.scrolled_window_set_policy(side, 2, 1)
    call gtk.widget_set_size_request(side, 176, -1)
    box = gtk.list_box_new()
    w["places"] = []
    if not w["save"] and not w["folder"]:
        w["places"].append([RECENT, "document-open-recent-symbolic", i18n.T("Recent")])
    end
    seen = []
    for place in SPECIAL:
        uri = special_uri(place[2])
        if uri != "" and uri not in seen:
            seen.append(uri)
            w["places"].append([uri, place[0], i18n.T(place[1])])
        end
    end
    # zalozky ze spravce souboru (URI a nepovinny nazev)
    for line in glib.read_text(glib.user_config_dir() + "/gtk-3.0/bookmarks").split("\n"):
        parts = line.strip().split(" ")
        if parts[0].startswith("file://") and parts[0] not in seen and fs.exists(parts[0]):
            seen.append(parts[0])
            w["places"].append([parts[0], "folder-symbolic", " ".join(parts[1:]) if len(parts) > 1 else glib.base_name(fs.path(parts[0]))])
        end
    end
    for mount in fs.mounts():
        w["places"].append([mount[1], "drive-removable-media-symbolic", mount[0]])
    end
    w["places"].append(["file:///", "computer-symbolic", i18n.T("Computer")])
    for place in w["places"]:
        row = gtk.box_new(gtk.HORIZONTAL, 8)
        call gtk.box_pack_start(row, gtk.image_new_from_icon_name(place[1], 1), False, False, 0)
        name = gtk.label_new(place[2])
        call gtk.label_set_ellipsize(name, 3)
        call gtk.label_set_xalign(name, 0)
        call gtk.box_pack_start(row, name, True, True, 0)
        call gtk.list_box_add(box, row)
    end
    w["place_list"] = box
    call gtk.container_add(side, box)
    return side
end

function build_footer(w):
    options = w["options"]
    foot = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_add_class(foot, "fc-foot")
    hidden = gtk.check_button_new(i18n.T("Show Hidden Files"))
    call gtk.toggle_button_set_active(hidden, S["conf"].get("SHOW_HIDDEN", "") == "yes")
    call gtk.widget_set_tooltip(hidden, i18n.T("Files and folders whose name starts with a dot (Ctrl+H)"))
    call gtk.connect_data(hidden, "toggled", 0, on_hidden, w)
    w["hidden"] = hidden
    call gtk.box_pack_start(foot, hidden, False, False, 0)
    # volby aplikace (napr. kodovani textu)
    for c in options.get("choices", []):
        widget = 0
        if len(c[2]) == 0:
            widget = gtk.check_button_new(c[1])
            call gtk.toggle_button_set_active(widget, c[3] == "true")
            call gtk.box_pack_start(foot, widget, False, False, 0)
        else:
            chosen = c[3] if c[3] != "" else c[2][0][0]
            widget = ui.combo(c[2], chosen, "", on_choice, w)
            call gtk.box_pack_start(foot, gtk.label_new(c[1]), False, False, 0)
            call gtk.box_pack_start(foot, widget, False, False, 0)
        end
        w["choices"].append({"id": c[0], "combo": len(c[2]) > 0, "widget": widget})
    end
    w["accept"] = button(accept_text(w), on_accept, w)
    call gtk.widget_add_class(w["accept"], "suggested-action")
    call gtk.box_pack_end(foot, w["accept"], False, False, 0)
    call gtk.box_pack_end(foot, button(i18n.T("Cancel"), on_cancel, w), False, False, 0)
    w["filters"] = [f for f in options.get("filters", [])]
    current = options.get("current_filter", None)
    if current != None:
        if current not in w["filters"]:
            w["filters"].append(current)
        end
        w["filter"] = w["filters"].index(current)
    end
    w["filter_combo"] = 0
    if len(w["filters"]) > 0:
        w["filter_combo"] = ui.combo([[String(i), w["filters"][i][0]] for i in range(len(w["filters"]))], String(w["filter"]), "", on_filter, w)
        call gtk.accessible_name(w["filter_combo"], i18n.T("File type"))
        call gtk.box_pack_end(foot, w["filter_combo"], False, False, 0)
        w["rules"] = w["filters"][w["filter"]][1]
    end
    return foot
end

function choice_value(c):
    if c["combo"]:
        return ui.combo_active_id(c["widget"])
    end
    return "true" if gtk.toggle_button_get_active(c["widget"]) else "false"
end

function on_choice(w, id):
    return 0
end

# Slozka, kterou chce aplikace, jinak naposledy pouzita, jinak Stazene / Domu
function start_folder(w):
    options = w["options"]
    if w["save"]:
        call gtk.entry_set_text(w["name"], options.get("current_name", ""))
        target = fs.uri_of_bytes(options.get("current_file", []))
        if target != "":
            call gtk.entry_set_text(w["name"], glib.base_name(fs.path(target)))
            if fs.exists(fs.parent(target)):
                return fs.parent(target)
            end
        end
    end
    saving = w["save"] or len(w["names"]) > 0
    for uri in [fs.uri_of_bytes(options.get("current_folder", [])), S["conf"].get("SAVE_FOLDER" if saving else "OPEN_FOLDER", ""),
                special_uri(2) if saving else ""]:
        if uri != "" and fs.exists(uri):
            return uri
        end
    end
    return home_uri()
end

# ---- slozka ----------------------------------------------------------------------------------------------------------

function go(w, uri):
    call fs.cancel(w["job"])
    w["job"] = None
    call close_strip(w)
    call fs.free_icons(w["items"])
    w["items"] = []
    w["uri"] = uri
    w["query"] = ""
    w["quiet"] = True
    call gtk.entry_set_text(w["search"], "")
    w["quiet"] = False
    call show_path(w)
    if uri == RECENT:
        for recent in fs.recent_uris(RECENT_MAX):
            item = fs.info(recent)
            if item != None:
                w["items"].append(item)
            end
        end
        call show_items(w)
        return 0
    end
    call fs.table_fill(w["table"], [])
    w["shown"] = []
    call update_accept(w)
    w["job"] = fs.list_folder(uri, on_items, w)
    # rychla slozka se ukaze hned; "Nacitam..." az kdyz nacitani trva (bez probliknuti)
    if w["loading_at"] == 0:
        w["loading_at"] = glib.timeout_add_data(250, show_loading, w)
    end
    return 0
end

function show_loading(w):
    w["loading_at"] = 0
    if w["done"] or w["job"] == None:
        return False
    end
    call gtk.label_set_text(w["loading_label"], i18n.T("Searching…") if w["query"] != "" else i18n.T("Loading…"))
    call gtk.spinner_set(w["loading_spinner"], True)
    call gtk.stack_set_visible_child_name(w["stack"], "loading")
    call busy(w, True)
    if env.get("LUXOS_UI_TEST", "") != "":
        call print("loading " + w["uri"])
    end
    return False
end

function busy(w, on):
    call gtk.spinner_set(w["busy"], on)
    call gtk.widget_set_visible(w["busy"], on)
    return 0
end

function on_items(w, items, done, message):
    for item in items:
        w["items"].append(item)
    end
    if done:
        w["job"] = None
        call gtk.spinner_set(w["loading_spinner"], False)
        call busy(w, False)
        call show_items(w)
        if message != "":
            call gtk.label_set_text(w["empty"], i18n.T("This folder can't be opened."))
            call strip(w, "error", message, "", "")
        end
    end
    return 0
end

# Razeni se pamatuje: sloupec a smer ("3 down" = nejnovejsi nahore)
function sorting():
    parts = S["conf"].get("SORT", "1 up").split(" ")
    if len(parts) != 2 or parts[0] not in ["1", "2", "3"]:
        return [1, False]
    end
    return [Int(parts[0]), parts[1] == "down"]
end

function on_sort(w, column):
    order = sorting()
    # jmena od A, velikost a cas od nejvetsiho a nejnovejsiho; druhy klik smer obrati
    down = not order[1] if order[0] == column else column != 1
    call remember("SORT", String(column) + (" down" if down else " up"))
    return show_items(w)
end

# Serazene a vyfiltrovane polozky do tabulky: slozky napred, jmena podle jazyka, cisla podle velikosti
function show_items(w):
    order = sorting()
    recent = w["uri"] == RECENT
    call fs.table_sort(w["table"], 0 if recent else order[0], order[1])
    hidden = gtk.toggle_button_get_active(w["hidden"])
    query = w["query"].lower()
    folders = {}
    files = {}
    count = 0
    skipped = 0
    for item in w["items"]:
        count += 1
        if item["dir"] or (not w["folder"] and (len(w["rules"]) == 0 or fs.matches(item, w["rules"]))):
            if item["hidden"] and not hidden:
                skipped += 1
            elif query == "" or item["name"].lower().find(query) >= 0:
                key = item["key"]
                if order[0] > 1:
                    key = String(1000000000000000000 + (item["size"] if order[0] == 2 and not item["dir"] else (item["time"] if order[0] == 3 else 0))) + key
                end
                if recent:
                    key = ""
                end
                key = key + "\t" + String(100000000 + count)
                if item["dir"] and not recent:
                    folders[key] = item
                else:
                    files[key] = item
                end
            end
        end
    end
    down = order[1] and not recent
    w["shown"] = ordered(folders, down) + ordered(files, down)
    call fs.table_fill(w["table"], [[item["icon"], item["name"], "" if item["dir"] else glib.format_size(item["size"]),
                                     when(item["time"])] for item in w["shown"]])
    if len(w["shown"]) == 0:
        note = i18n.T("This folder is empty.")
        if query != "":
            note = i18n.T("Nothing found.")
        elif skipped > 0:
            note = i18n.T("There are only hidden files here.")
        elif count > 0:
            note = i18n.T("No matching files.")
        end
        call gtk.label_set_text(w["empty"], note)
    end
    call gtk.stack_set_visible_child_name(w["stack"], "list" if len(w["shown"]) > 0 else "empty")
    # po navratu o slozku vys a po vytvoreni slozky zustane vybrana
    if w["want"] != "":
        for i in range(len(w["shown"])):
            if w["shown"][i]["uri"] == w["want"]:
                call fs.table_select(w["table"], i)
            end
        end
        w["want"] = ""
    end
    call on_select(w)
    return 0
end

function ordered(keyed, down):
    keys = sorted(keyed.keys())
    out = [keyed[key] for key in keys]
    if not down:
        return out
    end
    count = len(out)
    return [out[count - 1 - i] for i in range(count)]
end

function when(stamp):
    if stamp == 0:
        return ""
    end
    return glib.format_unix(stamp, "%x %H:%M")
end

function show_path(w):
    for child in gtk.container_get_children(w["crumbs"]):
        call gtk.widget_destroy(child)
    end
    chain = []
    if w["uri"] == RECENT:
        chain = [[RECENT, i18n.T("Recent")]]
    else:
        home = home_uri()
        uri = w["uri"]
        while uri != "":
            name = i18n.T("Home") if uri == home else glib.base_name(fs.path(uri))
            if uri == "file:///":
                name = i18n.T("Computer")
            end
            chain.insert(0, [uri, name if name != "" else uri])
            uri = "" if uri == home else fs.parent(uri)
        end
    end
    # jen konec dlouhe cesty; zbytek je o slozku vys (Alt+Nahoru) nebo v postrannim seznamu
    if len(chain) > 4:
        first = chain[len(chain) - 5]
        chain = [[first[0], "…"]] + chain[len(chain) - 4:len(chain)]
    end
    for i in range(len(chain)):
        if i > 0:
            arrow = gtk.label_new("›")
            call gtk.widget_add_class(arrow, "hint")
            call gtk.box_pack_start(w["crumbs"], arrow, False, False, 0)
        end
        b = gtk.button_new_empty()
        name = gtk.label_new(chain[i][1])
        call gtk.label_set_ellipsize(name, 2)
        call gtk.label_set_max_width_chars(name, 18)
        call gtk.container_add(b, name)
        call gtk.connect_data(b, "clicked", 0, on_crumb, [w, chain[i][0]])
        call gtk.box_pack_start(w["crumbs"], b, False, False, 0)
    end
    call gtk.widget_show_all(w["crumbs"])
    # vybrane misto v postrannim seznamu
    chosen = -1
    for i in range(len(w["places"])):
        if w["places"][i][0] == w["uri"] and chosen < 0:
            chosen = i
        end
    end
    call select_place(w["place_list"], chosen)
    return 0
end

function select_place(box, index):
    unsafe:
        if index < 0:
            return __lsl_qbe_call1(__lsl_symbol("gtk_list_box_unselect_all"), fs.ptr(box))
        end
        row = __lsl_qbe_call2(__lsl_symbol("gtk_list_box_get_row_at_index"), fs.ptr(box), fs.ptr(index))
        return __lsl_qbe_call2(__lsl_symbol("gtk_list_box_select_row"), fs.ptr(box), row)
    end
end

# ---- vyber ------------------------------------------------------------------------------------------------------------

function selected(w):
    return [w["shown"][i] for i in fs.table_selected(w["table"]) if i < len(w["shown"])]
end

function on_table(w, event):
    if event == "select":
        return on_select(w)
    elif event.startswith("sort "):
        return on_sort(w, Int(event[5:len(event)]))
    end
    items = selected(w)
    if len(items) == 1 and items[0]["dir"]:
        return go(w, items[0]["uri"])
    end
    return on_accept(w, 0)
end

function on_select(w):
    items = selected(w)
    if w["save"] and len(items) == 1 and not items[0]["dir"]:
        call gtk.entry_set_text(w["name"], items[0]["name"])
    end
    call update_accept(w)
    if w["preview"] != 0:
        call glib.source_remove(w["preview"])
        w["preview"] = 0
    end
    if len(items) == 1 and items[0]["type"].startswith("image/") and items[0]["size"] < PREVIEW_MAX_BYTES:
        w["preview"] = glib.timeout_add_data(120, show_preview, w)
    else:
        call gtk.widget_hide(w["image_box"])
    end
    return 0
end

function show_preview(w):
    w["preview"] = 0
    items = selected(w)
    if len(items) != 1:
        return False
    end
    file = fs.path(items[0]["uri"])
    pixbuf = 0 if file == "" else gtk.pixbuf_new_from_file_at_scale(file, PREVIEW, PREVIEW, True)
    if pixbuf == 0:
        call gtk.widget_hide(w["image_box"])
        return False
    end
    call gtk.image_set_from_pixbuf(w["image"], pixbuf)
    call glib.object_unref(pixbuf)
    call gtk.label_set_text(w["image_label"], items[0]["name"])
    call gtk.widget_show(w["image_box"])
    return False
end

function update_accept(w):
    ready = True
    if w["save"]:
        ready = gtk.entry_get_text(w["name"]).strip() != "" and w["uri"] != RECENT
    elif w["folder"]:
        ready = w["uri"] != "" and w["uri"] != RECENT
    else:
        ready = len(selected(w)) > 0
    end
    call gtk.widget_set_sensitive(w["accept"], ready)
    return 0
end

function on_accept(w, widget):
    if w["done"]:
        return 0
    end
    items = selected(w)
    if w["save"]:
        return accept_save(w)
    elif w["folder"]:
        folders = [item["uri"] for item in items if item["dir"]]
        if len(folders) == 0:
            folders = [w["uri"]]
        end
        if len(w["names"]) > 0:
            w["uri"] = folders[0]
            return finish(w, OK, [free_name(folders[0], glib.base_name(fs.path(name))) for name in w["names"]])
        end
        return finish(w, OK, folders)
    end
    if len(items) == 1 and items[0]["dir"]:
        return go(w, items[0]["uri"])
    end
    files = [item["uri"] for item in items if not item["dir"]]
    if len(files) > 0:
        call finish(w, OK, files)
    end
    return 0
end

# Ulozit vic souboru naraz nic neprepise: "fotka (1).jpg"
function free_name(folder, name):
    dot = last_dot(name)
    stem = name[0:dot] if dot > 0 else name
    extension = name[dot:len(name)] if dot > 0 else ""
    uri = fs.child(folder, name)
    n = 1
    while fs.exists(uri):
        uri = fs.child(folder, stem + " (" + String(n) + ")" + extension)
        n += 1
    end
    return uri
end

function accept_save(w):
    name = gtk.entry_get_text(w["name"]).strip()
    if name == "" or w["uri"] == RECENT:
        return 0
    end
    if name.startswith("/") or name.startswith("~/"):
        return open_path(w, name)
    end
    uri = "" if name.find("/") >= 0 or name == "." or name == ".." else fs.child(w["uri"], name)
    if uri == "":
        return strip(w, "error", i18n.T("This name can't be used. A name can't contain a slash."), "", "")
    end
    found = fs.info(uri)
    if found == None:
        return finish(w, OK, [uri])
    end
    call fs.unref(found["icon"])
    if found["dir"]:
        return go(w, uri)
    end
    w["pending"] = uri
    return strip(w, "replace", i18n.TF("“%s” already exists. Replacing it overwrites its content.", [name]), i18n.T("Replace"), "")
end

# ---- pruh s otazkou ----------------------------------------------------------------------------------------------------

function strip(w, mode, message, action, value):
    w["strip_mode"] = mode
    call gtk.label_set_text(w["strip_label"], message)
    call gtk.widget_set_visible(w["strip_ok"], action != "")
    call gtk.button_set_label(w["strip_ok"], action)
    call gtk.widget_set_visible(w["strip_entry"], mode == "folder")
    call gtk.entry_set_text(w["strip_entry"], value)
    call gtk.widget_show(w["strip"])
    if mode == "folder":
        call gtk.widget_grab_focus(w["strip_entry"])
    elif action != "":
        # Enter znovu nesmi soubor prepsat omylem
        call gtk.widget_grab_focus(w["strip_cancel"])
    end
    return 0
end

function close_strip(w):
    w["strip_mode"] = ""
    w["pending"] = ""
    call gtk.widget_hide(w["strip"])
    return 0
end

function on_strip_cancel(w, widget):
    return close_strip(w)
end

function on_strip_ok(w, widget):
    if w["strip_mode"] == "replace":
        return finish(w, OK, [w["pending"]])
    elif w["strip_mode"] == "folder":
        name = gtk.entry_get_text(w["strip_entry"]).strip()
        if name == "":
            return 0
        end
        uri = "" if name.find("/") >= 0 or name == "." or name == ".." else fs.child(w["uri"], name)
        if uri == "":
            return strip(w, "error", i18n.T("This name can't be used. A name can't contain a slash."), "", "")
        end
        message = fs.make_folder(uri)
        if message != "":
            return strip(w, "error", message, "", "")
        end
        return go(w, uri)
    end
    return 0
end

function on_new_folder(w, widget):
    if w["uri"] != RECENT:
        call strip(w, "folder", i18n.T("Name of the new folder:"), i18n.T("Create"), i18n.T("New Folder"))
    end
    return 0
end

# ---- ovladani ----------------------------------------------------------------------------------------------------------

function on_crumb(target, widget):
    return go(target[0], target[1])
end

function on_place(w, row, box):
    if row == 0:
        return 0
    end
    index = gtk.list_box_row_get_index(row)
    if index >= 0 and index < len(w["places"]):
        uri = w["places"][index][0]
        # show_path synchronizes the sidebar with the folder that is already open.
        if uri != w["uri"]:
            call go(w, uri)
        end
    end
    return 0
end

function on_hidden(w, widget):
    call remember("SHOW_HIDDEN", "yes" if gtk.toggle_button_get_active(widget) else "no")
    return show_items(w)
end

function on_filter(w, id):
    w["filter"] = Int(id)
    w["rules"] = w["filters"][w["filter"]][1]
    return show_items(w)
end

function on_name(w, widget):
    if w["strip_mode"] == "replace" or w["strip_mode"] == "error":
        call close_strip(w)
    end
    if w.get("accept", 0) != 0:
        call update_accept(w)
    end
    return 0
end

function on_search(w, widget):
    if w["quiet"] or w["done"]:
        return 0
    end
    query = gtk.entry_get_text(w["search"])
    # cesta se otevre az po Enteru
    w["query"] = "" if query.startswith("/") or query.startswith("~") else query.strip()
    if w["job"] != None:
        # slozka se jeste nacita: vysledek ukaze on_items, kolecko uz bezi
        return 0
    end
    if len(w["items"]) < SEARCH_SLOW:
        return show_items(w)
    end
    # velka slozka: nejdriv ukazat kolecko, filtrovat az v dalsim kroku smycky (okno se prekresli)
    call busy(w, True)
    if w["search_at"] == 0:
        w["search_at"] = glib.timeout_add_data(40, search_now, w)
    end
    return 0
end

function search_now(w):
    w["search_at"] = 0
    if not w["done"]:
        call show_items(w)
        call busy(w, False)
    end
    return False
end

function on_search_enter(w, widget):
    query = gtk.entry_get_text(w["search"]).strip()
    if query.startswith("/") or query.startswith("~"):
        return open_path(w, query)
    end
    if query != w["query"]:
        w["query"] = query
        call show_items(w)
    end
    if len(w["shown"]) > 0:
        if len(selected(w)) == 0:
            call fs.table_select(w["table"], 0)
        end
        call gtk.widget_grab_focus(w["table"]["view"])
    end
    return 0
end

# Napsana cesta: slozka se otevre, soubor se vybere ve sve slozce
function open_path(w, name):
    if name == "~" or name.startswith("~/"):
        name = glib.home_dir() + name[1:len(name)]
    end
    uri = fs.of_path(name)
    item = fs.info(uri)
    if item == None:
        up = fs.parent(uri)
        if w["save"] and up != "" and fs.exists(up):
            call gtk.entry_set_text(w["name"], glib.base_name(name))
            return go(w, up)
        end
        return strip(w, "error", i18n.T("This file or folder doesn't exist."), "", "")
    end
    call fs.unref(item["icon"])
    if item["dir"]:
        call go(w, uri)
    else:
        w["want"] = uri
        if item["hidden"]:
            call gtk.toggle_button_set_active(w["hidden"], True)
        end
        call go(w, fs.parent(uri))
    end
    if not w["save"]:
        call gtk.widget_grab_focus(w["table"]["view"])
    end
    return 0
end

function go_up(w):
    up = "" if w["uri"] == RECENT else fs.parent(w["uri"])
    if up != "":
        w["want"] = w["uri"]
        call go(w, up)
    end
    return True
end

function on_key(w, event, window):
    name = gtk.event_key_name(event)
    held = gtk.event_key_state(event)
    ctrl = (held // 4) % 2 == 1
    alt = (held // 8) % 2 == 1
    focus = gtk.window_get_focus(window)
    in_list = focus == w["table"]["view"]
    if name == "Escape":
        if w["strip_mode"] != "":
            call close_strip(w)
        elif focus == w["search"] and gtk.entry_get_text(w["search"]) != "":
            call gtk.entry_set_text(w["search"], "")
        else:
            call finish(w, CANCELLED, [])
        end
        return True
    elif ctrl and name.lower() == "h":
        call gtk.toggle_button_set_active(w["hidden"], not gtk.toggle_button_get_active(w["hidden"]))
        return True
    elif ctrl and name.lower() == "f":
        call gtk.widget_grab_focus(w["search"])
        return True
    elif (ctrl and name.lower() == "l") or (in_list and name in ["slash", "KP_Divide"]):
        call gtk.entry_set_text(w["search"], "/")
        call gtk.entry_grab_focus_without_selecting(w["search"])
        call fs.select_end(w["search"])
        return True
    elif (alt and name == "Up") or (in_list and name == "BackSpace"):
        return go_up(w)
    elif in_list and not ctrl and not alt and name != "space":
        return fs.search_event(w["search"], event)
    end
    return False
end

function on_cancel(w, widget):
    return finish(w, CANCELLED, [])
end

function on_delete(w, event, window):
    call finish(w, CANCELLED, [])
    return True
end

# ---- testy -------------------------------------------------------------------------------------------------------------

function gtk_head_click(w, column):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_tree_view_column_clicked"), fs.ptr(w["table"]["heads"][column - 1]))
    end
end

function on_test(cmd, arg):
    w = ui.state["chooser"]
    if cmd == "select":
        unsafe:
            call __lsl_qbe_call1(__lsl_symbol("gtk_tree_selection_unselect_all"), fs.ptr(w["table"]["selection"]))
            for name in arg.split("|"):
                for i in range(len(w["shown"])):
                    if w["shown"][i]["name"] == name:
                        row = __lsl_qbe_call1(__lsl_symbol("gtk_tree_path_new_from_string"), fs.cstr(String(i)))
                        call __lsl_qbe_call2(__lsl_symbol("gtk_tree_selection_select_path"), fs.ptr(w["table"]["selection"]), row)
                        call __lsl_qbe_call1(__lsl_symbol("gtk_tree_path_free"), row)
                    end
                end
            end
        end
    elif cmd == "sort":
        call gtk_head_click(w, Int(arg))
    elif cmd == "activate":
        call on_table(w, "activate")
    elif cmd == "name":
        call gtk.entry_set_text(w["name"], arg)
    elif cmd == "search":
        call gtk.entry_set_text(w["search"], arg)
    elif cmd == "enter":
        call on_search_enter(w, 0)
    elif cmd == "filter":
        call ui.combo_set_active_id(w["filter_combo"], arg)
    elif cmd == "hidden":
        call gtk.toggle_button_set_active(w["hidden"], arg == "on")
    elif cmd == "list":
        call print("list " + w["uri"] + " " + "|".join([item["name"] for item in w["shown"]]))
    end
    return 0
end

# ---- start -------------------------------------------------------------------------------------------------------------

function main():
    call glib.unbuffered()
    call glib.set_prgname("luxos-file-chooser")
    # GTK by se jinak pri startu ptalo portalu, ktery prave ceka na tuto sluzbu
    unsafe:
        call __lsl_qbe_call1(__lsl_symbol("unsetenv"), glib.cstr("GTK_USE_PORTAL"))
    end
    call gtk.init()
    S["conf"] = text.parse_kv(glib.read_text(conf_path()))
    try:
        S["bus"] = gio.session_bus()
        call gio.register_object(S["bus"], PATH, XML, on_method)
    else:
        call print("luxos-file-chooser: " + String(last_error()))
        call exit(1)
    end
    if not gio.own_name(S["bus"], NAME):
        call exit(0)
    end
    call idle_start()
    call glib.main()
    return 0
end

call main()
