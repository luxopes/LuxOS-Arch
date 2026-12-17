# LuxOS - zamek obrazovky na Waylandu (1.1.0): ext-session-lock-v1, jedna zamykaci plocha na monitor (i pripojeny
# za zamceni), kresba cairem (luxos_lock_draw, spolecna s prihlasovaci obrazovkou). Nahrazuje xfce4-screensaver
# s luxos-lock-ui.c a vypada stejne (luxos_lock_draw). V klidu tapeta a hodiny, nebo setric vybrany v nastaveni
# xfce4-screensaver (luxos_saver, stejne jako X11 setric luxos-screensaver); klavesa, klik nebo dotek ukaze
# vyzvu k heslu (prvni znak uz je v poli), po LOCK["idle_after"] bez vstupu s prazdnym polem se vrati klid. Klik na
# rozlozeni prepne rozlozeni, na sipku odesle heslo; Uspat / Restartovat / Vypnout podle logind (CanSuspend, ...).
#
#   luxos-lock            zamknout hned; konci po odemceni (kod 0)
#   luxos-lock --notify   navic radek "ready" na stdout, az je zamceno a kazdy monitor ma nakreslenou plochu
#   --screen-off-ms=N     po N ms necinnosti kompozitor vypne obrazovku (luxos-lock-session): zamek pak nekresli
#                         (luxos-lock-session ceka na nej pred uspanim)
# Kody: 0 odemceno, 1 chyba (kompozitor skoncil), 2 kompozitor zamek neumi, 3 zamek odmitnut (uz zamceno).
#
# Bezpecnost: PAM bezi v oddelenem programu luxos-auth (jeden proces na pokus), heslo nikdy neni v LSL: znaky drzi
# libluxos-wl v zamcenem bufferu a posle je primo do roury pomocnika (wl.lock_secret_write). Kdyz zamek spadne,
# kompozitor obrazovku dal zakryva (ext-session-lock) a luxos-lock-session spusti novy zamek. Odemyka jen
# uspesne overeni nebo signal Unlock od logind (loginctl unlock-session, vyzaduje opravneni).
# Otisk prstu bezi soubezne s heslem (sluzba luxos-lock-fingerprint, je-li pam_fprintd); neuspesny otisk
# se do pam_faillock nepocita.
#
# Testy: LUXOS_LOCK_AUTH (jiny luxos-auth, napr. s napodobenym PAM), LUXOS_LOCK_FPRINT_MODULE (misto
# /usr/lib/security/pam_fprintd.so), LUXOS_LOCK_POWER_SUPPLY (misto /sys/class/power_supply),
# LUXOS_LOCK_NET (misto /sys/class/net), LUXOS_LOCK_PROMPT_MS (vyzva -> klid), LUXOS_LOCK_NOW="HH:MM" (pevne hodiny), LUXOS_LOCK_DEMO_NAME (jmeno na
# snimcich), LUXOS_LOCK_SAVER=styl (klid jako setric, misto nastaveni), LUXOS_LOCK_POWER=fake (tlacitka napajeni bez logind, klik jen do stopy), LUXOS_LOCK_TRACE=1 (udalosti na stdout).
load env, cairo, glib, gio, gtk, math
load luxos_glib as lglib
load luxos_gio as lgio
load luxos_sys
load luxos_text as text
load luxos_i18n as i18n
load luxos_wl as wl
load luxos_material as material
load luxos_lock_draw as draw
load luxos_lock_sys as sys
load luxos_tokens as tokens
load luxos_xfconf as xfconf
load luxos_saver as saver

AUTH = "/usr/lib/luxos/luxos-auth"
FPRINT_MODULE = "/usr/lib/security/pam_fprintd.so"
GREETER_CONF = "/etc/lightdm/luxos-greeter.conf"
KEY_RETURN = 65293
KEY_KP_ENTER = 65421
KEY_ESCAPE = 65307
LOGIN1 = "org.freedesktop.login1"
SWITCH = "cz.luxos.SessionSwitch"
SWITCH_PATH = "/cz/luxos/SessionSwitch"
LIVE_USER = exists("/run/archiso") and sys.user_name() == "lux"

notify = False
screen_off_ms = 0
for i in range(1, arg_count()):
    if arg(i) == "--notify":
        notify = True
    elif arg(i).startswith("--screen-off-ms="):
        screen_off_ms = text.to_int(arg(i)[16:], 0)
    end
end
trace = env.get("LUXOS_LOCK_TRACE", "") == "1"
STALL_FRAMES = 30
STALL_RETRY_MS = 1000
# Animace v tempu displeje: dalsi snimek az po zobrazeni predchoziho (SURFACE_FRAME = wl_surface.frame), ne
# pevnym casovacem 16 ms (na 144 Hz displeji nesladeny s obnovovanim = trhana animace). Pojistka, kdyby
# kompozitor snimek nepotvrdil (vypnuta obrazovka): FRAME_FALLBACK_MS.
FRAME_FALLBACK_MS = 100
# Chvili po zamceni se vyzva jednou nakresli mimo obrazovku (pisma, avatar, sklo poprve): prvni snimek
# animace vyzvy jinak trval ~40 ms misto ~5 ms a animace na zacatku cukla
WARM_UP_MS = 300

# surfaces: id plochy -> [vystup, sirka, vyska, nakresleno, klic tapety, aktivni mista]
state = {"frame_wait": False, "paint_us": [], "locked": False, "unlocking": False, "ready": False, "surfaces": {}, "redraw": 0, "frame_timer": 0, "soft_timer": 0, "stalled": 0, "dark": False, "dark_watch": 0,
         "auth": [], "auth_error": False, "locked_hint": "", "caps_at_submit": False, "fp": [], "fp_seen": False,
         "fp_off": False, "fp_ended": 0, "system": 0, "session": "", "last_input": 0, "idle_timer": 0,
         "can": {}, "power_timer": 0, "power_tries": 0, "switching": False, "resume_on_activate": False,
         "auth_generation": 0}
# napajeni: klic kresby, dotaz a metoda logind, popisek (jako luxos-lock-ui.c)
POWER = [["suspend", "CanSuspend", "Suspend", "Sleep"], ["reboot", "CanReboot", "Reboot", "Restart"],
         ["poweroff", "CanPowerOff", "PowerOff", "Shut Down"]]
ui = draw.new_ui("lock")


function log(line):
    if trace:
        print line
    end
    return 0
end

function quit(code):
    call wl.lock_secret_clear()
    call wl.disconnect()
    call exit(code)
end

# ---- nastaveni a uzivatel ----

function load_config():
    conf = text.parse_kv(lglib.read_text(GREETER_CONF))
    state["font"] = conf.get("font", "Inter").strip()
    fmt = conf.get("clock-format", "").strip()
    if fmt == "":
        fmt = "%-H:%M"
        if i18n.lang() == "en" and conf.get("clock-24h", "").strip() != "true":
            fmt = "%-I:%M"
        end
    end
    # format uzivatele (Nastaveni > Datum a cas: CLOCK_24H v ~/.config/luxos/appearance.conf) ma prednost
    user = text.parse_kv(lglib.read_text(glib.user_config_dir() + "/luxos/appearance.conf")).get("CLOCK_24H", "").strip()
    if user == "yes":
        fmt = "%-H:%M"
    elif user == "no":
        fmt = "%-I:%M"
    end
    state["clock_fmt"] = fmt
    if conf.get("show-battery", "true").strip() == "false":
        state["no_battery"] = True
    end
    return 0
end

# Klid jako setric xfce4-screensaver: rezim 0 jen cerna, 1 nahodne tema ze seznamu, 2 vybrane tema
# (LUXOS_LOCK_SAVER = styl primo, testy)
function load_saver():
    style = env.get("LUXOS_LOCK_SAVER", "") if trace else ""
    if style == "":
        conf = xfconf.channel("xfce4-screensaver")
        themes = xfconf.array("xfce4-screensaver", "/saver/themes/list")
        mode = conf.get("/saver/mode", "2")
        style = saver.DEFAULT_STYLE
        if mode == "0":
            style = "blank"
        elif len(themes) > 0:
            pick = 0
            if mode == "1":
                pick = Int(glib.monotonic_time() // 1000) % len(themes)
            end
            style = saver.style_for_theme(themes[pick])
        end
    end
    ui["saver"] = style
    call log("saver " + style)
    return 0
end

function load_user():
    name = env.get("LUXOS_LOCK_DEMO_NAME", "") if trace else ""
    if name == "":
        name = sys.real_name()
    end
    if name == "" or name == "Unknown":
        name = sys.user_name()
    end
    ui["name"] = name
    paths = [glib.home_dir() + "/.face"]
    if state["system"] != 0:
        call lgio.call_async(state["system"], "org.freedesktop.Accounts", "/org/freedesktop/Accounts",
                             "org.freedesktop.Accounts", "FindUserByName", [sys.user_name()], "(s)", 2000, on_account, 0)
    end
    call load_face(paths[0])
    return 0
end

function load_face(path):
    if path != "" and exists(path):
        face = gtk.pixbuf_new_from_file_at_scale(path, 256, 256, True)
        if face != 0:
            ui["face"] = face
            call redraw()
        end
    end
    return 0
end

function on_account(data, reply, error):
    if reply != None and len(reply) > 0:
        call lgio.call_async(state["system"], "org.freedesktop.Accounts", reply[0], "org.freedesktop.DBus.Properties",
                             "Get", ["org.freedesktop.Accounts.User", "IconFile"], "(ss)", 2000, on_icon, 0)
    end
    return 0
end

function on_icon(data, reply, error):
    if reply != None and len(reply) > 0 and ui["face"] == None:
        call load_face(String(reply[0]))
    end
    return 0
end

# ---- hodiny a baterie ----

function update_clock():
    fixed = env.get("LUXOS_LOCK_NOW", "") if trace else ""
    if fixed.startswith("@"):
        # testy: cas ze souboru, at se muze behem zamceni zmenit
        fixed = lglib.read_text(fixed[1:]).strip()
    end
    if fixed != "":
        ui["clock"] = fixed
    else:
        ui["clock"] = luxos_sys.strftime_local(state["clock_fmt"])
    end
    ui["date"] = i18n.format_tm(lglib.localtime(lglib.now()), "long")
    return 0
end

function power_dir():
    path = env.get("LUXOS_LOCK_POWER_SUPPLY", "") if trace else ""
    if path == "":
        return "/sys/class/power_supply"
    end
    return path
end

function update_status():
    ui["battery"] = None
    if not state.get("no_battery", False):
        ui["battery"] = sys.battery(power_dir())
    end
    net = env.get("LUXOS_LOCK_NET", "") if trace else ""
    if net == "":
        net = "/sys/class/net"
    end
    ui["net"] = sys.network(net, "/proc/net/wireless")
    return 0
end

# Baterie a sit kazdych 5 s (jako zamek v X11): po odpojeni nabijecky zustaval blesk az do dalsi
# cele minuty. Kresli se jen pri zmene; se zhasnutou obrazovkou se jen precte stav (draw_all nic nekresli).
STATUS_EVERY_S = 5

function status_tick():
    before = [ui["battery"], ui["net"]]
    shown = [ui["clock"], ui["date"]]
    call update_status()
    # hodiny i tady: casovace GLib bezi na monotonnim case, ktery ve spanku stoji, takze minute_tick
    # by po probuzeni ukazoval cas usnuti az do konce sve zbyvajici minuty
    call update_clock()
    if [ui["battery"], ui["net"]] != before:
        if ui["battery"] != None:
            call log("battery " + String(ui["battery"][0]) + (" charging" if ui["battery"][1] else " discharging"))
        end
        call redraw()
    elif [ui["clock"], ui["date"]] != shown:
        call redraw()
    end
    return True
end

function minute_tick():
    call update_clock()
    call update_status()
    call redraw()
    call glib.timeout_add((60 - lglib.localtime(lglib.now())[5]) * 1000 + 50, minute_tick)
    return False
end

# Probuzeni ze spanku (logind PrepareForSleep false): cas, baterie a sit hned, ne az s dalsim tikem
function on_sleep_signal(sender, path, interface, signal, values):
    if len(values) > 0 and values[0] == False:
        call update_clock()
        call log("resume clock " + ui["clock"])
        call update_status()
        call redraw()
    end
    return 0
end

# ---- kresleni ----

# Tapeta vystupu v rozliseni plochy; rozmazana verze az po prvnim snimku (zamceni nesmi cekat)
function backdrop_for(s, scale):
    name = wl.output_name(s[0])
    path = material.wallpaper_path(name)
    bd = draw.backdrop(path, s[1], s[2], scale)
    if s[4] != bd["key"]:
        call log("wallpaper " + name + " " + path)
        s[4] = bd["key"]
    end
    if bd["blur"] == None and state["soft_timer"] == 0:
        state["soft_timer"] = glib.timeout_add(30, prepare_soft)
    end
    return bd
end

function prepare_soft():
    state["soft_timer"] = 0
    for id in state["surfaces"]:
        s = state["surfaces"][id]
        if s[1] > 0:
            ms = draw.backdrop_soft(draw.backdrop(material.wallpaper_path(wl.output_name(s[0])), s[1], s[2], wl.surface_scale(id)))
            if ms > 0:
                call log("blur " + String(ms) + " ms")
            end
        end
    end
    return False
end

function redraw():
    if state["redraw"] == 0:
        state["redraw"] = glib.idle_add(draw_all)
    end
    return 0
end

function draw_all():
    state["redraw"] = 0
    if state["dark"]:
        # obrazovka je vypnuta: nic nekreslit (ani spořic), probudi az vstup
        return False
    end
    again = draw.step(ui)
    held = False
    t0 = glib.monotonic_time()
    for id in state["surfaces"]:
        s = state["surfaces"][id]
        if s[1] <= 0:
            continue
        end
        image = wl.surface_begin(id)
        if image == 0:
            # oba bufery u kompozitoru: zkusit za snimek
            again = True
            held = True
            continue
        end
        scale = wl.surface_scale(id)
        ui["scale"] = scale
        call draw.paint(image, s[1], s[2], ui, backdrop_for(s, scale))
        call wl.surface_commit(id, image)
        s[3] = True
        if trace and ui["hits"] != s[5]:
            for h in ui["hits"]:
                call log("hit " + h[4][0] + " " + String(h[0]) + " " + String(h[1]) + " " + String(h[2]) + " " + String(h[3]))
            end
        end
        s[5] = ui["hits"]
    end
    # bufery dlouho u kompozitoru = obrazovka je vypnuta (DPMS) a nic se nezobrazuje: zkouset jen
    # jednou za sekundu, ne kazdy snimek (spořic by jinak bezel celou dobu na plny vykon)
    state["stalled"] = state["stalled"] + 1 if held else 0
    if trace and again:
        # doba kresleni snimku animace (LUXOS_LOCK_TRACE): po animaci jeden radek "anim N frames, avg/max us"
        state["paint_us"].append(glib.monotonic_time() - t0)
    elif trace and len(state["paint_us"]) > 0:
        total = 0
        worst = 0
        for us in state["paint_us"]:
            total += us
            worst = max(worst, us)
        end
        call log("anim " + String(len(state["paint_us"])) + " frames, avg " + String(total // len(state["paint_us"])) + " us, max " + String(worst) + " us")
        state["paint_us"] = []
    end
    if held and state["stalled"] <= STALL_FRAMES and state["frame_timer"] != 0 and not state["frame_wait"]:
        # bufer jeste drzi kompozitor (hned po zobrazeni snimku muze uvolneni predchoziho prijit pozdeji):
        # zkusit za snimek, ne az s dlouhym casovacem blikani kurzoru (zmena Caps Lock, baterie se ukazala pozde)
        call glib.source_remove(state["frame_timer"])
        state["frame_timer"] = 0
    end
    if state["frame_timer"] == 0:
        if again and state["stalled"] > STALL_FRAMES:
            state["frame_timer"] = glib.timeout_add(STALL_RETRY_MS, redraw_later)
        elif again and not held:
            state["frame_wait"] = True
            state["frame_timer"] = glib.timeout_add(FRAME_FALLBACK_MS, redraw_later)
        elif again:
            state["frame_timer"] = glib.timeout_add(tokens.MOTION["frame"], redraw_later)
        elif ui["wake"] > 0:
            # blikani kurzoru: dalsi snimek az pri zmene
            state["frame_timer"] = glib.timeout_add(ui["wake"], redraw_later)
        end
    end
    call check_ready()
    return False
end

function redraw_later():
    state["frame_timer"] = 0
    state["frame_wait"] = False
    call redraw()
    return False
end

# predchozi snimek je na obrazovce: dalsi snimek animace hned (misto pojistneho casovace)
function frame_shown():
    if not state["frame_wait"]:
        return 0
    end
    state["frame_wait"] = False
    if state["frame_timer"] != 0:
        call glib.source_remove(state["frame_timer"])
        state["frame_timer"] = 0
    end
    return redraw()
end

function check_ready():
    if state["ready"] or not state["locked"] or len(state["surfaces"]) == 0:
        return 0
    end
    for id in state["surfaces"]:
        if not state["surfaces"][id][3]:
            return 0
        end
    end
    call wl.roundtrip()
    state["ready"] = True
    call set_locked_hint(True, ignore_reply)
    call glib.timeout_add(WARM_UP_MS, warm_up)
    if notify:
        call luxos_sys.out("ready\n")
    else:
        call log("ready")
    end
    return 0
end

function warm_up():
    for id in state["surfaces"]:
        s = state["surfaces"][id]
        if s[1] <= 0:
            continue
        end
        scale = wl.surface_scale(id)
        t0 = glib.monotonic_time()
        image = cairo.image_surface_create(cairo.FORMAT_ARGB32, Int(Float(s[1]) * scale), Int(Float(s[2]) * scale))
        saved = [ui["reveal"], ui["hits"], ui["scale"]]
        ui["scale"] = scale
        # rozpulena vyzva (pruhledne vrstvy jako uprostred animace) a cela vyzva
        for reveal in [0.5, 1.0]:
            ui["reveal"] = reveal
            call draw.paint(image, s[1], s[2], ui, backdrop_for(s, scale))
        end
        ui["reveal"] = saved[0]
        ui["hits"] = saved[1]
        ui["scale"] = saved[2]
        call cairo.surface_destroy(image)
        call log("warm up " + String((glib.monotonic_time() - t0) // 1000) + " ms")
        break
    end
    return False
end

# ---- hlasky, zatreseni, klid a vyzva ----

function set_hint(message, error):
    ui["hint"] = message
    ui["error"] = error
    call redraw()
    return 0
end

function shake():
    call show_prompt()
    call draw.shake(ui)
    call log("shake")
    call redraw()
    return 0
end

# Vyzva k heslu (prechod z klidu); rozmazana tapeta musi byt hotova pred prvnim snimkem prechodu
function show_prompt():
    state["last_input"] = glib.monotonic_time()
    if draw.prompt(ui, True):
        call prepare_soft()
        call power_refresh()
        call log("prompt")
        if state["idle_timer"] == 0:
            state["idle_timer"] = glib.timeout_add(1000, idle_check)
        end
    end
    call redraw()
    return 0
end

function idle_check():
    quiet = (glib.monotonic_time() - state["last_input"]) / 1000 >= text.to_int(env.get("LUXOS_LOCK_PROMPT_MS", "") if trace else "", tokens.LOCK["idle_after"])
    if quiet and ui["length"] == 0 and not ui["busy"] and ui["rev_to"] > 0.0:
        state["idle_timer"] = 0
        call draw.prompt(ui, False)
        if not ui["lockout"]:
            call set_hint("", False)
        end
        call log("idle")
        call redraw()
        return False
    end
    return True
end

# pam_faillock: ucet docasne zamceny -> minuty (0 = nevime), jinak -1 (jako account_locked v luxos-lock-ui.c)
function account_locked(message):
    t = message.lower()
    for key in ["account is locked", "is locked due to", "left to unlock", "zamčen", "uzamčen", "zablokov", "do odemčení"]:
        if t.find(key) >= 0:
            words = t.replace("(", " ").split(" ")
            for i in range(len(words) - 1):
                if text.is_digits(words[i]) and words[i] != "" and words[i + 1].startswith("minut"):
                    return Int(words[i])
                end
            end
            return 0
        end
    end
    return -1
end

# ---- overeni ----

function auth_env():
    out = ["PATH=/usr/bin:/bin"]
    for name in ["LANG", "LC_ALL", "LC_MESSAGES", "HOME", "USER", "LOGNAME", "XDG_RUNTIME_DIR", "DBUS_SYSTEM_BUS_ADDRESS"]:
        value = env.get(name, "")
        if value != "":
            out.append(name + "=" + value)
        end
    end
    return out
end

function auth_program():
    # Ladicí prepisy (podvrzeny overovac apod.) plati jen s LUXOS_LOCK_TRACE=1 (testy), ne v produkci
    path = env.get("LUXOS_LOCK_AUTH", "") if trace else ""
    if path == "":
        return AUTH
    end
    return path
end

function submit():
    if state["switching"] or len(state["auth"]) > 0 or (wl.lock_secret_length() == 0 and not ui["resume"]):
        return 0
    end
    state["auth_generation"] = state["auth_generation"] + 1
    child = sys.spawn_lines([auth_program(), "password"], auth_env(), on_auth_line, ["password", state["auth_generation"]])
    if len(child) == 0:
        call wl.lock_secret_clear()
        call auth_failed()
        return 0
    end
    # heslo jde do roury hned (pomocnik si ho precte az na vyzvu PAM); co se pise dal, je novy pokus
    call wl.lock_secret_write(child[1])
    call lglib.close_fd(child[1])
    state["auth"] = child
    # PAM bez odpovedi (sitove overeni bez site): po minute pokus vzdat
    call lglib.timeout_add_data(60000, auth_timeout, child[0])
    state["auth_error"] = False
    state["locked_hint"] = ""
    state["caps_at_submit"] = ui["caps"]
    call draw.typed(ui)
    ui["busy"] = True
    ui["lockout"] = False
    ui["length"] = 0
    call set_hint("", False)
    call log("auth start")
    return 0
end

function auth_timeout(pid):
    if len(state["auth"]) > 0 and state["auth"][0] == pid:
        call luxos_sys.kill(pid, 9)
    end
    return False
end

function auth_failed():
    if ui["resume"]:
        ui["resume"] = False
        ui["placeholder"] = i18n.T("Enter Password")
        call show_prompt()
    end
    if state["locked_hint"] != "":
        call set_hint(state["locked_hint"], True)
    elif not state["auth_error"]:
        if state["caps_at_submit"]:
            call set_hint(i18n.T("Incorrect password – Caps Lock is on"), True)
        else:
            call set_hint(i18n.T("Incorrect password. Try again."), True)
        end
    end
    call shake()
    return 0
end

function pam_message(kind, message, fingerprint):
    mins = account_locked(message)
    if mins >= 0:
        if mins > 0:
            state["locked_hint"] = i18n.TF("Too many failed attempts. The account is locked for %d min, then try again.", [mins])
        else:
            state["locked_hint"] = i18n.T("Too many failed attempts. Wait a moment, then try again.")
        end
        call set_hint(state["locked_hint"], True)
        ui["lockout"] = True
        return 0
    end
    if fingerprint:
        if kind == "info":
            state["fp_seen"] = True
            if not ui["error"]:
                call set_hint(i18n.T("Touch the fingerprint sensor or enter your password"), False)
            end
        else:
            call set_hint(i18n.T("Fingerprint not recognized. Try again or enter your password."), True)
            call shake()
        end
        return 0
    end
    if message != "":
        state["auth_error"] = kind == "error"
        call set_hint(message, kind == "error")
    end
    return 0
end

function on_auth_line(attempt, line, status):
    if attempt[1] != state["auth_generation"]:
        return 0
    end
    kind = attempt[0]
    fingerprint = kind == "fingerprint"
    call log(kind + ": " + line.split(" ")[0])
    if line == "":
        # pomocnik skoncil (i bez radku result, napr. pad): pokus neprosel
        if fingerprint:
            state["fp"] = []
            state["fp_ended"] = glib.monotonic_time()
            if not state["fp_seen"]:
                state["fp_off"] = True
            end
        elif len(state["auth"]) > 0:
            state["auth"] = []
            ui["busy"] = False
            call auth_failed()
        end
        return 0
    end
    word = text.partition(line, " ")
    if word[0] == "result":
        if word[1].startswith("ok"):
            return unlock()
        end
        if not fingerprint:
            if len(state["auth"]) > 0:
                call luxos_sys.kill(state["auth"][0], 15)
            end
            state["auth"] = []
            ui["busy"] = False
            call auth_failed()
            # po spatnem hesle otisk znovu (mohl mezitim vyprset)
            call fingerprint_start()
        end
        return 0
    end
    if word[0] == "info" or word[0] == "error":
        call pam_message(word[0], word[1], fingerprint)
    end
    return 0
end

function fingerprint_start():
    module = env.get("LUXOS_LOCK_FPRINT_MODULE", "") if trace else ""
    if module == "":
        module = FPRINT_MODULE
    end
    if ui["resume"] or state["switching"] or state["fp_off"] or len(state["fp"]) > 0 or not exists(module):
        return 0
    end
    # po skonceni (vyprseni, max-tries) az za 2 s, at ctecku netrapime smyckou
    if state["fp_ended"] != 0 and glib.monotonic_time() - state["fp_ended"] < 2000000:
        return 0
    end
    child = sys.spawn_lines([auth_program(), "fingerprint"], auth_env(), on_auth_line, ["fingerprint", state["auth_generation"]])
    if len(child) > 0:
        call lglib.close_fd(child[1])
        state["fp"] = child
        call log("fingerprint start")
    end
    return 0
end

function unlock():
    if state["unlocking"]:
        return 0
    end
    state["unlocking"] = True
    call log("unlock")
    for child in [state["auth"], state["fp"]]:
        if len(child) > 0:
            call luxos_sys.kill(child[0], 15)
        end
    end
    call wl.unlock()
    if state["system"] != 0 and state["session"] != "":
        # Proces musi zustat nazivu, dokud logind nezpracuje zmenu; jinak zustane relace oznacena jako zamcena.
        call set_locked_hint(False, on_unlocked)
    else:
        call quit(0)
    end
    return 0
end

# ---- logind: LockedHint a Unlock (loginctl unlock-session) ----

function set_locked_hint(on, handler):
    if state["system"] != 0 and state["session"] != "":
        call lgio.call_async(state["system"], LOGIN1, state["session"], "org.freedesktop.login1.Session", "SetLockedHint",
                             [on], "(b)", 2000, handler, 0)
    end
    return 0
end

function ignore_reply(data, reply, error):
    return 0
end

function on_unlocked(data, reply, error):
    # uspech vraci reply (i prazdny seznam) a error ""; chyba vraci reply None
    if reply == None and data < 20:
        # relace by zustala v logind oznacena jako zamcena: z greeteru by slo "Obnovit" bez hesla
        call log("locked hint failed " + String(error))
        call lglib.timeout_add_data(250, on_unlocked_retry, data + 1)
        return 0
    end
    if reply == None:
        call log("locked hint still failing, giving up")
    end
    call quit(0)
    return 0
end

function on_unlocked_retry(data):
    if state["system"] != 0 and state["session"] != "":
        call lgio.call_async(state["system"], LOGIN1, state["session"], "org.freedesktop.login1.Session", "SetLockedHint",
                             [False], "(b)", 2000, on_unlocked, data)
    else:
        call quit(0)
    end
    return False
end

function on_session(data, reply, error):
    if reply == None or len(reply) == 0:
        return 0
    end
    path = String(reply[0])
    if path != state["session"]:
        state["session"] = path
        # odesilatele hlida sbernice: signal muze poslat jen vlastnik jmena org.freedesktop.login1
        call gio.subscribe_values(state["system"], LOGIN1, "org.freedesktop.login1.Session", "Unlock", path, on_unlock_signal)
        if LIVE_USER:
            call gio.subscribe_values(state["system"], LOGIN1, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                      path, on_session_activity)
        end
    end
    if state["ready"] and not state["unlocking"]:
        call set_locked_hint(True, ignore_reply)
    end
    return 0
end

function resume_live():
    if state["resume_on_activate"]:
        state["resume_on_activate"] = False
        call wl.lock_secret_clear()
        call submit()
    end
    return 0
end

function on_session_activity(sender, path, interface, signal, values):
    # Navrat z greeteru: odemknout az po prazdnem pokusu, ktery prijme PAM u live uctu.
    if (path == state["session"] and len(values) >= 2 and values[0] == "org.freedesktop.login1.Session"
        and values[1].get("Active", False) == True):
        call resume_live()
    end
    return 0
end

function on_live_active(data, reply, error):
    if reply != None and len(reply) > 0 and reply[0] == True:
        call resume_live()
    end
    return 0
end

function on_unlock_signal(sender, path, interface, signal, values):
    call log("logind unlock")
    return unlock()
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

function query_session():
    # spousti ho uzivatelska sluzba mimo relaci: "auto" = graficka relace uzivatele (jako luxos-lock-session)
    id = env.get("XDG_SESSION_ID", "")
    if id == "":
        id = "auto"
    end
    call lgio.call_async(state["system"], LOGIN1, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "GetSession",
                         [id], "(s)", 2000, on_session, 0)
    return 0
end

function on_logind_owner(data, sender, path, interface, signal, values):
    if len(values) > 2 and String(values[2]) != "":
        call query_session()
    end
    return 0
end

function logind_start():
    state["system"] = system_bus()
    if state["system"] != 0:
        call lgio.subscribe_data(state["system"], "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                 "/org/freedesktop/DBus", LOGIN1, 0, on_logind_owner, 0)
        call query_session()
        call gio.subscribe_values(state["system"], LOGIN1, "org.freedesktop.login1.Manager", "PrepareForSleep",
                                  "/org/freedesktop/login1", on_sleep_signal)
    end
    return 0
end

# ---- udalosti Waylandu ----

function add_surface(output):
    id = wl.lock_surface(output)
    if id > 0:
        state["surfaces"][id] = [output, 0, 0, False, "", []]
    end
    return 0
end

# ---- napajeni (logind, bez hesla): tlacitka jen pri odpovedi "yes"; dotaz znovu pri vyzve a pak kazdou sekundu
# (nejvys 5x), dokud nejsou vsechna potvrzena - po probuzeni logind a polkit chvili neodpovidaji ----

function sync_power():
    ui["power"] = [[p[0], i18n.T(p[3])] for p in POWER if state["can"].get(p[0], False)]
    if state["system"] != 0 and exists("/usr/share/dbus-1/system-services/cz.luxos.SessionSwitch.service"):
        ui["power"] = [["switch", i18n.T("Switch User")]] + ui["power"]
    end
    call redraw()
    return 0
end

function on_can(key, reply, error):
    if reply != None and len(reply) > 0:
        state["can"][key] = String(reply[0]) == "yes"
        call sync_power()
    end
    return 0
end

function power_query():
    if trace and env.get("LUXOS_LOCK_POWER", "") == "fake":
        for p in POWER:
            state["can"][p[0]] = True
        end
        return sync_power()
    end
    if state["system"] == 0:
        return 0
    end
    for p in POWER:
        call lgio.call_async(state["system"], LOGIN1, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", p[1],
                             [], "", 5000, on_can, p[0])
    end
    return 0
end

function power_refresh():
    call power_query()
    state["power_tries"] = 5
    if state["power_timer"] == 0:
        state["power_timer"] = glib.timeout_add(1000, power_retry)
    end
    return 0
end

function power_retry():
    state["power_tries"] = state["power_tries"] - 1
    if len([p for p in POWER if state["can"].get(p[0], False)]) == len(POWER) or state["power_tries"] < 0:
        state["power_timer"] = 0
        return False
    end
    call power_query()
    return True
end

function on_power_done(key, reply, error):
    if reply == None:
        call log("power " + key + " failed")
        call set_hint(i18n.T("This action is not available right now."), True)
    end
    return 0
end

function power(key):
    call log("power " + key)
    if trace and env.get("LUXOS_LOCK_POWER", "") == "fake":
        return 0
    end
    if state["system"] == 0:
        return set_hint(i18n.T("This action is not available right now."), True)
    end
    for p in POWER:
        if p[0] == key:
            call lgio.call_async(state["system"], LOGIN1, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", p[2],
                                 [False], "(b)", 25000, on_power_done, key)
        end
    end
    return 0
end

function on_switch_done(data, reply, error):
    state["switching"] = False
    ui["busy"] = False
    if reply == None:
        call log("switch failed " + error)
        call set_hint(i18n.T("This action is not available right now."), True)
    else:
        call draw.prompt(ui, False)
        if ui["resume"] and state["session"] != "":
            state["resume_on_activate"] = True
            # Pri rychlem navratu muze signal Active prijit driv nez potvrzeni Switch.
            call lgio.call_async(state["system"], LOGIN1, state["session"], "org.freedesktop.DBus.Properties", "Get",
                                 ["org.freedesktop.login1.Session", "Active"], "(ss)", 2000, on_live_active, 0)
        end
    end
    call redraw()
    return 0
end

function switch_user():
    if state["switching"] or not state["locked"] or not state["ready"]:
        return 0
    end
    state["switching"] = True
    state["auth_generation"] = state["auth_generation"] + 1
    for kind in ["auth", "fp"]:
        child = state[kind]
        if len(child) > 0:
            call luxos_sys.kill(child[0], 15)
            state[kind] = []
        end
    end
    call wl.lock_secret_clear()
    ui["length"] = 0
    ui["busy"] = True
    call set_hint("", False)
    call lgio.call_async(state["system"], SWITCH, SWITCH_PATH, SWITCH, "Switch", [], "", 10000, on_switch_done, 0)
    return 0
end

# ---- mys a dotyk ----

function hit_at(id, x, y):
    if id not in state["surfaces"]:
        return None
    end
    for h in state["surfaces"][id][5]:
        if x >= h[0] and x < h[0] + h[2] and y >= h[1] and y < h[1] + h[3]:
            return h[4]
        end
    end
    return None
end

function click(id, x, y):
    call log("pointer " + String(x) + " " + String(y))
    if ui["rev_to"] <= 0.0:
        call show_prompt()
        call fingerprint_start()
        return 0
    end
    state["last_input"] = glib.monotonic_time()
    action = hit_at(id, x, y)
    if action == None:
        return 0
    end
    call log("click " + action[0])
    if action[0] == "layout" or action[0] == "chip":
        call wl.lock_layout_next()
    elif action[0] == "go":
        call submit()
    elif action[0] == "switch":
        call switch_user()
    elif action[0] != "field" and action[0] != "user":
        call power(action[0])
    end
    return 0
end

function motion(id, x, y):
    action = hit_at(id, x, y)
    key = "" if action == None else action[0]
    if key != ui["hover"]:
        ui["hover"] = key
        call redraw()
    end
    return 0
end

function keyboard_changed(caps, group):
    ui["caps"] = caps != 0
    # vpravo nahore vzdy, pod polem jen pri vic rozlozenich (jako luxos-lock-ui.c)
    ui["layouts"] = wl.lock_layout_count()
    ui["layout"] = wl.lock_layout_code(group)
    if ui["layout"] == "":
        ui["layout"] = "US"
    end
    call log("keyboard caps=" + String(ui["caps"]) + " layout=" + ui["layout"])
    call redraw()
    return 0
end

function key(sym, length):
    call log("key " + String(sym) + " " + String(length))
    if state["switching"]:
        call wl.lock_secret_clear()
        return 0
    end
    if ui["resume"] and length > 0:
        call wl.lock_secret_clear()
        length = 0
    end
    ui["length"] = length
    call draw.typed(ui)
    if sym == KEY_ESCAPE and length == 0 and not ui["busy"]:
        # Esc s prazdnym polem: zpet do klidu
        state["last_input"] = 0
        call idle_check()
        return 0
    end
    call show_prompt()
    if sym == KEY_RETURN or sym == KEY_KP_ENTER:
        call submit()
    elif ui["error"] and length > 0 and not ui["lockout"]:
        call set_hint("", False)
    end
    call fingerprint_start()
    call redraw()
    return 0
end

function event(kind, handle, a, b):
    if kind == wl.SURFACE_CONFIGURE:
        if handle in state["surfaces"]:
            s = state["surfaces"][handle]
            s[1] = a
            s[2] = b
            call log("configure " + String(a) + "x" + String(b))
            r = draw.field_rect(a, b, ui)
            call log("field " + String(Int(r[0])) + " " + String(Int(r[1])) + " " + String(Int(r[2])) + " " + String(Int(r[3])))
            if wl.surface_scale(handle) != 1.0:
                call log("scale " + String(wl.surface_scale(handle)))
            end
            call draw_all()
        end
    elif kind == wl.KEY:
        call key(a, b)
    elif kind == wl.KEYBOARD:
        call keyboard_changed(a, b)
    elif kind == wl.POINTER:
        call click(handle, a, b)
    elif kind == wl.SURFACE_FRAME:
        call frame_shown()
    elif kind == wl.POINTER_MOTION:
        call motion(handle, a, b)
    elif kind == wl.LOCKED:
        state["locked"] = True
        call log("locked")
        call fingerprint_start()
        call check_ready()
    elif kind == wl.LOCK_FINISHED:
        # pred "locked" = kompozitor zamek odmitl (jiny zamek uz bezi)
        if not state["locked"]:
            call log("denied")
            call quit(3)
        end
        call quit(1)
    elif kind == wl.OUTPUT_NEW:
        call add_surface(handle)
    elif kind == wl.OUTPUT_REMOVED:
        for id in List(state["surfaces"].keys()):
            if state["surfaces"][id][0] == handle:
                call state["surfaces"].pop(id)
            end
        end
    elif kind == wl.IDLE and handle == state["dark_watch"]:
        state["dark"] = True
        call log("dark")
    elif kind == wl.RESUMED and handle == state["dark_watch"]:
        state["dark"] = False
        call log("light")
        call update_status()
        call redraw()
    elif kind == wl.DISCONNECTED:
        call quit(1)
    end
    return 0
end

function main():
    call material.grayscale_text()
    call load_config()
    ui["resume"] = LIVE_USER
    ui["placeholder"] = i18n.T("Continue") if LIVE_USER else i18n.T("Enter Password")
    ui["lang"] = i18n.lang()
    ui["font"] = state.get("font", "Inter")
    ui["caps_text"] = i18n.T("Caps Lock is on")
    call update_clock()
    call update_status()
    call load_saver()
    call wl.on_event(event)
    if not wl.connect(""):
        call luxos_sys.eprint("luxos-lock: no Wayland compositor")
        call exit(1)
    end
    if wl.has("ext_session_lock_manager_v1") == 0:
        call luxos_sys.eprint("luxos-lock: compositor has no ext-session-lock-v1")
        call quit(2)
    end
    # az po pripojeni: nedumpovatelny proces nema citelne /proc/PID/exe a kompozitor by zamku nedal
    # privilegovany ext-session-lock (allowlist podle programu); heslo se zatim nezadavalo
    call sys.protect()
    call wl.lock_secret(True)
    if not wl.lock():
        call quit(3)
    end
    for output in wl.outputs():
        call add_surface(output)
    end
    if screen_off_ms > 0:
        state["dark_watch"] = wl.idle_watch_inhibited(screen_off_ms)
    end
    call logind_start()
    call load_user()
    call glib.timeout_add((60 - lglib.localtime(lglib.now())[5]) * 1000 + 50, minute_tick)
    call glib.timeout_add_seconds(STATUS_EVERY_S, status_tick)
    call glib.main()
    return 0
end

call main()
