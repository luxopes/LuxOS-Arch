# Vyska listy (BAR_HEIGHT v appearance.conf, px): pismo a ikony rostou pomaleji nez lista (scaled), na 40 px jako
# hlavni panel Windows je ikona 20 px a pismo 16 px.
load luxos_text as text

HEIGHT = 28
HEIGHT_MIN = 24
HEIGHT_MAX = 56
# Nabidka velikosti v Nastaveni a ve Studiu
SIZES = [["24", "Small"], ["28", "Standard"], ["34", "Large"], ["40", "Larger"], ["48", "Largest"]]

# Polozky horni listy na Waylandu: [id widgetu, klic nastaveni, popisek, vychozi viditelnost].
ITEMS = [
    ["app", "BAR_SHOW_APP", "Application Name", True],
    ["workspaces", "BAR_SHOW_WORKSPACES", "Workspaces", True],
    ["tasks", "BAR_SHOW_TASKS", "Open Windows", False],
    ["cpu", "BAR_SHOW_CPU", "CPU", False],
    ["memory", "BAR_SHOW_MEMORY", "Memory", False],
    ["traffic", "BAR_SHOW_TRAFFIC", "Network Activity", False],
    ["tray", "BAR_SHOW_TRAY", "Status Tray Plugin", True],
    ["keyboard", "BAR_SHOW_KEYBOARD", "Keyboard Layouts", True],
    ["network", "BAR_SHOW_NETWORK", "Wi-Fi", True],
    ["sound", "BAR_SHOW_SOUND", "Sound", True],
    ["battery", "BAR_SHOW_BATTERY", "Battery", True],
    ["search", "BAR_SHOW_SEARCH", "Search", True],
    ["control-center", "BAR_SHOW_CONTROL_CENTER", "Control Center", True],
    ["notifications", "BAR_SHOW_NOTIFICATIONS", "Notifications", True]
]

RIGHT_ORDER = ["tray", "cpu", "memory", "traffic", "keyboard", "network", "sound", "battery",
    "search", "control-center", "notifications"]

function right_order(value):
    order = []
    for id in value.strip().strip("\"'").split(","):
        if id in RIGHT_ORDER and id not in order:
            order.append(id)
        end
    end
    return order + [id for id in RIGHT_ORDER if id not in order]
end

# Vyska listy z hodnot appearance.conf (chybejici nebo mimo rozsah = vychozi)
function height(conf):
    value = conf.get("BAR_HEIGHT", "").strip().strip("\"'")
    if not text.is_digits(value) or len(value) > 3 or Int(value) < HEIGHT_MIN or Int(value) > HEIGHT_MAX:
        return HEIGHT
    end
    return Int(value)
end

# Rozmer navrzeny pro vychozi listu na liste vysoke bar_height
function scaled(size, bar_height):
    return Int(Float(size) * (1.0 + 0.6 * (Float(bar_height) / Float(HEIGHT) - 1.0)) + 0.5)
end

function enabled(conf, item):
    value = conf.get(item[1], "").strip()
    if len(value) >= 2 and (value[0] == "\"" or value[0] == "'"):
        value = value[1:-1]
    end
    if value == "0" or value == "1":
        return value == "1"
    end
    return item[3]
end
