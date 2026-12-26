# LuxOS - remaining battery time shared by the top bar and Control Center.
# UPower can change its estimate every second. Both programs get the same updates and accept a new estimate
# only in the next 30 s window of UpdateTime, so they always show the same time and change together.
load luxos_i18n as i18n

WINDOW = 30
CHARGING = 1
DISCHARGING = 2

# shown = the last result of steady() or {}, props = properties of the UPower DisplayDevice
function steady(shown, props):
    state = props.get("State", 0)
    window = props.get("UpdateTime", 0) // WINDOW
    if shown.get("seconds", 0) > 0 and shown["state"] == state and shown["window"] == window:
        return shown
    end
    return {"state": state, "window": window, "seconds": seconds_left(state, props)}
end

function seconds_left(state, props):
    if state == CHARGING:
        return props.get("TimeToFull", 0)
    end
    if state == DISCHARGING:
        return props.get("TimeToEmpty", 0)
    end
    return 0
end

# "On battery · 2 h 22 min remaining"
function describe(shown):
    state = shown.get("state", 0)
    label = i18n.T("Fully charged")
    template = "%s remaining"
    if state == CHARGING:
        label = i18n.T("Charging")
        template = "%s until full"
    elif state == DISCHARGING:
        label = i18n.T("On battery")
    end
    seconds = shown.get("seconds", 0)
    if seconds > 60 and seconds < 360000:
        label = label + " · " + i18n.TF(template, [duration(seconds)])
    end
    return label
end

function duration(seconds):
    mins = seconds // 60
    if mins >= 60:
        return String(mins // 60) + " h " + String(mins % 60) + " min"
    end
    return String(mins) + " min"
end
