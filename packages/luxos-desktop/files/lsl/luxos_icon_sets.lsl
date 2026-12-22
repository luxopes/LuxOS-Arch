# Installed icon and pointer sets, used by Settings > Appearance and LuxOS Studio.
#
#   sets.themes(cursors)    [[id, name]] of the installed pointer sets (True) or icon sets (False)
#   sets.options()          icon sets for a choice, the LuxOS icons first
#   sets.current(), sets.set_icons(id)
#   sets.theme_name(id)     name of the icon theme ("luxos" follows the light and dark mode)
load env
load luxos_glib, glib as glib
load luxos_i18n as i18n
load luxos_look as look

# not complete sets: additions to other sets and the fallback hicolor
NOT_THEMES = ["hicolor", "locolor", "default", "AdwaitaLegacy", "ubuntu-mono-dark", "ubuntu-mono-light"]
LUXOS_ICONS = "luxos"

function user_dir():
    return env.get("LUXOS_ICON_IMPORT_DIR", glib.user_data_dir() + "/icons")
end

function icon_dirs():
    dirs = env.get("LUXOS_ICON_DIRS", "")
    if dirs != "":
        return dirs.split(":")
    end
    out = [glib.home_dir() + "/.icons", glib.user_data_dir() + "/icons"]
    for d in env.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if d != "":
            out.append(d + "/icons")
        end
    end
    return out
end

function index_theme(path):
    out = {}
    for raw in glib.read_text(path + "/index.theme").split("\n"):
        line = raw.strip()
        cut = line.find("=")
        if cut > 0 and not (line[:cut].strip() in out):
            out[line[:cut].strip()] = line[cut + 1:].strip()
        end
    end
    return out
end

# [[id, popisek]] nainstalovanych sad: kurzory (podslozka cursors) nebo ikony (Directories v index.theme)
function themes(cursors):
    found = {}
    for d in icon_dirs():
        for name in glib.list_dir(d):
            path = d + "/" + name
            if name in found or name.startswith(".") or not glib.is_dir(path):
                continue
            end
            info = index_theme(path)
            if cursors:
                if glib.is_dir(path + "/cursors"):
                    found[name] = info.get("Name", name)
                end
            elif info.get("Directories", "") != "" and info.get("Hidden", "") != "true" and not (name in NOT_THEMES):
                found[name] = info.get("Name", name)
            end
        end
    end
    return [[k, found[k]] for k in sorted(found.keys())]
end

function options():
    out = [[LUXOS_ICONS, i18n.T("LuxOS (follows Light and Dark)")]]
    for item in themes(False):
        if not item[0].startswith("WhiteSur"):
            out.append(item)
        end
    end
    return out
end

function current():
    name = look.channel("xsettings").get("/Net/IconThemeName", "")
    if name == "" or name.startswith("WhiteSur"):
        return LUXOS_ICONS
    end
    return name
end

function theme_name(id):
    if id != LUXOS_ICONS:
        return id
    end
    if glib.read_text(glib.user_config_dir() + "/luxos/appearance").strip() == "dark":
        return "WhiteSur-dark"
    end
    return "WhiteSur-light"
end

function set_icons(id):
    name = theme_name(id)
    call look.xf_set("xsettings", "/Net/IconThemeName", "string", name)
    return look.gs_string("icon-theme", name)
end

function is_installed(id, cursors):
    if id == LUXOS_ICONS and not cursors:
        return True
    end
    return id in [item[0] for item in themes(cursors)]
end
