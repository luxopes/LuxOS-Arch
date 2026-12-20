# LuxOS - horni lista na Waylandu (1.1.0): plocha layer-shell nahore na kazdem monitoru (vrstva TOP, kotva
# nahore/vlevo/vpravo, vyhradni zona), pozadi z matneho skla tapety (luxos_material). Nahrazuje xfce4-panel
# s pluginem luxos-bar.c, genmon skripty (hodiny, baterie, sit, nazev aplikace) a systray.
#
#   vlevo     logo LuxOS (nabidka systemu, luxos_bar_popup; BAR_START=launchpad = tlacitko Start: Launchpad, prave
#             tlacitko nabidka systemu) a nazev aktivni aplikace (wlr-foreign-toplevel, stav activated);
#             BAR_SHOW_TASKS=1 = seznam oken jako hlavni panel Windows (ikona a nazev, klik aktivuje/minimalizuje)
#   uprostred hodiny jako luxos-clock (datum podle jazyka plochy), klik = kalendar; BAR_CLOCK=right je da vpravo
#   vpravo    oznamovaci oblast (StatusNotifierItem), rozlozeni klavesnice jako tucny kod (US, CZ; z luxwm): klik
#             prepne na dalsi rozlozeni, prave tlacitko nebo podrzeni = nabidka rozlozeni; zvuk, Wi-Fi/sit, baterie,
#             zvonek s historii oznameni (luxos-notify) a Ovladaci centrum (luxos-cc-toggle)
#
# Spodni rohy zaoblene jako lista verze 1.0.5 (luxos-appearance, border-radius 0 0 10px 10px); BAR_STYLE=classic
# v appearance.conf = rovne. BAR_POSITION=bottom (LuxOS Studio, styl Windows) da listu dolu: zaoblene horni rohy,
# zavoj a tapeta pod ni od spodniho okraje, vyskakovaci okna nad ni. BAR_HEIGHT = vyska listy v px (vychozi 28),
# pismo a ikony rostou s ni (bar_items.scaled).
# Pismo listy: v tmavem rezimu bile, ve svetlem podle tapety pod listou (kontrast WCAG s hysterezi,
# tokens.want_dark_ink jako luxos-bar.c); BAR_TEXT=white|dark v appearance.conf ho pevne nastavi. Pod bilym
# pismem na svetle tapete zavoj (scrim) - samostatna plocha na vrstve BOTTOM bez vstupu (DESKTOP_SCRIM=0 vypne).
# Stav sleduji udalosti Waylandu a D-Busu. Casovace maji hodiny a volitelny ukazatel CPU.
#
# SIGUSR1 otevre okno Wi-Fi pod listou, kde se naposledy klikalo (zbytek dlazdice Wi-Fi v Ovladacim centru),
# SIGUSR2 nabidku LuxOS s napajenim (tlacitko napajeni v Ovladacim centru); PID je v $XDG_RUNTIME_DIR/luxos-bar.pid.
#
# Ladeni a testy: LUXOS_BAR_TRACE=1 vypisuje udalosti na stdout, LUXOS_BAR_NOW="YYYY-MM-DD HH:MM" zastavi hodiny.
load env, cairo, math
load glib, gtk, gio
load luxos_glib as lglib
load luxos_gtk
load luxos_sys
load luxos_text as text
load luxos_i18n as i18n
load luxos_layer as layer
load luxos_wl as wl
load luxos_tokens as tokens
load luxos_material as material
load luxos_bar_status as status
load luxos_bar_items as bar_items
load luxos_dock_model as panel_values
load luxos_monitor_model as monitor_model
load luxos_bar_popup as popup
load luxos_hub_popup as hub_popup
load luxos_sni as sni
load luxos_luxwm as wm

RADIUS = 10
# Lista bez pozadi (BAR_COVER=clear, jako zamykaci obrazovka; luxos-bar.c verze 1.1.1): ostra tapeta, bile pismo
# se stinem a ztmaveni shora BAR_SHADE (0-100, vychozi 35): plna sila SHADE_MAX do 35 % vysky listy, do ztracena
# SHADE_EXTRA px pod listou (v okne zavoje)
SHADE_MAX = 0.75
SHADE_EXTRA = 14
DEFAULT_APPS = "/usr/share/applications"
RENAMED_APPS = "/var/lib/luxos/apps/applications"

# Kratke nazvy aplikaci, jejichz Name= je zbytecne dlouhe (luxos-appname-watch)
SHORT = {"thunar": "Files", "luxos-terminal": "Terminal", "xfce4-terminal": "Terminal", "luxos-text": "Text Editor",
    "xfce4-settings-manager": "Settings", "org.xfce.ristretto": "Image Viewer", "ristretto": "Image Viewer",
    "org.gnome.evince": "Document Viewer", "evince": "Document Viewer", "xfce4-taskmanager": "System Monitor",
    "luxos-calendar": "Calendar", "luxos-control-center": "Control Center", "luxos-whats-new": "What's New",
    "luxos-screenshot": "Screenshot"}

SIGUSR1 = 10
SIGUSR2 = 12
# Podrzeni kodu rozlozeni = nabidka misto prepnuti
LONG_PRESS_MS = 500

bars = []
ui = {"provider": 0, "app": "", "app_names": {}, "wm_classes": None, "clock": "", "clock_tip": "", "conf": {},
      "dark": False, "trace": env.get("LUXOS_BAR_TRACE", "") == "1", "layout_menu": 0, "layout_items": [],
      "layout_names": [], "thumbs": {}, "flags": {}, "kb_press": 0, "kb_held": False, "kb_widget": 0,
      "last_bar": None, "height": bar_items.HEIGHT}
ws_state = {"current": 1, "count": 4}
cpu = {"enabled": False, "timer": 0, "sample": [0, 0], "text": "CPU —"}
meters = {"timer": 0, "net": [], "time": 0, "memory": "RAM —", "traffic": "↓ — · ↑ —"}
# Vlajky rozlozeni klavesnice jako panel xkb v X11 relaci (xfce4-xkb-plugin, display-type 0); bez vlajky kod
FLAGS = env.get("LUXOS_XKB_FLAGS", "/usr/share/xfce4/xkb/flags")
FLAG_W = 20
FLAG_H = 15

function trace(message):
    if ui["trace"]:
        print message
    end
    return 0
end

function ptr(value):
    unsafe:
        return __lsl_unbox_int(value)
    end
end

function real_time_us():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("g_get_real_time"))
    end
end

function monotonic_ms():
    return glib.monotonic_time() // 1000
end

# ---- nastaveni vzhledu ------------------------------------------------------------------------

function config_dir():
    return glib.user_config_dir() + "/luxos"
end

function read_conf():
    ui["conf"] = text.parse_kv(lglib.read_text(config_dir() + "/appearance.conf"))
    ui["dark"] = lglib.read_text(config_dir() + "/appearance").strip() == "dark"
    ui["blur"] = material.compositor_blur()
    ui["clear"] = conf("BAR_COVER", "") == "clear"
    # hlavni panel jako ve Windows (Studio, Styl Windows): plna bila (v tmavem rezimu tmava) plocha, jen mirne
    # pruhledna podle BAR_OPACITY, pismo podle rezimu i bez rozmazani v kompozitoru (bez vyrezu tapety)
    ui["material"] = conf("BAR_COVER", "") == "material"
    shade = conf("BAR_SHADE", "35")
    ui["shade"] = min(100, Int(shade)) if text.is_digits(shade) else 35
    ui["opacity"] = panel_values.number(conf("BAR_OPACITY", ""), 62, 0, 100)
    visible = {}
    for item in bar_items.ITEMS:
        visible[item[0]] = bar_items.enabled(ui["conf"], item)
    end
    ui["items_visible"] = visible
    ui["height"] = bar_items.height(ui["conf"])
    call sni.set_size(sz(16))
    return 0
end

# Rozmer pro vychozi listu prepocteny na nastavenou vysku
function sz(size):
    return bar_items.scaled(size, ui["height"])
end

# Pismo listy role TYPE v nastavene velikosti
function bar_font(role):
    t = tokens.TYPE[role]
    return "font-size: " + String(sz(t[0])) + "px; font-weight: " + String(t[2]) + ";"
end

function item_enabled(kind):
    return ui["items_visible"].get(kind, True)
end

function conf(key, fallback):
    value = ui["conf"].get(key, fallback).strip()
    if len(value) >= 2 and (value[0] == "\"" or value[0] == "'"):
        value = value[1:-1]
    end
    return value
end

function bar_css():
    white = tokens.css_color(tokens.COLORS["on_glass"])
    dark = tokens.css_color(tokens.COLORS["on_glass_light"])
    plain = (" background: none;"
        + " background-image: none;"
        + " border: none;"
        + " box-shadow: none;"
        + " outline: none;")
    # nazev aplikace a hodiny body_strong (hodiny s cislicemi stejne siroke), stisknuta polozka ink 0,14, najeti 0,08
    return (tokens.gtk3_css(ui["dark"], ui["blur"]) + "window.luxos-bar {"
            + " background: transparent;"
        + " }\n"
        + ".luxos-bar label {"
            + " font-size: " + String(sz(tokens.TYPE["body"][0])) + "px;"
        + " }\n"
        + ".luxos-bar .lb-app {"
            + " " + bar_font("body_strong")
        + " }\n"
        + ".luxos-bar .lb-clock {"
            + " " + bar_font("body_strong")
            + " font-feature-settings: \"tnum\";"
        + " }\n"
        + ".luxos-bar .lb-cpu {"
            + " min-width: " + String(sz(66)) + "px;"
            + " font-feature-settings: \"tnum\";"
        + " }\n"
        # seznam oken (styl Windows): aktivni okno podbarvene a podtrzene barvou zvyrazneni
        + ".luxos-bar button.lb.lb-task {"
            + " padding: 0 " + String(sz(8)) + "px;"
        + " }\n"
        + ".luxos-bar button.lb.lb-task.active {"
            + " box-shadow: inset 0 -2px " + tokens.css_color(tokens.COLORS["accent"]) + ";"
        + " }\n"
        + ".luxos-bar.ink-white button.lb.lb-task.active {"
            + " background-color: alpha(" + white + ", 0.14);"
        + " }\n"
        + ".luxos-bar.ink-dark button.lb.lb-task.active {"
            + " background-color: alpha(" + dark + ", 0.14);"
        + " }\n"
        + ".luxos-bar button.lb.lb-task.minimized label {"
            + " opacity: 0.6;"
        + " }\n"
        + ".luxos-bar button.lb {"
            + plain
            + " padding: 0 " + String(sz(5)) + "px;"
            + " margin: 3px 1px;"
            + " min-height: 0;"
            + " min-width: 0;"
            + " border-radius: " + String(tokens.RADIUS["xs"]) + "px;"
        + " }\n"
        # rozlozeni klavesnice jako text verze 1.1.1 (luxos-xkb.c): tucny kod barvou pisma listy, bez ramecku
        + ".luxos-bar .lb-badge {"
            + " font-weight: " + String(tokens.WEIGHT["bold"]) + ";"
            + " letter-spacing: 0.4px;"
            + " padding: 0 2px;"
        + " }\n"
        # zapnuty Caps Lock = podtrzeny kod (jako luxos-xkb.c); vnitrni stin nemeni rozmer stitku
        + ".luxos-bar .lb-badge.caps {"
            + " box-shadow: inset 0 -2px alpha(currentColor, 0.9);"
        + " }\n"
        + ".luxos-bar.ink-white label,"
        + " .luxos-bar.ink-white image {"
            + " color: " + white + ";"
        + " }\n"
        + ".luxos-bar.ink-white label {"
            + " text-shadow: 0 1px 2px rgba(0, 0, 0, 0.30);"
        + " }\n"
        + ".luxos-bar.ink-white image {"
            + " -gtk-icon-shadow: 0 1px 2px rgba(0, 0, 0, 0.30);"
        + " }\n"
        + ".luxos-bar.ink-white button.lb:hover {"
            + " background-color: alpha(" + white + ", 0.08);"
        + " }\n"
        + ".luxos-bar.ink-white button.lb.open {"
            + " background-color: alpha(" + white + ", 0.14);"
        + " }\n"
        + ".luxos-bar.ink-dark label,"
        + " .luxos-bar.ink-dark image {"
            + " color: " + dark + ";"
        + " }\n"
        + ".luxos-bar.ink-dark button.lb:hover {"
            + " background-color: alpha(" + dark + ", 0.08);"
        + " }\n"
        + ".luxos-bar.ink-dark button.lb.open {"
            + " background-color: alpha(" + dark + ", 0.14);"
        + " }\n"
        + ".luxos-bar.clear label {"
            + " text-shadow: 0 1px 3px rgba(0, 0, 0, 0.55);"
        + " }\n"
        + ".luxos-bar.clear image {"
            + " -gtk-icon-shadow: 0 1px 3px rgba(0, 0, 0, 0.55);"
        + " }\n")
end

function apply_css():
    css = bar_css()
    if ui["provider"] == 0:
        ui["provider"] = gtk.css_load(css)
    else:
        call luxos_gtk.css_set(ui["provider"], css)
    end
    return 0
end

# Zmena appearance.conf nebo rezimu (luxos-appearance): nova tapeta, CSS a pismo bez restartu
function on_conf_changed(path, event, other):
    # G_FILE_MONITOR_EVENT_CHANGES_DONE_HINT 1, DELETED 2, CREATED 3, MOVED_IN 9, RENAMED 8
    if event != 1 and event != 2 and event != 3 and event != 8 and event != 9:
        return 0
    end
    was_clear = ui.get("clear", False)
    was_bottom = bottom()
    was_height = ui["height"]
    call read_conf()
    call update_cpu_timer()
    call update_meters_timer()
    call material.reload()
    ui["thumbs"] = {}
    call apply_css()
    call popup.set_dark(ui["dark"])
    if ui["clear"] != was_clear or bottom() != was_bottom or ui["height"] != was_height:
        # jmenny prostor plochy (rozmazani v kompozitoru ano/ne) se po namapovani nemeni; presunuta lista (Studio)
        # znovu, at kompozitor prepocita vyhradne zony; jina vyska meni i velikost ikon
        for bar in List(bars):
            monitor = bar["monitor"]
            call remove_bar(monitor)
            call add_bar(monitor)
        end
    else:
        for bar in bars:
            call place_clock(bar)
            call order_bar(bar)
            call refresh_look(bar)
            call apply_status(bar)
        end
    end
    # i po znovupostaveni listy (vzhled Vykon -> LuxOS meni BAR_COVER): jinak hodiny tikaly dal po minute
    # a sekundy se vratily az za minutu
    # format hodin (CLOCK_24H, BAR_SECONDS, BAR_DATE) se mohl zmenit; se sekundami tik kazdou sekundu
    ui["clock"] = ""
    call update_clock()
    call schedule_clock()
    return 0
end

# ---- tapeta pod listou: pismo a zavoj -----------------------------------------------------------

# Zmensenina tapety (bez rozostreni) a jeji mapa na vystup jako material.map_for (vyplni, prebytek orizne)
function thumb(path):
    key = path + "|" + String(lglib.stat(path))
    hit = ui["thumbs"].get(key)
    if hit != None:
        return hit
    end
    pb = gtk.pixbuf_new_from_file_at_scale(path, 256, 256, True)
    if pb == 0:
        return None
    end
    w = gtk.pixbuf_get_width(pb)
    h = gtk.pixbuf_get_height(pb)
    surface = cairo.image_surface_create(cairo.FORMAT_RGB24, w, h)
    cr = cairo.create(surface)
    call gtk.cairo_set_source_pixbuf(cr, pb, 0, 0)
    call cairo.paint(cr)
    call cairo.destroy(cr)
    call glib.object_unref(pb)
    hit = [cairo.surface_to_intarray(surface), w, h]
    call cairo.surface_destroy(surface)
    ui["thumbs"] = {key: hit}
    return hit
end

# Prumerny linearni jas pasu 0..band px nahore (lista dole: dole) na vystupu out_w x out_h; ton [r, g, b, a]
# se primicha v sRGB (luxos-bar.c white_contrast)
function top_lum(th, out_w, out_h, band, tint):
    IntArray(pixels) = th[0]
    pw = Float(th[1])
    ph = Float(th[2])
    sc = min(pw / Float(max(1, out_w)), ph / Float(max(1, out_h)))
    ox = (pw - Float(out_w) * sc) / 2.0
    oy = (ph - Float(out_h) * sc) / 2.0
    x0 = Int(ox)
    x1 = max(x0 + 1, Int(ox + Float(out_w) * sc))
    y0 = Int(oy)
    if bottom():
        y0 = Int(oy + Float(out_h - band) * sc)
    end
    y1 = max(y0 + 1, Int(oy + Float(band) * sc + 0.5) + (y0 - Int(oy)))
    a = Float(tint[3])
    total = 0.0
    count = 0
    for y in range(y0, min(y1, th[2])):
        for x in range(x0, min(x1, th[1])):
            px = pixels[y * th[1] + x]
            r = Float((px >> 16) & 255) * (1.0 - a) + tint[0] * 255.0 * a
            g = Float((px >> 8) & 255) * (1.0 - a) + tint[1] * 255.0 * a
            b = Float(px & 255) * (1.0 - a) + tint[2] * 255.0 * a
            total = total + tokens.luminance(Int(r + 0.5), Int(g + 0.5), Int(b + 0.5))
            count = count + 1
        end
    end
    return total / Float(max(1, count))
end

# Bile nebo tmave pismo a sila zavoje pro listu podle tapety jejiho vystupu
function decide_look(bar):
    if ui["clear"]:
        shade = Float(ui["shade"]) / 100.0
        changed = bar["dark_ink"] or bar["scrim"] != shade
        bar["dark_ink"] = False
        bar["scrim"] = shade
        if changed or not bar["traced"]:
            bar["traced"] = True
            call trace("look " + bar["output"] + " ink=white clear shade=" + String(ui["shade"]))
        end
        return 0
    end
    if ui["blur"] or ui["material"]:
        # material listy ma kontrast 4,5:1 pro pismo rezimu nad cimkoli (tokens MATERIAL thin), bez zavoje
        changed = bar["dark_ink"] == ui["dark"] or bar["scrim"] != 0.0
        bar["dark_ink"] = not ui["dark"]
        bar["scrim"] = 0.0
        if changed or not bar["traced"]:
            bar["traced"] = True
            call trace("look " + bar["output"] + " ink=" + ("dark" if bar["dark_ink"] else "white") + " material")
        end
        return 0
    end
    forced = conf("BAR_TEXT", "")
    path = material.wallpaper_path(bar["output"])
    th = None
    if path != "":
        th = thumb(path)
    end
    dark_ink = False
    if not ui["dark"]:
        if forced == "dark":
            dark_ink = True
        elif forced != "white" and th != None:
            # tapeta sama (bez kouroveho tonu listy z X11: pod pismem je sklo se zavojem); prahy INK odpovidaji
            # namerenym tapetam (bila ~1,0, bezova ~1,2, Citrus ~1,5, Sunrise ~2,4)
            c = tokens.white_contrast(top_lum(th, bar["out_w"], bar["out_h"], ui["height"], [0.0, 0.0, 0.0, 0.0]))
            dark_ink = tokens.want_dark_ink(c, bar["dark_ink"])
        end
    end
    scrim = 0.0
    if not dark_ink and th != None and conf("DESKTOP_SCRIM", "1") != "0":
        scrim = tokens.scrim_strength(top_lum(th, bar["out_w"], bar["out_h"], tokens.INK["scrim_height"], [0.0, 0.0, 0.0, 0.0]))
        if scrim < 0.01:
            scrim = 0.0
        end
    end
    changed = dark_ink != bar["dark_ink"] or bar["scrim"] != scrim
    bar["dark_ink"] = dark_ink
    bar["scrim"] = scrim
    if changed or bar["traced"] == False:
        bar["traced"] = True
        ink = "white"
        if dark_ink:
            ink = "dark"
        end
        call trace("look " + bar["output"] + " ink=" + ink + " scrim=" + String(Int(scrim * 100.0)))
    end
    return 0
end

function refresh_look(bar):
    call decide_look(bar)
    call luxos_gtk.widget_set_class(bar["win"], "ink-dark", bar["dark_ink"])
    call luxos_gtk.widget_set_class(bar["win"], "ink-white", not bar["dark_ink"])
    call luxos_gtk.widget_set_class(bar["win"], "clear", ui["clear"])
    call update_scrim(bar)
    call gtk.widget_queue_draw(bar["win"])
    return 0
end

# Zavoj: 1 nahore, do ztracena na scrim_height (tokens.scrim_profile), nejvys scrim_max x sila
function paint_scrim(cr, strength, height):
    if strength <= 0.0:
        return 0
    end
    top = tokens.INK["scrim_max"] * strength
    pattern = cairo.pattern_create_linear(0.0, 0.0, 0.0, Float(tokens.INK["scrim_height"]))
    for i in range(9):
        t = Float(i) / 8.0
        call cairo.pattern_add_color_stop_rgba(pattern, t, 0.0, 0.0, 0.0, top * tokens.scrim_profile(t))
    end
    call cairo.set_source(cr, pattern)
    call cairo.rectangle(cr, 0.0, 0.0, 100000.0, Float(height))
    call cairo.fill(cr)
    call cairo.pattern_destroy(pattern)
    return 0
end

# Ztmaveni listy bez pozadi: plne do 35 % vysky listy, smoothstep do nuly SHADE_EXTRA px pod listou
function paint_shade(cr, strength, height):
    top = SHADE_MAX * strength
    if top <= 0.0:
        return 0
    end
    pattern = cairo.pattern_create_linear(0.0, 0.35 * Float(ui["height"]), 0.0, Float(ui["height"] + SHADE_EXTRA - 1))
    for i in range(9):
        t = Float(i) / 8.0
        call cairo.pattern_add_color_stop_rgba(pattern, t, 0.0, 0.0, 0.0, top * (1.0 - t * t * (3.0 - 2.0 * t)))
    end
    call cairo.set_source(cr, pattern)
    call cairo.rectangle(cr, 0.0, 0.0, 100000.0, Float(height))
    call cairo.fill(cr)
    call cairo.pattern_destroy(pattern)
    return 0
end

# Ostry pas tapety pod listou jako plocha (rezim tapety, barva pozadi); dekoduje se jen pri zmene tapety nebo
# rozmeru, drzi se jen pas listy
function sharp_strip(bar, w):
    path = material.wallpaper_path(bar["output"])
    mode = material.wallpaper_mode(bar["output"])
    s = bar["scale"]
    key = path + "|" + String(lglib.stat(path)) + "|" + mode + "|" + String([bar["out_w"], bar["out_h"], w, s, bottom(), ui["height"]])
    if bar.get("sharp_key", "") == key:
        return bar["sharp"]
    end
    if bar.get("sharp", 0) != 0:
        call cairo.surface_destroy(bar["sharp"])
    end
    surface = cairo.image_surface_create(cairo.FORMAT_RGB24, w * s, ui["height"] * s)
    call material.set_device_scale(surface, s)
    cr = cairo.create(surface)
    c = material.wallpaper_color()
    call cairo.set_source_rgb(cr, c[0], c[1], c[2])
    call cairo.paint(cr)
    dims = material.image_size(path) if path != "" else [0, 0]
    if dims[0] > 0 and dims[1] > 0:
        k = 1.0
        if mode == "fill":
            k = max(Float(bar["out_w"]) / Float(dims[0]), Float(bar["out_h"]) / Float(dims[1]))
        elif mode == "fit":
            k = min(Float(bar["out_w"]) / Float(dims[0]), Float(bar["out_h"]) / Float(dims[1]))
        end
        pb = gtk.pixbuf_new_from_file_at_scale(path, max(1, Int(Float(dims[0]) * k * Float(s) + 0.5)),
                                               max(1, Int(Float(dims[1]) * k * Float(s) + 0.5)), True)
        if pb != 0:
            m = material.map_mode([0, 0, gtk.pixbuf_get_width(pb), gtk.pixbuf_get_height(pb), dims[0], dims[1]],
                                  bar["out_w"], bar["out_h"], mode)
            if bottom():
                call cairo.translate(cr, 0.0, Float(ui["height"] - bar["out_h"]))
            end
            call cairo.scale(cr, 1.0 / m[2], 1.0 / m[2])
            call gtk.cairo_set_source_pixbuf(cr, pb, -m[3], -m[4])
            call cairo.paint(cr)
            call glib.object_unref(pb)
        end
    end
    call cairo.destroy(cr)
    bar["sharp"] = surface
    bar["sharp_key"] = key
    return surface
end

function rounded():
    return conf("BAR_STYLE", "rounded") != "classic"
end

function bottom():
    return conf("BAR_POSITION", "top") == "bottom"
end

# Lista dole: kresleni u okraje obrazovky (zavoj, ztmaveni, vlasova cara) prevracene, okraj obrazovky je dole
function flip(cr, height):
    if bottom():
        call cairo.translate(cr, 0.0, Float(height))
        call cairo.scale(cr, 1.0, -1.0)
    end
    return 0
end

function on_bar_draw(bar, cr, widget):
    w = gtk.widget_get_allocated_width(widget)
    call cairo.save(cr)
    if rounded():
        # rohy u okraje obrazovky mimo plochu: zaoblene jen ty u plochy
        top = 0.0 if bottom() else Float(-RADIUS)
        call material.rounded_path(cr, 0.0, top, Float(w), Float(ui["height"] + RADIUS), Float(RADIUS))
        call cairo.clip(cr)
    end
    call paint_bar(bar, cr, w)
    call cairo.restore(cr)
    return False
end

function paint_bar(bar, cr, w):
    if ui["clear"]:
        call cairo.save(cr)
        call cairo.set_operator(cr, cairo.OPERATOR_SOURCE)
        call cairo.set_source_surface(cr, sharp_strip(bar, w), 0.0, 0.0)
        call cairo.paint(cr)
        call cairo.restore(cr)
        call cairo.save(cr)
        call flip(cr, ui["height"])
        call paint_shade(cr, bar["scrim"], ui["height"])
        call cairo.restore(cr)
        if not bar["drawn"]:
            bar["drawn"] = True
            call trace("drawn " + bar["output"] + " " + String(w) + "x" + String(ui["height"]) + " clear")
        end
        return 0
    end
    if ui["blur"] or ui["material"]:
        # rozmazane pozadi kresli kompozitor; tonovani a vlasova cara dole (svetla lista nad svetlym oknem)
        call cairo.save(cr)
        call cairo.set_operator(cr, cairo.OPERATOR_SOURCE)
        fill = tokens.material("bar", ui["dark"], ui["blur"])
        if ui["material"] and not ui["dark"]:
            fill = [255, 255, 255, fill[3]]
        end
        call material.set_rgba(cr, [fill[0], fill[1], fill[2], material.adjusted_alpha(Float(fill[3]), ui["opacity"], 62)])
        call cairo.paint(cr)
        call cairo.set_operator(cr, cairo.OPERATOR_OVER)
        call material.set_rgba(cr, [255, 255, 255, 0.08] if ui["dark"] else [0, 0, 0, 0.10])
        call cairo.rectangle(cr, 0.0, 0.0 if bottom() else Float(ui["height"] - 1), Float(w), 1.0)
        call cairo.fill(cr)
        call cairo.restore(cr)
        if not bar["drawn"]:
            bar["drawn"] = True
            call trace("drawn " + bar["output"] + " " + String(w) + "x" + String(ui["height"]) + " material")
        end
        return 0
    end
    ink = 0
    if bar["dark_ink"]:
        ink = 1
    end
    hit = material.strip(bar["output"], bar["out_w"], bar["out_h"], 0, bar["out_h"] - ui["height"] if bottom() else 0, w, ui["height"], 0, ink,
                         bar["scale"])
    call cairo.save(cr)
    call cairo.set_operator(cr, cairo.OPERATOR_SOURCE)
    if hit != None:
        call cairo.set_source_surface(cr, hit[0], 0.0, 0.0)
    else:
        # bez tapety nepruhledny material listy podle barvy pisma
        call material.set_rgba(cr, tokens.material("bar", not bar["dark_ink"], False))
    end
    call cairo.paint_with_alpha(cr, material.adjusted_alpha(1.0, ui["opacity"], 62))
    call cairo.restore(cr)
    call cairo.save(cr)
    call flip(cr, ui["height"])
    call paint_scrim(cr, bar["scrim"], ui["height"])
    call cairo.restore(cr)
    if not bar["drawn"]:
        bar["drawn"] = True
        call trace("drawn " + bar["output"] + " " + String(w) + "x" + String(ui["height"]))
    end
    return 0
end

function on_scrim_draw(bar, cr, widget):
    call cairo.set_operator(cr, cairo.OPERATOR_SOURCE)
    call cairo.set_source_rgba(cr, 0.0, 0.0, 0.0, 0.0)
    call cairo.paint(cr)
    call cairo.set_operator(cr, cairo.OPERATOR_OVER)
    call flip(cr, gtk.widget_get_allocated_height(widget))
    if ui["clear"]:
        call paint_shade(cr, bar["scrim"], ui["height"] + SHADE_EXTRA)
    else:
        call paint_scrim(cr, bar["scrim"], tokens.INK["scrim_height"])
    end
    return False
end

# Kliky na zavoj jdou na plochu pod nim (prazdna vstupni oblast)
function on_scrim_realize(bar, widget):
    call luxos_gtk.widget_input_rect(widget, 0, 0, 0, 0)
    return 0
end

function update_scrim(bar):
    if bar["scrim"] <= 0.0:
        if bar["scrim_win"] != 0:
            call gtk.widget_hide(bar["scrim_win"])
        end
        return 0
    end
    win = bar["scrim_win"]
    if win == 0:
        win = gtk.window_new("luxos-bar-scrim")
        call layer.init_for_window(win)
        call layer.set_namespace(win, "luxos-bar-scrim")
        call layer.set_layer(win, layer.LAYER_BOTTOM)
        call layer.set_monitor(win, bar["monitor"])
        call layer.set_anchors(win, [layer.EDGE_BOTTOM if bottom() else layer.EDGE_TOP, layer.EDGE_LEFT, layer.EDGE_RIGHT])
        # -1: az k okraji obrazovky, pod vyhradnou zonou listy
        call layer.set_exclusive_zone(win, -1)
        call layer.set_keyboard_mode(win, layer.KEYBOARD_NONE)
        call gtk.widget_set_size_request(win, -1, tokens.INK["scrim_height"])
        call luxos_gtk.window_set_rgba(win)
        call gtk.widget_add_class(win, "luxos-bar")
        call connect(bar, win, "draw", 1, on_scrim_draw, bar)
        call connect(bar, win, "realize", 0, on_scrim_realize, bar)
        bar["scrim_win"] = win
    end
    call gtk.widget_show(win)
    call gtk.widget_queue_draw(win)
    return 0
end

# ---- listy na monitorech ------------------------------------------------------------------------

# Obsluha signalu patrici liste: zaznam uvolni GLib se zanikem okna (odpojeni monitoru)
function connect(bar, instance, signal, nargs, handler, bound):
    call lglib.connect_data(instance, signal, nargs, handler, bound)
    return 0
end

function bar_button(bar, child, tooltip, on_click, kind):
    b = gtk.button_new_empty()
    call gtk.widget_add_class(b, "lb")
    call gtk.widget_set_can_focus(b, False)
    call gtk.container_add(b, child)
    if tooltip != "":
        call gtk.widget_set_tooltip(b, tooltip)
    end
    call connect(bar, b, "button-press-event", 1, on_click, kind)
    return b
end

function icon(name):
    image = gtk.image_new_from_icon_name(name, 1)
    call set_icon(image, name)
    return image
end

# Bar icons grow with the bar height
function set_icon(image, name):
    call luxos_gtk.image_set_icon_scaled(image, name, sz(16))
end

function icon_item(bar, kind, icon_name, tooltip, side):
    image = icon(icon_name)
    b = bar_button(bar, image, tooltip, on_item_press, kind)
    bar["items"][kind] = [b, image, 0]
    call gtk.box_pack_start(side, b, False, False, 0)
    return b
end

# Zatez ze dvou vzorku /proc/stat, spolecna pro vsechny monitory.
function sample_cpu(unused):
    next = monitor_model.read_cpu("/proc/stat")
    total = next[0] - cpu["sample"][0]
    idle = next[1] - cpu["sample"][1]
    if cpu["sample"][0] > 0 and total > 0:
        percent = min(100, max(0, (100 * (total - idle) + total // 2) // total))
        cpu["text"] = "CPU " + String(percent) + "%"
        for bar in bars:
            call gtk.label_set_text(bar["items"]["cpu"][1], cpu["text"])
        end
        call trace("cpu " + String(percent))
    end
    cpu["sample"] = next
    return True
end

function update_cpu_timer():
    enabled = item_enabled("cpu")
    if enabled == cpu["enabled"]:
        return 0
    end
    cpu["enabled"] = enabled
    if enabled:
        cpu["sample"] = monitor_model.read_cpu("/proc/stat")
        cpu["timer"] = lglib.timeout_add_seconds_data(2, sample_cpu, 0)
    else:
        call glib.source_remove(cpu["timer"])
        cpu["timer"] = 0
        cpu["text"] = "CPU —"
    end
    return 0
end

function sample_meters(unused):
    if item_enabled("memory"):
        mem = monitor_model.read_mem("/proc/meminfo")
        if mem[1] > 0:
            meters["memory"] = "RAM " + String(100 * mem[0] // mem[1]) + "%"
        end
    end
    if item_enabled("traffic"):
        net = monitor_model.read_net("/proc/net/dev")
        time = monotonic_ms()
        if len(meters["net"]) == 2 and time > meters["time"]:
            dt = time - meters["time"]
            down = Float(max(0, net[0] - meters["net"][0])) * 1000.0 / Float(dt)
            up = Float(max(0, net[1] - meters["net"][1])) * 1000.0 / Float(dt)
            meters["traffic"] = "↓ " + monitor_model.human_bytes(down, True, ".") + " · ↑ " + monitor_model.human_bytes(up, True, ".")
        end
        meters["net"] = net
        meters["time"] = time
    else:
        meters["net"] = []
    end
    for bar in bars:
        for id in ["memory", "traffic"]:
            call gtk.label_set_text(bar["items"][id][1], meters[id])
        end
    end
    return True
end

function update_meters_timer():
    if item_enabled("memory") or item_enabled("traffic"):
        call sample_meters(0)
        if meters["timer"] == 0:
            meters["timer"] = lglib.timeout_add_seconds_data(2, sample_meters, 0)
        end
    elif meters["timer"] != 0:
        call glib.source_remove(meters["timer"])
        meters["timer"] = 0
        meters["net"] = []
    end
    return 0
end

# ---- OSD overlay (volume/brightness) -----------------------------------------------------------------

OSD_W = 240
OSD_H = 48
OSD_R = 14.0
OSD_BAR_W = 140.0
OSD_BAR_H = 4.0
OSD_ICON_SIZE = 20.0
OSD_TIMEOUT = 1500

osd = {"win": 0, "area": 0, "timer": 0, "value": 0, "kind": "", "muted": False, "bright_est": 50}

function on_brightness_read(unused, output, status_code):
    if status_code == 0:
        fields = output.strip().split(",")
        if len(fields) >= 4:
            percent = fields[3].strip()
            if percent.endswith("%") and text.is_digits(percent[:-1]):
                osd["bright_est"] = max(0, min(100, Int(percent[:-1])))
            end
        end
    end
    return 0
end

function osd_create():
    if osd["win"] != 0:
        return 0
    end
    win = gtk.window_new("luxos-osd")
    call layer.init_for_window(win)
    call layer.set_namespace(win, "luxos-osd")
    call layer.set_layer(win, layer.LAYER_OVERLAY)
    call layer.set_anchors(win, [layer.EDGE_TOP])
    call layer.set_margin(win, layer.EDGE_TOP, 80)
    call layer.set_keyboard_mode(win, layer.KEYBOARD_NONE)
    call gtk.widget_set_size_request(win, OSD_W, OSD_H)
    call gtk.widget_set_app_paintable(win, True)
    call gtk.widget_set_rgba_visual(win)
    area = gtk.drawing_area_new()
    call gtk.container_add(win, area)
    call glib.signal_connect(area, "draw", on_osd_draw, 1)
    osd["win"] = win
    osd["area"] = area
    return 0
end

function on_osd_draw(cr, area):
    w = Float(gtk.widget_get_allocated_width(area))
    h = Float(gtk.widget_get_allocated_height(area))
    # pozadi
    call cairo.rounded_rectangle(cr, 0.0, 0.0, w, h, OSD_R)
    call cairo.set_source_rgba(cr, 0.1, 0.1, 0.14, 0.88)
    call cairo.fill(cr)
    # ikona
    call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.9)
    ix = 16.0
    iy = (h - OSD_ICON_SIZE) / 2.0
    if osd["kind"] == "volume":
        if osd["muted"] or osd["value"] <= 0:
            call draw_osd_speaker_muted(cr, ix, iy)
        else:
            call draw_osd_speaker(cr, ix, iy)
        end
    else:
        call draw_osd_sun(cr, ix, iy)
    end
    # progress bar
    bx = 44.0
    by = (h - OSD_BAR_H) / 2.0
    # pozadi baru
    call cairo.rounded_rectangle(cr, bx, by, OSD_BAR_W, OSD_BAR_H, 2.0)
    call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.2)
    call cairo.fill(cr)
    # vyplneny progress
    pct = Float(max(0, min(100, osd["value"]))) / 100.0
    pw = OSD_BAR_W * pct
    if pw > 0.5:
        call cairo.rounded_rectangle(cr, bx, by, pw, OSD_BAR_H, 2.0)
        call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.9)
        call cairo.fill(cr)
    end
    # procenta
    label = String(osd["value"]) + " %"
    call cairo.select_font_face(cr, "Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    call cairo.set_font_size(cr, 12.0)
    ext = cairo.text_extents(cr, label)
    tx = bx + OSD_BAR_W + 8.0
    ty = h / 2.0 - ext[1] / 2.0
    call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.9)
    call cairo.move_to(cr, tx, ty)
    call cairo.show_text(cr, label)
    return False
end

function draw_osd_speaker(cr, x, y):
    s = OSD_ICON_SIZE
    call cairo.move_to(cr, x + s * 0.1, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.3, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.55, y + s * 0.12)
    call cairo.line_to(cr, x + s * 0.55, y + s * 0.88)
    call cairo.line_to(cr, x + s * 0.3, y + s * 0.65)
    call cairo.line_to(cr, x + s * 0.1, y + s * 0.65)
    call cairo.close_path(cr)
    call cairo.fill(cr)
    # vlnky
    call cairo.set_line_width(cr, 1.5)
    call cairo.arc(cr, x + s * 0.6, y + s * 0.5, s * 0.18, -0.8, 0.8)
    call cairo.stroke(cr)
    call cairo.arc(cr, x + s * 0.6, y + s * 0.5, s * 0.32, -0.7, 0.7)
    call cairo.stroke(cr)
    return 0
end

function draw_osd_speaker_muted(cr, x, y):
    s = OSD_ICON_SIZE
    call cairo.move_to(cr, x + s * 0.1, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.3, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.55, y + s * 0.12)
    call cairo.line_to(cr, x + s * 0.55, y + s * 0.88)
    call cairo.line_to(cr, x + s * 0.3, y + s * 0.65)
    call cairo.line_to(cr, x + s * 0.1, y + s * 0.65)
    call cairo.close_path(cr)
    call cairo.fill(cr)
    # krizek
    call cairo.set_line_width(cr, 2.0)
    call cairo.move_to(cr, x + s * 0.65, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.9, y + s * 0.65)
    call cairo.stroke(cr)
    call cairo.move_to(cr, x + s * 0.9, y + s * 0.35)
    call cairo.line_to(cr, x + s * 0.65, y + s * 0.65)
    call cairo.stroke(cr)
    return 0
end

function draw_osd_sun(cr, x, y):
    s = OSD_ICON_SIZE
    cx = x + s / 2.0
    cy = y + s / 2.0
    # kruh
    call cairo.arc(cr, cx, cy, s * 0.2, 0.0, 6.2832)
    call cairo.fill(cr)
    # paprsky
    call cairo.set_line_width(cr, 1.5)
    r1 = s * 0.3
    r2 = s * 0.44
    index = 0
    while index < 8:
        angle = Float(index) * 0.7854
        call cairo.move_to(cr, cx + r1 * math.cos(angle), cy + r1 * math.sin(angle))
        call cairo.line_to(cr, cx + r2 * math.cos(angle), cy + r2 * math.sin(angle))
        call cairo.stroke(cr)
        index += 1
    end
    return 0
end

function osd_hide_tick(unused):
    osd["timer"] = 0
    if osd["win"] != 0:
        call gtk.widget_hide(osd["win"])
    end
    return False
end

function show_osd(kind, value, muted):
    call osd_create()
    osd["kind"] = kind
    osd["value"] = value
    osd["muted"] = muted
    if osd["timer"] != 0:
        call glib.source_remove(osd["timer"])
    end
    osd["timer"] = lglib.timeout_add_data(OSD_TIMEOUT, osd_hide_tick, 0)
    if osd["win"] != 0:
        call gtk.widget_show_all(osd["win"])
        if osd["area"] != 0:
            call gtk.widget_queue_draw(osd["area"])
        end
    end
    return 0
end

# ---- workspace indikator (obdelniky jako X11 pager) ------------------------------------------------

WS_BOX_W = 16
WS_BOX_H = 10
WS_GAP = 3
WS_MARGIN = 6
WS_R = 2.5

function ws_width():
    count = ws_state["count"]
    if count <= 1:
        return 0
    end
    return count * sz(WS_BOX_W) + (count - 1) * sz(WS_GAP) + sz(WS_MARGIN) * 2
end

function on_ws_draw(bar, cr, area):
    count = ws_state["count"]
    if count <= 1:
        return False
    end
    w = Float(gtk.widget_get_allocated_width(area))
    h = Float(gtk.widget_get_allocated_height(area))
    total = Float(count * sz(WS_BOX_W) + (count - 1) * sz(WS_GAP))
    sx = (w - total) / 2.0
    sy = (h - Float(sz(WS_BOX_H))) / 2.0
    # barva pisma listy: na bile liste (styl Windows) tmave
    ink = [255, 255, 255]
    if bar["dark_ink"]:
        ink = tokens.COLORS["on_glass_light"]
    end
    index = 0
    while index < count:
        bx = sx + Float(index) * Float(sz(WS_BOX_W) + sz(WS_GAP))
        active = index == ws_state["current"] - 1
        call cairo.rounded_rectangle(cr, bx, sy, Float(sz(WS_BOX_W)), Float(sz(WS_BOX_H)), WS_R)
        if active:
            call material.set_rgba(cr, [ink[0], ink[1], ink[2], 0.85])
            call cairo.fill(cr)
        else:
            call material.set_rgba(cr, [ink[0], ink[1], ink[2], 0.3])
            call cairo.fill(cr)
        end
        index += 1
    end
    return False
end

function on_ws_press(bar, event, area):
    if gtk.event_button(event) == 3 and plain_press(event):
        return show_ctx_menu("workspaces", event)
    end
    if gtk.event_button(event) != 1:
        return False
    end
    count = ws_state["count"]
    if count <= 1:
        return True
    end
    w = Float(gtk.widget_get_allocated_width(area))
    total = Float(count * sz(WS_BOX_W) + (count - 1) * sz(WS_GAP))
    sx = (w - total) / 2.0
    px = Float(Int(gtk.event_x(event)))
    index = 0
    while index < count:
        bx = sx + Float(index) * Float(sz(WS_BOX_W) + sz(WS_GAP))
        if px >= bx and px < bx + Float(sz(WS_BOX_W)):
            call wm.request({"cmd": "switch_workspace", "number": index + 1}, None)
            return True
        end
        index += 1
    end
    return True
end

function on_wm_event(event):
    if event.get("event", "") == "workspace":
        ws_state["current"] = event.get("current", 1)
        ws_state["count"] = event.get("count", 4)
        for b in bars:
            pager = b.get("pager", 0)
            if pager != 0:
                call gtk.widget_set_size_request(pager, ws_width(), -1)
                call gtk.widget_set_visible(pager, item_enabled("workspaces") and ws_state["count"] > 1)
                call gtk.widget_queue_draw(pager)
            end
        end
    elif event.get("event", "") == "media":
        call on_media_key(event.get("action", ""))
    end
    return 0
end

function on_media_key(action):
    if action == "volume_up_key" or action == "volume_down_key":
        delta = 5 if action == "volume_up_key" else -5
        volume = status.state["sound"]["volume"]
        if volume < 0:
            return 0
        end
        if osd["kind"] == "volume" and osd["timer"] != 0:
            volume = osd["value"]
        end
        target = max(0, min(100, volume + delta))
        call status.set_volume(target)
        call show_osd("volume", target, False)
    elif action == "volume_mute_key":
        muted = not status.state["sound"]["muted"]
        call lglib.spawn_quiet(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
        call show_osd("volume", max(0, status.state["sound"]["volume"]), muted)
    elif action == "brightness_up_key" or action == "brightness_down_key":
        delta = 5 if action == "brightness_up_key" else -5
        call status.change_brightness(delta)
        osd["bright_est"] = max(0, min(100, osd.get("bright_est", 50) + delta))
        call show_osd("brightness", osd["bright_est"], False)
    elif action == "mic_mute_key":
        call lglib.spawn_quiet(["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle"])
    elif action == "media_play_key" or action == "media_next_key" or action == "media_previous_key":
        cmd = "play-pause"
        if action == "media_next_key":
            cmd = "next"
        elif action == "media_previous_key":
            cmd = "previous"
        end
        call lglib.spawn_quiet(["playerctl", cmd])
    end
    return 0
end

function build_bar(bar):
    win = bar["win"]
    box = gtk.box_new(0, 0)
    call gtk.widget_set_margins(box, 0, 4, 0, 0)
    left = gtk.box_new(0, 0)
    right = gtk.box_new(0, 0)
    call icon_item(bar, "menu", "luxos-logo-symbolic", "", left)
    app = gtk.label_new(ui["app"])
    call gtk.widget_add_class(app, "lb-app")
    call gtk.label_set_ellipsize(app, 3)
    call gtk.label_set_max_width_chars(app, 40)
    call gtk.widget_set_margins(app, 0, 6, 0, 0)
    call gtk.box_pack_start(left, app, False, False, 0)
    bar["app"] = app
    # workspace indikator (tecky)
    pager = gtk.drawing_area_new()
    call gtk.widget_set_size_request(pager, ws_width(), -1)
    call gtk.widget_add_events(pager, 256)
    call connect(bar, pager, "draw", 1, on_ws_draw, bar)
    call connect(bar, pager, "button-press-event", 1, on_ws_press, bar)
    call gtk.box_pack_start(left, pager, False, False, 0)
    bar["pager"] = pager
    tasks = gtk.box_new(0, 2)
    call gtk.widget_set_margins(tasks, 6, 0, 0, 0)
    call gtk.box_pack_start(left, tasks, False, False, 0)
    bar["tasks"] = tasks
    bar["task_buttons"] = {}
    clock = gtk.label_new(ui["clock"])
    call gtk.widget_add_class(clock, "lb-clock")
    b = bar_button(bar, clock, ui["clock_tip"], on_item_press, "calendar")
    bar["items"]["calendar"] = [b, clock, 0]
    bar["clock"] = clock
    tray = gtk.box_new(0, 0)
    call gtk.box_pack_start(right, tray, False, False, 0)
    bar["tray"] = tray
    meter = gtk.label_new(cpu["text"])
    call gtk.widget_add_class(meter, "lb-cpu")
    cb = bar_button(bar, meter, i18n.T("System Monitor"), on_item_press, "cpu")
    bar["items"]["cpu"] = [cb, meter, 0]
    call gtk.box_pack_start(right, cb, False, False, 0)
    for id in ["memory", "traffic"]:
        label = gtk.label_new(meters[id])
        button = bar_button(bar, label, i18n.T("System Monitor"), on_item_press, id)
        bar["items"][id] = [button, label, 0]
        call gtk.box_pack_start(right, button, False, False, 0)
    end
    badge = gtk.label_new("")
    call gtk.widget_add_class(badge, "lb-badge")
    # podtrzeni Caps Lock hned pod pismem, ne u spodniho okraje listy
    call gtk.widget_set_valign(badge, gtk.ALIGN_CENTER)
    flag = gtk.image_new_from_pixbuf(0)
    call luxos_gtk.widget_set_no_show_all(flag, True)
    call luxos_gtk.widget_set_no_show_all(badge, True)
    keys = gtk.box_new(0, 0)
    call gtk.box_pack_start(keys, flag, False, False, 0)
    call gtk.box_pack_start(keys, badge, False, False, 0)
    kb = bar_button(bar, keys, "", on_item_press, "keyboard")
    call gtk.widget_add_class(kb, "kb")
    call connect(bar, kb, "button-release-event", 1, on_keyboard_release, 0)
    bar["items"]["keyboard"] = [kb, badge, flag]
    if ui["trace"]:
        call gtk.connect(kb, "size-allocate", on_badge_allocate)
    end
    call gtk.box_pack_start(right, kb, False, False, 0)
    # poradi jako lista na X11: klavesnice, sit, zvuk, baterie, Hledani, Ovladaci centrum, oznameni, hodiny
    call icon_item(bar, "network", "network-wireless-signal-excellent-symbolic", i18n.T("Wi-Fi"), right)
    call icon_item(bar, "sound", "audio-volume-high-symbolic", i18n.T("Sound"), right)
    battery = gtk.box_new(0, 3)
    bat_icon = icon("battery-level-100-symbolic")
    bat_label = gtk.label_new("")
    call gtk.box_pack_start(battery, bat_icon, False, False, 0)
    call gtk.box_pack_start(battery, bat_label, False, False, 0)
    bb = bar_button(bar, battery, "", on_item_press, "battery")
    bar["items"]["battery"] = [bb, bat_icon, bat_label]
    call gtk.box_pack_start(right, bb, False, False, 0)
    call icon_item(bar, "search", "luxos-search-symbolic", i18n.T("Search"), right)
    call icon_item(bar, "control-center", "luxos-control-center-symbolic", i18n.T("Control Center"), right)
    call icon_item(bar, "notifications", "notification-symbolic", i18n.T("Notifications"), right)
    call connect(bar, bar["items"]["sound"][0], "scroll-event", 1, on_sound_scroll, 0)
    call gtk.widget_add_events(bar["items"]["sound"][0], 2097152 + 8388608)
    call connect(bar, bar["items"]["battery"][0], "scroll-event", 1, on_battery_scroll, 0)
    call gtk.widget_add_events(bar["items"]["battery"][0], 2097152 + 8388608)
    call gtk.box_pack_start(box, left, False, False, 0)
    call gtk.box_pack_end(box, right, False, False, 0)
    bar["box"] = box
    bar["right"] = right
    bar["clock_center"] = None
    call place_clock(bar)
    call order_bar(bar)
    call gtk.widget_add_events(win, 256)
    call lglib.connect_data(win, "button-press-event", 1, on_bar_right_click, bar)
    call gtk.container_add(win, box)
    return 0
end

# ---- prave tlacitko na liste: kontextova nabidka ---------------------------------------------------
# Prave tlacitko na prazdne casti listy (klavesnice ma navic vlastni nabidku): nastaveni listy,
# Monitor systemu a Nastaveni. Nabidka vznikne jednou a zustane (gtk_menu_popup_at_pointer s udalosti kliku).
ctx_menu = {}

# Nastaveni polozky, na kterou se kliklo: [popisek, prikaz]. Polozky bez vlastniho nastaveni (Hledani, Ovladaci
# centrum, hodiny, aplikace) maji jen obecnou nabidku listy.
function item_settings(kind):
    if kind == "sound":
        return [i18n.T("Sound Settings…"), ["luxos-settings", "sound"]]
    elif kind == "network":
        return [i18n.T("Wi-Fi Settings…"), ["luxos-settings", "wifi"]]
    elif kind == "battery":
        return [i18n.T("Battery & Power Settings…"), ["luxos-settings", "power"]]
    elif kind == "notifications":
        return [i18n.T("Notification Settings…"), ["luxos-settings", "notifications"]]
    elif kind == "workspaces":
        return [i18n.T("Windows & Workspaces Settings…"), ["luxos-settings", "windows"]]
    end
    return None
end

# Nabidka pro polozku listy: jeji nastaveni nahore, pod nim obecne polozky listy; vznikne jednou pro kazdy druh
# Hodiny: zobrazeni primo v nabidce (zaskrtavaci polozky), stav se meni, proto se nabidka stavi pokazde znovu
function clock_menu():
    if "calendar" in ctx_menu:
        call gtk.widget_destroy(ctx_menu["calendar"])
    end
    menu = luxos_gtk.menu_new()
    call gtk.widget_add_class(menu, "lx-popup")
    for entry in [[i18n.T("Show Seconds"), "BAR_SECONDS", clock_seconds()], [i18n.T("24-Hour Time"), "CLOCK_24H", clock_24h()],
                  [i18n.T("Show Date"), "BAR_DATE", clock_date()]]:
        item = luxos_gtk.check_menu_item_new(entry[0])
        call luxos_gtk.check_menu_item_set_active(item, entry[2])
        call lglib.connect_data(item, "toggled", 0, on_clock_option, entry[1])
        call luxos_gtk.menu_append(menu, item)
    end
    call luxos_gtk.menu_append(menu, luxos_gtk.separator_menu_item_new())
    for entry in [[i18n.T("Date & Time Settings…"), ["luxos-settings", "datetime"]], [i18n.T("Open Clock"), ["luxos-clock-app"]]]:
        item = luxos_gtk.menu_item_new(entry[0])
        call lglib.connect_data(item, "activate", 0, on_ctx_activate, entry[1])
        call luxos_gtk.menu_append(menu, item)
    end
    call gtk.widget_show_all(menu)
    ctx_menu["calendar"] = menu
    return menu
end

# Zapis do appearance.conf (Nastaveni > Datum a cas cte totez); lista ho sleduje a hodiny prekresli sama
function on_clock_option(key, item):
    on = luxos_gtk.check_menu_item_get_active(item)
    path = config_dir() + "/appearance.conf"
    lines = []
    found = False
    for line in lglib.read_text(path).split("\n"):
        if line.split("=")[0].strip() == key:
            lines.append(key + "=" + ("yes" if on else "no"))
            found = True
        elif line != "":
            lines.append(line)
        end
    end
    if not found:
        lines.append(key + "=" + ("yes" if on else "no"))
    end
    call lglib.mkdir_p(config_dir())
    call lglib.write_atomic(path, "\n".join(lines) + "\n")
    return 0
end

function ctx_menu_get(kind):
    if kind == "calendar":
        return clock_menu()
    end
    if kind in ctx_menu:
        return ctx_menu[kind]
    end
    menu = luxos_gtk.menu_new()
    call gtk.widget_add_class(menu, "lx-popup")
    entries = [[i18n.T("Customize Menu Bar…"), ["luxos-studio", "bar"]], [i18n.T("Menu Bar Items…"), ["luxos-settings", "menu-bar"]], [i18n.T("System Monitor"), ["luxos-monitor"]],
               None, [i18n.T("Open Settings"), ["luxos-settings"]]]
    own = item_settings(kind)
    if own != None:
        entries = [own, None] + entries
    end
    for entry in entries:
        if entry == None:
            call luxos_gtk.menu_append(menu, luxos_gtk.separator_menu_item_new())
            continue
        end
        item = luxos_gtk.menu_item_new(entry[0])
        call lglib.connect_data(item, "activate", 0, on_ctx_activate, entry[1])
        call luxos_gtk.menu_append(menu, item)
    end
    call gtk.widget_show_all(menu)
    ctx_menu[kind] = menu
    return menu
end

function on_bar_right_click(bar, event, win):
    return show_ctx_menu("", event)
end

function show_ctx_menu(kind, event):
    if gtk.event_button(event) != 3:
        return False
    end
    call popup.close_all()
    menu = ctx_menu_get(kind)
    # rodic nabidky = okno udalosti (lista na monitoru, kde se kliklo)
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_menu_popup_at_pointer"), __lsl_unbox_int(menu), __lsl_unbox_int(event))
    end
    return True
end

function on_ctx_activate(argv, item):
    call lglib.spawn_quiet(argv)
    return 0
end

# Hodiny na stredu cele listy, ne mezi levou a pravou casti (luxos-bar.c bod 1); BAR_CLOCK=right v appearance.conf
# je da vpravo. Zmena nastaveni hodiny presune bez restartu listy.
function place_clock(bar):
    center = conf("BAR_CLOCK", "center") != "right"
    if bar["clock_center"] == center:
        return 0
    end
    b = bar["items"]["calendar"][0]
    unsafe:
        call __lsl_qbe_call1(__lsl_symbol("g_object_ref"), ptr(b))
        if bar["clock_center"] == True:
            call __lsl_qbe_call2(__lsl_symbol("gtk_box_set_center_widget"), ptr(bar["box"]), 0)
        elif bar["clock_center"] == False:
            call __lsl_qbe_call2(__lsl_symbol("gtk_container_remove"), ptr(bar["right"]), ptr(b))
        end
        if center:
            call __lsl_qbe_call2(__lsl_symbol("gtk_box_set_center_widget"), ptr(bar["box"]), ptr(b))
        else:
            call gtk.box_pack_start(bar["right"], b, False, False, 0)
        end
        call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), ptr(b))
    end
    bar["clock_center"] = center
    return 0
end

function order_bar(bar):
    order = bar_items.right_order(conf("BAR_ORDER", ""))
    for i in range(len(order)):
        id = order[i]
        widget = bar["tray"] if id == "tray" else bar["items"][id][0]
        call gtk.box_reorder_child(bar["right"], widget, i)
    end
    return 0
end

function add_bar(monitor):
    for bar in bars:
        if bar["monitor"] == monitor:
            return bar
        end
    end
    geo = layer.monitor_geometry(monitor)
    win = gtk.window_new("luxos-bar")
    bar = {"win": win, "monitor": monitor, "output": hub_popup.output_for(monitor), "out_w": geo[2], "out_h": geo[3],
           "scale": max(1, monitor_scale(monitor)), "dark_ink": False, "scrim": 0.0, "scrim_win": 0, "items": {},
           "drawn": False, "traced": False}
    call layer.init_for_window(win)
    # polomer pro rozmazani v kompozitoru (vsechny rohy; horni lezi na okraji obrazovky)
    if ui["clear"]:
        call layer.set_namespace(win, "luxos-bar")
    else:
        call layer.set_namespace(win, "luxos-bar@bar:" + String(RADIUS if rounded() else tokens.radius_of("bar")))
    end
    call layer.set_layer(win, layer.LAYER_TOP)
    call layer.set_monitor(win, monitor)
    call layer.set_anchors(win, [layer.EDGE_BOTTOM if bottom() else layer.EDGE_TOP, layer.EDGE_LEFT, layer.EDGE_RIGHT])
    call layer.set_keyboard_mode(win, layer.KEYBOARD_NONE)
    call layer.auto_exclusive_zone_enable(win)
    call gtk.widget_set_size_request(win, -1, ui["height"])
    call luxos_gtk.window_set_rgba(win)
    call gtk.widget_add_class(win, "luxos-bar")
    call build_bar(bar)
    call connect(bar, win, "draw", 1, on_bar_draw, bar)
    # zaznam se neuvolnuje: GdkMonitor muze zit i po odpojeni (reference GDK) a signal poslat pozdeji
    call lglib.connect_data(monitor, "notify::geometry", 1, on_monitor_changed, bar)
    bars.append(bar)
    call refresh_look(bar)
    call gtk.widget_show_all(win)
    call apply_status(bar)
    call sni.attach(bar["tray"])
    call trace("bar added " + bar["output"] + " " + String(geo[2]) + "x" + String(geo[3]))
    return bar
end

function monitor_scale(monitor):
    unsafe:
        return __lsl_qbe_icall1(__lsl_symbol("gdk_monitor_get_scale_factor"), ptr(monitor))
    end
end

function remove_bar(monitor):
    for bar in List(bars):
        if bar["monitor"] == monitor:
            call bars.remove(bar)
            call popup.close_all()
            call sni.detach(bar["tray"])
            if bar["scrim_win"] != 0:
                call gtk.widget_destroy(bar["scrim_win"])
            end
            call gtk.widget_destroy(bar["win"])
            if bar.get("sharp", 0) != 0:
                call cairo.surface_destroy(bar["sharp"])
            end
            call material.forget_output(bar["output"])
            call trace("bar removed " + bar["output"])
        end
    end
    return 0
end

function on_monitor_added(monitor, display):
    call add_bar(monitor)
    return 0
end

function on_monitor_removed(monitor, display):
    call remove_bar(monitor)
    return 0
end

# Zmena rozliseni nebo meritka monitoru: jiny vyrez tapety
function on_monitor_changed(bar, pspec, monitor):
    if bar not in bars:
        return 0
    end
    geo = layer.monitor_geometry(monitor)
    bar["out_w"] = geo[2]
    bar["out_h"] = geo[3]
    bar["scale"] = max(1, monitor_scale(monitor))
    call refresh_look(bar)
    return 0
end

# ---- nazev aktivni aplikace ---------------------------------------------------------------------

# Radky skupiny [Desktop Entry] souboru .desktop -> slovnik
function desktop_entry(path):
    result = {}
    inside = False
    for line in lglib.read_text(path).split("\n"):
        if line.startswith("["):
            inside = line.strip() == "[Desktop Entry]"
            continue
        end
        cut = line.find("=")
        if inside and cut > 0:
            key = line[0:cut].strip()
            if key not in result:
                result[key] = line[cut + 1:].strip()
            end
        end
    end
    return result
end

function apps_dirs():
    data = env.get("XDG_DATA_HOME", "")
    if data == "":
        data = glib.home_dir() + "/.local/share"
    end
    return [data + "/applications", DEFAULT_APPS]
end

# StartupWMClass -> soubor; jen kdyz app_id neodpovida nazvu souboru (aplikace X11 pres XWayland, stare GTK)
function wm_class_index():
    if ui["wm_classes"] == None:
        index = {}
        for dir in apps_dirs():
            for name in lglib.list_dir(dir):
                if name.endswith(".desktop"):
                    wm_class = desktop_entry(dir + "/" + name).get("StartupWMClass", "")
                    if wm_class != "" and wm_class.lower() not in index:
                        index[wm_class.lower()] = dir + "/" + name
                    end
                end
            end
        end
        ui["wm_classes"] = index
    end
    return ui["wm_classes"]
end

function desktop_file(app_id):
    for dir in apps_dirs():
        if exists(dir + "/" + app_id + ".desktop"):
            return dir + "/" + app_id + ".desktop"
        end
    end
    return wm_class_index().get(app_id.lower(), "")
end

function app_name(app_id):
    hit = ui["app_names"].get(app_id)
    if hit != None:
        return hit
    end
    name = ""
    short = SHORT.get(app_id.lower())
    if short != None:
        name = i18n.T(short)
    else:
        path = desktop_file(app_id)
        if path != "":
            # prejmenovane aplikace LuxOS (luxos-apps-sync) maji prednost
            base = path[text.rfind(path, "/") + 1:]
            if exists(RENAMED_APPS + "/" + base):
                path = RENAMED_APPS + "/" + base
            end
            entry = desktop_entry(path)
            lang = i18n.lang()
            locale = env.get("LANG", "").split(".")[0]
            for key in ["Name[" + locale + "]", "Name[" + lang + "]", "Name"]:
                if name == "":
                    name = entry.get(key, "")
                end
            end
        end
    end
    ui["app_names"][app_id] = name
    return name
end

# Nazev do listy: Name z .desktop, bez nej titulek okna, nikdy syrovy app_id nebo nazev programu.
# Korenove okno Xwayland v sandboxu ("Xwayland on :0") luxwm prejmenuje na aplikaci ze sandboxu.
function window_name(app_id, title):
    name = ""
    if app_id != "":
        name = app_name(app_id)
    end
    if name == "" and title != "" and not title.startswith("Xwayland on "):
        name = title
    end
    return name
end

function update_app():
    name = ""
    if wl.available():
        for t in wl.toplevels():
            if (wl.toplevel_state(t) & wl.STATE_ACTIVATED) != 0:
                name = window_name(wl.toplevel_app_id(t), wl.toplevel_title(t))
                break
            end
        end
    end
    if name == "":
        name = i18n.T("Desktop")
    end
    if name == ui["app"]:
        return 0
    end
    ui["app"] = name
    for bar in bars:
        call gtk.label_set_text(bar["app"], name)
    end
    call trace("app " + name)
    return 0
end

# ---- seznam oken (BAR_SHOW_TASKS, styl Windows) --------------------------------------------------------

function task_icon(app_id):
    path = desktop_file(app_id) if app_id != "" else ""
    name = desktop_entry(path).get("Icon", "") if path != "" else ""
    if name.startswith("/"):
        pb = gtk.pixbuf_new_from_file_at_scale(name, sz(16), sz(16), True)
        if pb != 0:
            image = gtk.image_new_from_pixbuf(pb)
            call glib.object_unref(pb)
            return image
        end
        name = ""
    end
    image = gtk.image_new_from_icon_name(name if name != "" else "application-x-executable", 1)
    call gtk.image_set_pixel_size(image, sz(16))
    return image
end

function task_title(t):
    title = wl.toplevel_title(t)
    if title == "" or title.startswith("Xwayland on "):
        title = window_name(wl.toplevel_app_id(t), "")
    end
    return title
end

function update_tasks():
    shown = item_enabled("tasks") and wl.available()
    handles = wl.toplevels() if shown else []
    for bar in bars:
        buttons = bar["task_buttons"]
        for h in List(buttons):
            if not (h in handles):
                call gtk.widget_destroy(buttons[h][0])
                call buttons.pop(h)
            end
        end
        for h in handles:
            if not (h in buttons):
                box = gtk.box_new(0, 6)
                image = task_icon(wl.toplevel_app_id(h))
                label = gtk.label_new("")
                call gtk.label_set_ellipsize(label, 3)
                call gtk.label_set_max_width_chars(label, 20)
                call gtk.box_pack_start(box, image, False, False, 0)
                call gtk.box_pack_start(box, label, False, False, 0)
                b = bar_button(bar, box, "", on_task_press, h)
                call gtk.widget_add_class(b, "lb-task")
                call gtk.box_pack_start(bar["tasks"], b, False, False, 0)
                buttons[h] = [b, label]
                if ui["trace"]:
                    call lglib.connect_data(b, "size-allocate", 1, on_task_allocate, wl.toplevel_app_id(h))
                end
                call gtk.widget_show_all(b)
            end
            state = wl.toplevel_state(h)
            title = task_title(h)
            if gtk.label_get_text(buttons[h][1]) != title:
                call gtk.label_set_text(buttons[h][1], title)
                call gtk.widget_set_tooltip(buttons[h][0], title)
            end
            active = (state & wl.STATE_ACTIVATED) != 0 and (state & wl.STATE_MINIMIZED) == 0
            call luxos_gtk.widget_set_class(buttons[h][0], "active", active)
            call luxos_gtk.widget_set_class(buttons[h][0], "minimized", (state & wl.STATE_MINIMIZED) != 0)
        end
        call gtk.widget_set_visible(bar["tasks"], shown)
    end
    return 0
end

# Klik na okno v seznamu: aktivni okno minimalizuje, jine (i minimalizovane) aktivuje - jako hlavni panel Windows
function on_task_press(handle, event, widget):
    if gtk.event_button(event) != 1 or plain_press(event) == False:
        return True
    end
    state = wl.toplevel_state(handle)
    if (state & wl.STATE_ACTIVATED) != 0 and (state & wl.STATE_MINIMIZED) == 0:
        call trace("task minimize " + wl.toplevel_app_id(handle))
        call wl.minimize(handle, True)
    else:
        call trace("task activate " + wl.toplevel_app_id(handle))
        call wl.activate(handle)
    end
    return True
end

function on_wl(kind, handle, a, b):
    if kind == wl.TOPLEVEL_NEW or kind == wl.TOPLEVEL_CHANGED or kind == wl.TOPLEVEL_CLOSED:
        call update_app()
        call update_tasks()
    elif kind == wl.OUTPUT_NEW or kind == wl.HEAD_NEW or kind == wl.HEAD_CHANGED:
        # vystup Waylandu muze prijit az po monitoru GDK: nazev pro tapetu doplnit
        for bar in bars:
            name = hub_popup.output_for(bar["monitor"])
            if name != bar["output"]:
                bar["output"] = name
                call refresh_look(bar)
            end
        end
    end
    return 0
end

# ---- hodiny ----------------------------------------------------------------------------------------

function clock_parts():
    fixed = env.get("LUXOS_BAR_NOW", "")
    if fixed != "":
        d = fixed.split(" ")[0].split("-")
        y = Int(d[0])
        m = Int(d[1])
        day = Int(d[2])
        return [y, m, day, glib.weekday(y, m, day) - 1, fixed.split(" ")[1]]
    end
    p = luxos_sys.strftime_local("%Y %-m %-d %u %H:%M:%S").split(" ")
    return [Int(p[0]), Int(p[1]), Int(p[2]), Int(p[3]) - 1, p[4]]
end

# 12/24 h: CLOCK_24H=yes|no v appearance.conf (Nastaveni > Datum a cas), jinak podle jazyka (en_US = 12 h)
function clock_24h():
    value = ui["conf"].get("CLOCK_24H", "").strip()
    if value != "":
        return value == "yes"
    end
    lang = env.get("LC_TIME", "")
    if lang == "":
        lang = env.get("LANG", "")
    end
    for prefix in ["en_US", "en_CA", "en_AU", "en_NZ", "en_PH", "en_IN"]:
        if lang.startswith(prefix):
            return False
        end
    end
    return True
end

# Sekundy (BAR_SECONDS=yes) a datum (BAR_DATE=no ho skryje) v appearance.conf: prave tlacitko na hodinach
function clock_seconds():
    return ui["conf"].get("BAR_SECONDS", "").strip() == "yes"
end

function clock_date():
    return ui["conf"].get("BAR_DATE", "").strip() != "no"
end

# "HH:MM" nebo "HH:MM:SS" (LUXOS_BAR_NOW v testech bez sekund)
function clock_time(hms):
    parts = hms.split(":")
    tail = ":" + parts[1]
    if clock_seconds():
        tail = tail + ":" + (parts[2] if len(parts) > 2 else "00")
    end
    if clock_24h():
        return parts[0] + tail
    end
    hour = Int(parts[0])
    suffix = "AM" if hour < 12 else "PM"
    hour = hour % 12
    if hour == 0:
        hour = 12
    end
    return String(hour) + tail + " " + suffix
end

function update_clock():
    p = clock_parts()
    now = clock_time(p[4])
    if clock_date():
        now = i18n.weekday_short(p[3]) + " " + i18n.format_date(p[0], p[1], p[2], p[3], "short") + "  " + now
    end
    tip = i18n.format_date(p[0], p[1], p[2], p[3], "year")
    if now == ui["clock"]:
        return 0
    end
    ui["clock"] = now
    ui["clock_tip"] = tip
    call trace("clock " + now)
    for bar in bars:
        call gtk.label_set_text(bar["clock"], now)
        call gtk.widget_set_tooltip(bar["items"]["calendar"][0], tip)
    end
    return 0
end

# Jednorazovy casovac na zacatek dalsi minuty (po probuzeni hned znovu, viz status.on_resume)
function schedule_clock():
    if ui.get("clock_timer", 0) != 0:
        call glib.source_remove(ui["clock_timer"])
    end
    left = 60000 - (real_time_us() // 1000) % 60000 + 20
    if clock_seconds():
        left = 1000 - (real_time_us() // 1000) % 1000 + 20
    end
    ui["clock_timer"] = lglib.timeout_add_data(left, on_clock_tick, 0)
    return 0
end

function on_clock_tick(unused):
    ui["clock_timer"] = 0
    call update_clock()
    call schedule_clock()
    # necinna lista naalokuje jen par kB za minutu; automaticky uklid prijde az po 2 MiB alokaci, do te doby
    # by halda (RSS) rostla o odpad; uklid zde trva pod 1 ms (namereno 0,6-0,8 ms)
    call gc()
    return False
end

# ---- stav systemu --------------------------------------------------------------------------------

function set_item(bar, kind, icon_name, tooltip, visible):
    item = bar["items"][kind]
    call gtk.widget_set_visible(item[0], visible and item_enabled(kind))
    if icon_name != "":
        call set_icon(item[1], icon_name)
    end
    call gtk.widget_set_tooltip(item[0], tooltip)
    return 0
end

function apply_status(bar):
    s = status.state
    net = s["network"]
    call set_item(bar, "network", net["icon"], net["tip"], net["icon"] != "")
    snd = s["sound"]
    call set_item(bar, "sound", snd["icon"], snd["tip"], snd["icon"] != "")
    bat = s["battery"]
    call set_item(bar, "battery", bat["icon"], bat["tip"], bat["icon"] != "")
    call gtk.label_set_text(bar["items"]["battery"][2], bat["text"])
    notes = s["notifications"]
    call set_icon(bar["items"]["notifications"][1], notes["icon"])
    call gtk.widget_set_visible(bar["app"], item_enabled("app"))
    call update_tasks()
    call gtk.widget_set_visible(bar["pager"], item_enabled("workspaces") and ws_state["count"] > 1)
    call gtk.widget_set_visible(bar["tray"], item_enabled("tray"))
    for kind in ["cpu", "memory", "traffic", "search", "control-center", "notifications"]:
        call gtk.widget_set_visible(bar["items"][kind][0], item_enabled(kind))
    end
    call gtk.label_set_text(bar["items"]["cpu"][1], cpu["text"])
    kb = s["keyboard"]
    item = bar["items"]["keyboard"]
    call gtk.label_set_text(item[1], kb["short"])
    call luxos_gtk.widget_set_class(item[1], "caps", kb["caps"])
    # vlajka jako panel xkb na X11 jen na prani (BAR_KEYBOARD=flag v appearance.conf), jinak stitek
    pixbuf = 0
    if conf("BAR_KEYBOARD", "") == "flag":
        pixbuf = flag_pixbuf(kb["short"].lower())
    end
    if pixbuf != 0:
        call gtk.image_set_from_pixbuf(item[2], pixbuf)
    end
    call gtk.widget_set_visible(item[2], pixbuf != 0)
    call gtk.widget_set_visible(item[1], pixbuf == 0)
    # jedno rozlozeni: neni co prepinat (jako luxos-xkb.c na X11), jen zapnuty Caps Lock je videt
    call gtk.widget_set_visible(item[0], item_enabled("keyboard") and (len(kb["layouts"]) > 1 or kb["caps"]))
    call gtk.widget_set_tooltip(item[0], kb["tip"])
    return 0
end

function flag_pixbuf(code):
    if code == "":
        return 0
    end
    key = code + String(ui["height"])
    if key not in ui["flags"]:
        ui["flags"][key] = 0
        path = FLAGS + "/" + code + ".svg"
        if exists(path):
            safe:
                ui["flags"][key] = gtk.pixbuf_new_from_file_at_scale(path, sz(FLAG_W), sz(FLAG_H), 1)
            end
            call trace("flag " + code + (" " + path if ui["flags"][key] != 0 else " failed"))
        end
    end
    return ui["flags"][key]
end

function on_status(kind):
    if kind == "network":
        net = status.state["network"]
        call popup.wifi_status(net["portal"], net["context"])
    elif kind == "suspend" or kind == "resume":
        call popup.wifi_sleep(kind == "suspend")
    end
    for bar in bars:
        call apply_status(bar)
    end
    call trace("status " + kind + " " + status.summary(kind))
    if kind == "resume":
        call update_clock()
        call schedule_clock()
    end
    return 0
end

# ---- kliky ------------------------------------------------------------------------------------------

function plain_press(event):
    unsafe:
        # GdkEventButton.type: GDK_BUTTON_PRESS 4
        return __lsl_qbe_s32(__lsl_qbe_load32(__lsl_unbox_int(event))) == 4
    end
end

function bar_of(widget):
    win = gtk.widget_get_toplevel(widget)
    for bar in bars:
        if bar["win"] == win:
            return bar
        end
    end
    return None
end

function on_menu_item(argv, item):
    call lglib.spawn_app(argv)
    return 0
end

# Nabidka rozlozeni pod odznakem: aktivni zaskrtnute, klik prepne (luxwm), dole nastaveni. Stavi se znovu
# jen pri jinem seznamu rozlozeni (zaznamy signalu se neuvolnuji).
function show_layouts(widget):
    kb = status.state["keyboard"]
    if ui["layout_menu"] == 0 or ui["layout_names"] != kb["names"]:
        if ui["layout_menu"] != 0:
            call gtk.widget_destroy(ui["layout_menu"])
        end
        menu = luxos_gtk.menu_new()
        items = []
        for i in range(len(kb["names"])):
            item = luxos_gtk.check_menu_item_new(kb["names"][i])
            call lglib.connect_data(item, "activate", 0, on_layout_item, i)
            call luxos_gtk.menu_append(menu, item)
            items.append(item)
        end
        if len(items) > 0:
            call luxos_gtk.menu_append(menu, luxos_gtk.separator_menu_item_new())
        end
        settings = luxos_gtk.menu_item_new(i18n.T("Keyboard Settings…"))
        call lglib.connect_data(settings, "activate", 0, on_menu_item, ["luxos-keyboard"])
        call luxos_gtk.menu_append(menu, settings)
        menu_bar = luxos_gtk.menu_item_new(i18n.T("Menu Bar Items…"))
        call lglib.connect_data(menu_bar, "activate", 0, on_menu_item, ["luxos-settings", "menu-bar"])
        call luxos_gtk.menu_append(menu, menu_bar)
        call gtk.widget_show_all(menu)
        ui["layout_menu"] = menu
        ui["layout_items"] = items
        ui["layout_names"] = [name for name in kb["names"]]
    end
    # set_active posle "activate"; on_layout_item prepina jen na neaktivni rozlozeni, takze nic nespusti
    for i in range(len(ui["layout_items"])):
        call luxos_gtk.check_menu_item_set_active(ui["layout_items"][i], i == kb["current"])
    end
    call trace("layout menu " + String(len(ui["layout_items"])))
    unsafe:
        call __lsl_qbe_call5(__lsl_symbol("gtk_menu_popup_at_widget"), ptr(ui["layout_menu"]), ptr(widget), 7, 1, 0)
    end
    return 0
end

# Poloha odznaku pro testy (klik na nabidku rozlozeni)
function on_badge_allocate(allocation, widget):
    a = gtk.widget_get_allocation(widget)
    if a[2] <= 1:
        return 0
    end
    unsafe:
        xy = __lsl_byte_zeros(8)
        base = lglib.data(xy)
        call __lsl_qbe_call6(__lsl_symbol("gtk_widget_translate_coordinates"), ptr(widget), ptr(gtk.widget_get_toplevel(widget)), 0, 0, base, base + 4)
        x = __lsl_qbe_s32(__lsl_qbe_load32(base))
    end
    call trace("badge keyboard " + String(x) + " " + String(a[2]))
    return 0
end

# testy: poloha tlacitka okna v liste
function on_task_allocate(app_id, allocation, widget):
    a = gtk.widget_get_allocation(widget)
    if a[2] <= 1:
        return 0
    end
    unsafe:
        xy = __lsl_byte_zeros(8)
        base = lglib.data(xy)
        call __lsl_qbe_call6(__lsl_symbol("gtk_widget_translate_coordinates"), ptr(widget), ptr(gtk.widget_get_toplevel(widget)), 0, 0, base, base + 4)
        x = __lsl_qbe_s32(__lsl_qbe_load32(base))
    end
    call trace("task at " + app_id + " " + String(x) + " " + String(a[2]))
    return 0
end

function on_layout_item(index, item):
    # zaskrtnuti nastavi i program (set_active), prepina jen klik na neaktivni rozlozeni
    if index != status.state["keyboard"]["current"] and luxos_gtk.check_menu_item_get_active(item):
        call trace("layout switch " + String(index))
        call status.switch_layout(index)
    end
    return 0
end

# Klik na kod rozlozeni: prepnout hned pri pusteni na dalsi rozlozeni; podrzeni LONG_PRESS_MS = nabidka
function keyboard_press(widget):
    ui["kb_press"] += 1
    ui["kb_held"] = True
    ui["kb_widget"] = widget
    call lglib.timeout_add_data(LONG_PRESS_MS, on_keyboard_long, ui["kb_press"])
    return 0
end

function on_keyboard_long(press):
    if press == ui["kb_press"] and ui["kb_held"]:
        ui["kb_held"] = False
        call show_layouts(ui["kb_widget"])
    end
    return False
end

function on_keyboard_release(unused, event, widget):
    if gtk.event_button(event) != 1 or not ui["kb_held"]:
        return True
    end
    ui["kb_held"] = False
    kb = status.state["keyboard"]
    if len(kb["layouts"]) > 1:
        call trace("layout next " + String((kb["current"] + 1) % len(kb["layouts"])))
        call status.next_layout()
    end
    return True
end

function on_item_press(kind, event, widget):
    # rozlozeni klavesnice: prave tlacitko = nabidka
    if kind == "keyboard" and gtk.event_button(event) == 3 and plain_press(event):
        call popup.close_all()
        call show_layouts(widget)
        return True
    end
    # jen prvni stisk: rychly druhy klik posle navic GDK_2BUTTON_PRESS (prepnuti by se vratilo)
    if gtk.event_button(event) == 3 and plain_press(event) and kind == "menu" and conf("BAR_START", "menu") == "launchpad":
        # tlacitko Start: prave tlacitko = nabidka systemu (napajeni), jako ve Windows
        bar = bar_of(widget)
        if bar != None:
            ui["last_bar"] = bar
            call open_popup(bar, "system", widget, gtk.event_time(event))
        end
        return True
    end
    if gtk.event_button(event) == 3 and plain_press(event):
        return show_ctx_menu(kind, event)
    end
    if gtk.event_button(event) != 1 or plain_press(event) == False:
        return True
    end
    bar = bar_of(widget)
    if bar == None:
        return False
    end
    ui["last_bar"] = bar
    if kind == "menu" and conf("BAR_START", "menu") == "launchpad":
        # tlacitko Start (styl Windows): Launchpad; nabidka systemu je na pravem tlacitku
        call popup.close_all()
        call trace("start launchpad")
        call glib.spawn_quiet(["luxos-launchpad"])
    elif kind == "menu":
        call open_popup(bar, "system", widget, gtk.event_time(event))
    elif kind in ["cpu", "memory", "traffic"]:
        call popup.close_all()
        call lglib.spawn_quiet(["luxos-monitor"])
    elif kind == "control-center" or kind == "battery":
        call popup.close_all()
        call open_hub(bar, widget, gtk.event_time(event), "luxos-cc-toggle")
    elif kind == "calendar":
        call popup.close_all()
        call open_hub(bar, widget, gtk.event_time(event), "luxos-calendar-toggle")
    elif kind == "keyboard":
        call popup.close_all()
        call keyboard_press(widget)
    elif kind == "search":
        call popup.close_all()
        call glib.spawn_quiet(["luxos-search"])
    else:
        name = kind
        if kind == "network":
            name = "wifi"
        end
        call open_popup(bar, name, widget, gtk.event_time(event))
    end
    return True
end

function open_popup(bar, name, widget, event_time):
    a = gtk.widget_get_allocation(widget)
    call popup.toggle(name, bar["monitor"], bar["output"], bar["out_w"], bar["out_h"], bar["scale"], a[0] + a[2] // 2,
                      widget, event_time)
    return 0
end

# Lista, kde se naposledy klikalo (signaly z Ovladaciho centra), jinak prvni; None = zadna
function signal_bar():
    bar = ui["last_bar"]
    if bar == None or bar not in bars:
        if len(bars) == 0:
            return None
        end
        bar = bars[0]
    end
    return bar
end

# SIGUSR1 (Ovladaci centrum): okno Wi-Fi pod ikonou site listy, kde se naposledy klikalo; bez ikony site pod
# Ovladacim centrem
function on_sigusr1():
    bar = signal_bar()
    if bar == None:
        return True
    end
    widget = bar["items"]["network"][0]
    if not gtk.widget_get_visible(widget):
        widget = bar["items"]["control-center"][0]
    end
    call trace("signal wifi")
    if not popup.is_visible("wifi"):
        call open_popup(bar, "wifi", widget, monotonic_ms())
    end
    return True
end

# SIGUSR2 (tlacitko napajeni Ovladaciho centra): nabidka LuxOS pod logem (zamknout, odhlasit, restart, vypnout)
function on_sigusr2():
    bar = signal_bar()
    if bar == None:
        return True
    end
    call trace("signal system")
    if not popup.is_visible("system"):
        call open_popup(bar, "system", bar["items"]["menu"][0], monotonic_ms())
    end
    return True
end

function write_pid():
    safe:
        call lglib.write_atomic(hub_popup.runtime_file("luxos-bar.pid"), String(glib.getpid()) + "\n")
    end
    return 0
end

# Ovladaci centrum a Kalendar bezi v luxos-hub a signal nic nenese: monitor listy a stred tlacitka mu preda soubor
function open_hub(bar, widget, pressed, toggle):
    a = gtk.widget_get_allocation(widget)
    geo = layer.monitor_geometry(bar["monitor"])
    call hub_popup.write_anchor(geo[0], geo[1], a[0] + a[2] // 2, pressed)
    call trace(toggle + " " + String(geo[0]) + " " + String(a[0] + a[2] // 2))
    call glib.spawn_quiet([toggle])
    return 0
end

function on_sound_scroll(unused, event, widget):
    d = gtk.event_scroll_direction(event)
    if d == 0:
        call status.change_volume(5)
    elif d == 1:
        call status.change_volume(-5)
    elif d == 4:
        deltas = gtk.event_scroll_deltas(event)
        if deltas[1] < 0.0:
            call status.change_volume(5)
        elif deltas[1] > 0.0:
            call status.change_volume(-5)
        end
    end
    vol = status.state["sound"]["volume"]
    muted = status.state["sound"]["muted"]
    call show_osd("volume", max(0, min(100, vol)), muted)
    return True
end

function on_battery_scroll(unused, event, widget):
    d = gtk.event_scroll_direction(event)
    delta = 0
    if d == 0:
        delta = 5
        call status.change_brightness(5)
    elif d == 1:
        delta = -5
        call status.change_brightness(-5)
    elif d == 4:
        deltas = gtk.event_scroll_deltas(event)
        if deltas[1] < 0.0:
            delta = 5
            call status.change_brightness(5)
        elif deltas[1] > 0.0:
            delta = -5
            call status.change_brightness(-5)
        end
    end
    osd["bright_est"] = max(0, min(100, osd.get("bright_est", 50) + delta))
    call show_osd("brightness", osd["bright_est"], False)
    return True
end

# ---- start -------------------------------------------------------------------------------------------

function gtk_ready():
    unsafe:
        return __lsl_qbe_icall2(__lsl_symbol("gtk_init_check"), 0, 0) != 0
    end
end

call glib.setlocale()
if not gtk_ready() or not layer.is_wayland() or not layer.is_supported():
    # kod 2: systemd ji znovu nespousti (luxos-bar.service RestartPreventExitStatus)
    call luxos_sys.eprint("luxos-bar: needs a Wayland compositor with layer-shell")
    call exit(2)
end
call material.grayscale_text()
call read_conf()
call apply_css()
# jedno spojeni: protokoly luxos_wl na soketu GDK (udalosti rozesila GDK)
if wl.on_event(on_wl):
    if wl.attach(layer.wl_display()):
        # globaly, pak udalosti vazanych objektu (nazvy vystupu)
        call wl.roundtrip()
        call wl.roundtrip()
    end
end
call update_clock()
call popup.init(ui["dark"], trace)
call status.start(on_status)
call sni.start(trace)
display = layer.default_display()
for monitor in layer.monitors():
    call add_bar(monitor)
end
call glib.signal_connect(display, "monitor-added", on_monitor_added, 1)
call glib.signal_connect(display, "monitor-removed", on_monitor_removed, 1)
call update_app()
call schedule_clock()
call update_cpu_timer()
call update_meters_timer()
call gio.file_monitor(config_dir() + "/appearance.conf", on_conf_changed)
call gio.file_monitor(config_dir() + "/appearance", on_conf_changed)
call lglib.unix_signal_add(SIGUSR1, on_sigusr1)
call lglib.unix_signal_add(SIGUSR2, on_sigusr2)
call write_pid()
# IPC luxwm: workspace indikator
call wm.listen(on_wm_event)
call wm.subscribe(["workspace"])
call wm.subscribe(["media"])
call lglib.spawn_capture(["brightnessctl", "-m"], on_brightness_read, 0)
call trace("ready")
# Aktualizace nahradila /usr/bin/luxos-bar: skoncit, systemd (Restart=always) spusti novou verzi a nove volby
# (napr. styl Windows z LuxOS Studia) plati bez odhlaseni. Az pri druhe kontrole po sobe, at se nekonci
# uprostred instalace baliku. LUXOS_BAR_UPDATE_CHECK jen pro testy (sekundy).
update_seen = [0]

function update_check(unused):
    if lglib.self_replaced():
        update_seen[0] = update_seen[0] + 1
        if update_seen[0] >= 2:
            call trace("new version installed, restarting")
            call gtk.main_quit()
            return False
        end
    else:
        update_seen[0] = 0
    end
    return True
end

call lglib.timeout_add_seconds_data(text.to_int(env.get("LUXOS_BAR_UPDATE_CHECK", ""), 60), update_check, 0)
call gtk.main()
