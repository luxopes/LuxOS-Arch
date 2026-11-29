# LuxOS - Sporic baterie se zavrenym vikem (bezi uvnitr luxos-hub). Kdyz je vik zavreny, pocitac je na
# baterii a presto nespi (hraje hudba, pripojeny monitor, akce vika jen vypnout obrazovku), zapne po
# LUXOS_LID_SAVER_DELAY s (vychozi 20) Spořič baterie. Pri bezne akci vika (uspat) se do te doby uspi
# a nic se neprepina. Po otevreni vika nebo pripojeni nabijecky ho zase vypne - ale jen kdyz ho zapnul
# on (znacka $XDG_RUNTIME_DIR/luxos-powersaver-lid-on) a kdyz ho nedrzi automaticky Sporic pri 20 %
# (luxos-powersaver-auto-on). Stav z UPower (LidIsClosed, OnBattery) a signalu PropertiesChanged,
# bez dotazovani. Vypnuti: ~/.config/luxos/powersaver-lid-off (Baterie a napajeni).
#   call lidsaver.subscribe(system_bus)
load env
load luxos_glib, glib as glib
load luxos_gio, gio as gio
load luxos_text as text

UPOWER = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower"

state = {"system": 0, "timer": 0}

function program():
    value = env.get("LUXOS_POWERSAVER", "")
    if value == None or value == "":
        return "luxos-powersaver"
    end
    return value
end

function config_dir():
    base = env.get("XDG_CONFIG_HOME", "")
    if base == None or base == "":
        base = glib.home_dir() + "/.config"
    end
    return base + "/luxos"
end

function runtime_dir():
    base = env.get("XDG_RUNTIME_DIR", "")
    if base == None or base == "":
        return "/tmp"
    end
    return base
end

function mark_path():
    return runtime_dir() + "/luxos-powersaver-lid-on"
end

function log(message):
    return eprint("luxos-hub: lid saver: " + message)
end

function upower(prop):
    result = False
    try:
        result = gio.get_property_value(state["system"], UPOWER, UPOWER_PATH, UPOWER, prop) == True
    else:
        result = False
    end
    return result
end

# Ma byt Sporic zapnuty kvuli zavrenemu viku? (volba, vik, baterie)
function wanted():
    if exists(config_dir() + "/powersaver-lid-off"):
        return False
    end
    return upower("LidIsClosed") and upower("OnBattery")
end

function subscribe(system):
    if system == 0 or glib.find_program_in_path(program()) == "":
        return 0
    end
    state["system"] = system
    call gio.subscribe_values(system, UPOWER, "org.freedesktop.DBus.Properties", "PropertiesChanged", UPOWER_PATH, on_props)
    call evaluate()
    return 0
end

function on_props(sender, path, interface, signal, values):
    if len(values) < 2 or type(values[1]) != "Dictionary":
        return 0
    end
    if "LidIsClosed" in values[1] or "OnBattery" in values[1]:
        call evaluate()
    end
    return 0
end

function cancel_timer():
    if state["timer"] != 0:
        call glib.source_remove(state["timer"])
        state["timer"] = 0
    end
    return 0
end

function evaluate():
    if wanted():
        if not exists(mark_path()) and state["timer"] == 0:
            state["timer"] = glib.timeout_add_seconds(text.to_int(env.get("LUXOS_LID_SAVER_DELAY", ""), 20), on_timer)
        end
        return 0
    end
    call cancel_timer()
    if exists(mark_path()):
        call unlink(mark_path())
        if not exists(runtime_dir() + "/luxos-powersaver-auto-on"):
            call log("lid open or charging: battery saver off")
            call glib.spawn_quiet([program(), "off"])
        end
    end
    return 0
end

function on_timer():
    state["timer"] = 0
    # porad zavreno a na baterii; Sporic zapnuty uzivatelem (nebo pri 20 %) se nechava byt
    if wanted() and not exists(config_dir() + "/powersaver"):
        call writefile(mark_path(), "")
        call log("lid closed on battery: battery saver on")
        call glib.spawn_quiet([program(), "on"])
    end
    return False
end
