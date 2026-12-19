# LuxOS - apps kept in the Dock, changed from the desktop and Launchpad menus. The running Dock watches
# dock.conf and shows the change right away.
#
#   available(file)   True when the app can be kept in the Dock
#   pinned(file)      True when the app is in the Dock
#   toggle(file)      adds the app to the Dock or removes it
#   label(file)       text of the menu item
load luxos_glib, glib as glib
load luxos_apps as apps
load luxos_dock_model as model

function conf_dir():
    return glib.user_config_dir() + "/luxos"
end

function read_conf():
    return model.parse_conf(glib.read_text(conf_dir() + "/dock.conf"))
end

# The id of an installed app, otherwise the path (an app that exists only on the desktop)
function entry_for(file):
    desktop_id = apps.base_name(file)
    if apps.find(desktop_id) != 0:
        return desktop_id
    end
    return file
end

# The same app saved as an id or as a path has the same key
function key(entry):
    info = 0
    if entry != "trash":
        info = apps.find_entry(entry)
    end
    if info == 0:
        return entry
    end
    return apps.path(info)
end

# dock.conf separates the items with spaces
function available(file):
    return read_conf()["hide"] != "off" and file.endswith(".desktop") and entry_for(file).find(" ") < 0
end

function pinned(file):
    wanted = key(entry_for(file))
    return wanted in [key(entry) for entry in read_conf()["items"]]
end

function label(file):
    if pinned(file):
        return "Remove from Dock"
    end
    return "Keep in Dock"
end

function toggle(file):
    conf = read_conf()
    wanted = key(entry_for(file))
    kept = [entry for entry in conf["items"] if key(entry) != wanted]
    if len(kept) == len(conf["items"]):
        kept = model.with_item(kept, entry_for(file))
    end
    conf["items"] = kept
    call glib.mkdir_p(conf_dir())
    call glib.write_atomic(conf_dir() + "/dock.conf", model.conf_text(conf))
    return 0
end
