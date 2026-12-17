# LuxOS - kdy zamknout obrazovku v relaci na Waylandu (sluzba uzivatele luxos-lock.service). Sam nic nekresli:
# zamek luxos-lock spousti az pri zamceni, v klidu tak drzi jen spojeni s kompozitorem a sbernici.
#
#   necinnost   ext-idle-notify-v1 sleduje vstup pro zamek nezavisle na prehravani.
#               v nastaveni LuxOS (luxos-lock-settings): /saver/idle-activation/delay + /lock/saver-activation/delay
#               v minutach, jen kdyz jsou zapnute (zmena souboru plati hned)
#   logind      signal Lock relace (loginctl lock-session, polozka Zamknout v liste) a PrepareForSleep: pred uspanim
#               drzi zpozdovaci inhibitor, dokud zamek nehlasi "ready" (nakreslene plochy) - obrazovka po probuzeni
#               nikdy neukaze plochu; /lock/sleep-activation false = pred uspanim nezamykat. Otevreni vika
#               po akci "zamknout" zapne displej i bez uspani.
#   pad zamku   kompozitor obrazovku dal zakryva; spusti se novy zamek, ktery zamek prevezme
#   napajeni    jako xfce4-power-manager na X11 (kanal xfce4-power-manager, ten na Waylandu nebezi): po
#               dpms-on-battery-off / dpms-on-ac-off minutach necinnosti vypne obrazovku (luxwm-msg screen-off,
#               vstup ji zapne), po inactivity-on-battery / inactivity-on-ac (14 = nikdy) uspi pres logind,
#               jen kdyz idle neblokuje inhibitor logind (prehravani: luxos-hub) ani kompozitoru (video, hra);
#               zdroj napajeni kontroluje jednou za minutu
#   aplikace    org.freedesktop.ScreenSaver na sbernici relace (hry, prehravace a portal bez idle-inhibit Waylandu):
#               dokud nejaka drzi Inhibit, obrazovka se nevypne a pocitac neuspi; konci s UnInhibit nebo odpojenim.
#               Zamek bezi dal (viz necinnost)
#
# Testy: LUXOS_LOCK_PROGRAM (jiny luxos-lock a jeho argumenty oddelene mezerou), LUXOS_LOCK_IDLE_MS (pevna
# necinnost v ms), LUXOS_SCREEN_OFF_MS a LUXOS_SUSPEND_MS (pevne casy napajeni), LUXOS_LUXWM_MSG (jiny luxwm-msg),
# LUXOS_POWER_SUPPLY (jiny /sys/class/power_supply), LUXOS_LOCK_TRACE=1 (udalosti na stdout).
load env, glib, gio
load luxos_glib as lglib
load luxos_gio as lgio
load luxos_sys
load luxos_text as text
load luxos_wl as wl
load luxos_lock_sys as sys
load luxos_luxwm as wm
load luxos_xfconf as xfconf

LOCKER = "/usr/bin/luxos-lock"
LOGIN1 = "org.freedesktop.login1"
LOGIN1_PATH = "/org/freedesktop/login1"
LOGIN1_MANAGER = "org.freedesktop.login1.Manager"

trace = env.get("LUXOS_LOCK_TRACE", "") == "1"
state = {"locker": 0, "ready": False, "watch": 0, "idle_ms": 0, "system": 0, "session": "", "inhibitor": -1,
         "sleeping": False, "sleep_lock": True, "crashes": [], "monitor": 0, "pm_monitor": 0,
         "cover_pending": False, "lock_after_sleep": False, "retry": 0,
         "screen_watch": 0, "screen_ms": 0, "suspend_watch": 0, "suspend_ms": 0, "cookie": 0}
PM = "xfce4-power-manager"
IDLE_NEVER = 14
SAVER = "org.freedesktop.ScreenSaver"
SAVER_XML = "<node><interface name='org.freedesktop.ScreenSaver'><method name='Inhibit'><arg name='application_name' type='s' direction='in'/><arg name='reason' type='s' direction='in'/><arg name='cookie' type='u' direction='out'/></method><method name='UnInhibit'><arg name='cookie' type='u' direction='in'/></method><method name='GetActive'><arg name='active' type='b' direction='out'/></method><method name='Lock'/><method name='SimulateUserActivity'/></interface></node>"
# cookie -> jmeno klienta na sbernici (":1.42")
holders = {}


function log(line):
    if trace:
        call luxos_sys.out(line + "\n")
    end
    return 0
end

# ---- nastaveni (xfconf xfce4-screensaver bez xfconfd: na Waylandu nemusi bezet) ----

function channel_path():
    return xfconf.user_path("xfce4-screensaver")
end

function settings():
    return xfconf.channel("xfce4-screensaver")
end

function minutes(value, default):
    if value == "" or not text.is_digits(value):
        return default
    end
    return Int(value)
end

function apply_settings():
    conf = settings()
    state["sleep_lock"] = conf.get("/lock/sleep-activation", "true") != "false"
    if state["sleep_lock"]:
        call take_inhibitor()
    elif state["inhibitor"] >= 0:
        call lglib.close_fd(state["inhibitor"])
        state["inhibitor"] = -1
        call log("inhibitor off")
    end
    ms = 0
    fixed = env.get("LUXOS_LOCK_IDLE_MS", "") if trace else ""
    if fixed != "":
        ms = Int(fixed)
    elif conf.get("/saver/idle-activation/enabled", "true") != "false" and conf.get("/lock/enabled", "true") != "false" and conf.get("/lock/saver-activation/enabled", "true") != "false":
        ms = (minutes(conf.get("/saver/idle-activation/delay", ""), 10) + minutes(conf.get("/lock/saver-activation/delay", ""), 0)) * 60000
    end
    if ms == state["idle_ms"] and state["watch"] != 0:
        return 0
    end
    if state["watch"] != 0:
        call wl.idle_release(state["watch"])
        state["watch"] = 0
    end
    state["idle_ms"] = ms
    if ms > 0:
        state["watch"] = wl.idle_watch(ms)
    end
    call log("idle " + String(ms))
    return 0
end

function on_channel_changed(path, event, other):
    call apply_settings()
    return 0
end

# ---- napajeni: vypnuti obrazovky a uspani pri necinnosti ----

function on_battery():
    base = env.get("LUXOS_POWER_SUPPLY", "") if trace else ""
    if base == None or base == "":
        base = "/sys/class/power_supply"
    end
    battery = False
    for name in lglib.list_dir(base):
        kind = lglib.read_text(base + "/" + name + "/type").strip()
        if kind == "Mains" and lglib.read_text(base + "/" + name + "/online").strip() == "1":
            return False
        elif kind == "Battery":
            battery = True
        end
    end
    return battery
end

# Necinnost [handle, ms] podle ms (0 = zadna); stejna hodnota necha bezici sledovani
function rewatch(key, ms):
    if ms == state[key + "_ms"] and (ms == 0 or state[key + "_watch"] != 0):
        return 0
    end
    if state[key + "_watch"] != 0:
        call wl.idle_release(state[key + "_watch"])
        state[key + "_watch"] = 0
    end
    state[key + "_ms"] = ms
    if ms > 0:
        state[key + "_watch"] = wl.idle_watch_inhibited(ms)
    end
    call log(key + " " + String(ms))
    return 0
end

function apply_power():
    if len(holders) > 0:
        call rewatch("screen", 0)
        call rewatch("suspend", 0)
        return 0
    end
    conf = xfconf.channel(PM)
    side = "battery" if on_battery() else "ac"
    screen = 0
    fixed = env.get("LUXOS_SCREEN_OFF_MS", "") if trace else ""
    if fixed != "":
        screen = Int(fixed)
    elif conf.get("/" + PM + "/dpms-enabled", "true") != "false":
        screen = minutes(conf.get("/" + PM + "/dpms-on-" + side + "-off", ""), 10 if side == "battery" else 20) * 60000
    end
    call rewatch("screen", screen)
    sleep = minutes(conf.get("/" + PM + "/inactivity-on-" + side, ""), IDLE_NEVER)
    fixed = env.get("LUXOS_SUSPEND_MS", "") if trace else ""
    if fixed != "":
        call rewatch("suspend", Int(fixed))
    else:
        call rewatch("suspend", 0 if sleep <= IDLE_NEVER else sleep * 60000)
    end
    return 0
end

# Casy vypnuti obrazovky a uspani znovu od nuly
function restart_power():
    call rewatch("screen", 0)
    call rewatch("suspend", 0)
    return apply_power()
end

function power_tick():
    call apply_power()
    return True
end

function on_power_changed(path, event, other):
    call apply_power()
    return 0
end

# LUXOS_LUXWM_MSG: jiny luxwm-msg (testy)
function luxwm_msg(word):
    program = env.get("LUXOS_LUXWM_MSG", "") if trace else ""
    call lglib.spawn_quiet([program if program != "" else "luxwm-msg", word])
    return 0
end

function screen_off():
    call log("screen off")
    return luxwm_msg("screen-off")
end

function on_block_inhibited(data, reply, error):
    if reply == None or len(reply) == 0:
        call log("no BlockInhibited " + String(error))
        return 0
    end
    if "idle" in String(reply[0]).split(":"):
        call log("suspend blocked")
        return 0
    end
    call log("suspend idle")
    call lgio.call_async(state["system"], LOGIN1, LOGIN1_PATH, LOGIN1_MANAGER, "Suspend",
                         [False], "(b)", 5000, on_suspend, 0)
    return 0
end

function on_suspend(data, reply, error):
    if error != None:
        call log("suspend failed " + String(error))
    end
    return 0
end

function idle_suspend():
    if state["system"] == 0:
        return 0
    end
    call lgio.call_async(state["system"], LOGIN1, LOGIN1_PATH, "org.freedesktop.DBus.Properties", "Get",
                         [LOGIN1_MANAGER, "BlockInhibited"], "(ss)", 5000, on_block_inhibited, 0)
    return 0
end

# ---- zamek ----

function locker_argv():
    custom = env.get("LUXOS_LOCK_PROGRAM", "") if trace else ""
    extra = ["--notify"]
    if state["screen_ms"] > 0:
        # zamek prestane kreslit, az kompozitor obrazovku vypne
        extra.append("--screen-off-ms=" + String(state["screen_ms"]))
    end
    if custom == "":
        return [LOCKER] + extra
    end
    return custom.split(" ") + extra
end

function cover_reply(reply):
    if reply.get("ok", False):
        state["cover_pending"] = False
    end
    return 0
end

function cover_session():
    state["cover_pending"] = True
    call wm.request({"cmd": "lock_begin"}, cover_reply)
    return 0
end

function compositor_connected(connected):
    if connected and state["cover_pending"]:
        call cover_session()
    end
    return 0
end

function lock_now(why):
    if state["locker"] != 0:
        return 0
    end
    child = sys.spawn_lines(locker_argv(), [], on_locker, 0)
    if len(child) == 0:
        call luxos_sys.eprint("luxos-lock-session: cannot start luxos-lock")
        if state["retry"] == 0:
            state["retry"] = glib.timeout_add(2000, relock)
        end
        return 0
    end
    call lglib.close_fd(child[1])
    state["locker"] = child[0]
    state["ready"] = False
    call log("lock " + why)
    return 0
end

function on_locker(data, line, status):
    if line == "ready":
        state["ready"] = True
        state["lock_after_sleep"] = False
        call log("locker ready")
        # zamceno a nakresleno: uspani muze pokracovat
        call release_inhibitor()
        return 0
    end
    if line != "":
        # ladici radky zamku (LUXOS_LOCK_TRACE=1) do vlastniho zaznamu; bez TRACE zamek pise jen "ready"
        call log("locker: " + line)
        return 0
    end
    state["locker"] = 0
    code = (status >> 8) & 255
    signal = status & 127
    call log("locker exit " + String(code) + " signal " + String(signal))
    if signal == 0 and (code == 0 or code == 3):
        # Odemčeno po ověření, nebo zámek už vlastní jiný klient.
        state["ready"] = False
        return 0
    end
    # pad: obrazovka zustava zakryta, novy zamek ji prevezme (pri smycce padu pomaleji)
    now = glib.monotonic_time()
    recent = []
    for t in state["crashes"]:
        if now - t < 10000000:
            recent.append(t)
        end
    end
    recent.append(now)
    state["crashes"] = recent
    delay = 0
    if len(recent) > 3:
        delay = 2000
    end
    if state["retry"] == 0:
        state["retry"] = glib.timeout_add(delay, relock)
    end
    return 0
end

function relock():
    state["retry"] = 0
    call lock_now("restart")
    return False
end

# ---- logind ----

function take_inhibitor():
    if state["system"] == 0 or state["inhibitor"] >= 0 or not state["sleep_lock"]:
        return 0
    end
    state["inhibitor"] = lgio.inhibit_fd(state["system"], "sleep", "LuxOS", "Lock the screen before suspend", "delay")
    call log("inhibitor " + String(state["inhibitor"] >= 0))
    return 0
end

function release_inhibitor():
    if state["inhibitor"] >= 0 and state["sleeping"]:
        call lglib.close_fd(state["inhibitor"])
        state["inhibitor"] = -1
        call log("inhibitor released")
    end
    return 0
end

function on_sleep(sender, path, interface, signal, values):
    if len(values) == 0:
        return 0
    end
    if values[0] == True:
        state["sleeping"] = True
        call log("prepare sleep")
        if not state["sleep_lock"]:
            return 0
        end
        if state["locker"] != 0 and state["ready"]:
            call release_inhibitor()
        else:
            state["lock_after_sleep"] = True
            # Kompozitor zakryje relaci i v případě selhání zamykacího procesu.
            call cover_session()
            call lock_now("sleep")
        end
    else:
        state["sleeping"] = False
        call log("resume")
        if state["lock_after_sleep"]:
            call cover_session()
            call lock_now("resume")
        end
        if state["inhibitor"] >= 0:
            call lglib.close_fd(state["inhibitor"])
            state["inhibitor"] = -1
        end
        # otevreni vika neni vstup: obrazovku vypnutou pred uspanim zapnout
        call luxwm_msg("screen-on")
        call take_inhibitor()
    end
    return 0
end

function on_lock_signal(sender, path, interface, signal, values):
    return lock_now("logind")
end

function on_lid_change(sender, path, interface, signal, values):
    if len(values) >= 2 and values[0] == LOGIN1_MANAGER and type(values[1]) == "Dictionary":
        if values[1].get("LidClosed", True) == False:
            call log("lid open")
            call luxwm_msg("screen-on")
        end
    end
    return 0
end

function on_session_locked(data, reply, error):
    # Sluzba se restartovala, zamek uz ale obrazovku drzi (ext-session-lock): spustit okno hesla
    if reply != None and len(reply) > 0 and reply[0] == True and state["locker"] == 0:
        call cover_session()
        call lock_now("locked")
    end
    return 0
end

function on_session(data, reply, error):
    if reply == None or len(reply) == 0:
        call log("no session " + String(error))
        return 0
    end
    state["session"] = String(reply[0])
    call gio.subscribe_values(state["system"], LOGIN1, "org.freedesktop.login1.Session", "Lock", state["session"], on_lock_signal)
    call lgio.call_async(state["system"], LOGIN1, state["session"], "org.freedesktop.DBus.Properties", "Get",
                         ["org.freedesktop.login1.Session", "LockedHint"], "(ss)", 3000, on_session_locked, 0)
    call log("session " + state["session"])
    return 0
end

function system_bus():
    bus = 0
    safe:
        bus = gio.system_bus()
    end
    if bus == None:
        return 0
    end
    return bus
end

function logind_start():
    state["system"] = system_bus()
    if state["system"] == 0:
        return 0
    end
    call gio.subscribe_values(state["system"], LOGIN1, LOGIN1_MANAGER, "PrepareForSleep", LOGIN1_PATH, on_sleep)
    call gio.subscribe_values(state["system"], LOGIN1, "org.freedesktop.DBus.Properties", "PropertiesChanged", LOGIN1_PATH, on_lid_change)
    # uzivatelska sluzba (luxos-lock.service) neni v zadne relaci a XDG_SESSION_ID nema: "auto" = relace
    # volajiciho, jinak graficka relace uzivatele (GetSessionByPID tu konci chybou a Lock nikdy neprisel)
    id = env.get("XDG_SESSION_ID", "")
    if id == "":
        id = "auto"
    end
    call lgio.call_async(state["system"], LOGIN1, LOGIN1_PATH, LOGIN1_MANAGER, "GetSession",
                         [id], "(s)", 5000, on_session, 0)
    call take_inhibitor()
    return 0
end

# ---- org.freedesktop.ScreenSaver ----

function on_saver(sender, path, interface, method, values, invocation):
    if method == "Inhibit":
        state["cookie"] = state["cookie"] + 1
        holders[state["cookie"]] = sender
        call gio.return_value(invocation, [state["cookie"]], "(u)")
        call log("inhibited " + String(len(holders)))
        return apply_power()
    elif method == "UnInhibit":
        # cizi cookie nikdo neuvolni
        if holders.get(values[0], "") == sender:
            call holders.pop(values[0])
            call log("inhibited " + String(len(holders)))
            call apply_power()
        end
    elif method == "GetActive":
        call gio.return_value(invocation, [state["locker"] != 0], "(b)")
        return 0
    elif method == "Lock":
        call lock_now("application")
    elif method == "SimulateUserActivity":
        call restart_power()
    end
    call gio.return_value(invocation, [], "")
    return 0
end

# Klient skoncil bez UnInhibit
function on_owner_changed(sender, path, interface, signal, values):
    if len(holders) == 0 or len(values) < 3 or values[2] != "":
        return 0
    end
    gone = [c for c in holders.keys() if holders[c] == values[0]]
    if len(gone) == 0:
        return 0
    end
    for c in gone:
        call holders.pop(c)
    end
    call log("inhibited " + String(len(holders)))
    return apply_power()
end

function saver_start():
    try:
        bus = gio.session_bus()
        call gio.register_object(bus, "/org/freedesktop/ScreenSaver", SAVER_XML, on_saver)
        call gio.register_object(bus, "/ScreenSaver", SAVER_XML, on_saver)
        call gio.subscribe_values(bus, "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus", on_owner_changed)
        if not gio.own_name(bus, SAVER):
            call luxos_sys.eprint("luxos-lock-session: " + SAVER + " is owned by another program")
        end
    else:
        # bez sbernice relace zamek funguje dal
        call log("no session bus " + String(last_error()))
    end
    return 0
end

# ---- Wayland ----

function event(kind, handle, a, b):
    if kind == wl.IDLE and handle == state["watch"]:
        call lock_now("idle")
    elif kind == wl.IDLE and handle == state["screen_watch"]:
        call screen_off()
    elif kind == wl.IDLE and handle == state["suspend_watch"]:
        call idle_suspend()
    elif kind == wl.DISCONNECTED:
        call exit(1)
    end
    return 0
end

function main():
    call wl.on_event(event)
    if not wl.connect(""):
        call luxos_sys.eprint("luxos-lock-session: no Wayland compositor")
        call exit(2)
    end
    if wl.has("ext_session_lock_manager_v1") == 0:
        call luxos_sys.eprint("luxos-lock-session: compositor has no ext-session-lock-v1")
        call exit(2)
    end
    call wm.on_state(compositor_connected)
    call wm.connect(None)
    call apply_settings()
    call lglib.mkdir_p(glib.user_config_dir() + "/xfce4/xfconf/xfce-perchannel-xml")
    safe:
        state["monitor"] = gio.file_monitor(channel_path(), on_channel_changed)
    end
    call apply_power()
    safe:
        state["pm_monitor"] = gio.file_monitor(xfconf.user_path(PM), on_power_changed)
    end
    call glib.timeout_add(60000, power_tick)
    call logind_start()
    call saver_start()
    call log("started")
    call glib.main()
    return 0
end

call main()
