# LuxOS - Nastaveni > Launchpad: vlastni kategorie. V razeni Podle kategorie je Launchpad ukazuje jako prvni
# slozky (pred Internetem, Kancelari...); aplikace z vlastni kategorie ve sve standardni slozce chybi.
# Soubor ~/.config/luxos/launchpad-categories.json (luxos_launchpad_categories); Launchpad ho sleduje a zmenu
# ukaze hned. Kategorie: Pridat kategorii..., Upravit... (nazev a aplikace v dialogu s hledanim), posun nahoru,
# Smazat (aplikace se vrati do standardnich slozek).
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_apps as apps
load luxos_launchpad_categories as lpcat
load luxos_launchpad_model as model
load luxos_settings_ui as ui

app = {"window": 0, "list": 0, "dialog": 0, "rows": [], "name": 0, "save": 0}

# Aplikace, ktere ukazuje Launchpad (stejne jako jeho hlavni mrizka): [id, nazev, ikona]
function launchpad_apps():
    out = []
    seen = {}
    for info in apps.all():
        desktop_id = apps.id(info)
        if desktop_id == "" or desktop_id in seen or desktop_id in ["luxos-launchpad.desktop", "luxos-search.desktop"]:
            continue
        end
        if apps.nodisplay(info) or not apps.shown_here(info):
            continue
        end
        seen[desktop_id] = True
        out.append([desktop_id, apps.name(info), apps.string(info, "Icon")])
    end
    keys = [model.fold(a[1]) for a in out]
    return model.sort_by(out, keys)
end

function app_count_text(n):
    return i18n.TF("Apps: %s", [String(n)])
end

function fill(box):
    cats = lpcat.load()
    g = ui.group(box, i18n.T("Custom Categories"))
    if len(cats) == 0:
        call ui.row(g, i18n.T("No custom categories yet"),
                    i18n.T("Sort Launchpad by category to see apps in folders. Your own categories come first."), 0)
    end
    for i in range(len(cats)):
        c = cats[i]
        buttons = gtk.box_new(gtk.HORIZONTAL, 6)
        if i > 0:
            up = gtk.button_new_from_icon_name("go-up-symbolic", 4)
            call gtk.widget_set_tooltip(up, i18n.T("Move up"))
            call glib.connect_data(up, "clicked", 0, on_up, i)
            call gtk.box_pack_start(buttons, up, False, False, 0)
        end
        edit = gtk.button_new(i18n.T("Edit…"))
        call glib.connect_data(edit, "clicked", 0, on_edit, i)
        call gtk.box_pack_start(buttons, edit, False, False, 0)
        remove = gtk.button_new(i18n.T("Delete"))
        call gtk.widget_add_class(remove, "destructive-action")
        call glib.connect_data(remove, "clicked", 0, on_delete, i)
        call gtk.box_pack_start(buttons, remove, False, False, 0)
        call ui.row(g, c["name"], app_count_text(len(c["apps"])), buttons)
    end
    add = gtk.button_new(i18n.T("Add Category…"))
    call gtk.widget_set_halign(add, gtk.ALIGN_START)
    call gtk.widget_set_margins(add, 0, 0, 12, 0)
    call glib.connect_data(add, "clicked", 0, on_edit, -1)
    call gtk.box_pack_start(box, add, False, False, 0)
    note = ui.label(i18n.T("In Launchpad, choose Category at the bottom: custom categories are the first folders. An app in a custom category is not repeated in its usual folder."), "dim")
    call gtk.widget_set_margins(note, 0, 0, 12, 0)
    call gtk.box_pack_start(box, note, False, False, 0)
    return 0
end

function refresh():
    for child in gtk.container_get_children(app["list"]):
        call gtk.widget_destroy(child)
    end
    call fill(app["list"])
    call gtk.widget_show_all(app["list"])
    return 0
end

# ---- zmeny ----------------------------------------------------------------------------------------------------

function name_taken(cats, name, skip):
    for i in range(len(cats)):
        if i != skip and cats[i]["name"].lower() == name.strip().lower():
            return True
        end
    end
    return False
end

# index -1 = nova kategorie; vraci True kdyz se ulozila
function store(index, name, ids):
    cats = lpcat.load()
    name = name.strip()[0:lpcat.MAX_NAME]
    if name == "" or name_taken(cats, name, index):
        return False
    end
    item = {"name": name, "apps": ids[0:lpcat.MAX_APPS]}
    if index < 0:
        if len(cats) >= lpcat.MAX_CATEGORIES:
            return False
        end
        cats.append(item)
    elif index < len(cats):
        cats[index] = item
    else:
        return False
    end
    call lpcat.save(cats)
    return True
end

function delete(index):
    cats = lpcat.load()
    if index < 0 or index >= len(cats):
        return False
    end
    call cats.pop(index)
    call lpcat.save(cats)
    return True
end

function move_up(index):
    cats = lpcat.load()
    if index < 1 or index >= len(cats):
        return False
    end
    item = cats.pop(index)
    call cats.insert(index - 1, item)
    call lpcat.save(cats)
    return True
end

function on_up(index, button):
    call move_up(index)
    return refresh()
end

function on_delete(index, button):
    cats = lpcat.load()
    if index >= len(cats):
        return 0
    end
    dialog = gtk.dialog_new()
    call gtk.window_set_title(dialog, "")
    call gtk.window_set_transient_for(dialog, app["window"])
    call gtk.window_set_modal(dialog, True)
    area = gtk.dialog_get_content_area(dialog)
    call gtk.container_set_border_width(area, 12)
    call gtk.box_set_spacing(area, 10)
    head = gtk.label_new("")
    call gtk.label_set_markup(head, "<big><b>" + glib.markup_escape(i18n.TF("Delete the category “%s”?", [cats[index]["name"]])) + "</b></big>")
    call gtk.label_set_line_wrap(head, True)
    call gtk.box_pack_start(area, head, False, False, 0)
    body = ui.label(i18n.T("The apps stay installed and go back to their usual folders."), "")
    call gtk.box_pack_start(area, body, False, False, 0)
    call gtk.dialog_add_button(dialog, i18n.T("Cancel"), 0)
    button = gtk.dialog_add_button(dialog, i18n.T("Delete"), 1)
    call gtk.widget_add_class(button, "destructive-action")
    call gtk.widget_show_all(area)
    answer = gtk.dialog_run(dialog)
    call gtk.widget_destroy(dialog)
    if answer == 1:
        call delete(index)
        call refresh()
    end
    return 0
end

# ---- dialog Upravit / Pridat ----------------------------------------------------------------------------------

function on_edit(index, button):
    cats = lpcat.load()
    current = {"name": "", "apps": []}
    if index >= 0 and index < len(cats):
        current = cats[index]
    end
    dialog = gtk.dialog_new()
    call gtk.window_set_title(dialog, i18n.T("Add Category") if index < 0 else i18n.T("Edit Category"))
    call gtk.window_set_transient_for(dialog, app["window"])
    call gtk.window_set_modal(dialog, True)
    call gtk.window_set_default_size(dialog, 440, 560)
    call gtk.dialog_add_button(dialog, i18n.T("Cancel"), 0)
    app["save"] = gtk.dialog_add_button(dialog, i18n.T("Save"), 1)
    call gtk.widget_add_class(app["save"], "suggested-action")
    area = gtk.dialog_get_content_area(dialog)
    call gtk.box_set_spacing(area, 8)
    call gtk.container_set_border_width(area, 12)
    call gtk.box_pack_start(area, ui.label(i18n.T("Name"), ""), False, False, 0)
    app["name"] = gtk.entry_new()
    call gtk.entry_set_max_length(app["name"], lpcat.MAX_NAME)
    call gtk.entry_set_placeholder_text(app["name"], i18n.T("For example School, Work or Games"))
    call gtk.entry_set_text(app["name"], current["name"])
    call gtk.box_pack_start(area, app["name"], False, False, 0)
    app["error"] = ui.label("", "dim")
    call gtk.box_pack_start(area, app["error"], False, False, 0)
    call gtk.box_pack_start(area, ui.label(i18n.T("Apps"), ""), False, False, 0)
    search = gtk.search_entry_new()
    call gtk.entry_set_placeholder_text(search, i18n.T("Type to search"))
    call gtk.box_pack_start(area, search, False, False, 0)
    scroll = gtk.scrolled_window_new()
    call gtk.scrolled_window_set_policy(scroll, gtk.POLICY_NEVER, gtk.POLICY_AUTOMATIC)
    list_box = gtk.box_new(gtk.VERTICAL, 2)
    call gtk.container_add(scroll, list_box)
    call gtk.box_pack_start(area, scroll, True, True, 0)
    rows = []
    for a in launchpad_apps():
        line = gtk.box_new(gtk.HORIZONTAL, 8)
        check = gtk.check_button_new("")
        call gtk.toggle_button_set_active(check, a[0] in current["apps"])
        call gtk.box_pack_start(line, check, False, False, 0)
        icon = gtk.image_new_from_icon_name(a[2] if a[2] != "" else "application-x-executable", 5)
        # ikony LuxOS (PNG bez mensich velikosti) by byly vetsi nez ostatni
        call gtk.image_set_pixel_size(icon, 24)
        call gtk.box_pack_start(line, icon, False, False, 0)
        name = gtk.label_new(a[1])
        call gtk.label_set_xalign(name, 0)
        call gtk.box_pack_start(line, name, True, True, 0)
        # klik na nazev nebo ikonu prepne zaskrtnuti (cely radek jako tlacitko)
        b = gtk.button_new("")
        call gtk.container_remove(b, gtk.bin_get_child(b))
        call gtk.container_add(b, line)
        call gtk.button_set_relief(b, gtk.RELIEF_NONE)
        call glib.connect_data(b, "clicked", 0, on_row_click, check)
        call gtk.box_pack_start(list_box, b, False, False, 0)
        rows.append([b, check, a[0], model.fold(a[1] + " " + a[0])])
    end
    app["rows"] = rows
    call gtk.connect(search, "search-changed", on_app_search)
    call gtk.connect(app["name"], "changed", on_name_changed)
    app["editing"] = index
    call on_name_changed(app["name"])
    call gtk.widget_show_all(dialog)
    while True:
        answer = gtk.dialog_run(dialog)
        if answer != 1:
            break
        end
        ids = [r[2] for r in rows if gtk.toggle_button_get_active(r[1])]
        if store(index, gtk.entry_get_text(app["name"]), ids):
            break
        end
    end
    call gtk.widget_destroy(dialog)
    app["rows"] = []
    call refresh()
    return 0
end

function on_row_click(check, button):
    call gtk.toggle_button_set_active(check, not gtk.toggle_button_get_active(check))
    return 0
end

function on_app_search(entry):
    q = model.fold(gtk.entry_get_text(entry).strip())
    for r in app["rows"]:
        if q == "" or r[3].find(q) >= 0:
            call gtk.widget_show(r[0])
        else:
            call gtk.widget_hide(r[0])
        end
    end
    return 0
end

function on_name_changed(entry):
    name = gtk.entry_get_text(entry).strip()
    taken = name != "" and name_taken(lpcat.load(), name, app["editing"])
    call gtk.widget_set_sensitive(app["save"], name != "" and not taken)
    call gtk.label_set_text(app["error"], i18n.T("A category with this name already exists.") if taken else "")
    return 0
end

# ---- stranka --------------------------------------------------------------------------------------------------

function build(host):
    app["window"] = host["window"]
    page = ui.page_box()
    app["list"] = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(page, app["list"], False, False, 0)
    call fill(app["list"])
    return page
end

# Testy (bez dialogu): "save N|nazev|id1,id2" (N = -1 nova), "delete N", "up N"
function test(command, rest):
    if command == "save":
        parts = rest.split("|")
        ids = [x for x in parts[2].split(",") if x != ""] if len(parts) > 2 else []
        call store(Int(parts[0]), parts[1] if len(parts) > 1 else "", ids)
        call refresh()
        return True
    elif command == "delete":
        call delete(Int(rest.strip()))
        call refresh()
        return True
    elif command == "up":
        call move_up(Int(rest.strip()))
        call refresh()
        return True
    end
    return False
end
