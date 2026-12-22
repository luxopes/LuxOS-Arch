# LuxOS - animated wallpaper of luxos-backdrop. A video with the same name next to the wallpaper picture
# (snow.jpg + snow.mp4) plays below the desktop surface. Decoding: libluxos-video (files/src/luxos-video),
# loaded only when a video is used.
#
# The video does not play:
#   - with WALLPAPER_ANIMATE=0 in appearance.conf or with animations turned off (Settings > Accessibility)
#   - when luxwm draws without a graphics card (LUXOS_BACKDROP_VIDEO=1 plays anyway, for tests)
#   - in the wallpaper modes fit, center and tile, because the video always fills the monitor
# It pauses on battery and while every monitor is covered by a maximized or full screen window.
#
#   companion(picture)                  video next to the picture or ""
#   start(backdrops, refresh, trace)    call once before the first backdrop
#   wanted(b)                           video for the backdrop now or ""
#   place(b)                            call while drawing: starts, stops or resizes the video of the backdrop
#   detach(b)                           call before the window of the backdrop is destroyed
#   update_playing(), on_wm_event(e)    pause or continue
load env
load gtk, gio
load luxos_glib as glib
load luxos_luxwm as wm
load luxos_material as material
load luxos_text as text

DEFAULT_LIB = "/usr/lib/luxos/libluxos-video.so.0"
FUNCTIONS = ["lvid_open", "lvid_show", "lvid_hide", "lvid_play", "lvid_state", "lvid_frames", "lvid_close"]
EXTENSIONS = [".mp4", ".webm", ".mkv", ".mov"]
SHOWING = 1
FAILED = 2
CHECK_MS = 50
RTLD_NOW = 2
UPOWER = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower"

# path of the video -> player
players = {}
# videos that could not be played, not tried again until the next login
broken = []
fns = {}
desktop = {"backdrops": [], "refresh": None, "trace": None, "software": True, "battery": False, "covered": False,
           "check": 0, "system": 0, "asking": False}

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

function trace(message):
    f = desktop["trace"]
    return f(message)
end

# ---- library ----

function load_library():
    if len(fns) > 0:
        return True
    end
    path = env.get("LUXOS_VIDEO_LIB", "")
    if path == "":
        path = DEFAULT_LIB
    end
    unsafe:
        handle = __lsl_qbe_call2(__lsl_symbol("dlopen"), cstr(path), RTLD_NOW)
    end
    if handle == 0:
        return False
    end
    for name in FUNCTIONS:
        unsafe:
            fns[name] = __lsl_qbe_call2(__lsl_symbol("dlsym"), handle, cstr(name))
        end
    end
    return True
end

function player_call(name, player):
    unsafe:
        return __lsl_qbe_icall1(ptr(fns[name]), ptr(player))
    end
end

function open_player(path):
    if not load_library():
        return 0
    end
    unsafe:
        display = __lsl_qbe_call1(__lsl_symbol("gdk_wayland_display_get_wl_display"), __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default")))
        return __lsl_qbe_call2(ptr(fns["lvid_open"]), display, cstr(path))
    end
end

function window_surface(b):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(b["win"]))
        return __lsl_qbe_call1(__lsl_symbol("gdk_wayland_window_get_wl_surface"), window)
    end
end

# ---- which video ----

function companion(picture):
    dot = text.rfind(picture, ".")
    if dot <= text.rfind(picture, "/"):
        return ""
    end
    for extension in EXTENSIONS:
        path = picture[0:dot] + extension
        if exists(path):
            return path
        end
    end
    return ""
end

function forced():
    return env.get("LUXOS_BACKDROP_VIDEO", "") == "1"
end

function allowed():
    if desktop["software"] and not forced():
        return False
    end
    if material.prefs().get("WALLPAPER_ANIMATE", "1") == "0":
        return False
    end
    return gtk.object_get_bool(gtk.settings_get_default(), "gtk-enable-animations")
end

function wanted(b):
    if not allowed() or material.wallpaper_mode(b["output"]) != "fill":
        return ""
    end
    path = companion(material.wallpaper_path(b["output"]))
    if path in broken:
        return ""
    end
    return path
end

# ---- videos on the monitors ----

# The desktop surface needs an alpha channel, otherwise the video below it could not be seen
function allow_transparency(win):
    unsafe:
        screen = __lsl_qbe_call0(__lsl_symbol("gdk_screen_get_default"))
        visual = __lsl_qbe_call1(__lsl_symbol("gdk_screen_get_rgba_visual"), screen)
        if visual != 0:
            call __lsl_qbe_call2(__lsl_symbol("gtk_widget_set_visual"), ptr(win), visual)
        end
    end
    return 0
end

function place(b):
    path = wanted(b)
    if path != b["video"]:
        call detach(b)
        if path != "":
            call attach(b, path)
        end
    end
    if b["video"] == "":
        return 0
    end
    unsafe:
        call __lsl_qbe_call4(ptr(fns["lvid_show"]), ptr(players[path]), window_surface(b), ptr(b["w"]), ptr(b["h"]))
    end
    return 0
end

function attach(b, path):
    if path not in players:
        player = open_player(path)
        if player == 0:
            broken.append(path)
            call trace("video failed " + path)
            return 0
        end
        players[path] = player
    end
    b["video"] = path
    call update_playing()
    if desktop["check"] == 0:
        desktop["check"] = glib.timeout_add_data(CHECK_MS, check_started, 0)
    end
    return 0
end

function detach(b):
    path = b["video"]
    if path == "":
        return 0
    end
    unsafe:
        call __lsl_qbe_call2(ptr(fns["lvid_hide"]), ptr(players[path]), window_surface(b))
    end
    b["video"] = ""
    b["live"] = False
    for other in desktop["backdrops"]:
        if other["video"] == path:
            return 0
        end
    end
    call player_call("lvid_close", players[path])
    call players.pop(path)
    call trace("video closed " + path)
    return 0
end

# The picture stays until the first frame of the video is on the screen
function check_started(unused):
    waiting = False
    for b in desktop["backdrops"]:
        if b["video"] != "" and not b["live"]:
            state = player_call("lvid_state", players[b["video"]])
            if state == SHOWING:
                b["live"] = True
                call gtk.widget_queue_draw(b["win"])
                call trace("video playing " + b["output"] + " " + b["video"])
            elif state == FAILED:
                broken.append(b["video"])
                call gtk.widget_queue_draw(b["win"])
            else:
                waiting = True
            end
        end
    end
    if not waiting:
        desktop["check"] = 0
    end
    return waiting
end

# ---- pause ----

function update_playing():
    playing = not desktop["battery"] and not desktop["covered"]
    for path in players:
        unsafe:
            call __lsl_qbe_call2(ptr(fns["lvid_play"]), ptr(players[path]), 1 if playing else 0)
        end
    end
    return 0
end

function is_covered(b, windows):
    x = b["x"] + b["w"] // 2
    y = b["y"] + b["h"] // 2
    for w in windows:
        frame = w["frame"]
        if (w["maximized"] or w["fullscreen"]) and len(frame) == 4:
            if frame[0] <= x and x < frame[0] + frame[2] and frame[1] <= y and y < frame[1] + frame[3]:
                return True
            end
        end
    end
    return False
end

function on_windows(reply):
    desktop["asking"] = False
    covered = True
    for b in desktop["backdrops"]:
        if not is_covered(b, reply.get("windows", [])):
            covered = False
        end
    end
    if covered != desktop["covered"]:
        desktop["covered"] = covered
        call trace("video covered " + String(covered))
        call update_playing()
    end
    return 0
end

function on_wm_event(event):
    if len(players) > 0 and not desktop["asking"]:
        desktop["asking"] = wm.request({"cmd": "list_windows"}, on_windows)
    end
    return 0
end

function read_battery():
    battery = False
    safe:
        battery = gio.get_property_value(desktop["system"], UPOWER, UPOWER_PATH, UPOWER, "OnBattery") == True
    end
    if battery != desktop["battery"]:
        desktop["battery"] = battery
        call trace("video battery " + String(battery))
        call update_playing()
    end
    return 0
end

function on_upower(sender, path, interface, signal, values):
    if len(values) >= 2 and type(values[1]) == "Dictionary" and "OnBattery" in values[1]:
        call read_battery()
    end
    return 0
end

# ---- start ----

function refresh_all():
    f = desktop["refresh"]
    for b in desktop["backdrops"]:
        call f(b)
    end
    return 0
end

function on_animations_changed(unused, pspec, settings):
    return refresh_all()
end

function on_compositor_state(reply):
    desktop["software"] = reply.get("software_rendering", False)
    return refresh_all()
end

function on_connected(up):
    desktop["asking"] = False
    if up:
        call wm.request({"cmd": "get_state"}, on_compositor_state)
    end
    return 0
end

function start(backdrops, refresh, trace_function):
    desktop["backdrops"] = backdrops
    desktop["refresh"] = refresh
    desktop["trace"] = trace_function
    call wm.on_state(on_connected)
    call wm.subscribe(["window", "workspace"])
    call glib.connect_data(gtk.settings_get_default(), "notify::gtk-enable-animations", 1, on_animations_changed, 0)
    safe:
        desktop["system"] = gio.system_bus()
        call gio.subscribe_values(desktop["system"], UPOWER, "org.freedesktop.DBus.Properties", "PropertiesChanged", UPOWER_PATH, on_upower)
        call read_battery()
    end
    return 0
end
