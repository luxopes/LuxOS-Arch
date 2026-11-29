# LuxOS - Nastaveni > Wi-Fi: seznam siti jako v macOS (nad sdilenim QR kodem). Prepinac Wi-Fi, aktualni sit
# (Podrobnosti, Odpojit), zname site (ulozene profily; v dosahu se silou signalu) a ostatni site v dosahu
# (zamek u zabezpecenych). Pripojeni k nove siti: otevrena hned, WPA heslem, 802.1X uzivatelem a heslem -
# stejne dialogy jako Nastaveni > Ulozene site (luxos_page_connections), hesla jen pres passwd-file.
#   call wifilist.build(box, window, on_share)   on_share: volani tlacitka Sdilet (QR kod nize na strance)
#   call wifilist.refresh()                      pri zobrazeni stranky a po zmenach
load env
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_text as text
load luxos_settings_ui as ui
load luxos_page_connections as conn

W = {"box": 0, "window": 0, "job": 0, "radio": None, "scan": [], "saved": [], "pending": 0, "busy": False,
     "status": "", "switch": 0}

function nmcli():
    return env.get("LUXOS_NMCLI", "nmcli")
end

function run(args, handler, data):
    call glib.spawn_capture(["sh", "-c", "LC_ALL=C exec \"$@\" 2>&1", "nmcli", nmcli()] + args, handler, data)
end

function build(box, window):
    W["box"] = box
    W["window"] = window
    conn.app["window"] = window
    conn.app["on_change"] = refresh
    conn.app["on_status"] = on_status
    call gtk.box_pack_start(box, ui.label(i18n.T("Loading…"), "dim"), False, False, 0)
    return 0
end

function on_status(message):
    W["status"] = message
    call render()
    return 0
end

# ---- nacteni: radio, ulozene profily, site v dosahu (tri nmcli soubezne) ------------------------------------------

function refresh():
    if W["box"] == 0:
        return 0
    end
    W["job"] += 1
    W["pending"] = 3
    call run(["-t", "radio", "wifi"], on_radio, W["job"])
    call run(["-t", "-f", "NAME,UUID,TYPE,TIMESTAMP,ACTIVE,DEVICE", "connection", "show"], on_saved, W["job"])
    call run(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto"], on_scan, W["job"])
    return 0
end

function part_done(job):
    if job != W["job"]:
        return 0
    end
    W["pending"] -= 1
    if W["pending"] <= 0:
        call render()
    end
    return 0
end

function on_radio(job, output, status):
    if job == W["job"]:
        W["radio"] = output.strip() == "enabled" if status == 0 else None
    end
    return part_done(job)
end

function on_saved(job, output, status):
    if job == W["job"]:
        saved = []
        for line in output.split("\n"):
            f = conn.fields(line)
            if len(f) >= 6 and f[2] == "802-11-wireless":
                saved.append({"name": f[0], "uuid": f[1], "type": f[2], "ts": text.to_int(f[3], 0), "active": f[4] == "yes",
                              "device": f[5], "group": "wifi"})
            end
        end
        W["saved"] = saved
    end
    return part_done(job)
end

# Jedna polozka na SSID (nejsilnejsi pristupovy bod), skryte site bez nazvu ven
function on_scan(job, output, status):
    if job == W["job"]:
        best = {}
        for line in output.split("\n"):
            f = conn.fields(line)
            if len(f) < 4 or f[1] == "":
                continue
            end
            signal = text.to_int(f[2], 0)
            old = best.get(f[1], None)
            if old == None or signal > old["signal"]:
                best[f[1]] = {"ssid": f[1], "signal": signal, "security": f[3], "in_use": f[0] == "*"}
            end
        end
        W["scan"] = [best[k] for k in best.keys()]
    end
    return part_done(job)
end

# ---- vykresleni ---------------------------------------------------------------------------------------------------

function bars(signal):
    if signal >= 75:
        return "network-wireless-signal-excellent-symbolic"
    elif signal >= 50:
        return "network-wireless-signal-good-symbolic"
    elif signal >= 25:
        return "network-wireless-signal-ok-symbolic"
    end
    return "network-wireless-signal-weak-symbolic"
end

function secured(security):
    s = security.strip()
    return s != "" and s != "--"
end

function signal_widget(net):
    box = gtk.box_new(gtk.HORIZONTAL, 4)
    if secured(net["security"]):
        call gtk.box_pack_start(box, gtk.image_new_from_icon_name("network-wireless-encrypted-symbolic", 1), False, False, 0)
    end
    call gtk.box_pack_start(box, gtk.image_new_from_icon_name(bars(net["signal"]), 1), False, False, 0)
    return box
end

function button(label_text, handler, data):
    b = gtk.button_new(label_text)
    call glib.connect_data(b, "clicked", 0, handler, data)
    return b
end

function sort_nets(nets):
    keys = [String(2000 - n["signal"]) + n["ssid"].lower() for n in nets]
    order = sorted([keys[i] + "\t" + String(i) for i in range(len(nets))])
    return [nets[Int(k.split("\t")[1])] for k in order]
end

function render():
    box = W["box"]
    if box == 0:
        return 0
    end
    for child in gtk.container_get_children(box):
        call gtk.widget_destroy(child)
    end
    g = ui.group(box, i18n.T("Wi-Fi"))
    sw = ui.switch(W["radio"] == True, on_radio_switch, 0)
    call gtk.widget_set_sensitive(sw, W["radio"] != None)
    call ui.row(g, i18n.T("Wi-Fi"), "" if W["radio"] != False else i18n.T("Wi-Fi is off."), sw)
    if W["radio"] == True:
        in_range = {}
        for n in W["scan"]:
            in_range[n["ssid"]] = n
        end
        saved_names = {}
        for c in W["saved"]:
            saved_names[c["name"]] = c
        end
        current = [c for c in W["saved"] if c["active"]]
        for c in current:
            net = in_range.get(c["name"], {"ssid": c["name"], "signal": 100, "security": "WPA2", "in_use": True})
            buttons = gtk.box_new(gtk.HORIZONTAL, 6)
            call gtk.box_pack_start(buttons, signal_widget(net), False, False, 4)
            call gtk.box_pack_start(buttons, button(i18n.T("Details…"), on_details, c), False, False, 0)
            call gtk.box_pack_start(buttons, button(i18n.T("Disconnect"), on_down, c), False, False, 0)
            call ui.row(g, c["name"], i18n.T("Connected"), buttons)
        end
        known = [c for c in W["saved"] if not c["active"]]
        if len(known) > 0:
            g = ui.group(box, i18n.T("Known Networks"))
            for c in known:
                net = in_range.get(c["name"], None)
                buttons = gtk.box_new(gtk.HORIZONTAL, 6)
                if net != None:
                    call gtk.box_pack_start(buttons, signal_widget(net), False, False, 4)
                    call gtk.box_pack_start(buttons, button(i18n.T("Connect"), on_up, c), False, False, 0)
                end
                call gtk.box_pack_start(buttons, button(i18n.T("Details…"), on_details, c), False, False, 0)
                hint = i18n.T("In range") if net != None else i18n.TF("Last used: %s", [conn.last_used(c["ts"])])
                call ui.row(g, c["name"], hint, buttons)
            end
        end
        others = sort_nets([n for n in W["scan"] if not (n["ssid"] in saved_names)])
        g = ui.group(box, i18n.T("Other Networks"))
        if len(others) == 0:
            call ui.row(g, i18n.T("No other networks in range"), "", 0)
        end
        for n in others:
            buttons = gtk.box_new(gtk.HORIZONTAL, 6)
            call gtk.box_pack_start(buttons, signal_widget(n), False, False, 4)
            call gtk.box_pack_start(buttons, button(i18n.T("Connect"), on_join_visible, n), False, False, 0)
            hint = i18n.T("Open network") if not secured(n["security"]) else n["security"]
            call ui.row(g, n["ssid"], hint, buttons)
        end
    end
    foot = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_set_margins(foot, 0, 0, 14, 0)
    call gtk.box_pack_start(foot, button(i18n.T("Join Other Network…"), on_join_other, 0), False, False, 0)
    call gtk.box_pack_start(foot, button(i18n.T("Saved Networks…"), on_saved_page, 0), False, False, 0)
    call gtk.box_pack_start(foot, button(i18n.T("Refresh"), on_refresh, 0), False, False, 0)
    call gtk.box_pack_start(box, foot, False, False, 0)
    if W["status"] != "":
        call gtk.box_pack_start(box, ui.label(W["status"], "dim"), False, False, 6)
    end
    call gtk.widget_show_all(box)
    return 0
end

# ---- akce ---------------------------------------------------------------------------------------------------------

function on_radio_switch(unused, on):
    W["status"] = ""
    call run(["radio", "wifi", "on" if on else "off"], on_action_done, "radio")
    return 0
end

function on_up(c, b):
    W["status"] = i18n.TF("Connecting to %s…", [c["name"]])
    call render()
    call run(["connection", "up", "uuid", c["uuid"]], on_action_done, "up")
    return 0
end

function on_down(c, b):
    call run(["connection", "down", "uuid", c["uuid"]], on_action_done, "down")
    return 0
end

function on_action_done(what, output, status):
    W["status"] = ""
    if status != 0:
        message = "Could not connect: %s" if what == "up" else "Could not disconnect: %s"
        W["status"] = i18n.TF(message, [conn.first_error(output)])
    end
    # radio: nmcli po zapnuti chvili jeste nevidi site
    if what == "radio":
        call glib.timeout_add(1500, refresh_later)
        return 0
    end
    return refresh()
end

function refresh_later():
    call refresh()
    return False
end

function on_details(c, b):
    return conn.on_details(c, b)
end

# Sit v dosahu: otevrena hned, jinak dialog s predvyplnenym nazvem a zabezpecenim
function on_join_visible(n, b):
    if not secured(n["security"]):
        return conn.add_wifi({"ssid": n["ssid"], "kind": "none", "hidden": False, "method": "peap", "identity": "", "password": ""})
    end
    kind = "eap" if n["security"].find("802.1X") >= 0 else "psk"
    return conn.join_dialog_kind(n["ssid"], kind, False)
end

function on_join_other(unused, b):
    return conn.join_dialog_kind("", "psk", True)
end

function on_saved_page(unused, b):
    call glib.spawn_app(["luxos-settings", "connections"])
    return 0
end

function on_refresh(unused, b):
    W["status"] = ""
    return refresh()
end
