# LuxOS - Nastaveni > Ulozene site: vlastni sprava pripojeni NetworkManageru misto nm-connection-editor (okno
# GNOME "Network Connections" v cizim vzhledu). Seznam ulozenych pripojeni (Wi-Fi, Ethernet, VPN, ostatni) s casem
# posledniho pouziti, Pripojit/Odpojit, Podrobnosti (pripojovat automaticky, merene pripojeni, Sporic dat v teto
# siti, IPv4 automaticky nebo rucne, vlastni DNS, zapomenout sit) a Pripojit k jine siti (skryta sit, WPA Personal, podnikova 802.1X
# PEAP/TTLS - lista ji otevira pro site 802.1X: luxos-settings connections --join SSID).
#
# Vse pres nmcli (LUXOS_NMCLI pro testy) asynchronne; zmena systemoveho pripojeni muze pozadat o heslo spravce
# (polkit, agent relace). Hesla nikdy v argumentech prikazu: `nmcli connection up ... passwd-file SOUBOR`
# (soukromy soubor 0600 v XDG_RUNTIME_DIR, smazany hned po pripojeni).
load env
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk
load luxos_i18n as i18n
load luxos_text as text
load luxos_settings_ui as ui

# on_change: volani po kazde zmene (stranka Wi-Fi pouziva stejne dialogy a obnovi si seznam sama)
app = {"window": 0, "list": 0, "job": 0, "conns": [], "status": 0, "join": False, "join_ssid": "", "on_change": None,
       "details": None}

function changed():
    f = app["on_change"]
    if f != None:
        call f()
    end
    return 0
end

GROUPS = [["wifi", "Wi-Fi"], ["ethernet", "Ethernet"], ["vpn", "VPN"], ["other", "Other"]]

function nmcli():
    return env.get("LUXOS_NMCLI", "nmcli")
end

# nmcli bez prekladu, chyby (stderr) do vystupu
function run_nmcli(args, handler, data):
    call glib.spawn_capture(["sh", "-c", "LC_ALL=C exec \"$@\" 2>&1", "nmcli", nmcli()] + args, handler, data)
end

# Pole radku `nmcli -t` (oddelovac ":", v hodnotach escapovane "\:" a "\\")
function fields(line):
    out = []
    cur = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur = cur + line[i + 1]
            i += 2
            continue
        end
        if ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur = cur + ch
        end
        i += 1
    end
    out.append(cur)
    return out
end

function group_of(kind):
    if kind == "802-11-wireless":
        return "wifi"
    elif kind == "802-3-ethernet":
        return "ethernet"
    elif kind == "vpn" or kind == "wireguard":
        return "vpn"
    end
    return "other"
end

function last_used(ts):
    if ts <= 0:
        return i18n.T("Never")
    end
    age = Int(glib.now()) - ts
    if age < 60:
        return i18n.T("Just now")
    elif age < 3600:
        return i18n.TF("%d min ago", [age // 60])
    elif age < 86400:
        return i18n.TF("%d h ago", [age // 3600])
    end
    return i18n.TF("%d days ago", [age // 86400])
end

function first_error(output):
    for line in output.split("\n"):
        line = line.strip()
        if line != "":
            return line.replace("Error: ", "")
        end
    end
    return ""
end

function set_status(message):
    f = app.get("on_status", None)
    if f != None:
        call f(message)
    end
    if app["status"] != 0:
        call gtk.label_set_text(app["status"], message)
        call gtk.widget_set_visible(app["status"], message != "")
    end
    return 0
end

# ---- seznam ----------------------------------------------------------------------------------------------------

function load():
    app["job"] += 1
    call run_nmcli(["-t", "-f", "NAME,UUID,TYPE,TIMESTAMP,ACTIVE,DEVICE", "connection", "show"], on_list, app["job"])
    return 0
end

function on_list(job, output, status):
    if job != app["job"]:
        return 0
    end
    conns = []
    if status == 0:
        for line in output.split("\n"):
            f = fields(line)
            if len(f) < 6 or f[2] == "loopback" or f[1] == "":
                continue
            end
            ts = text.to_int(f[3], 0)
            conns.append({"name": f[0], "uuid": f[1], "type": f[2], "ts": ts, "active": f[4] == "yes",
                          "device": f[5], "group": group_of(f[2])})
        end
    end
    app["conns"] = conns
    call render(status == 0, output)
    if app["join"]:
        app["join"] = False
        call join_dialog(app["join_ssid"], True)
    end
    return 0
end

function sort_key(c):
    age = String(19999999999 - c["ts"])
    return ("0" if c["active"] else "1") + age + c["name"].lower()
end

function render(ok, output):
    call changed()
    if app["list"] == 0:
        return 0
    end
    for child in gtk.container_get_children(app["list"]):
        call gtk.widget_destroy(child)
    end
    box = app["list"]
    if not ok:
        call gtk.box_pack_start(box, ui.label(i18n.TF("NetworkManager is not available: %s", [first_error(output)]), "dim"), False, False, 0)
    end
    for grp in GROUPS:
        items = [c for c in app["conns"] if c["group"] == grp[0]]
        if len(items) == 0:
            continue
        end
        keys = [sort_key(c) for c in items]
        order = sorted([keys[i] + "\t" + String(i) for i in range(len(items))])
        g = ui.group(box, i18n.T(grp[1]))
        for k in order:
            c = items[Int(k.split("\t")[1])]
            hint = i18n.T("Connected") if c["active"] else i18n.TF("Last used: %s", [last_used(c["ts"])])
            buttons = gtk.box_new(gtk.HORIZONTAL, 6)
            toggle = gtk.button_new(i18n.T("Disconnect") if c["active"] else i18n.T("Connect"))
            call glib.connect_data(toggle, "clicked", 0, on_toggle, c)
            call gtk.box_pack_start(buttons, toggle, False, False, 0)
            details = gtk.button_new(i18n.T("Details…"))
            call glib.connect_data(details, "clicked", 0, on_details, c)
            call gtk.box_pack_start(buttons, details, False, False, 0)
            call ui.row(g, c["name"], hint, buttons)
        end
    end
    foot = gtk.box_new(gtk.HORIZONTAL, 8)
    call gtk.widget_set_margins(foot, 0, 0, 14, 0)
    join = gtk.button_new(i18n.T("Join Other Network…"))
    call glib.connect_data(join, "clicked", 0, on_join, 0)
    call gtk.box_pack_start(foot, join, False, False, 0)
    call gtk.box_pack_start(box, foot, False, False, 0)
    app["status"] = ui.label("", "dim")
    call gtk.widget_set_margins(app["status"], 0, 0, 8, 0)
    call gtk.box_pack_start(box, app["status"], False, False, 0)
    call gtk.widget_show_all(box)
    call gtk.widget_hide(app["status"])
    return 0
end

function on_toggle(c, button):
    call gtk.widget_set_sensitive(button, False)
    call set_status("")
    verb = "down" if c["active"] else "up"
    call run_nmcli(["connection", verb, "uuid", c["uuid"]], on_done, [c, verb])
    return 0
end

function on_done(data, output, status):
    if status != 0:
        what = "Could not connect: %s" if data[1] == "up" else "Could not disconnect: %s"
        call load()
        call set_status(i18n.TF(what, [first_error(output)]))
        return 0
    end
    return load()
end

# ---- podrobnosti -------------------------------------------------------------------------------------------------

DETAIL_FIELDS = "connection.autoconnect,connection.metered,ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns"

function on_details(c, button):
    call run_nmcli(["-t", "-f", DETAIL_FIELDS, "connection", "show", "uuid", c["uuid"]], on_detail_values, c)
    return 0
end

function on_detail_values(c, output, status):
    if status != 0:
        return set_status(i18n.TF("Could not read the connection: %s", [first_error(output)]))
    end
    values = {}
    for line in output.split("\n"):
        cut = line.find(":")
        if cut > 0:
            values[line[0:cut]] = line[cut + 1:].replace("\\:", ":").strip()
        end
    end
    return details_dialog(c, values)
end

function valid_ipv4(value):
    parts = value.split(".")
    if len(parts) != 4:
        return False
    end
    for p in parts:
        if not text.is_digits(p) or len(p) > 3 or Int(p) > 255:
            return False
        end
    end
    return True
end

# "192.168.1.20/24" (bez prefixu /24) nebo None
function valid_address(value):
    value = value.strip()
    cut = value.find("/")
    if cut < 0:
        return (value + "/24") if valid_ipv4(value) else None
    end
    prefix = value[cut + 1:]
    if valid_ipv4(value[0:cut]) and text.is_digits(prefix) and Int(prefix) >= 1 and Int(prefix) <= 32:
        return value
    end
    return None
end

function dns_list(value):
    out = []
    for part in value.replace(" ", ",").split(","):
        part = part.strip()
        if part != "":
            out.append(part)
        end
    end
    return out
end

# ---- Sporic dat v teto siti (luxos-datasaver network on|off UUID, seznam v ~/.config/luxos/datasaver-networks) ----

function datasaver_networks_path():
    base = env.get("XDG_CONFIG_HOME", "")
    if base == None or base == "":
        base = glib.home_dir() + "/.config"
    end
    return base + "/luxos/datasaver-networks"
end

function datasaver_on(uuid):
    path = datasaver_networks_path()
    if not exists(path):
        return False
    end
    for line in glib.read_text(path).split("\n"):
        if line.strip() == uuid:
            return True
        end
    end
    return False
end

function set_datasaver(uuid, on):
    if on != datasaver_on(uuid):
        call glib.spawn_quiet([env.get("LUXOS_DATASAVER", "luxos-datasaver"), "network", "on" if on else "off", uuid])
    end
    return 0
end

function field_row(grid, row, title, widget):
    l = gtk.label_new(title)
    call gtk.label_set_xalign(l, 0)
    call gtk.grid_attach(grid, l, 0, row, 1, 1)
    call gtk.widget_set_hexpand(widget, True)
    call gtk.grid_attach(grid, widget, 1, row, 1, 1)
    return widget
end

function entry_with(value, placeholder):
    e = gtk.entry_new()
    call gtk.entry_set_text(e, value if value != "--" else "")
    call gtk.entry_set_placeholder_text(e, placeholder)
    return e
end

function on_method_changed(fields_list, combo):
    manual = ui.combo_active_id(combo) == "manual"
    for w in fields_list:
        call gtk.widget_set_sensitive(w, manual)
    end
    return 0
end

function details_dialog(c, values):
    dialog = gtk.dialog_new()
    call gtk.window_set_title(dialog, c["name"])
    call gtk.window_set_transient_for(dialog, app["window"])
    call gtk.window_set_modal(dialog, True)
    call gtk.window_set_default_size(dialog, 440, -1)
    forget = gtk.dialog_add_button(dialog, i18n.T("Forget Network"), 2)
    call gtk.widget_add_class(forget, "destructive-action")
    call gtk.dialog_add_button(dialog, i18n.T("Cancel"), 0)
    save = gtk.dialog_add_button(dialog, i18n.T("Save"), 1)
    call gtk.widget_add_class(save, "suggested-action")
    area = gtk.dialog_get_content_area(dialog)
    call gtk.container_set_border_width(area, 14)
    call gtk.box_set_spacing(area, 10)
    grid = gtk.grid_new()
    call gtk.grid_set_row_spacing(grid, 8)
    call gtk.grid_set_column_spacing(grid, 12)
    call gtk.box_pack_start(area, grid, False, False, 0)
    auto = gtk.switch_new()
    call gtk.switch_set_active(auto, values.get("connection.autoconnect", "yes") == "yes")
    call gtk.widget_set_halign(auto, gtk.ALIGN_START)
    call field_row(grid, 0, i18n.T("Connect automatically"), auto)
    metered = gtk.switch_new()
    call gtk.switch_set_active(metered, values.get("connection.metered", "").startswith("yes"))
    call gtk.widget_set_halign(metered, gtk.ALIGN_START)
    call field_row(grid, 1, i18n.T("Metered connection"), metered)
    hint = ui.label(i18n.T("Limits background downloads and updates on this network."), "dim")
    call gtk.grid_attach(grid, hint, 1, 2, 1, 1)
    saver = gtk.switch_new()
    call gtk.switch_set_active(saver, datasaver_on(c["uuid"]))
    call gtk.widget_set_halign(saver, gtk.ALIGN_START)
    call field_row(grid, 3, i18n.T("Turn on Data Saver"), saver)
    saver_hint = ui.label(i18n.T("Data Saver turns on by itself when you connect to this network and off when you leave it."), "dim")
    call gtk.label_set_line_wrap(saver_hint, True)
    call gtk.label_set_max_width_chars(saver_hint, 40)
    call gtk.grid_attach(grid, saver_hint, 1, 4, 1, 1)
    method = values.get("ipv4.method", "auto")
    combo = gtk.combo_box_text_new()
    call gtk.combo_box_text_append(combo, "auto", i18n.T("Automatic (DHCP)"))
    call gtk.combo_box_text_append(combo, "manual", i18n.T("Manual"))
    call ui.combo_set_active_id(combo, "manual" if method == "manual" else "auto")
    call field_row(grid, 5, i18n.T("IP address"), combo)
    address = field_row(grid, 6, "", entry_with(values.get("ipv4.addresses", "").split(",")[0], "192.168.1.20/24"))
    gateway = field_row(grid, 7, i18n.T("Gateway"), entry_with(values.get("ipv4.gateway", ""), "192.168.1.1"))
    dns = field_row(grid, 8, i18n.T("DNS servers"), entry_with(values.get("ipv4.dns", "").replace(",", ", "), i18n.T("Automatic")))
    error = ui.label("", "dim")
    call gtk.box_pack_start(area, error, False, False, 0)
    call glib.connect_data(combo, "changed", 0, on_method_changed, [address, gateway])
    call on_method_changed([address, gateway], combo)
    call gtk.widget_show_all(dialog)
    app["details"] = {"dialog": dialog, "saver": saver}
    while True:
        answer = gtk.dialog_run(dialog)
        if answer == 2:
            call gtk.widget_destroy(dialog)
            return forget_network(c)
        end
        if answer != 1:
            break
        end
        args = ["connection", "modify", "uuid", c["uuid"],
                "connection.autoconnect", "yes" if gtk.switch_get_active(auto) else "no",
                "connection.metered", "yes" if gtk.switch_get_active(metered) else "unknown"]
        if ui.combo_active_id(combo) == "manual":
            addr = valid_address(gtk.entry_get_text(address))
            gw = gtk.entry_get_text(gateway).strip()
            if addr == None or (gw != "" and not valid_ipv4(gw)):
                call gtk.label_set_text(error, i18n.T("Enter a valid IPv4 address, for example 192.168.1.20/24."))
                continue
            end
            args = args + ["ipv4.method", "manual", "ipv4.addresses", addr, "ipv4.gateway", gw]
        else:
            args = args + ["ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", ""]
        end
        servers = dns_list(gtk.entry_get_text(dns))
        bad = [s for s in servers if not valid_ipv4(s)]
        if len(bad) > 0:
            call gtk.label_set_text(error, i18n.TF("Not a valid DNS server: %s", [bad[0]]))
            continue
        end
        if len(servers) > 0:
            args = args + ["ipv4.dns", ",".join(servers), "ipv4.ignore-auto-dns", "yes"]
        else:
            args = args + ["ipv4.dns", "", "ipv4.ignore-auto-dns", "no"]
        end
        call set_datasaver(c["uuid"], gtk.switch_get_active(saver))
        call run_nmcli(args, on_modified, c)
        break
    end
    app["details"] = None
    call gtk.widget_destroy(dialog)
    return 0
end

function on_modified(c, output, status):
    if status != 0:
        return set_status(i18n.TF("Could not save the changes: %s", [first_error(output)]))
    end
    # aktivni pripojeni: zmena hned (jinak az pri dalsim pripojeni)
    if c["active"] and c["device"] != "":
        call run_nmcli(["device", "reapply", c["device"]], on_reapplied, c)
        return 0
    end
    return load()
end

function on_reapplied(c, output, status):
    return load()
end

function forget_network(c):
    dialog = gtk.dialog_new()
    call gtk.window_set_title(dialog, "")
    call gtk.window_set_transient_for(dialog, app["window"])
    call gtk.window_set_modal(dialog, True)
    area = gtk.dialog_get_content_area(dialog)
    call gtk.container_set_border_width(area, 14)
    call gtk.box_set_spacing(area, 10)
    head = gtk.label_new("")
    call gtk.label_set_markup(head, "<big><b>" + glib.markup_escape(i18n.TF("Forget “%s”?", [c["name"]])) + "</b></big>")
    call gtk.label_set_line_wrap(head, True)
    call gtk.box_pack_start(area, head, False, False, 0)
    call gtk.box_pack_start(area, ui.label(i18n.T("The computer will no longer connect to this network by itself. You can join it again later."), ""), False, False, 0)
    call gtk.dialog_add_button(dialog, i18n.T("Cancel"), 0)
    b = gtk.dialog_add_button(dialog, i18n.T("Forget Network"), 1)
    call gtk.widget_add_class(b, "destructive-action")
    call gtk.widget_show_all(area)
    answer = gtk.dialog_run(dialog)
    call gtk.widget_destroy(dialog)
    if answer == 1:
        call run_nmcli(["connection", "delete", "uuid", c["uuid"]], on_deleted, c)
    end
    return 0
end

function on_deleted(c, output, status):
    call load()
    if status != 0:
        call set_status(i18n.TF("Could not forget the network: %s", [first_error(output)]))
    end
    return 0
end

# ---- pripojit k jine siti ----------------------------------------------------------------------------------------

function on_join(unused, button):
    return join_dialog("", False)
end

function on_security_changed(parts, combo):
    kind = ui.combo_active_id(combo)
    for w in parts["password_row"]:
        call gtk.widget_set_visible(w, kind != "none")
    end
    for w in parts["enterprise"]:
        call gtk.widget_set_visible(w, kind == "eap")
    end
    return 0
end

function join_dialog(ssid, enterprise):
    return join_dialog_kind(ssid, "eap" if enterprise else "psk", ssid == "")
end

# Hidden = sit neni v dosahu videt (vychozi pri rucnim zadani nazvu); viditelna sit ze seznamu (Wi-Fi, lista) ne
function join_dialog_kind(ssid, kind_default, hidden_default):
    dialog = gtk.dialog_new()
    call gtk.window_set_title(dialog, i18n.T("Join Other Network"))
    call gtk.window_set_transient_for(dialog, app["window"])
    call gtk.window_set_modal(dialog, True)
    call gtk.window_set_default_size(dialog, 440, -1)
    call gtk.dialog_add_button(dialog, i18n.T("Cancel"), 0)
    ok = gtk.dialog_add_button(dialog, i18n.T("Connect"), 1)
    call gtk.widget_add_class(ok, "suggested-action")
    area = gtk.dialog_get_content_area(dialog)
    call gtk.container_set_border_width(area, 14)
    call gtk.box_set_spacing(area, 10)
    grid = gtk.grid_new()
    call gtk.grid_set_row_spacing(grid, 8)
    call gtk.grid_set_column_spacing(grid, 12)
    call gtk.box_pack_start(area, grid, False, False, 0)
    name = field_row(grid, 0, i18n.T("Network name"), entry_with(ssid, ""))
    hidden = gtk.switch_new()
    call gtk.switch_set_active(hidden, hidden_default)
    call gtk.widget_set_halign(hidden, gtk.ALIGN_START)
    call field_row(grid, 1, i18n.T("Hidden network"), hidden)
    security = gtk.combo_box_text_new()
    call gtk.combo_box_text_append(security, "psk", i18n.T("WPA/WPA2/WPA3 Personal"))
    call gtk.combo_box_text_append(security, "eap", i18n.T("Enterprise (802.1X)"))
    call gtk.combo_box_text_append(security, "none", i18n.T("None"))
    call ui.combo_set_active_id(security, kind_default)
    call field_row(grid, 2, i18n.T("Security"), security)
    method = gtk.combo_box_text_new()
    call gtk.combo_box_text_append(method, "peap", "PEAP")
    call gtk.combo_box_text_append(method, "ttls", "TTLS")
    call ui.combo_set_active_id(method, "peap")
    m_label = gtk.label_new(i18n.T("Method"))
    call gtk.label_set_xalign(m_label, 0)
    call gtk.grid_attach(grid, m_label, 0, 3, 1, 1)
    call gtk.grid_attach(grid, method, 1, 3, 1, 1)
    identity = entry_with("", i18n.T("User name"))
    i_label = gtk.label_new(i18n.T("Identity"))
    call gtk.label_set_xalign(i_label, 0)
    call gtk.grid_attach(grid, i_label, 0, 4, 1, 1)
    call gtk.grid_attach(grid, identity, 1, 4, 1, 1)
    password = entry_with("", "")
    call gtk.entry_set_visibility(password, False)
    p_label = gtk.label_new(i18n.T("Password"))
    call gtk.label_set_xalign(p_label, 0)
    call gtk.grid_attach(grid, p_label, 0, 5, 1, 1)
    call gtk.grid_attach(grid, password, 1, 5, 1, 1)
    error = ui.label("", "dim")
    call gtk.box_pack_start(area, error, False, False, 0)
    parts = {"password_row": [p_label, password], "enterprise": [m_label, method, i_label, identity]}
    call gtk.widget_show_all(dialog)
    call glib.connect_data(security, "changed", 0, on_security_changed, parts)
    call on_security_changed(parts, security)
    result = None
    while True:
        answer = gtk.dialog_run(dialog)
        if answer != 1:
            break
        end
        ssid_text = gtk.entry_get_text(name).strip()
        kind = ui.combo_active_id(security)
        if ssid_text == "":
            call gtk.label_set_text(error, i18n.T("Enter the network name."))
            continue
        end
        if kind == "eap" and gtk.entry_get_text(identity).strip() == "":
            call gtk.label_set_text(error, i18n.T("Enter your user name."))
            continue
        end
        result = {"ssid": ssid_text, "kind": kind, "hidden": gtk.switch_get_active(hidden),
                  "method": ui.combo_active_id(method), "identity": gtk.entry_get_text(identity).strip(),
                  "password": gtk.entry_get_text(password)}
        break
    end
    call gtk.widget_destroy(dialog)
    if result != None:
        call add_wifi(result)
    end
    return 0
end

function add_wifi(r):
    args = ["connection", "add", "type", "wifi", "con-name", r["ssid"], "ssid", r["ssid"],
            "connection.autoconnect", "yes", "802-11-wireless.hidden", "yes" if r["hidden"] else "no"]
    secret = ""
    if r["kind"] == "psk":
        args = args + ["wifi-sec.key-mgmt", "wpa-psk"]
        secret = "802-11-wireless-security.psk:" + r["password"]
    elif r["kind"] == "eap":
        args = args + ["wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", r["method"], "802-1x.phase2-auth", "mschapv2",
                       "802-1x.identity", r["identity"]]
        secret = "802-1x.password:" + r["password"]
    end
    call set_status(i18n.TF("Connecting to %s…", [r["ssid"]]))
    call run_nmcli(args, on_added, [r, secret])
    return 0
end

function on_added(data, output, status):
    if status != 0:
        return set_status(i18n.TF("Could not connect: %s", [first_error(output)]))
    end
    # "Connection 'X' (uuid) successfully added."
    uuid = ""
    a = text.rfind(output, "(")
    b = text.rfind(output, ")")
    if a >= 0 and b > a:
        uuid = output[a + 1:b]
    end
    args = ["connection", "up", "uuid", uuid]
    path = ""
    if data[1] != "":
        path = glib.user_runtime_dir() + "/luxos-join-" + String(glib.getpid()) + ".secrets"
        if ui.write_private(path, data[1] + "\n"):
            args = args + ["passwd-file", path]
        else:
            path = ""
        end
    end
    call run_nmcli(args, on_joined, [data[0], uuid, path])
    return 0
end

function on_joined(data, output, status):
    if data[2] != "":
        call glib.unlink(data[2])
    end
    if status != 0:
        # spatne heslo apod.: neuplny profil smazat, at nezustane v seznamu
        call run_nmcli(["connection", "delete", "uuid", data[1]], on_cleanup, 0)
        return set_status(i18n.TF("Could not connect: %s", [first_error(output)]))
    end
    return load()
end

function on_cleanup(unused, output, status):
    return load()
end

# ---- stranka -----------------------------------------------------------------------------------------------------

function build(host):
    app["window"] = host["window"]
    page = ui.page_box()
    app["list"] = gtk.box_new(gtk.VERTICAL, 0)
    call gtk.box_pack_start(page, app["list"], False, False, 0)
    call gtk.box_pack_start(app["list"], ui.label(i18n.T("Loading…"), "dim"), False, False, 0)
    return page
end

# luxos-settings connections [--join SSID]: lista (sit 802.1X) otevre rovnou pripojeni podnikove site
function show(host):
    args = host.get("args", [])
    if "--join" in args:
        i = args.index("--join")
        app["join"] = True
        app["join_ssid"] = args[i + 1] if i + 1 < len(args) else ""
    end
    return load()
end

function leave(host):
    app["job"] += 1
    return 0
end

# Testy: "join SSID|psk|heslo", "forget UUID", "toggle UUID", "details UUID" (Podrobnosti; dialog bezi ve vlastni
# smycce, dalsi prikazy skriptu v ni pokracuji), "details-saver on|off", "details-save"
function test(command, rest):
    d = app["details"]
    if command == "details-saver" and d != None:
        call gtk.switch_set_active(d["saver"], rest.strip() == "on")
        return True
    elif command == "details-save" and d != None:
        call gtk.dialog_response(d["dialog"], 1)
        return True
    elif command == "details":
        for c in app["conns"]:
            if c["uuid"] == rest.strip():
                call on_details(c, 0)
            end
        end
        return True
    end
    if command == "join":
        p = rest.split("|")
        call add_wifi({"ssid": p[0], "kind": p[1], "hidden": False, "method": "peap", "identity": p[3] if len(p) > 3 else "",
                       "password": p[2] if len(p) > 2 else ""})
        return True
    elif command == "forget" or command == "toggle":
        for c in app["conns"]:
            if c["uuid"] == rest.strip():
                if command == "forget":
                    call run_nmcli(["connection", "delete", "uuid", c["uuid"]], on_deleted, c)
                else:
                    call on_toggle(c, gtk.button_new(""))
                end
            end
        end
        return True
    end
    return False
end
