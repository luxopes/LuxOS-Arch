# LuxOS - po aktualizaci z 1.0.x na 1.1: uzivatel si vybere horni listu (nova vychozi z /etc/skel, nebo jeho
# dosavadni) a spravce i ochranu systemu (/usr jen pro cteni, luxos-care). Bez volby se nic nezmeni.
#
#   luxos-upgrade-setup --auto   po prihlaseni (luxos-wayland-session, luxos-session) pred Co je noveho: jen
#                                uzivatel z 1.0.x (whats-new-seen < 1.1.0); dokud nestiskne Pokracovat, ukaze
#                                se pri kazdem prihlaseni (~/.config/luxos/upgrade-1.1: pending | done)
#   luxos-upgrade-setup          okno vzdy (testy)
#
# Nova lista: radky BAR_* v ~/.config/luxos/appearance.conf nahradi radky BAR_* z /etc/skel (vychozi pro nove
# instalace), ostatni radky zustanou; puvodni soubor se jednou ulozi jako appearance.conf.before-1.1. Ochrana
# systemu: pkexec luxos-care-helper set-protect on|off (polkit org.luxos.care.mode, jako Aktualizace softwaru),
# jen kdyz se volba lisi od soucasneho stavu.
# Testy: LUXOS_UI_TEST (luxos_settings_ui); LUXOS_SKEL_APPEARANCE, LUXOS_CARE_CONF, LUXOS_PKEXEC, LUXOS_CARE_HELPER.
load env
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_settings_ui as ui
load luxos_whats_new as wn

TARGET = "1.1.0"
CFG = glib.user_config_dir() + "/luxos"
APPEARANCE = CFG + "/appearance.conf"
BACKUP = CFG + "/appearance.conf.before-1.1"
STATE = CFG + "/upgrade-1.1"
SEEN = CFG + "/whats-new-seen"
SKEL = env.get("LUXOS_SKEL_APPEARANCE", "/etc/skel/.config/luxos/appearance.conf")
CARE_CONF = env.get("LUXOS_CARE_CONF", "/etc/luxos/care.conf")
PKEXEC = env.get("LUXOS_PKEXEC", "pkexec")
HELPER = env.get("LUXOS_CARE_HELPER", "/usr/lib/luxos/care/luxos-care-helper")
CSS = (".upgrade-title {"
        + " font-size: 22px;"
        + " font-weight: 700;"
    + " }\n"
    + ".upgrade-error {"
        + " color: #c2410c;"
    + " }\n")

S = {"window": 0, "bar_new": True, "admin": False, "protect_now": False, "protect": False, "busy": False,
     "continue": 0, "error": 0, "dark": False}

# Uzivatel z 1.0.x, ktery jeste nevybral (live ISO a nove ucty nikdy: Prohlidka jim oznaci 1.1 jako videnou)
function needed():
    if exists("/run/archiso"):
        return False
    end
    mark = glib.read_text(STATE).strip()
    if mark == "done":
        return False
    end
    if mark == "pending":
        return True
    end
    seen = wn.read_seen(SEEN)
    if seen == "" or wn.compare(seen, TARGET) >= 0:
        return False
    end
    # Co je noveho hned potom oznaci 1.1 jako videnou: volba musi prezit i zavreni okna bez Pokracovat
    call glib.mkdir_p(CFG)
    call glib.write_atomic(STATE, "pending\n")
    return True
end

# ---- horni lista ----

function skel_bar_lines():
    return [line.strip() for line in glib.read_text(SKEL).split("\n") if line.strip().startswith("BAR_")]
end

function apply_new_bar():
    new = skel_bar_lines()
    # bez vychozich hodnot (chybi /etc/skel) se nic nemaze
    if new == []:
        return False
    end
    old = glib.read_text(APPEARANCE)
    call glib.mkdir_p(CFG)
    if exists(APPEARANCE) and not exists(BACKUP):
        call glib.write_atomic(BACKUP, old)
    end
    lines = [line for line in old.split("\n") if line.strip() != "" and not line.strip().startswith("BAR_")]
    # lista, Dock a luxos-backdrop soubor sleduji: nahradit najednou (jako luxos-appearance set_pref)
    return glib.write_atomic(APPEARANCE, "\n".join(lines + new) + "\n")
end

# ---- ochrana systemu ----

function protect_on():
    return ui.read_kv(CARE_CONF).get("PROTECT", "").strip().replace("\"", "") == "yes"
end

function is_admin():
    return "wheel" in ui.run(["id", "-Gn"]).split(" ")
end

# ---- okno ----

function finish():
    call glib.write_atomic(STATE, "done\n")
    call gtk.main_quit()
    return 0
end

function set_busy(on):
    S["busy"] = on
    call gtk.widget_set_sensitive(S["continue"], not on)
    return 0
end

function on_protect_done(bound, pid, status):
    call set_busy(False)
    if status == 0:
        return finish()
    end
    # zruseni hesla nebo chyba: okno zustane, volba jde zmenit nebo zopakovat
    call gtk.widget_show(S["error"])
    return 0
end

function on_continue(button):
    if S["busy"]:
        return 0
    end
    if S["bar_new"]:
        call apply_new_bar()
    end
    if S["admin"] and S["protect"] != S["protect_now"]:
        call gtk.widget_hide(S["error"])
        call set_busy(True)
        argv = [PKEXEC, HELPER, "set-protect", "on" if S["protect"] else "off"]
        if glib.spawn_watched_data(argv, on_protect_done, 0) == 0:
            call set_busy(False)
            call gtk.widget_show(S["error"])
        end
        return 0
    end
    return finish()
end

function on_bar(unused, on):
    S["bar_new"] = on
    return 0
end

function on_protect(unused, on):
    S["protect"] = on
    return 0
end

# Zavreni krizkem = pozdeji: nic dalsiho se nezmeni a okno se ukaze pri dalsim prihlaseni
function on_destroy(window):
    call gtk.main_quit()
    return 0
end

function build():
    w = ui.window(i18n.T("Welcome to LuxOS 1.1"), "luxos-app", 600, 0, 480, 0)
    S["window"] = w
    call gtk.window_set_wmclass(w, "luxos-upgrade-setup", "luxos-upgrade-setup")
    call gtk.window_set_position(w, gtk.WIN_POS_CENTER)
    call gtk.connect(w, "destroy", on_destroy)
    # pozadi .content na cele okno, okraje uvnitr (jinak by kolem obsahu byl ramecek jine barvy)
    outer = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.widget_add_class(outer, "content")
    page = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.widget_set_margins(page, 24, 24, 20, 24)
    call gtk.box_pack_start(outer, page, True, True, 0)

    head = gtk.box_new(gtk.HORIZONTAL, 16)
    logo = gtk.image_new_from_icon_name("luxos-app", gtk.ICON_DIALOG)
    call gtk.image_set_pixel_size(logo, 64)
    call gtk.widget_set_valign(logo, gtk.ALIGN_START)
    call gtk.box_pack_start(head, logo, False, False, 0)
    texts = gtk.box_new(gtk.VERTICAL, 6)
    call gtk.box_pack_start(texts, ui.label(i18n.T("Welcome to LuxOS 1.1"), "upgrade-title"), False, False, 0)
    intro = ui.label(i18n.T("Choose what should change after the update. You can change the menu bar later in Settings and system protection in Software Update."), "hint")
    call gtk.label_set_max_width_chars(intro, 52)
    call gtk.box_pack_start(texts, intro, False, False, 0)
    call gtk.box_pack_start(head, texts, True, True, 0)
    call gtk.box_pack_start(page, head, False, False, 0)

    ui.state["hint_class"] = "hint"
    ui.state["hint_chars"] = 46
    g = ui.group(page, i18n.T("Menu Bar"))
    call ui.row(g, i18n.T("New menu bar"),
                i18n.T("No background, white text and the clock in the middle with seconds. Off: your menu bar stays exactly as it was."),
                ui.switch(S["bar_new"], on_bar, 0))

    if S["admin"]:
        g = ui.group(page, i18n.T("System protection"))
        call ui.row(g, i18n.T("Protect system files (read-only system)"),
                    i18n.T("Recommended. Apps and updates cannot damage the system. Turn off only if you change system files by hand; you can switch it later with luxos-care protect."),
                    ui.switch(S["protect"], on_protect, 0))
        S["error"] = ui.label(i18n.T("System protection was not changed."), "upgrade-error")
        call gtk.widget_set_margins(S["error"], 4, 4, 10, 0)
        call gtk.widget_set_no_show_all(S["error"], True)
        call gtk.box_pack_start(page, S["error"], False, False, 0)
    end

    buttons = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_set_margins(buttons, 0, 0, 24, 0)
    S["continue"] = gtk.button_new(i18n.T("Continue"))
    call gtk.widget_add_class(S["continue"], "suggested-action")
    call gtk.connect(S["continue"], "clicked", on_continue)
    call gtk.box_pack_end(buttons, S["continue"], False, False, 0)
    call gtk.box_pack_start(page, buttons, False, False, 0)

    call gtk.container_add(w, outer)
    return w
end

function main():
    if "--auto" in args and not needed():
        return 0
    end
    call glib.set_prgname("luxos-upgrade-setup")
    call gtk.init()
    S["dark"] = ui.dark_mode()
    call gtk.css_load(ui.css(S["dark"]) + CSS)
    S["admin"] = is_admin()
    S["protect_now"] = protect_on()
    S["protect"] = S["protect_now"]
    call build()
    call gtk.widget_show_all(S["window"])
    call gtk.widget_grab_focus(S["continue"])
    call gtk.main()
    return 0
end

call exit(main())
