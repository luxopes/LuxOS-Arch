# LuxOS Studio > Icons and Pointer: installed icon sets with a preview, more sets from the repositories (installed
# by the helper of LuxOS Store) and sets from a downloaded archive (luxos-icon-import).
load env
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_look as look
load luxos_icon_sets as sets
load luxos_settings_ui as ui

# [package, name, download size, folder in /usr/share/icons]
CATALOG = [["papirus-icon-theme", "Papirus", "23 MB", "Papirus"],
    ["breeze-icons", "Breeze", "8 MB", "breeze"],
    ["tela-circle-icon-theme-blue", "Tela Circle", "4 MB", "Tela-circle-blue"]]
POINTER_CATALOG = [["capitaine-cursors", "Capitaine", "2 MB", "capitaine-cursors"],
    ["vimix-cursors", "Vimix", "1 MB", "Vimix-cursors"]]
PREVIEW = ["system-file-manager", "firefox", "utilities-terminal", "preferences-system", "folder", "user-trash"]
PREVIEW_SIZE = 32
ARCHIVES = ["*.zip", "*.tar", "*.tar.gz", "*.tgz", "*.tar.xz", "*.tar.zst", "*.tar.bz2"]
STORE_HELPER = "/usr/lib/luxos/luxos-store-helper"

S = {"window": 0, "set_value": 0, "refresh": 0, "busy": "", "message": ""}

function setup(window, set_value, refresh):
    call S.update({"window": window, "set_value": set_value, "refresh": refresh})
    return 0
end

function rebuild(message):
    S["message"] = message
    return S["refresh"]("icons")
end

# ---- installed sets ---------------------------------------------------------------------------------------------

function icon_theme(name):
    unsafe:
        theme = __lsl_qbe_call0(__lsl_symbol("gtk_icon_theme_new"))
        call __lsl_qbe_call2(__lsl_symbol("gtk_icon_theme_set_custom_theme"), theme, glib.cstr(name))
        return theme
    end
end

function theme_image(theme, icon):
    unsafe:
        # 16 = GTK_ICON_LOOKUP_FORCE_SIZE
        pixbuf = __lsl_qbe_call5(__lsl_symbol("gtk_icon_theme_load_icon"), glib.ptr(theme), glib.cstr(icon), PREVIEW_SIZE, 16, 0)
    end
    if pixbuf == 0:
        return gtk.image_new()
    end
    image = gtk.image_new_from_pixbuf(pixbuf)
    call glib.object_unref(pixbuf)
    return image
end

function preview(id):
    theme = icon_theme(sets.theme_name(id))
    rows = gtk.box_new(gtk.VERTICAL, 8)
    for start in [0, 3]:
        line = gtk.box_new(gtk.HORIZONTAL, 8)
        for icon in PREVIEW[start:start + 3]:
            image = theme_image(theme, icon)
            call gtk.widget_set_size_request(image, PREVIEW_SIZE, PREVIEW_SIZE)
            call gtk.box_pack_start(line, image, False, False, 0)
        end
        call gtk.box_pack_start(rows, line, False, False, 0)
    end
    call glib.object_unref(theme)
    call gtk.widget_set_margins(rows, 12, 12, 8, 4)
    call gtk.widget_set_halign(rows, gtk.ALIGN_CENTER)
    return rows
end

function on_set(id, button):
    call S["set_value"]("ICONS", id)
    return rebuild("")
end

function set_card(id, name, selected):
    card = gtk.button_new_empty()
    call gtk.widget_add_class(card, "mode")
    inner = gtk.box_new(gtk.VERTICAL, 6)
    call gtk.box_pack_start(inner, preview(id), False, False, 0)
    call gtk.box_pack_start(inner, gtk.label_new(name), False, False, 0)
    call gtk.container_add(card, inner)
    call gtk.widget_set_class(card, "current", selected)
    call glib.connect_data(card, "clicked", 0, on_set, id)
    return card
end

function build_sets(box):
    g = ui.group(box, i18n.T("Icon Sets"))
    flow = ui.flow_box(3, 12)
    call gtk.widget_set_margins(flow, 12, 12, 12, 12)
    selected = sets.current()
    for item in sets.options():
        name = "LuxOS" if item[0] == sets.LUXOS_ICONS else item[1]
        call gtk.container_add(flow, set_card(item[0], name, item[0] == selected))
    end
    call gtk.box_pack_start(g["box"], flow, False, False, 0)
    return 0
end

# ---- pointer ----------------------------------------------------------------------------------------------------

function on_pointer(unused, id):
    return S["set_value"]("POINTER", id)
end

function build_pointer(box):
    g = ui.group(box, i18n.T("Pointer"))
    current = look.cursor()[0]
    options = sets.themes(True)
    if not (current in [item[0] for item in options]):
        options.append([current, current])
    end
    call ui.row(g, i18n.T("Pointer"), "", ui.combo(options, current, "", on_pointer, 0))
    return 0
end

# ---- more sets --------------------------------------------------------------------------------------------------

function exit_code(status):
    return (status >> 8) & 255 if status & 127 == 0 else 1
end

function on_install(package, button):
    S["busy"] = package
    helper = env.get("LUXOS_STORE_HELPER", STORE_HELPER)
    if glib.spawn_capture(["pkexec", helper, "install", package], on_installed, 0) == 0:
        S["busy"] = ""
        return rebuild(i18n.T("The installation failed."))
    end
    return rebuild("")
end

function on_installed(unused, output, status):
    S["busy"] = ""
    code = exit_code(status)
    if code == 0:
        return rebuild(i18n.T("The set was added."))
    end
    # pkexec: 126 and 127 = the password window was closed
    return rebuild(i18n.T("Change cancelled.") if code in [126, 127] else i18n.T("The installation failed."))
end

function build_catalog(box):
    missing = [item for item in CATALOG if not sets.is_installed(item[3], False)]
    missing = missing + [item for item in POINTER_CATALOG if not sets.is_installed(item[3], True)]
    g = ui.group(box, i18n.T("Add More"))
    for item in missing:
        b = gtk.button_new(i18n.T("Installing…") if S["busy"] == item[0] else i18n.T("Install"))
        call gtk.widget_set_sensitive(b, S["busy"] == "")
        call glib.connect_data(b, "clicked", 0, on_install, item[0])
        kind = i18n.T("Pointer") if item in POINTER_CATALOG else i18n.T("Icons")
        call ui.row(g, item[1], kind + ", " + item[2], b)
    end
    b = gtk.button_new(i18n.T("Choose…"))
    call gtk.widget_set_sensitive(b, S["busy"] == "")
    call glib.connect_data(b, "clicked", 0, on_choose, 0)
    call ui.row(g, i18n.T("Add from a file"), i18n.T("A downloaded icon or pointer set (ZIP or TAR)."), b)
    if S["message"] != "":
        message = ui.label(S["message"], "hint")
        call gtk.widget_set_margins(message, 16, 16, 4, 12)
        call gtk.box_pack_start(g["box"], message, False, False, 0)
    end
    return 0
end

# ---- sets from a file -------------------------------------------------------------------------------------------

function on_choose(unused, button):
    path = ui.choose_file(S["window"], i18n.T("Add from a file"), i18n.T("Archives"), ARCHIVES)
    if path != "":
        call import_file(path)
    end
    return 0
end

function import_file(path):
    S["busy"] = "file"
    tool = env.get("LUXOS_ICON_IMPORT", "/usr/lib/luxos/luxos-icon-import")
    if glib.spawn_capture([tool, path], on_imported, 0) == 0:
        S["busy"] = ""
        return rebuild(i18n.T("The file could not be opened."))
    end
    return rebuild("")
end

# exit codes of luxos-icon-import
function on_imported(unused, output, status):
    S["busy"] = ""
    messages = {"0": i18n.T("The set was added."), "3": i18n.T("This file does not contain an icon or pointer set."),
                "4": i18n.T("A set with this name is already installed."), "5": i18n.T("The file is too large.")}
    return rebuild(messages.get(String(exit_code(status)), i18n.T("The file could not be opened.")))
end

function on_trash(path, button):
    call glib.trash_file(path)
    return rebuild("")
end

function build_own(box):
    folder = sets.user_dir()
    own = [name for name in glib.list_dir(folder) if name != "hicolor" and not name.startswith(".") and sets.index_theme(folder + "/" + name) != {}]
    if len(own) == 0:
        return 0
    end
    g = ui.group(box, i18n.T("Added from a File"))
    in_use = [sets.current(), look.cursor()[0]]
    for name in sorted(own):
        b = gtk.button_new(i18n.T("Move to Trash"))
        call gtk.widget_set_sensitive(b, not (name in in_use))
        call glib.connect_data(b, "clicked", 0, on_trash, folder + "/" + name)
        call ui.row(g, name, i18n.T("In use") if name in in_use else "", b)
    end
    return 0
end

function fill(box):
    call build_sets(box)
    call build_pointer(box)
    call build_catalog(box)
    return build_own(box)
end
