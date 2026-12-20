# LuxOS - Uvitani: po prvnim prihlaseni (po Prohlidce) a na live ISO. Logo, zakladni zkratky a tlacitka Tmavy rezim,
# Obchod, Aktualizovat, Prihlasit se k LuxAI, Prohlidka, Zkratky a Zavrit (na live ISO Nainstalovat LuxOS). Drive
# yad (bash): sedm tlacitek v jedne rade roztahlo okno na Waylandu pres 1260 px; tady dve rady jako v okne
# O tomto pocitaci. Po zavreni ~/.config/luxos/welcome-done (relace ho pak znovu neotevre).
# Na pomalejsim pocitaci (Wayland, 1.1) navic doporuci vzhled Vykon ze Studia: bez rozmazani a animaci.
# Testy: LUXOS_UI_TEST (luxos_settings_ui), LUXOS_WELCOME_LIVE=1 jako na live ISO, LUXOS_WELCOME_CPUINFO
# a LUXOS_WELCOME_MEMINFO misto /proc/cpuinfo a /proc/meminfo.
load env
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_settings_ui as ui
load luxos_studio_model as studio

CSS = (".welcome-title {"
        + " font-size: 24px;"
        + " font-weight: 700;"
    + " }\n"
    + ".welcome-dim {"
        + " opacity: 0.7;"
    + " }\n"
    + ".welcome-warn {"
        + " color: #c2410c;"
    + " }\n")
COLUMNS = 4

cfg = glib.user_config_dir() + "/luxos"
state = {"window": 0, "dark": False, "theme": 0, "luxai": 0, "saver": 0}

# Pomaly pocitac: malo pameti, nejvys dve vlakna procesoru nebo usporny procesor (Celeron, Atom, Pentium
# Silver, AMD A4/A6/E, Athlon Silver/Gold) s nejvys ctyrmi vlakny. Na takovem pocitaci rozmazani a animace
# luxwm berou grafice i procesoru citelne vykonu.
SLOW_MEMORY_KB = 3670016
LOW_POWER = ["celeron", "atom", "pentium(r) silver", "pentium silver", "pentium(r) cpu n", "amd a4", "amd a6",
             "amd e1", "amd e2", "athlon silver", "athlon gold", "athlon(tm) silver", "athlon(tm) gold"]

function file_or(variable, path):
    other = env.get(variable, "")
    return glib.read_text(other if other != "" else path)
end

function digits(text):
    for c in text:
        if not (c in "0123456789"):
            return False
        end
    end
    return text != ""
end

# "Intel N4020" ve tvaru z /proc/cpuinfo bez znacek (R), (TM) a "CPU @ ..."
function cpu_name(model):
    name = model.replace("(R)", "").replace("(TM)", "").replace("(tm)", "").replace("(r)", "")
    at = name.find(" @ ")
    if at > 0:
        name = name[:at]
    end
    name = name.replace(" CPU", "").replace(" Processor", "")
    while "  " in name:
        name = name.replace("  ", " ")
    end
    return name.strip()
end

# Popis slabeho pocitace ("Intel Celeron N4020, 2 threads, 4 GB RAM") nebo "" (pocitac je dost rychly)
function slow_machine():
    model = ""
    threads = 0
    for line in file_or("LUXOS_WELCOME_CPUINFO", "/proc/cpuinfo").split(chr(10)):
        if line.startswith("processor"):
            threads += 1
        elif line.startswith("model name") and model == "":
            model = line[line.find(":") + 1:].strip()
        end
    end
    memory = 0
    for line in file_or("LUXOS_WELCOME_MEMINFO", "/proc/meminfo").split(chr(10)):
        if line.startswith("MemTotal:"):
            safe:
                memory = Int(line[9:].strip().split(" ")[0])
            end
        end
    end
    if threads == 0 or memory == 0:
        return ""
    end
    lower = model.lower()
    low_power = False
    for word in LOW_POWER:
        if word in lower:
            low_power = True
        end
    end
    # Intel N100, N4020, N5000 ... (Pentium/Celeron bez nazvu v novejsich procesorech)
    for token in lower.replace("-", " ").split(" "):
        if len(token) >= 4 and len(token) <= 5 and token.startswith("n") and digits(token[1:]):
            low_power = True
        end
    end
    if not (memory < SLOW_MEMORY_KB or threads <= 2 or (low_power and threads <= 4)):
        return ""
    end
    # GB nahoru: MemTotal je o rezervu firmwaru a jadra mensi nez osazena pamet (4 GB = asi 3,7 GiB)
    size = String(max(1, (memory + 1048575) // 1048576))
    return i18n.TF("%s, %s threads, %s GB RAM", [cpu_name(model) if model != "" else i18n.T("processor"), String(threads), size])
end

# Doporuceni plati jen na Waylandu (vzhled Studia ridi luxwm, lista a Dock z 1.1) a jen kdyz jeste neni zapnuty
function recommend_saver():
    if not ui.wayland():
        return ""
    end
    saver = studio.preset("saver")
    if saver == None or studio.matches(studio.read(), saver):
        return ""
    end
    return slow_machine()
end

function on_saver(button):
    saver = studio.preset("saver")
    now = studio.read()
    if studio.write(studio.changes(now, studio.preset_values(saver, now))):
        call gtk.button_set_label(button, i18n.T("Performance Look Is On"))
        call gtk.widget_set_sensitive(button, False)
    end
    return 0
end

function live():
    return exists("/run/archiso") or env.get("LUXOS_WELCOME_LIVE", "") == "1"
end

function signed_in():
    return glib.read_text(glib.user_config_dir() + "/luxai/account.json").strip() != ""
end

function theme_text():
    return i18n.T("Light Mode") if state["dark"] else i18n.T("Dark Mode")
end

function finish():
    call ui.touch(cfg + "/welcome-done")
    call gtk.main_quit()
    return 0
end

function install_failed(button):
    call gtk.widget_set_sensitive(button, True)
    dialog = gtk.message_dialog_new(state["window"], gtk.MESSAGE_WARNING, gtk.BUTTONS_OK,
                                    i18n.TF("Could not start: %s", [i18n.T("Install LuxOS")]))
    call gtk.dialog_run(dialog)
    call gtk.widget_destroy(dialog)
    return 0
end

function install_started(button, pid, status):
    if status != 0:
        return install_failed(button)
    end
    return finish()
end

# Po skončení luxos-first-run systemd ukončí i dosud nepřesunuté potomky. Instalátor proto spouští
# přímo uživatelský správce a Uvítání se zavře až po úspěšném exec v jeho vlastní službě.
function on_install(button):
    if glib.getenv("INVOCATION_ID") == "":
        if glib.spawn_quiet(["luxos-install-gui"]) != 0:
            return finish()
        end
        return install_failed(button)
    end
    call gtk.widget_set_sensitive(button, False)
    unit = "app-luxos-installer-" + String(glib.getpid())
    pid = glib.spawn_watched_data(["systemd-run", "--user", "--quiet", "--collect", "--unit=" + unit,
                                   "--property=Type=exec", "--property=PartOf=graphical-session.target",
                                   "--", "luxos-install-gui"], install_started, button)
    if pid == 0:
        return install_failed(button)
    end
    return 0
end

function on_theme(button):
    state["dark"] = not state["dark"]
    call ui.launch(["luxos-appearance", "toggle"])
    call gtk.button_set_label(button, theme_text())
    return 0
end

function on_store(button):
    call glib.spawn_app(["luxos-store"])
    return 0
end

function on_update(button):
    call glib.spawn_app(["luxos-update"])
    return 0
end

function on_luxai(button):
    call glib.spawn_app(["luxos-account", "login"])
    return 0
end

function on_tour(button):
    call glib.spawn_app(["luxos-tour"])
    return 0
end

function on_shortcuts(button):
    call glib.spawn_app(["luxos-shortcuts"])
    return 0
end

function on_close(button):
    return finish()
end

# Zavreni okna (i krizkem): stejne jako Zavrit
function on_destroy(window):
    return finish()
end

# Prihlaseni k LuxAI bezi v jinem okne: po navratu tlacitko zmizi
function on_focus(event, window):
    if state["luxai"] != 0 and signed_in():
        call gtk.widget_hide(state["luxai"])
    end
    return False
end

function button(text, icon, handler):
    b = gtk.button_new(text)
    image = gtk.image_new_from_icon_name(icon, gtk.ICON_MENU)
    # ikony aplikaci jen ve velkych PNG by GTK nezmensilo
    call gtk.image_set_pixel_size(image, 16)
    call gtk.button_set_image(b, image)
    call gtk.button_set_always_show_image(b, True)
    call gtk.connect(b, "clicked", handler)
    return b
end

function shortcut_lines():
    rows = [["Super + Space", i18n.T("Search: apps, files and windows")],
            ["Super, Super + A", i18n.T("Launchpad: all applications")],
            ["Super + Q", i18n.T("close window")],
            ["Super + Shift + 4", i18n.T("screenshot of a region")],
            ["lux", i18n.T("install and update software from Terminal")]]
    return "\n".join(["<b>" + glib.markup_escape(r[0]) + "</b>  ·  " + glib.markup_escape(r[1]) for r in rows])
end

function welcome():
    call glib.set_prgname("luxos-welcome")
    call gtk.init()
    call gtk.css_load(CSS)
    state["dark"] = ui.run(["luxos-appearance", "status"]) == "dark"
    window = gtk.window_new(i18n.T("Welcome to LuxOS"))
    state["window"] = window
    call gtk.window_set_wmclass(window, "luxos-welcome", "luxos-welcome")
    call gtk.window_set_icon_list(window, "luxos-app")
    call gtk.window_set_resizable(window, False)
    call gtk.window_set_position(window, gtk.WIN_POS_CENTER)

    page = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.widget_set_margins(page, 24, 24, 24, 24)
    head = gtk.box_new(gtk.HORIZONTAL, 22)
    logo = gtk.image_new_from_icon_name("luxos-app", gtk.ICON_DIALOG)
    call gtk.image_set_pixel_size(logo, 112)
    call gtk.widget_set_valign(logo, gtk.ALIGN_START)
    call gtk.box_pack_start(head, logo, False, False, 0)
    texts = gtk.box_new(gtk.VERTICAL, 10)
    call gtk.box_pack_start(texts, ui.label(i18n.T("Welcome to LuxOS"), "welcome-title"), False, False, 0)
    call gtk.box_pack_start(texts, ui.label(i18n.T("Fast, light and beautifully simple."), "welcome-dim"), False, False, 0)
    keys = ui.label("", "")
    call gtk.label_set_markup(keys, shortcut_lines())
    call gtk.label_set_line_wrap(keys, False)
    call gtk.box_pack_start(texts, keys, False, False, 4)
    # zive ISO s NVIDIA RTX 20xx+ na nouveau: aplikace kresli procesorem (/etc/X11/xinit/xinitrc.d/56-luxos-live-gpu.sh)
    if live() and env.get("LUXOS_SOFTWARE_GL", "") == "1":
        warn = ui.label(i18n.T("Your NVIDIA graphics card runs without acceleration in the live session, so games and 3D are slow. After you install LuxOS, the Drivers app installs the NVIDIA driver."), "welcome-warn")
        call gtk.label_set_line_wrap(warn, True)
        call gtk.label_set_max_width_chars(warn, 52)
        call gtk.label_set_xalign(warn, 0.0)
        call gtk.box_pack_start(texts, warn, False, False, 4)
    end
    machine = recommend_saver()
    if machine != "":
        hint = ui.label(i18n.TF("This computer is on the slower side (%s). The Performance look turns off blur and animations, so the desktop reacts faster and the battery lasts longer. You can change it any time in LuxOS Studio.", [machine]), "welcome-dim")
        call gtk.label_set_line_wrap(hint, True)
        call gtk.label_set_max_width_chars(hint, 52)
        call gtk.label_set_xalign(hint, 0.0)
        call gtk.box_pack_start(texts, hint, False, False, 4)
    end
    call gtk.box_pack_start(head, texts, True, True, 0)
    call gtk.box_pack_start(page, head, False, False, 0)

    buttons = []
    if live():
        buttons.append(button(i18n.T("Install LuxOS"), "luxos-installer", on_install))
    end
    if machine != "":
        state["saver"] = button(i18n.T("Use Performance Look"), "speedometer", on_saver)
        buttons.append(state["saver"])
    end
    state["theme"] = button(theme_text(), "preferences-desktop-theme", on_theme)
    buttons.append(state["theme"])
    if not live():
        buttons.append(button(i18n.T("LuxOS Store"), "luxos-store", on_store))
        buttons.append(button(i18n.T("Update"), "system-software-update", on_update))
        if not signed_in():
            state["luxai"] = button(i18n.T("Sign in to LuxAI"), "luxos-app", on_luxai)
            buttons.append(state["luxai"])
        end
    end
    buttons.append(button(i18n.T("LuxOS Tour"), "luxos-tour", on_tour))
    buttons.append(button(i18n.T("Shortcuts"), "shortcuts", on_shortcuts))
    close = button(i18n.T("Close"), "window-close", on_close)
    buttons.append(close)
    # tlacitka v mrizce po ctyrech (stejne siroka), okno tak zustane kolem 660 px jako v X11
    grid = gtk.grid_new()
    call gtk.grid_set_column_homogeneous(grid, True)
    call gtk.grid_set_column_spacing(grid, 8)
    call gtk.grid_set_row_spacing(grid, 8)
    call gtk.widget_set_margins(grid, 0, 0, 22, 0)
    for i in range(len(buttons)):
        call gtk.grid_attach(grid, buttons[i], i % COLUMNS, i // COLUMNS, 1, 1)
    end
    call gtk.box_pack_start(page, grid, False, False, 0)

    call gtk.container_add(window, page)
    call gtk.connect(window, "destroy", on_destroy)
    call gtk.connect(window, "focus-in-event", on_focus)
    call ui.attach_test(window)
    call gtk.widget_show_all(window)
    call gtk.widget_grab_focus(close)
    call gtk.main()
    return 0
end

call exit(welcome())
