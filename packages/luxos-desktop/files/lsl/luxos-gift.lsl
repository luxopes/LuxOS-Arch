# The Christmas gift from LuxOS: a box that opens with light and confetti; inside are wallpapers, ringtones and LuxAI credits.
#
#   luxos-gift          the window
#   luxos-gift --claim  adds the LuxAI credits to the signed-in account: 0 = added, 1 = failed, 2 = not signed in
#   luxos-gift --auto   from luxos-gift.timer and after signing in: only at Christmas and only until it is opened
load env, json, time
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_settings_ui as ui
load luxos_feedback as feedback
load luxos_gift as gift
load luxos_gift_draw as draw

CSS = (".gift-title { color: white; font-size: 26px; font-weight: 800; }\n"
    + ".gift-text { color: white; font-size: 14px; }\n"
    + ".gift-open { border-radius: 999px; padding: 8px 32px; font-weight: 700; }\n"
    + ".gift-card { border-radius: 12px; padding: 6px; }\n"
    + ".gift-card.current { box-shadow: 0 0 0 3px #ffd161; }\n")
FRAME_MS = 33
STEP = 0.033
OPENING_SECONDS = 1.6
# the snow stops, so a forgotten window does not keep the computer busy
SNOW_SECONDS = 60.0

S = {"time": 0.0, "opened_at": -1.0, "scene": 0, "confetti_area": 0, "pages": 0, "snow": [], "confetti": [], "cards": {},
     "player": 0, "playing": "", "sounds": {}, "credits_note": 0, "credits_button": 0}

# ---- animation --------------------------------------------------------------------------------------------------

function animations():
    return gtk.object_get_bool(gtk.settings_get_default(), "gtk-enable-animations")
end

function opening():
    if S["opened_at"] < 0.0:
        return 0.0
    end
    return min(1.0, (S["time"] - S["opened_at"]) / OPENING_SECONDS)
end

function on_frame(unused):
    S["time"] = S["time"] + STEP
    call draw.move_snow(S["snow"], STEP)
    S["confetti"] = draw.move_confetti(S["confetti"], STEP)
    if opening() >= 1.0 and gtk.stack_get_visible_child_name(S["pages"]) == "box":
        call show_presents()
    end
    if S["time"] > SNOW_SECONDS and opening() in [0.0, 1.0]:
        S["snow"] = []
    end
    call gtk.widget_queue_draw(S["scene"])
    call gtk.widget_queue_draw(S["confetti_area"])
    return len(S["snow"]) > 0 or len(S["confetti"]) > 0 or opening() > 0.0 and opening() < 1.0
end

function start_animation():
    return glib.timeout_add_data(FRAME_MS, on_frame, 0)
end

function on_draw_scene(unused, cr, area):
    call draw.scale_to(cr, Float(gtk.widget_get_allocated_width(area)), Float(gtk.widget_get_allocated_height(area)))
    call draw.draw_sky(cr)
    if gtk.stack_get_visible_child_name(S["pages"]) == "box":
        call draw.draw_box(cr, S["time"], opening())
    end
    call draw.draw_snow(cr, S["snow"])
    return False
end

function on_draw_confetti(unused, cr, area):
    call draw.scale_to(cr, Float(gtk.widget_get_allocated_width(area)), Float(gtk.widget_get_allocated_height(area)))
    call draw.draw_confetti(cr, S["confetti"])
    return False
end

# ---- sounds -----------------------------------------------------------------------------------------------------

function stop_sound():
    if S["player"] != 0:
        call glib.kill(S["player"], 15)
    end
    S["player"] = 0
    return show_playing("")
end

function show_playing(path):
    S["playing"] = path
    for key in S["sounds"].keys():
        icon = "media-playback-stop-symbolic" if key == path else "media-playback-start-symbolic"
        call gtk.button_set_image(S["sounds"][key], gtk.image_new_from_icon_name(icon, gtk.ICON_MENU))
    end
    return 0
end

function on_sound_done(unused, pid, status):
    if pid == S["player"]:
        S["player"] = 0
        call show_playing("")
    end
    return 0
end

function play(path):
    call stop_sound()
    S["player"] = glib.spawn_watched_data(["paplay", path], on_sound_done, 0)
    if S["player"] != 0:
        call show_playing(path)
    end
    return 0
end

function on_play(path, button):
    if S["playing"] == path:
        return stop_sound()
    end
    return play(path)
end

# ---- the box ----------------------------------------------------------------------------------------------------

function on_open(button):
    if S["opened_at"] >= 0.0:
        return 0
    end
    call ui.touch(gift.OPENED)
    call gtk.widget_set_sensitive(button, False)
    sounds = gift.sounds()
    if len(sounds) > 0:
        call play(sounds[0][2])
    end
    S["opened_at"] = S["time"]
    if not animations():
        return show_presents()
    end
    running = len(S["snow"]) > 0
    S["confetti"] = draw.burst(150)
    if not running:
        call start_animation()
    end
    return 0
end

function show_presents():
    call gtk.stack_set_visible_child_name(S["pages"], "presents")
    return gtk.widget_queue_draw(S["scene"])
end

function title(text):
    label = gtk.label_new(text)
    call gtk.widget_add_class(label, "gift-title")
    return label
end

function note(text):
    label = gtk.label_new(text)
    call gtk.label_set_line_wrap(label, True)
    call gtk.label_set_justify(label, 2)
    call gtk.widget_add_class(label, "gift-text")
    return label
end

function build_box():
    page = gtk.box_new(gtk.VERTICAL, 8)
    call gtk.widget_set_margins(page, 24, 24, 32, 32)
    call gtk.box_pack_start(page, title(i18n.T("Merry Christmas!")), False, False, 0)
    call gtk.box_pack_start(page, note(i18n.T("LuxOS has a gift for you.")), False, False, 0)
    button = gtk.button_new(i18n.T("Open the Gift"))
    call gtk.widget_add_class(button, "suggested-action")
    call gtk.widget_add_class(button, "gift-open")
    call gtk.widget_set_halign(button, gtk.ALIGN_CENTER)
    call gtk.connect(button, "clicked", on_open)
    call gtk.box_pack_end(page, button, False, False, 0)
    return page
end

# ---- the presents -----------------------------------------------------------------------------------------------

function on_wallpaper(path, button):
    for key in S["cards"].keys():
        call gtk.widget_set_class(S["cards"][key], "current", key == path)
    end
    return ui.launch(["luxos-appearance", "wallpaper", path])
end

function wallpaper_card(path, name):
    card = gtk.button_new_empty()
    call gtk.widget_add_class(card, "gift-card")
    box = gtk.box_new(gtk.VERTICAL, 6)
    picture = gtk.pixbuf_new_from_file_at_scale(path, 150, 94, False)
    if picture != 0:
        call gtk.box_pack_start(box, gtk.image_new_from_pixbuf(picture), False, False, 0)
        call glib.object_unref(picture)
    end
    call gtk.box_pack_start(box, gtk.label_new(name), False, False, 0)
    call gtk.container_add(card, box)
    call glib.connect_data(card, "clicked", 0, on_wallpaper, path)
    S["cards"][path] = card
    return card
end

function sound_button(name, path):
    button = gtk.button_new(name)
    call gtk.button_set_always_show_image(button, True)
    call glib.connect_data(button, "clicked", 0, on_play, path)
    S["sounds"][path] = button
    return button
end

# Four in a row. A GtkFlowBox asks for the height of a single column, which does not fit into the window.
function add_rows(page, widgets):
    for start in range(0, len(widgets), 4):
        row = gtk.box_new(gtk.HORIZONTAL, 10)
        call gtk.widget_set_halign(row, gtk.ALIGN_CENTER)
        for widget in widgets[start:start + 4]:
            call gtk.box_pack_start(row, widget, False, False, 0)
        end
        call gtk.box_pack_start(page, row, False, False, 0)
    end
    return 0
end

# ---- LuxAI credits ----------------------------------------------------------------------------------------------

# Its own process, so the window does not freeze while the server answers
function start_claim(may_sign_in):
    call gtk.widget_set_sensitive(S["credits_button"], False)
    return glib.spawn_watched_data([glib.readlink("/proc/self/exe"), "--claim"], on_claimed, may_sign_in)
end

function on_claimed(may_sign_in, pid, status):
    # wait status: the exit code is in the upper byte
    code = status // 256
    if code == 2 and may_sign_in:
        return glib.spawn_watched_data(["luxos-account", "login"], on_signed_in, 0)
    end
    if code == 0 and status == 0:
        return gtk.label_set_text(S["credits_note"], i18n.T("The credits are in your LuxAI account."))
    end
    call gtk.label_set_text(S["credits_note"], i18n.T("The credits could not be added. Please try again later."))
    return gtk.widget_set_sensitive(S["credits_button"], True)
end

function on_signed_in(unused, pid, status):
    if status == 0:
        return start_claim(False)
    end
    return gtk.widget_set_sensitive(S["credits_button"], True)
end

function on_credits(button):
    return start_claim(True)
end

function build_credits(page):
    S["credits_note"] = note(i18n.T("20,000 bonus credits for LuxAI. They are used after your monthly credits and last until the end of 2027."))
    S["credits_button"] = gtk.button_new(i18n.T("Get the Credits"))
    call gtk.widget_set_halign(S["credits_button"], gtk.ALIGN_CENTER)
    call gtk.connect(S["credits_button"], "clicked", on_credits)
    call gtk.box_pack_start(page, S["credits_note"], False, False, 0)
    return gtk.box_pack_start(page, S["credits_button"], False, False, 0)
end

function claim():
    account = feedback.load_account()
    if account == None:
        return 2
    end
    reply = feedback.request({}, account["sessionToken"], feedback.default_origin(), "/api/gift/christmas-2026")
    if reply.get("status", 200) == 401:
        return 2
    end
    return 0 if "data" in reply.keys() else 1
end

# ---- the last page ----------------------------------------------------------------------------------------------

function on_clock(button):
    return glib.spawn_app(["luxos-clock-app"])
end

function on_done(window, button):
    return gtk.widget_destroy(window)
end

function build_presents(window):
    page = gtk.box_new(gtk.VERTICAL, 14)
    call gtk.widget_set_margins(page, 24, 24, 28, 24)
    call gtk.box_pack_start(page, title(i18n.T("Your presents")), False, False, 0)
    call gtk.box_pack_start(page, note(i18n.T("Animated winter wallpapers. Click one to use it. You can find them later in Settings › Desktop & Dock.")), False, False, 0)
    call add_rows(page, [wallpaper_card(item[0], item[1]) for item in gift.wallpapers() if exists(item[0])])
    buttons = gtk.box_new(gtk.HORIZONTAL, 10)
    call gtk.widget_set_halign(buttons, gtk.ALIGN_CENTER)
    sounds = gift.sounds()
    if len(sounds) > 0:
        call build_sounds(page, sounds)
        clock = gtk.button_new(i18n.T("Open Clock"))
        call gtk.connect(clock, "clicked", on_clock)
        call gtk.box_pack_start(buttons, clock, False, False, 0)
    end
    call build_credits(page)
    done = gtk.button_new(i18n.T("Done"))
    call gtk.widget_add_class(done, "suggested-action")
    call glib.connect_data(done, "clicked", 0, on_done, window)
    call gtk.box_pack_start(buttons, done, False, False, 0)
    call gtk.box_pack_end(page, buttons, False, False, 0)
    return page
end

function build_sounds(page, sounds):
    call gtk.box_pack_start(page, note(i18n.T("New ringtones for alarms and timers in Clock. Click one to listen.")), False, False, 0)
    call add_rows(page, [sound_button(item[1], item[2]) for item in sounds])
    return show_playing("")
end

# ---- window -----------------------------------------------------------------------------------------------------

function drawing(handler):
    area = gtk.drawing_area_new()
    # without its own window the area does not catch clicks meant for the buttons under it
    call gtk.widget_set_has_window(area, False)
    call glib.connect_data(area, "draw", 1, handler, 0)
    return area
end

function on_destroy(window):
    call stop_sound()
    call gtk.main_quit()
    return 0
end

function show():
    call glib.set_prgname("luxos-gift")
    call gtk.init()
    call gtk.css_load(CSS)
    window = ui.window(i18n.T("A Gift from LuxOS"), "luxos-gift", 760, 560, 0, 0)
    call gtk.window_set_wmclass(window, "luxos-gift", "luxos-gift")
    # GTK_WIN_POS_CENTER = 1
    call gtk.window_set_position(window, 1)
    call gtk.connect(window, "destroy", on_destroy)
    S["scene"] = drawing(on_draw_scene)
    S["confetti_area"] = drawing(on_draw_confetti)
    S["pages"] = gtk.stack_new(True)
    call gtk.stack_set_transition_duration(S["pages"], 500)
    call gtk.stack_add_named(S["pages"], build_box(), "box")
    call gtk.stack_add_named(S["pages"], build_presents(window), "presents")
    layers = gtk.overlay_new()
    call gtk.container_add(layers, S["scene"])
    call gtk.overlay_add_overlay(layers, S["pages"])
    call gtk.overlay_add_overlay(layers, S["confetti_area"])
    call gtk.overlay_set_pass_through(layers, S["confetti_area"])
    call gtk.container_add(window, layers)
    if animations():
        S["snow"] = draw.snowfall(90)
        call start_animation()
    end
    call gtk.widget_show_all(window)
    call gtk.main()
    return 0
end

# Films, games and presentations are not interrupted
function fullscreen_window():
    reply = ui.run(["luxwm-msg", "list-windows"])
    windows = []
    safe:
        windows = json.decode(reply)["windows"]
    end
    return len([w for w in windows if w["fullscreen"] and w["focused"]]) > 0
end

function main():
    if "--claim" in args:
        return claim()
    end
    if "--auto" in args:
        if exists("/run/archiso") or not gift.waiting():
            return 0
        end
        while fullscreen_window():
            call time.sleep(30)
        end
    end
    return show()
end

exit(main())
