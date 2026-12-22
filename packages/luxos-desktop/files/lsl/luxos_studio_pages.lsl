# LuxOS Studio - stranky okna Studia. Okno je stejne jako Nastaveni (luxos-settings spusteny jako luxos-studio):
# postranni panel ze skla, stranky ze skupin radku. Kazda zmena se hned zapise (luxos_studio_model) a lista,
# Dock a luxwm ji hned ukazou na skutecne plose; nahled je tedy cela obrazovka. Tlacitko Vratit v zahlavi
# vrati vsechno do stavu pri otevreni Studia.
#
# Stranky: looks (hotove a vlastni vzhledy), bar (polozky listy, poradi, vzhled), dock (pripnute aplikace,
# velikost, chovani), icons (luxos_studio_icons), windows (tlacitka, stiny, animace, rozmazani). Polozky maji stejny tvar jako
# luxos_settings_pages, navic decorate(zahlavi, host) pro tlacitko Vratit.
load env, json
load cairo
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_apps as apps
load luxos_material as material
load luxos_bar_items as bar
load luxos_dock_model as dock
load luxos_studio_model as model
load luxos_look as look
load luxos_sys as lsys
load luxos_settings_ui as ui
load luxos_studio_icons as icons

BAR_ICONS = {"app": "preferences-desktop-apps-symbolic", "workspaces": "view-grid-symbolic", "tray": "view-more-symbolic",
    "tasks": "focus-windows-symbolic",
    "cpu": "utilities-system-monitor-symbolic", "memory": "media-flash-symbolic", "traffic": "network-transmit-receive-symbolic",
    "keyboard": "input-keyboard-symbolic", "network": "network-wireless-signal-excellent-symbolic",
    "sound": "audio-volume-high-symbolic", "battery": "battery-good-symbolic", "search": "system-search-symbolic",
    "control-center": "preferences-system-symbolic", "notifications": "preferences-system-notifications-symbolic"}

S = {"start": {}, "undo": 0, "boxes": {}, "stale": [], "current": "", "wallpaper": 0, "wallpaper_read": False,
     "cards": {}, "profile_entry": 0, "pin_combo": 0, "fill": {}, "blur_strength": 0, "bar_opacity": 0, "raw": {},
     "window": 0, "look_message": ""}

function ptr(value):
    unsafe:
        return __lsl_unbox_int(value)
    end
end

function cstr(value):
    unsafe:
        return __lsl_address(value) + 16
    end
end

# ---- zmeny ------------------------------------------------------------------------------------------------------

function snapshot():
    if len(S["start"]) == 0:
        S["start"] = model.read()
        S["raw"] = model.raw()
    end
    return S["start"]
end

function changed_since_start():
    now = model.read()
    start = snapshot()
    for key in start:
        if now.get(key, "") != start[key]:
            return True
        end
    end
    return False
end

function update_undo():
    if S["undo"] != 0:
        call gtk.widget_set_sensitive(S["undo"], changed_since_start())
    end
    return 0
end

# Ostatni stranky se pri dalsim zobrazeni postavi znovu z aktualnich hodnot
function mark_stale(except_page):
    S["stale"] = [id for id in S["boxes"] if id != except_page]
    return 0
end

# Zapise hodnoty a necha prekreslit stranku, ktere se zmena tyka (seznamy a vybrane karty)
function apply(values, rebuild):
    call snapshot()
    now = model.read()
    wanted = {}
    for key in values:
        wanted[key] = values[key]
    end
    if not model.write(model.changes(now, wanted)):
        call glib.report("luxos-studio: could not save " + String(List(values)) + "\n")
    end
    call mark_stale(S["current"] if not rebuild else "")
    if rebuild:
        call refresh(S["current"])
    end
    return update_undo()
end

function set_value(key, value):
    return apply({key: String(value)}, False)
end

function on_undo(unused, button):
    now = model.read()
    start = snapshot()
    back = {}
    for key in start:
        if now.get(key, "") != start[key]:
            back[key] = S["raw"].get(key, None)
        end
    end
    call model.restore(back)
    call mark_stale("")
    call refresh(S["current"])
    return update_undo()
end

function decorate(header, host):
    call snapshot()
    b = gtk.button_new(i18n.T("Revert"))
    call gtk.widget_set_tooltip(b, i18n.T("Revert all changes made since LuxOS Studio was opened"))
    call glib.connect_data(b, "clicked", 0, on_undo, 0)
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_header_bar_pack_end"), ptr(header), ptr(b))
    end
    S["undo"] = b
    return update_undo()
end

# ---- stavebni kameny --------------------------------------------------------------------------------------------

function icon_image(name, size):
    image = gtk.image_new_from_icon_name(name, gtk.ICON_MENU)
    call gtk.image_set_pixel_size(image, size)
    return image
end

function app_image(entry, size):
    if entry == "trash":
        return icon_image("user-trash", size)
    end
    info = apps.find_entry(entry)
    if info == 0:
        return icon_image("application-x-executable", size)
    end
    unsafe:
        gicon = __lsl_qbe_call1(__lsl_symbol("g_app_info_get_icon"), ptr(info))
        if gicon == 0:
            return icon_image("application-x-executable", size)
        end
        image = __lsl_qbe_call2(__lsl_symbol("gtk_image_new_from_gicon"), gicon, gtk.ICON_MENU)
    end
    call gtk.image_set_pixel_size(image, size)
    return image
end

function app_title(entry):
    if entry == "trash":
        return i18n.T("Trash")
    end
    info = apps.find_entry(entry)
    return apps.name(info) if info != 0 else apps.strip_desktop(apps.base_name(entry))
end

# Radek s ikonou vlevo (ui.row ikonu nema)
function icon_row(g, image, title, hint, widget):
    box = ui.row(g, title, hint, widget)
    call gtk.widget_set_valign(image, gtk.ALIGN_CENTER)
    call gtk.box_pack_start(box, image, False, False, 0)
    call gtk.box_reorder_child(box, image, 0)
    return box
end

function small_button(icon, tooltip, handler, bound):
    b = gtk.button_new_empty()
    call gtk.button_set_image(b, gtk.image_new_from_icon_name(icon, gtk.ICON_MENU))
    call gtk.widget_set_tooltip(b, tooltip)
    call gtk.widget_add_class(b, "flat")
    call glib.connect_data(b, "clicked", 0, handler, bound)
    return b
end

function on_switch_value(spec, on):
    call set_value(spec[0], spec[1] if on else spec[2])
    if spec[0] == "blur" and S["blur_strength"] != 0:
        call gtk.widget_set_sensitive(S["blur_strength"], on)
    elif spec[0] == "BAR_COVER" and S["bar_opacity"] != 0:
        call gtk.widget_set_sensitive(S["bar_opacity"], not on)
    end
    return 0
end

function on_combo_value(key, value):
    if value != "":
        call set_value(key, value)
    end
    return 0
end

function on_slider_value(key, value):
    return set_value(key, value)
end

function switch_row(g, title, hint, values, key, on_value, off_value):
    return ui.row(g, title, hint, ui.switch(values[key] == on_value, on_switch_value, [key, on_value, off_value]))
end

function combo_row(g, title, hint, values, key, options, custom):
    return ui.row(g, title, hint, ui.combo([[o[0], i18n.T(o[1])] for o in options], values[key], custom, on_combo_value, key))
end

function slider_row(g, title, hint, values, key, lo, hi):
    return ui.row(g, title, hint, ui.slider(lo, hi, Int(values[key]), 220, on_slider_value, key))
end

# Stranka: obsah se staví do boxu, ktery jde kdykoli postavit znovu
function page_shell(id, fill):
    page = ui.page_box()
    box = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(page, box, False, False, 0)
    S["boxes"][id] = box
    S["fill"][id] = fill
    call fill(box)
    return page
end

function refresh(id):
    if not (id in S["boxes"]):
        return 0
    end
    box = S["boxes"][id]
    for child in gtk.container_get_children(box):
        call gtk.widget_destroy(child)
    end
    call ui.state["rows"].clear()
    call S["fill"][id](box)
    call gtk.widget_show_all(box)
    S["stale"] = [p for p in S["stale"] if p != id]
    return 0
end

function show_page(id):
    S["current"] = id
    if id in S["stale"]:
        call refresh(id)
    end
    return update_undo()
end

# ---- Vzhledy ----------------------------------------------------------------------------------------------------

function wallpaper():
    if not S["wallpaper_read"]:
        S["wallpaper_read"] = True
        path = ""
        safe:
            path = material.wallpaper_path("")
        end
        if path != "":
            safe:
                S["wallpaper"] = gtk.pixbuf_new_from_file_at_scale(path, 320, 200, True)
            end
        end
    end
    return S["wallpaper"]
end

function rounded(cr, x, y, w, h, r):
    call cairo.new_path(cr)
    call cairo.arc(cr, x + w - r, y + r, r, -1.5708, 0.0)
    call cairo.arc(cr, x + w - r, y + h - r, r, 0.0, 1.5708)
    call cairo.arc(cr, x + r, y + h - r, r, 1.5708, 3.1416)
    call cairo.arc(cr, x + r, y + r, r, 3.1416, 4.7124)
    call cairo.close_path(cr)
    return 0
end

function number(values, key):
    return Float(Int(values[key]))
end

# Zmenseny obraz plochy pro hotovy vzhled: tapeta, lista, okno se stinem a Dock podle hodnot
function draw_look(values, cr, area):
    w = Float(gtk.widget_get_allocated_width(area))
    h = Float(gtk.widget_get_allocated_height(area))
    call cairo.save(cr)
    call rounded(cr, 0.0, 0.0, w, h, 8.0)
    call cairo.clip(cr)
    pix = wallpaper()
    if pix != 0:
        pw = Float(gtk.pixbuf_get_width(pix))
        ph = Float(gtk.pixbuf_get_height(pix))
        scale = max(w / pw, h / ph)
        call cairo.save(cr)
        call cairo.translate(cr, (w - pw * scale) / 2.0, (h - ph * scale) / 2.0)
        call cairo.scale(cr, scale, scale)
        call gtk.cairo_set_source_pixbuf(cr, pix, 0, 0)
        call cairo.paint(cr)
        call cairo.restore(cr)
    else:
        call cairo.set_source_rgb(cr, 0.20, 0.33, 0.62)
        call cairo.paint(cr)
    end
    # lista (nahore, nebo dole jako hlavni panel Windows)
    bar_h = 7.0 * number(values, "BAR_HEIGHT") / 28.0
    bar_y = h - bar_h if values.get("BAR_POSITION", "top") == "bottom" else 0.0
    cover = 0.0 if values.get("BAR_COVER", "") == "clear" else 0.75 * number(values, "BAR_OPACITY") / 100.0
    call cairo.set_source_rgba(cr, 0.96, 0.97, 0.99, 0.18 + cover)
    call cairo.rectangle(cr, 0.0, bar_y, w, bar_h)
    call cairo.fill(cr)
    call cairo.set_source_rgba(cr, 0.1, 0.1, 0.15, 0.8)
    clock_x = w / 2.0 - 6.0 if values["BAR_CLOCK"] == "center" else w - 18.0
    call cairo.rectangle(cr, clock_x, bar_y + bar_h / 2.0 - 1.0, 12.0, 2.0)
    call cairo.fill(cr)
    if values.get("BAR_SHOW_TASKS", "0") == "1":
        # seznam oken: tlacitka s ikonou a nazvem, prvni aktivni
        for i in range(3):
            tx = 10.0 + Float(i) * 22.0
            call cairo.set_source_rgba(cr, 0.1, 0.1, 0.15, 0.25 if i == 0 else 0.0)
            call cairo.rectangle(cr, tx - 1.0, bar_y + 0.5, 20.0, bar_h - 1.0)
            call cairo.fill(cr)
            call cairo.set_source_rgba(cr, 0.24, 0.48, 1.0, 1.0)
            call cairo.rectangle(cr, tx, bar_y + bar_h / 2.0 - 1.5, 3.0, 3.0)
            call cairo.fill(cr)
            call cairo.set_source_rgba(cr, 0.1, 0.1, 0.15, 0.7)
            call cairo.rectangle(cr, tx + 5.0, bar_y + bar_h / 2.0 - 0.5, 12.0, 1.0)
            call cairo.fill(cr)
        end
    end
    # okno se stinem
    shadow = number(values, "window_shadow") / 100.0
    wx = w * 0.16
    wy = h * 0.20
    ww = w * 0.50
    wh = h * 0.46
    for i in range(4):
        spread = Float(i + 1) * 1.6 * max(0.4, shadow)
        call cairo.set_source_rgba(cr, 0.0, 0.0, 0.0, 0.07 * shadow)
        call rounded(cr, wx - spread, wy - spread + 2.0 * shadow, ww + 2.0 * spread, wh + 2.0 * spread, 4.0 + spread)
        call cairo.fill(cr)
    end
    call cairo.set_source_rgb(cr, 0.97, 0.97, 0.98)
    call rounded(cr, wx, wy, ww, wh, 4.0)
    call cairo.fill(cr)
    lights = [[1.0, 0.37, 0.34], [1.0, 0.74, 0.18], [0.16, 0.78, 0.25]]
    light = 2.0 if values["WM_BUTTONS"] in ["auto", "standard"] else 3.0
    right = values.get("WM_BUTTON_SIDE", "left") == "right"
    for i in range(3):
        step = Float(i) * (light * 2.0 + 2.0)
        x = wx + ww - 6.0 - step if right else wx + 6.0 + step
        if values.get("WM_BUTTON_STYLE", "lights") == "icons":
            # tlacitka jako ve Windows: tmave znaky (x vpravo)
            call cairo.set_source_rgba(cr, 0.1, 0.1, 0.15, 0.75)
            call cairo.rectangle(cr, x - light, wy + 5.0 - 0.5, light * 2.0, 1.0)
            call cairo.fill(cr)
        else:
            c = lights[2 - i if right else i]
            call cairo.set_source_rgb(cr, c[0], c[1], c[2])
            call cairo.arc(cr, x, wy + 5.0, light, 0.0, 6.2832)
            call cairo.fill(cr)
        end
    end
    # Dock
    if values["HIDE"] == "off":
        call cairo.restore(cr)
        return False
    end
    if values.get("POSITION", "bottom") != "bottom":
        # svisly Dock u okraje
        icon = 4.0 + number(values, "ICON_SIZE") / 10.0
        count = 5
        dh = Float(count) * (icon + 2.0) + 2.0
        dw = icon * 1.45
        dx = 1.0 if values["POSITION"] == "left" else w - dw - 1.0
        dy = (h - dh) / 2.0
        call cairo.set_source_rgba(cr, 0.95, 0.96, 0.99, 0.15 + 0.75 * number(values, "DOCK_OPACITY") / 100.0)
        call rounded(cr, dx, dy, dw, dh, min(dw / 2.0, 5.0))
        call cairo.fill(cr)
        colors = [[0.24, 0.48, 1.0], [0.36, 0.78, 0.38], [1.0, 0.58, 0.0], [0.69, 0.32, 0.87], [1.0, 0.23, 0.19]]
        for i in range(count):
            c = colors[i]
            call cairo.set_source_rgb(cr, c[0], c[1], c[2])
            call rounded(cr, dx + (dw - icon) / 2.0, dy + 2.0 + Float(i) * (icon + 2.0), icon, icon, icon * 0.24)
            call cairo.fill(cr)
        end
        call cairo.restore(cr)
        return False
    end
    if values["HIDE"] == "autohide":
        call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.7)
        call rounded(cr, w / 2.0 - 16.0, h - 3.0, 32.0, 2.0, 1.0)
        call cairo.fill(cr)
    else:
        icon = 4.0 + number(values, "ICON_SIZE") / 8.0
        gap = icon * 0.29 * number(values, "SPACING") / 100.0
        count = 6
        dw = Float(count) * icon + Float(count - 1) * gap + icon * 0.5
        dh = icon * 1.45
        dx = (w - dw) / 2.0
        dy = h - dh - 2.0
        call cairo.set_source_rgba(cr, 0.95, 0.96, 0.99, 0.15 + 0.75 * number(values, "DOCK_OPACITY") / 100.0)
        call rounded(cr, dx, dy, dw, dh, min(dh / 2.0, 5.0))
        call cairo.fill(cr)
        colors = [[0.24, 0.48, 1.0], [0.36, 0.78, 0.38], [1.0, 0.58, 0.0], [0.69, 0.32, 0.87], [1.0, 0.23, 0.19], [0.35, 0.34, 0.84]]
        for i in range(count):
            c = colors[i]
            call cairo.set_source_rgb(cr, c[0], c[1], c[2])
            call rounded(cr, dx + icon * 0.25 + Float(i) * (icon + gap), dy + (dh - icon) / 2.0 - 0.5, icon, icon, icon * 0.24)
            call cairo.fill(cr)
        end
    end
    call cairo.restore(cr)
    return False
end

function look_card(values, caption, tooltip, handler, bound):
    preview = gtk.drawing_area_new()
    call gtk.widget_set_size_request(preview, 150, 94)
    call glib.connect_data(preview, "draw", 1, draw_look, values)
    b = gtk.button_new_empty()
    call gtk.widget_add_class(b, "mode")
    inner = gtk.box_new(gtk.VERTICAL, 6)
    call gtk.box_pack_start(inner, preview, False, False, 0)
    call gtk.box_pack_start(inner, gtk.label_new(caption), False, False, 0)
    call gtk.container_add(b, inner)
    call gtk.widget_set_tooltip(b, tooltip)
    call glib.connect_data(b, "clicked", 0, handler, bound)
    return b
end

function on_preset(id, button):
    p = model.preset(id)
    if p != None:
        call apply(model.preset_values(p, model.read()), True)
    end
    return 0
end

function on_profile(name, button):
    all = model.profiles()
    if name in all:
        call apply(model.profile_values(all[name], model.read()), True)
    end
    return 0
end

function on_profile_delete(name, button):
    call model.delete_profile(name)
    return refresh("looks")
end

function on_profile_export(name, button):
    path = model.export_profile(name, glib.user_special_dir(2))
    S["look_message"] = i18n.T("The look could not be saved.")
    if path != "":
        S["look_message"] = i18n.TF("Saved as %s.", [path])
    end
    return refresh("looks")
end

function import_look(path):
    name = model.import_profile(path)
    S["look_message"] = i18n.T("This file is not a LuxOS look.")
    if name != "":
        S["look_message"] = i18n.TF("%s was added to My Looks.", [name])
    end
    return refresh("looks")
end

function on_profile_import(unused, button):
    path = ui.choose_file(S["window"], i18n.T("Add a look from a file"), i18n.T("LuxOS looks"), ["*.luxlook"])
    if path != "":
        call import_look(path)
    end
    return 0
end

function profile_in_use(profile, values):
    for key in profile:
        if values.get(key, "") != profile[key]:
            return False
        end
    end
    return True
end

function on_profile_save(unused, widget):
    name = gtk.entry_get_text(S["profile_entry"]).strip()
    if name == "":
        return 0
    end
    call model.save_profile(name, model.read())
    return refresh("looks")
end

function fill_looks(box):
    values = model.read()
    g = ui.group(box, i18n.T("Built-in Looks"))
    flow = ui.flow_box(3, 12)
    call gtk.widget_set_margins(flow, 12, 12, 12, 12)
    S["cards"] = {}
    for p in model.PRESETS:
        preview = model.preset_values(p, values)
        card = look_card(preview, i18n.T(p["title"]), i18n.T(p["hint"]), on_preset, p["id"])
        call gtk.widget_set_class(card, "current", model.matches(values, p))
        S["cards"][p["id"]] = card
        call gtk.container_add(flow, card)
    end
    call gtk.box_pack_start(g["box"], flow, False, False, 0)
    hint = ui.label(i18n.T("A look changes the menu bar, the Dock and the windows at once. Revert in the title bar takes back everything you changed here."), "hint")
    call gtk.widget_set_margins(hint, 16, 16, 0, 12)
    call gtk.box_pack_start(g["box"], hint, False, False, 0)
    g = ui.group(box, i18n.T("My Looks"))
    profiles = model.profiles()
    for name in sorted(List(profiles)):
        controls = gtk.box_new(gtk.HORIZONTAL, 6)
        use = gtk.button_new(i18n.T("Use"))
        call glib.connect_data(use, "clicked", 0, on_profile, name)
        current = profile_in_use(profiles[name], values)
        call gtk.widget_set_sensitive(use, not current)
        call gtk.box_pack_start(controls, use, False, False, 0)
        call gtk.box_pack_start(controls, small_button("document-save-symbolic", i18n.T("Save to a file"), on_profile_export, name), False, False, 0)
        call gtk.box_pack_start(controls, small_button("user-trash-symbolic", i18n.T("Delete"), on_profile_delete, name), False, False, 0)
        call ui.row(g, name, i18n.T("In use") if current else "", controls)
    end
    entry = gtk.entry_new()
    call gtk.entry_set_max_length(entry, 40)
    call gtk.entry_set_placeholder_text(entry, i18n.T("Name"))
    call gtk.widget_set_size_request(entry, 160, -1)
    call glib.connect_data(entry, "activate", 0, on_profile_save, 0)
    S["profile_entry"] = entry
    save = gtk.button_new(i18n.T("Save"))
    call glib.connect_data(save, "clicked", 0, on_profile_save, 0)
    controls = gtk.box_new(gtk.HORIZONTAL, 6)
    call gtk.box_pack_start(controls, entry, False, False, 0)
    call gtk.box_pack_start(controls, save, False, False, 0)
    call ui.row(g, i18n.T("Save the current look"), i18n.T("Keeps the menu bar, Dock, windows and icons under a name."), controls)
    b = gtk.button_new(i18n.T("Choose…"))
    call glib.connect_data(b, "clicked", 0, on_profile_import, 0)
    call ui.row(g, i18n.T("Add a look from a file"), S["look_message"], b)
    return 0
end

# ---- Horni lista ------------------------------------------------------------------------------------------------

function bar_item(id):
    for item in bar.ITEMS:
        if item[0] == id:
            return item
        end
    end
    return None
end

function on_bar_move(spec, button):
    values = model.read()
    order = values["BAR_ORDER"].split(",")
    i = order.index(spec[0])
    j = i + spec[1]
    if j >= 0 and j < len(order):
        order[i] = order[j]
        order[j] = spec[0]
        call apply({"BAR_ORDER": ",".join(order)}, True)
    end
    return 0
end

function fill_bar(box):
    values = model.read()
    g = ui.group(box, i18n.T("Look"))
    call combo_row(g, i18n.T("Position on screen"), "", values, "BAR_POSITION", [["top", "Top"], ["bottom", "Bottom"]], "")
    call combo_row(g, i18n.T("Menu bar size"), i18n.T("Text and icons grow with it."), values, "BAR_HEIGHT", bar.SIZES,
                   values["BAR_HEIGHT"] + " px")
    call switch_row(g, i18n.T("Logo opens Launchpad"), i18n.T("Like the Start button. The system menu is on the right mouse button."),
                    values, "BAR_START", "launchpad", "menu")
    # bez pozadi (vychozi) kryti nic nemeni; pozadi listy dole je plocha jako hlavni panel Windows
    call switch_row(g, i18n.T("Menu bar without background"), i18n.T("Like the lock screen: only the wallpaper and white icons."),
                    values, "BAR_COVER", "clear", "material" if values["BAR_POSITION"] == "bottom" else "wallpaper")
    S["bar_opacity"] = ui.slider(0, 100, Int(values["BAR_OPACITY"]), 220, on_slider_value, "BAR_OPACITY")
    call gtk.widget_set_sensitive(S["bar_opacity"], values["BAR_COVER"] != "clear")
    call ui.row(g, i18n.T("Opacity"), i18n.T("0 % lets the wallpaper show through completely."), S["bar_opacity"])
    call switch_row(g, i18n.T("Rounded corners"), "", values, "BAR_STYLE", "rounded", "classic")
    call switch_row(g, i18n.T("Clock in the middle"), "", values, "BAR_CLOCK", "center", "right")
    call switch_row(g, i18n.T("Show Date"), "", values, "BAR_DATE", "yes", "no")
    call switch_row(g, i18n.T("Show Seconds"), "", values, "BAR_SECONDS", "yes", "no")
    g = ui.group(box, i18n.T("Left Side"))
    for id in ["app", "workspaces", "tasks"]:
        item = bar_item(id)
        sw = ui.switch(values[item[1]] == "1", on_switch_value, [item[1], "1", "0"])
        call icon_row(g, icon_image(BAR_ICONS[id], 16), i18n.T(item[2]), "", sw)
    end
    g = ui.group(box, i18n.T("Right Side"))
    order = values["BAR_ORDER"].split(",")
    for i in range(len(order)):
        id = order[i]
        item = bar_item(id)
        if item == None:
            continue
        end
        controls = gtk.box_new(gtk.HORIZONTAL, 2)
        left = small_button("go-previous-symbolic", i18n.T("Move Left"), on_bar_move, [id, -1])
        right = small_button("go-next-symbolic", i18n.T("Move Right"), on_bar_move, [id, 1])
        call gtk.widget_set_sensitive(left, i > 0)
        call gtk.widget_set_sensitive(right, i + 1 < len(order))
        sw = ui.switch(values[item[1]] == "1", on_switch_value, [item[1], "1", "0"])
        call gtk.widget_set_valign(sw, gtk.ALIGN_CENTER)
        call gtk.box_pack_start(controls, left, False, False, 0)
        call gtk.box_pack_start(controls, right, False, False, 0)
        call gtk.box_pack_start(controls, sw, False, False, 8)
        call icon_row(g, icon_image(BAR_ICONS[id], 16), i18n.T(item[2]), "", controls)
        ui.state["rows"][i18n.T(item[2])] = sw
    end
    hint = ui.label(i18n.T("Items are listed from left to right as they appear in the menu bar."), "hint")
    call gtk.widget_set_margins(hint, 16, 16, 8, 0)
    call gtk.box_pack_start(box, hint, False, False, 0)
    return 0
end

# ---- Dock -------------------------------------------------------------------------------------------------------

function on_pin_move(spec, button):
    pins = model.pins(model.read())
    i = pins.index(spec[0])
    j = i + spec[1]
    if j >= 0 and j < len(pins):
        pins[i] = pins[j]
        pins[j] = spec[0]
        call apply({"ITEMS": " ".join(pins)}, True)
    end
    return 0
end

function on_pin_remove(entry, button):
    pins = [p for p in model.pins(model.read()) if p != entry]
    return apply({"ITEMS": " ".join(pins)}, True)
end

function on_pin_add(unused, button):
    id = ui.combo_active_id(S["pin_combo"])
    if id == "" or id == "-":
        return 0
    end
    pins = model.pins(model.read())
    # Kos zustava posledni jako v Docku
    if "trash" in pins:
        pins.insert(pins.index("trash"), id)
    else:
        pins.append(id)
    end
    return apply({"ITEMS": " ".join(pins)}, True)
end

function pin_options(pins):
    pinned = [apps.base_name(p) for p in pins]
    keyed = {}
    for info in apps.all():
        id = apps.id(info)
        if id != "" and apps.shown_here(info) and not (id in pinned):
            keyed[apps.name(info).lower() + "\t" + id] = [id, apps.name(info)]
        end
    end
    return [["-", i18n.T("Choose an app…")]] + [keyed[k] for k in sorted(List(keyed))]
end

function fill_dock(box):
    values = model.read()
    pins = model.pins(values)
    g = ui.group(box, i18n.T("Pinned Apps"))
    for i in range(len(pins)):
        entry = pins[i]
        controls = gtk.box_new(gtk.HORIZONTAL, 2)
        left = small_button("go-previous-symbolic", i18n.T("Move Left"), on_pin_move, [entry, -1])
        right = small_button("go-next-symbolic", i18n.T("Move Right"), on_pin_move, [entry, 1])
        remove = small_button("list-remove-symbolic", i18n.T("Remove from Dock"), on_pin_remove, entry)
        call gtk.widget_set_sensitive(left, i > 0)
        call gtk.widget_set_sensitive(right, i + 1 < len(pins))
        for w in [left, right, remove]:
            call gtk.box_pack_start(controls, w, False, False, 0)
        end
        call icon_row(g, app_image(entry, 24), app_title(entry), "", controls)
    end
    S["pin_combo"] = ui.combo(pin_options(pins), "-", "", on_combo_ignore, 0)
    add = gtk.button_new(i18n.T("Add"))
    call glib.connect_data(add, "clicked", 0, on_pin_add, 0)
    controls = gtk.box_new(gtk.HORIZONTAL, 6)
    call gtk.box_pack_start(controls, S["pin_combo"], False, False, 0)
    call gtk.box_pack_start(controls, add, False, False, 0)
    call ui.row(g, i18n.T("Add an App"), "", controls)
    ui.state["rows"][i18n.T("Add an App")] = S["pin_combo"]
    g = ui.group(box, i18n.T("Size"))
    call slider_row(g, i18n.T("Icon size"), "", values, "ICON_SIZE", 24, 128)
    call slider_row(g, i18n.T("Magnification"), i18n.T("How much icons grow under the pointer. All the way left turns it off."), values, "ZOOM", 100, 200)
    call slider_row(g, i18n.T("Space between icons"), "", values, "SPACING", 50, 180)
    call slider_row(g, i18n.T("Opacity"), "", values, "DOCK_OPACITY", 0, 100)
    g = ui.group(box, i18n.T("Behavior"))
    call combo_row(g, i18n.T("Position on screen"), "", values, "POSITION", [["bottom", "Bottom"], ["left", "Left"], ["right", "Right"]], "")
    call combo_row(g, i18n.T("Show the Dock"), "", values, "HIDE",
                   [["none", "Always"], ["dodge", "When no window covers it"], ["autohide", "Only at the screen edge"],
                    ["off", "Never"]], "")
    call combo_row(g, i18n.T("Dots under open apps"), "", values, "INDICATOR",
                   [["windows", "One dot per window"], ["running", "One dot per app"], ["off", "No dots"]], "")
    call combo_row(g, i18n.T("Moving icons"), i18n.T("Animation when an icon is added, removed or moved."), values, "MOVE_MS",
                   [["0", "No animation"], ["120", "Fast"], ["200", "Normal"], ["320", "Slow"]], "%s ms")
    return 0
end

function on_combo_ignore(unused, value):
    return 0
end

# ---- Okna a efekty ----------------------------------------------------------------------------------------------

function reduce_motion():
    return look.wm_conf().get("reduce_motion", "no") == "yes"
end

function fill_windows(box):
    values = model.read()
    g = ui.group(box, i18n.T("Windows"))
    call combo_row(g, i18n.T("Window buttons"), i18n.T("Automatic makes them larger on touch screens."), values, "WM_BUTTONS",
                   [["auto", "Automatic"], ["standard", "Standard"], ["large", "Large"], ["larger", "Larger"]], "")
    call combo_row(g, i18n.T("Button position"), i18n.T("Close, minimize and maximize on the left or the right of the title bar."), values,
                   "WM_BUTTON_SIDE", [["left", "Left"], ["right", "Right"]], "")
    call combo_row(g, i18n.T("Button style"), "", values, "WM_BUTTON_STYLE",
                   [["lights", "Colored circles"], ["icons", "Icons, like in Windows"]], "")
    call combo_row(g, i18n.T("Window shadows"), "", values, "window_shadow",
                   [["0", "Off"], ["50", "Subtle"], ["100", "Normal"], ["150", "Strong"], ["200", "Very strong"]], "%s %")
    g = ui.group(box, i18n.T("Animations"))
    hint = i18n.T("Off while Reduce motion is on in Accessibility.") if reduce_motion() else ""
    call combo_row(g, i18n.T("Opening and closing windows"), hint, values, "window_animations",
                   [["0", "No animation"], ["60", "Fast"], ["100", "Normal"], ["160", "Slow"]], "%s %")
    call combo_row(g, i18n.T("Switching workspaces"), hint, values, "slide_ms",
                   [["0", "No animation"], ["250", "Fast"], ["420", "Normal"], ["650", "Slow"]], "%s ms")
    g = ui.group(box, i18n.T("Glass"))
    call switch_row(g, i18n.T("Blur behind the menu bar and Dock"), i18n.T("Also behind menus, notifications and Launchpad."), values, "blur", "yes", "no")
    strength = ui.combo([[o[0], i18n.T(o[1])] for o in [["16", "Soft"], ["32", "Normal"], ["48", "Strong"], ["64", "Very strong"]]],
                        values["blur_radius"], "%s px", on_combo_value, "blur_radius")
    call gtk.widget_set_sensitive(strength, values["blur"] == "yes")
    S["blur_strength"] = strength
    call ui.row(g, i18n.T("Blur strength"), "", strength)
    return 0
end

# ---- seznam stranek ----------------------------------------------------------------------------------------------

function build_looks(host):
    S["window"] = host["window"]
    return page_shell("looks", fill_looks)
end

function build_bar(host):
    return page_shell("bar", fill_bar)
end

function build_dock(host):
    return page_shell("dock", fill_dock)
end

function build_icons(host):
    call icons.setup(host["window"], set_value, refresh)
    return page_shell("icons", icons.fill)
end

function build_windows(host):
    return page_shell("windows", fill_windows)
end

function show_looks(host):
    return show_page("looks")
end

function show_bar(host):
    return show_page("bar")
end

function show_dock(host):
    return show_page("dock")
end

function show_icons(host):
    return show_page("icons")
end

function show_windows(host):
    return show_page("windows")
end

# Testy (luxos_testctl pres okno): values = vsechny hodnoty jako JSON, preset ID, profile-save NAZEV,
# profile NAZEV, bar-move ID -1|1, pin-move POLOZKA -1|1, pin-remove POLOZKA, pin-add ID, undo
function test(command, rest):
    rest = rest.strip()
    if command == "values":
        call lsys.out("values " + json.encode(model.read()) + "\n")
    elif command == "preset":
        call on_preset(rest, 0)
    elif command == "profile-save":
        call gtk.entry_set_text(S["profile_entry"], rest)
        call on_profile_save(0, 0)
    elif command == "profile":
        call on_profile(rest, 0)
    elif command == "bar-move":
        parts = rest.split(" ")
        call on_bar_move([parts[0], Int(parts[1])], 0)
    elif command == "pin-move":
        parts = rest.split(" ")
        call on_pin_move([parts[0], Int(parts[1])], 0)
    elif command == "pin-remove":
        call on_pin_remove(rest, 0)
    elif command == "pin-add":
        call ui.combo_set_active_id(S["pin_combo"], rest)
        call on_pin_add(0, 0)
    elif command == "look-export":
        call on_profile_export(rest, 0)
    elif command == "look-import":
        call import_look(rest)
    elif command == "icon-set":
        call icons.on_set(rest, 0)
    elif command == "icon-install":
        call icons.on_install(rest, 0)
    elif command == "icon-import":
        call icons.import_file(rest)
    elif command == "undo":
        call on_undo(0, 0)
    elif command == "undo-state":
        call lsys.out("undo " + ("on" if ui.sensitive(S["undo"]) else "off") + "\n")
    else:
        return False
    end
    return True
end

function page(id, title, icon, color, keywords, build, show):
    return {"id": id, "title": title, "icon": icon, "color": color, "group": 0, "keywords": keywords, "aliases": [],
            "only": "", "exec": [], "build": build, "leave": None, "cli": None, "show": show, "test": test}
end

function all():
    return [
        page("looks", "Looks", "preferences-desktop-theme-symbolic", "#af52de", ["presets", "profiles", "theme", "style"], build_looks, show_looks),
        page("bar", "Menu Bar", "view-more-symbolic", "#32ade6", ["panel", "items", "clock", "order", "opacity"], build_bar, show_bar),
        page("dock", "Dock", "user-desktop-symbolic", "#3d7bff", ["pinned apps", "icons", "magnification", "dots"], build_dock, show_dock),
        page("icons", "Icons and Pointer", "preferences-desktop-wallpaper-symbolic", "#ff9500", ["icon theme", "cursor", "mouse", "papirus", "install"], build_icons, show_icons),
        page("windows", "Windows & Effects", "view-dual-symbolic", "#5856d6", ["shadows", "animations", "blur", "buttons"], build_windows, show_windows)
    ]
end
