# The Christmas gift of 2026: four animated wallpapers and ringtones for Clock.
#
#   gift.unlocked()             after 24 December 2026 15:00 CET; before, the files are on the disk but not shown
#   gift.waiting()              the window should appear by itself: unlocked, not opened yet and still Christmas
#   gift.is_secret(path)        a wallpaper that must not be offered yet
#   gift.wallpapers()           [[path, title]]
#   gift.sounds()               [[id, title, path]] of the ringtones
load env
load luxos_glib, glib as glib
load luxos_i18n as i18n
load luxos_text as text

# 2026-12-24 15:00 CET and 2027-01-07 00:00 CET
OPENS = 1798120800
ENDS = 1799276400
OPENED = glib.user_config_dir() + "/luxos/gift-2026-opened"
WALLPAPER_DIR = env.get("LUXOS_GIFT_WALLPAPERS", "/usr/share/backgrounds/luxos")
SOUND_DIR = env.get("LUXOS_GIFT_SOUNDS", "/usr/share/sounds/luxos/clock/gift")
WALLPAPERS = [["luxos-silent-night", "Silent Night"], ["luxos-christmas-tram", "Christmas Tram"],
    ["luxos-northern-lights", "Northern Lights"], ["luxos-christmas-lantern", "Christmas Lantern"]]

function now():
    return Int(env.get("LUXOS_GIFT_NOW", String(glib.now())))
end

function unlocked():
    return now() >= OPENS
end

function waiting():
    return unlocked() and now() < ENDS and not exists(OPENED)
end

function is_secret(path):
    name = path[text.rfind(path, "/") + 1:].replace(".jpg", "")
    return not unlocked() and name in [item[0] for item in WALLPAPERS]
end

function wallpapers():
    return [[WALLPAPER_DIR + "/" + item[0] + ".jpg", i18n.T(item[1])] for item in WALLPAPERS]
end

# "jingle-bells.oga" -> "Jingle Bells"
function title_of(name):
    words = name[:text.rfind(name, ".")].replace("-", " ").split(" ")
    return " ".join([word[0:1].upper() + word[1:] for word in words])
end

function sounds():
    if not unlocked():
        return []
    end
    names = [name for name in glib.list_dir(SOUND_DIR) if name.endswith(".oga")]
    return [["gift:" + name, title_of(name), SOUND_DIR + "/" + name] for name in sorted(names)]
end
