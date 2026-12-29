# lsl: link libgtk-3.so.0 libgdk-3.so.0 libgdk_pixbuf-2.0.so.0 libcairo.so.2 libatk-1.0.so.0 libgio-2.0.so.0 libgobject-2.0.so.0 libglib-2.0.so.0
# LuxOS - doplnky k modulu gtk LSL 0.10.6 pro Ovladaci centrum, Kalendar a Snimek obrazovky; programy nacitaji
# `load luxos_gtk, gtk as gtk` (co tu neni, bere se ze standardniho modulu). Nazvy = funkce GTK bez gtk_.
#   connect_data(widget, signal, nargs, f, data)   obsluha s vazanou hodnotou (luxos_glib)
#   bin_get_child, image_new, window_get_focus_visible, widget_set_no_show_all, box_set_homogeneous, widget_has_class, widget_set_class(widget, trida, zapnuto),
#   label_set_lines, window_set_wmclass, widget_get_preferred_height/width -> [min, nat], scrolled_window_set_propagate_natural_height,
#   scrolled_window_get_max_content_height, widget_get_font_family, entry_set_width_chars,
#   dialog_new/dialog_add_button/dialog_get_content_area/dialog_set_default_response/dialog_run (agent Bluetooth),
#   css_set(provider, css) (novy obsah poskytovatele: prepnuti svetly/tmavy), settings_theme_name(), settings_prefer_dark(),
#   pointer_position() -> [x, y], screen_active_window() (GdkWindow aktivniho okna podle spravce oken, 0 kdyz neni;
#   nova reference -> glib.object_unref), window_set_rgba(okno) (RGBA visual + app paintable, jen s kompozitorem),
#   window_set_undecorated(okno) (bez zahlavi i od kompozitoru na Waylandu: vlastni semafor v obsahu),
#   Emoji a symboly: selection_set_text/_image, selection_owned, selection_request_text/_image (asynchronne,
#   CLIPBOARD i PRIMARY), x11_server_time(widget), window_set_icon_list(okno, ikona) 16-256 px,
#   primary_monitor_info() -> [x, y, w, h, nazev vystupu] (widgety plochy: tapeta hlavniho monitoru)
#   image_set_icon_scaled(image, name, px) (16 px theme icon scaled to px, bar icons)
#   aplikace prepsane z Pythonu: window_set_header(okno, nadpis), spinner_new/spinner_set, list_box_add (radek bez
#   zvyrazneni), list_box_set_placeholder, stack_new/stack_add_named/stack_*_visible_child_name, dialog_new_header,
#   file_chooser_native_new/native_dialog_run/file_chooser_add_image_filter, overlay_set_pass_through,
#   box_set_center_widget, window_get_focus, widget_get_sensitive, widget_is_button, editable_set_editable,
#   entry_get_visibility, entry_set_icon_tooltip, message_dialog_new(rodic, typ, tlacitka, text), radio_button_new(skupina,
#   popisek) (tlacitko bez kolecka jako prepinac Foto/Video Kamery), toggle_button_new_empty,
#   combo_box_text_remove_all, combo_box_set_active_id
load glib, gtk, cairo
load luxos_glib

RESPONSE_OK = -5
RESPONSE_CANCEL = -6
# GtkIconSize
ICON_MENU = 1
ICON_LARGE_TOOLBAR = 3
ICON_DIALOG = 6

function ptr(value):
    unsafe:
        return __lsl_unbox_int(value)
    end
end

function cstr(text):
    unsafe:
        return __lsl_address(text) + 16
    end
end

function data(bytes):
    unsafe:
        return __lsl_qbe_load64(__lsl_address(bytes) + 24)
    end
end

function flag(value):
    if value:
        return 1
    end
    return 0
end

function connect_data(widget, signal, nargs, handler, bound):
    return luxos_glib.connect_data(widget, signal, nargs, handler, bound)
end

function bin_get_child(bin):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_bin_get_child"), ptr(bin))
    end
end

function window_get_focus_visible(window):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_window_get_focus_visible"), ptr(window)) != 0
    end
end

function image_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_image_new"))
    end
end

function widget_set_no_show_all(widget, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_widget_set_no_show_all"), ptr(widget), flag(value))
    end
end

function widget_set_has_window(widget, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_widget_set_has_window"), ptr(widget), flag(value))
    end
end

function box_set_homogeneous(box, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_box_set_homogeneous"), ptr(box), flag(value))
    end
end

# nejvys N radku zalomeneho textu (s ellipsize se zbytek zkrati)
function label_set_lines(label, lines):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_label_set_lines"), ptr(label), ptr(lines))
    end
end

function widget_has_class(widget, name):
    unsafe:
        context = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_style_context"), ptr(widget))
        return __lsl_qbe_call2(__lsl_symbol("gtk_style_context_has_class"), context, cstr(name)) != 0
    end
end

function widget_set_class(widget, name, on):
    if on:
        return gtk.widget_add_class(widget, name)
    end
    return gtk.widget_remove_class(widget, name)
end

function window_set_wmclass(window, name, class_name):
    unsafe:
        return __lsl_qbe_call3(__lsl_symbol("gtk_window_set_wmclass"), ptr(window), cstr(name), cstr(class_name))
    end
end

function widget_get_preferred_height(widget):
    unsafe:
        cell = __lsl_byte_zeros(8)
        call __lsl_qbe_call3(__lsl_symbol("gtk_widget_get_preferred_height"), ptr(widget), data(cell), data(cell) + 4)
        return [__lsl_qbe_s32(__lsl_qbe_load32(data(cell))), __lsl_qbe_s32(__lsl_qbe_load32(data(cell) + 4))]
    end
end

function widget_get_preferred_width(widget):
    unsafe:
        cell = __lsl_byte_zeros(8)
        call __lsl_qbe_call3(__lsl_symbol("gtk_widget_get_preferred_width"), ptr(widget), data(cell), data(cell) + 4)
        return [__lsl_qbe_s32(__lsl_qbe_load32(data(cell))), __lsl_qbe_s32(__lsl_qbe_load32(data(cell) + 4))]
    end
end

function scrolled_window_set_propagate_natural_height(window, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_scrolled_window_set_propagate_natural_height"), ptr(window), flag(value))
    end
end

function scrolled_window_get_max_content_height(window):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gtk_scrolled_window_get_max_content_height"), ptr(window)))
    end
end

# Rodina pisma widgetu ("Inter"), "" kdyz neni
function widget_get_font_family(widget):
    unsafe:
        context = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_pango_context"), ptr(widget))
        description = __lsl_qbe_call1(__lsl_symbol("pango_context_get_font_description"), context)
        if description == 0:
            return ""
        end
        return glib.from_c(__lsl_qbe_call1(__lsl_symbol("pango_font_description_get_family"), description))
    end
end

function entry_set_width_chars(entry, chars):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_entry_set_width_chars"), ptr(entry), ptr(chars))
    end
end

# ---- dialog -----------------------------------------------------------------------------------------------

function dialog_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_dialog_new"))
    end
end

function dialog_add_button(dialog, text, response):
    unsafe:
        return __lsl_qbe_call3(__lsl_symbol("gtk_dialog_add_button"), ptr(dialog), cstr(text), ptr(response))
    end
end

function dialog_get_content_area(dialog):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_dialog_get_content_area"), ptr(dialog))
    end
end

function dialog_set_default_response(dialog, response):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_dialog_set_default_response"), ptr(dialog), ptr(response))
    end
end

function dialog_run(dialog):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gtk_dialog_run"), ptr(dialog)))
    end
end

function dialog_response(dialog, response):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_dialog_response"), ptr(dialog), ptr(response))
    end
end

# ---- okna nastaveni (aplikace prepsane z Pythonu: HeaderBar, seznamy, kolecko) -------------------------------

# HeaderBar s nadpisem a zaviracim tlacitkem jako titulek okna
function window_set_header(window, title):
    unsafe:
        bar = __lsl_qbe_call0(__lsl_symbol("gtk_header_bar_new"))
        call __lsl_qbe_call2(__lsl_symbol("gtk_header_bar_set_title"), bar, cstr(title))
        call __lsl_qbe_call2(__lsl_symbol("gtk_header_bar_set_show_close_button"), bar, 1)
        call __lsl_qbe_call2(__lsl_symbol("gtk_window_set_titlebar"), ptr(window), bar)
        return bar
    end
end

function header_bar_pack_start(bar, child):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_header_bar_pack_start"), ptr(bar), ptr(child))
    end
end

function header_bar_pack_end(bar, child):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_header_bar_pack_end"), ptr(bar), ptr(child))
    end
end

function spinner_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_spinner_new"))
    end
end

function spinner_set(spinner, active):
    unsafe:
        if active:
            call __lsl_qbe_call1(__lsl_symbol("gtk_spinner_start"), ptr(spinner))
        else:
            call __lsl_qbe_call1(__lsl_symbol("gtk_spinner_stop"), ptr(spinner))
        end
    end
end

function list_box_set_placeholder(box, child):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_list_box_set_placeholder"), ptr(box), ptr(child))
    end
end

# Radek seznamu bez zvyrazneni po kliknuti (Gtk.ListBoxRow(activatable=False))
function list_box_add(box, child):
    unsafe:
        row = __lsl_qbe_call0(__lsl_symbol("gtk_list_box_row_new"))
        call __lsl_qbe_call2(__lsl_symbol("gtk_list_box_row_set_activatable"), row, 0)
        call __lsl_qbe_call2(__lsl_symbol("gtk_container_add"), row, ptr(child))
        call __lsl_qbe_call2(__lsl_symbol("gtk_container_add"), ptr(box), row)
        return row
    end
end

# Stack se strankami podle jmena a prolinanim; vhomogeneous False = vyska podle viditelne stranky
function stack_new(vhomogeneous):
    unsafe:
        stack = __lsl_qbe_call0(__lsl_symbol("gtk_stack_new"))
        # GTK_STACK_TRANSITION_TYPE_CROSSFADE
        call __lsl_qbe_call2(__lsl_symbol("gtk_stack_set_transition_type"), stack, 1)
        call __lsl_qbe_call2(__lsl_symbol("gtk_stack_set_vhomogeneous"), stack, flag(vhomogeneous))
        return stack
    end
end

function stack_set_transition_duration(stack, ms):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_stack_set_transition_duration"), ptr(stack), ptr(ms))
    end
end

function stack_add_named(stack, child, name):
    unsafe:
        call __lsl_qbe_call3(__lsl_symbol("gtk_stack_add_named"), ptr(stack), ptr(child), cstr(name))
    end
end

function stack_set_visible_child_name(stack, name):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_stack_set_visible_child_name"), ptr(stack), cstr(name))
    end
end

function stack_get_visible_child_name(stack):
    unsafe:
        return glib.from_c(__lsl_qbe_call1(__lsl_symbol("gtk_stack_get_visible_child_name"), ptr(stack)))
    end
end

# Dialog s tlacitky v HeaderBar (Gtk.Dialog(use_header_bar=True))
function dialog_new_header():
    unsafe:
        return __lsl_qbe_call4(__lsl_symbol("g_object_new"), __lsl_qbe_call0(__lsl_symbol("gtk_dialog_get_type")), cstr("use-header-bar"), 1, 0)
    end
end

# Vyber souboru pres portal (Gtk.FileChooserNative); run -> RESPONSE_ACCEPT (-3), po pouziti object_unref
function file_chooser_native_new(title, parent, action, accept, cancel):
    unsafe:
        return __lsl_qbe_call5(__lsl_symbol("gtk_file_chooser_native_new"), cstr(title), ptr(parent), ptr(action), cstr(accept), cstr(cancel))
    end
end

function native_dialog_run(dialog):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gtk_native_dialog_run"), ptr(dialog)))
    end
end

# Filtr se vsemi formaty obrazku, ktere umi GdkPixbuf
function file_chooser_add_image_filter(chooser, name):
    unsafe:
        filter = __lsl_qbe_call0(__lsl_symbol("gtk_file_filter_new"))
        call __lsl_qbe_call2(__lsl_symbol("gtk_file_filter_set_name"), filter, cstr(name))
        call __lsl_qbe_call1(__lsl_symbol("gtk_file_filter_add_pixbuf_formats"), filter)
        call __lsl_qbe_call2(__lsl_symbol("gtk_file_chooser_add_filter"), ptr(chooser), filter)
    end
end

function overlay_set_pass_through(overlay, child):
    unsafe:
        call __lsl_qbe_call3(__lsl_symbol("gtk_overlay_set_overlay_pass_through"), ptr(overlay), ptr(child), 1)
    end
end

function box_set_center_widget(box, child):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_box_set_center_widget"), ptr(box), ptr(child))
    end
end

function window_get_focus(window):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_window_get_focus"), ptr(window))
    end
end

function editable_set_editable(editable, on):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_editable_set_editable"), ptr(editable), flag(on))
    end
end

function entry_get_visibility(entry):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gtk_entry_get_visibility"), ptr(entry))) != 0
    end
end

function entry_set_icon_tooltip(entry, position, text):
    unsafe:
        call __lsl_qbe_call3(__lsl_symbol("gtk_entry_set_icon_tooltip_text"), ptr(entry), ptr(position), cstr(text))
    end
end

function widget_get_sensitive(widget):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gtk_widget_get_sensitive"), ptr(widget))) != 0
    end
end

function widget_is_button(widget):
    unsafe:
        if ptr(widget) == 0:
            return False
        end
        return __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), ptr(widget), __lsl_qbe_call0(__lsl_symbol("gtk_button_get_type")))) != 0
    end
end

# Udalost mysi prisla z ovladaciho prvku (tlacitko, prepinac, pole, nabidka, posuvnik) uvnitr okna,
# ne z prazdneho mista. Tlacitka GTK druhy klik dvojkliku nespolknou a ten dojde az k oknu.
function event_on_control(event):
    unsafe:
        widget = __lsl_qbe_call1(__lsl_symbol("gtk_get_event_widget"), ptr(event))
        while widget != 0:
            # typy primo ve volani (GType ulozeny v Listu se do C nepreda spravne)
            if (__lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_button_get_type")))) != 0
                    or __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_switch_get_type")))) != 0
                    or __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_entry_get_type")))) != 0
                    or __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_combo_box_get_type")))) != 0
                    or __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_range_get_type")))) != 0
                    or __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), widget, __lsl_qbe_call0(__lsl_symbol("gtk_text_view_get_type")))) != 0):
                return True
            end
            widget = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_parent"), widget)
        end
        return False
    end
end

# ---- karty -------------------------------------------------------------------------------------------------

function notebook_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_notebook_new"))
    end
end

function notebook_append_page(notebook, child, tab_label):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call3(__lsl_symbol("gtk_notebook_append_page"), ptr(notebook), ptr(child), ptr(tab_label)))
    end
end

function notebook_set_current_page(notebook, index):
    unsafe:
        call __lsl_qbe_call2(__lsl_symbol("gtk_notebook_set_current_page"), ptr(notebook), ptr(index))
    end
end

# ---- styl a nastaveni --------------------------------------------------------------------------------------

function css_set(provider, css):
    unsafe:
        return __lsl_qbe_call4(__lsl_symbol("gtk_css_provider_load_from_data"), ptr(provider), cstr(css), -1, 0)
    end
end

function settings_theme_name():
    return gtk.object_get_string(gtk.settings_get_default(), "gtk-theme-name")
end

function settings_prefer_dark():
    return gtk.object_get_bool(gtk.settings_get_default(), "gtk-application-prefer-dark-theme")
end

# GTK 3 na Waylandu zada pres org_kde_kwin_server_decoration o zahlavi kompozitoru i pro okno bez dekoraci;
# okno s vlastnim zahlavim v obsahu by melo dve nad sebou. Ohlaseni CSD pred namapovanim to opravi.
function on_realize_csd(widget):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        if window != 0 and __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_type_check_instance_is_a"), window, __lsl_qbe_call0(__lsl_symbol("gdk_wayland_window_get_type")))) != 0:
            call __lsl_qbe_call1(__lsl_symbol("gdk_wayland_window_announce_csd"), window)
        end
    end
    return 0
end

function window_set_undecorated(window):
    call gtk.window_set_decorated(window, False)
    call gtk.connect(window, "realize", on_realize_csd)
    return 0
end

# Pruhledne pozadi okna (jen kdyz bezi kompozitor)
function window_set_rgba(window):
    if gtk.screen_is_composited():
        call gtk.widget_set_rgba_visual(window)
    end
    return gtk.widget_set_app_paintable(window, True)
end

# ---- GDK: kurzor a aktivni okno ---------------------------------------------------------------------------------

function pointer_position():
    unsafe:
        display = __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default"))
        seat = __lsl_qbe_call1(__lsl_symbol("gdk_display_get_default_seat"), display)
        pointer = __lsl_qbe_call1(__lsl_symbol("gdk_seat_get_pointer"), seat)
        cell = __lsl_byte_zeros(8)
        if pointer != 0:
            call __lsl_qbe_call4(__lsl_symbol("gdk_device_get_position"), pointer, 0, data(cell), data(cell) + 4)
        end
        return [__lsl_qbe_s32(__lsl_qbe_load32(data(cell))), __lsl_qbe_s32(__lsl_qbe_load32(data(cell) + 4))]
    end
end

function screen_active_window():
    unsafe:
        screen = __lsl_qbe_call0(__lsl_symbol("gdk_screen_get_default"))
        return __lsl_qbe_call1(__lsl_symbol("gdk_screen_get_active_window"), screen)
    end
end

# ==== Snimek obrazovky (luxos_shot): okna mimo spravce oken, nabidky, dialogy, obrazky =========================
#   root_window(), root_size() -> [w, h], root_scale(), rgba_available(), monitor_at_pointer() -> [x, y, w, h]
#   gdk_window_raise(widget), widget_xid(widget), widget_shape_rounded(okno, w, h, r), widget_input_rect(okno, x, y, w, h),
#   widget_input_rects(okno, [[x, y, w, h]..])
#   (w < 0 = cela plocha), current_event_state(), event_crossing_detail(e), event_x_root/y_root(e)
#   seat_grab_keyboard(widget) / seat_ungrab(), accessible_name(widget, text)
#   menu_new, menu_item_new(text), menu_item_markup(markup), radio_menu_item_new(skupina, text), check_menu_item_new,
#   check_menu_item_get/set_active, separator_menu_item_new, menu_append, menu_attach, menu_popup_above(menu, widget),
#   menu_popup_at_pointer, menu_popdown, menu_item_set_label
#   file_chooser_new(titulek, akce), file_chooser_set_folder/set_name/get_filename/set_overwrite_confirm
#   drag_source_uri/drag_source_image(widget, pixbuf), selection_set_uri(data, uri), selection_set_pixbuf(data, pb)
#   clipboard_set_image(pb) -> vlastnik, clipboard_owner(), clipboard_object()
#   pixbuf_from_window(x, y, w, h), pixbuf_sub_copy, pixbuf_scale, pixbuf_save_png/jpeg(pb, cesta) -> chyba ("" = ok),
#   pixbuf_has_alpha, pixbuf_flatten, pixbuf_to_surface(pb, scale), surface_to_pixbuf(s, w, h), object_unref,
#   cairo_push_group/pop_group_to_source, cairo_set_fill_rule, surface_data/surface_stride/surface_flush/surface_mark_dirty

SEAT_KEYBOARD = 8
NOTIFY_INFERIOR = 2
FILE_CHOOSER_OPEN = 0
FILE_CHOOSER_SAVE = 1
FILE_CHOOSER_SELECT_FOLDER = 2
RESPONSE_ACCEPT = -3

# Cele cislo se znamenkem z 32bitove hodnoty signalu (response dialogu)
function s32(value):
    unsafe:
        return __lsl_qbe_s32(ptr(value))
    end
end

function widget_get_toplevel_xid(widget):
    unsafe:
        top = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_toplevel"), ptr(widget))
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), top)
        if window == 0:
            return 0
        end
        return __lsl_qbe_call1(__lsl_symbol("gdk_x11_window_get_xid"), window)
    end
end

function root_window():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gdk_get_default_root_window"))
    end
end

function root_size():
    unsafe:
        root = __lsl_qbe_call0(__lsl_symbol("gdk_get_default_root_window"))
        return [__lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gdk_window_get_width"), root)), __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gdk_window_get_height"), root))]
    end
end

function root_scale():
    unsafe:
        root = __lsl_qbe_call0(__lsl_symbol("gdk_get_default_root_window"))
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("gdk_window_get_scale_factor"), root))
    end
end

function rgba_available():
    unsafe:
        screen = __lsl_qbe_call0(__lsl_symbol("gdk_screen_get_default"))
        return __lsl_qbe_call1(__lsl_symbol("gdk_screen_get_rgba_visual"), screen) != 0 and __lsl_qbe_call1(__lsl_symbol("gdk_screen_is_composited"), screen) != 0
    end
end

# Hlavni monitor: [x, y, sirka, vyska, nazev vystupu] (cely monitor; nazev jako v xfconf xfdesktop,
# napr. "eDP-1"; "" kdyz ho GDK nezna)
function primary_monitor_info():
    unsafe:
        display = __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default"))
        monitor = __lsl_qbe_call1(__lsl_symbol("gdk_display_get_primary_monitor"), display)
        if monitor == 0:
            monitor = __lsl_qbe_call2(__lsl_symbol("gdk_display_get_monitor"), display, 0)
        end
        if monitor == 0:
            return [0, 0, 0, 0, ""]
        end
        out = gtk.rectangle_of(monitor, False)
        model = __lsl_qbe_call1(__lsl_symbol("gdk_monitor_get_model"), monitor)
        if model == 0:
            out.append("")
        else:
            out.append(glib.from_c(model))
        end
        return out
    end
end

# Geometrie monitoru s mysi (cely monitor vcetne panelu)
function monitor_at_pointer():
    pointer = pointer_position()
    unsafe:
        display = __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default"))
        monitor = __lsl_qbe_call3(__lsl_symbol("gdk_display_get_monitor_at_point"), display, ptr(pointer[0]), ptr(pointer[1]))
        if monitor == 0:
            monitor = __lsl_qbe_call1(__lsl_symbol("gdk_display_get_primary_monitor"), display)
        end
        if monitor == 0:
            monitor = __lsl_qbe_call2(__lsl_symbol("gdk_display_get_monitor"), display, 0)
        end
        return gtk.rectangle_of(monitor, False)
    end
end

function gdk_window_raise(widget):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        if window != 0:
            call __lsl_qbe_call1(__lsl_symbol("gdk_window_raise"), window)
        end
        return 0
    end
end

# Identifikator okna X (0 kdyz okno jeste neni realizovane)
function widget_xid(widget):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        if window == 0:
            return 0
        end
        return __lsl_qbe_call1(__lsl_symbol("gdk_x11_window_get_xid"), window)
    end
end

# Bez kompozitoru by rohy byly cerne: tvar okna oriznout na zaobleny obdelnik
function widget_shape_rounded(widget, width, height, radius):
    unsafe:
        w = max(1, ptr(width))
        h = max(1, ptr(height))
        surface = __lsl_qbe_call3(__lsl_symbol("cairo_image_surface_create"), 3, w, h)
        cr = __lsl_qbe_call1(__lsl_symbol("cairo_create"), surface)
        call cairo.rounded_rectangle(cr, 0, 0, w, h, radius)
        call __lsl_qbe_call1(__lsl_symbol("cairo_fill"), cr)
        call __lsl_qbe_call1(__lsl_symbol("cairo_destroy"), cr)
        region = __lsl_qbe_call1(__lsl_symbol("gdk_cairo_region_create_from_surface"), surface)
        call __lsl_qbe_call2(__lsl_symbol("gtk_widget_shape_combine_region"), ptr(widget), region)
        call __lsl_qbe_call1(__lsl_symbol("cairo_region_destroy"), region)
        call __lsl_qbe_call1(__lsl_symbol("cairo_surface_destroy"), surface)
        return 0
    end
end

# Oblast okna, ktera prijima mys; w < 0 = cele okno
function widget_input_rect(widget, x, y, width, height):
    unsafe:
        if ptr(width) < 0:
            call __lsl_qbe_call2(__lsl_symbol("gtk_widget_input_shape_combine_region"), ptr(widget), 0)
            return 0
        end
        rect = __lsl_byte_zeros(16)
        call __lsl_qbe_store32(data(rect), ptr(x))
        call __lsl_qbe_store32(data(rect) + 4, ptr(y))
        call __lsl_qbe_store32(data(rect) + 8, ptr(width))
        call __lsl_qbe_store32(data(rect) + 12, ptr(height))
        region = __lsl_qbe_call1(__lsl_symbol("cairo_region_create_rectangle"), data(rect))
        call __lsl_qbe_call2(__lsl_symbol("gtk_widget_input_shape_combine_region"), ptr(widget), region)
        call __lsl_qbe_call1(__lsl_symbol("cairo_region_destroy"), region)
        return 0
    end
end

# Vstupni oblast ze seznamu obdelniku [x, y, w, h] (oznameni: jen bubliny; kompozitor pod ne da material)
function widget_input_rects(widget, rects):
    unsafe:
        region = __lsl_qbe_call0(__lsl_symbol("cairo_region_create"))
        rect = __lsl_byte_zeros(16)
        for r in rects:
            call __lsl_qbe_store32(data(rect), ptr(r[0]))
            call __lsl_qbe_store32(data(rect) + 4, ptr(r[1]))
            call __lsl_qbe_store32(data(rect) + 8, ptr(r[2]))
            call __lsl_qbe_store32(data(rect) + 12, ptr(r[3]))
            call __lsl_qbe_call2(__lsl_symbol("cairo_region_union_rectangle"), region, data(rect))
        end
        call __lsl_qbe_call2(__lsl_symbol("gtk_widget_input_shape_combine_region"), ptr(widget), region)
        call __lsl_qbe_call1(__lsl_symbol("cairo_region_destroy"), region)
        return 0
    end
end

# Stav modifikatoru prave zpracovavane udalosti (Ctrl pri kliknuti), 0 mimo udalost
function current_event_state():
    unsafe:
        cell = __lsl_byte_zeros(8)
        if __lsl_qbe_call1(__lsl_symbol("gtk_get_current_event_state"), data(cell)) == 0:
            return 0
        end
        return __lsl_qbe_load32(data(cell))
    end
end

# GdkEventCrossing.detail (GDK_NOTIFY_INFERIOR = presun na vnitrni widget)
function event_crossing_detail(event):
    unsafe:
        return __lsl_qbe_load32(ptr(event) + 76)
    end
end

# GdkEventButton/GdkEventMotion: souradnice v korenovem okne
function event_x_root(event):
    unsafe:
        return __lsl_float_from_bits(__lsl_qbe_load64(ptr(event) + 64))
    end
end

function event_y_root(event):
    unsafe:
        return __lsl_float_from_bits(__lsl_qbe_load64(ptr(event) + 72))
    end
end

# Klavesnice pro okno mimo spravce oken; True pri uspechu
function seat_grab_keyboard(widget):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        if window == 0 or __lsl_qbe_call1(__lsl_symbol("gdk_window_is_visible"), window) == 0:
            return False
        end
        display = __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default"))
        seat = __lsl_qbe_call1(__lsl_symbol("gdk_display_get_default_seat"), display)
        return __lsl_qbe_call8(__lsl_symbol("gdk_seat_grab"), seat, window, 8, 1, 0, 0, 0, 0) == 0
    end
end

function seat_ungrab():
    unsafe:
        display = __lsl_qbe_call0(__lsl_symbol("gdk_display_get_default"))
        seat = __lsl_qbe_call1(__lsl_symbol("gdk_display_get_default_seat"), display)
        call __lsl_qbe_call1(__lsl_symbol("gdk_seat_ungrab"), seat)
        return 0
    end
end

# Pristupnost: jmeno tlacitka s ikonou i bez tooltipu
function accessible_name(widget, name):
    unsafe:
        accessible = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_accessible"), ptr(widget))
        if accessible != 0:
            call __lsl_qbe_call2(__lsl_symbol("atk_object_set_name"), accessible, cstr(name))
        end
        return 0
    end
end

# ---- nabidky --------------------------------------------------------------------------------------------------

function menu_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_menu_new"))
    end
end

function menu_item_new(label):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_menu_item_new_with_label"), cstr(label))
    end
end

# Polozka s popiskem v markupu (napoveda <small>)
function menu_item_markup(markup):
    unsafe:
        item = __lsl_qbe_call0(__lsl_symbol("gtk_menu_item_new"))
        label = __lsl_qbe_call1(__lsl_symbol("gtk_label_new"), 0)
        call __lsl_qbe_call2(__lsl_symbol("gtk_label_set_markup"), label, cstr(markup))
        call __lsl_qbe_call2(__lsl_symbol("gtk_label_set_xalign"), label, __lsl_qbe_f32(0.0))
        call __lsl_qbe_call2(__lsl_symbol("gtk_container_add"), item, label)
        return item
    end
end

function radio_menu_item_new(group_item, label):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_radio_menu_item_new_with_label_from_widget"), ptr(group_item), cstr(label))
    end
end

function check_menu_item_new(label):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_check_menu_item_new_with_label"), cstr(label))
    end
end

function check_menu_item_get_active(item):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_check_menu_item_get_active"), ptr(item)) != 0
    end
end

function check_menu_item_set_active(item, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_check_menu_item_set_active"), ptr(item), flag(value))
    end
end

function separator_menu_item_new():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_separator_menu_item_new"))
    end
end

function menu_item_set_label(item, label):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_menu_item_set_label"), ptr(item), cstr(label))
    end
end

function menu_append(menu, item):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_menu_shell_append"), ptr(menu), ptr(item))
    end
end

function menu_attach(menu, widget):
    unsafe:
        return __lsl_qbe_call3(__lsl_symbol("gtk_menu_attach_to_widget"), ptr(menu), ptr(widget), 0)
    end
end

# Nabidka nad widgetem (levy dolni roh nabidky na levem hornim rohu widgetu; GTK ji pripadne preklopi)
function menu_popup_above(menu, widget):
    unsafe:
        return __lsl_qbe_call5(__lsl_symbol("gtk_menu_popup_at_widget"), ptr(menu), ptr(widget), 1, 7, 0)
    end
end

function menu_popup_at_pointer(menu):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_menu_popup_at_pointer"), ptr(menu), 0)
    end
end

function menu_popdown(menu):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_menu_popdown"), ptr(menu))
    end
end

# ---- dialog vyberu souboru ------------------------------------------------------------------------------------

function file_chooser_new(title, action):
    unsafe:
        return __lsl_qbe_call4(__lsl_symbol("gtk_file_chooser_dialog_new"), cstr(title), 0, ptr(action), 0)
    end
end

function file_chooser_set_folder(chooser, path):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_file_chooser_set_current_folder"), ptr(chooser), cstr(path)) != 0
    end
end

function file_chooser_set_name(chooser, name):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_file_chooser_set_current_name"), ptr(chooser), cstr(name))
    end
end

function file_chooser_get_filename(chooser):
    unsafe:
        return glib.take_c(__lsl_qbe_call1(__lsl_symbol("gtk_file_chooser_get_filename"), ptr(chooser)))
    end
end

# Filtr souboru podle typu MIME (napr. "audio/*"), zobrazi se pod nazvem name
function file_chooser_add_filter(chooser, name, mimes):
    unsafe:
        filter = __lsl_qbe_call0(__lsl_symbol("gtk_file_filter_new"))
        call __lsl_qbe_call2(__lsl_symbol("gtk_file_filter_set_name"), filter, cstr(name))
        for mime in mimes:
            call __lsl_qbe_call2(__lsl_symbol("gtk_file_filter_add_mime_type"), filter, cstr(mime))
        end
        return __lsl_qbe_call2(__lsl_symbol("gtk_file_chooser_add_filter"), ptr(chooser), filter)
    end
end

# Polozka seznamu na danou pozici (combo_box_text_append ze stdlib pridava jen na konec)
function combo_box_text_insert(combo, position, id, text):
    unsafe:
        return __lsl_qbe_call4(__lsl_symbol("gtk_combo_box_text_insert"), ptr(combo), ptr(position), cstr(id), cstr(text))
    end
end

function file_chooser_set_overwrite_confirm(chooser, value):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_file_chooser_set_do_overwrite_confirmation"), ptr(chooser), flag(value))
    end
end

# ---- tazeni a schranka ----------------------------------------------------------------------------------------

# Tazeni levym tlacitkem (GDK_BUTTON1_MASK) s kopii (GDK_ACTION_COPY); cil URI souboru nebo obrazek
function drag_source_setup(widget, uris, pixbuf):
    unsafe:
        call __lsl_qbe_call5(__lsl_symbol("gtk_drag_source_set"), ptr(widget), 256, 0, 0, 2)
        if uris:
            call __lsl_qbe_call1(__lsl_symbol("gtk_drag_source_add_uri_targets"), ptr(widget))
        else:
            call __lsl_qbe_call1(__lsl_symbol("gtk_drag_source_add_image_targets"), ptr(widget))
        end
        if ptr(pixbuf) != 0:
            call __lsl_qbe_call2(__lsl_symbol("gtk_drag_source_set_icon_pixbuf"), ptr(widget), ptr(pixbuf))
        end
        return 0
    end
end

function selection_set_uri(selection, uri):
    return selection_set_uris(selection, [uri])
end

function selection_set_uris(selection, uris):
    unsafe:
        array = glib.cstr_array(uris)
        return __lsl_qbe_call2(__lsl_symbol("gtk_selection_data_set_uris"), ptr(selection), glib.array_data(array))
    end
end

# Starts dragging files from a pressed button (GDK_ACTION_COPY | GDK_ACTION_MOVE); icon: cairo surface at x, y from the pointer
function drag_files_begin(widget, event, icon, x, y):
    unsafe:
        targets = __lsl_qbe_call2(__lsl_symbol("gtk_target_list_new"), 0, 0)
        call __lsl_qbe_call2(__lsl_symbol("gtk_target_list_add_uri_targets"), targets, 0)
        context = __lsl_qbe_call7(__lsl_symbol("gtk_drag_begin_with_coordinates"), ptr(widget), targets, 6, 1, ptr(event), -1, -1)
        call __lsl_qbe_call1(__lsl_symbol("gtk_target_list_unref"), targets)
        call __lsl_qbe_call3(__lsl_symbol("cairo_surface_set_device_offset"), ptr(icon), Float(x), Float(y))
        call __lsl_qbe_call2(__lsl_symbol("gtk_drag_set_icon_surface"), context, ptr(icon))
    end
    return 0
end

function selection_set_pixbuf(selection, pixbuf):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_selection_data_set_pixbuf"), ptr(selection), ptr(pixbuf))
    end
end

# Schranka (GDK_SELECTION_CLIPBOARD = atom 69)
function clipboard_object():
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), 69)
    end
end

function clipboard_set_image(pixbuf):
    unsafe:
        clip = __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), 69)
        call __lsl_qbe_call2(__lsl_symbol("gtk_clipboard_set_image"), clip, ptr(pixbuf))
        call __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_store"), clip)
        return __lsl_qbe_call1(__lsl_symbol("gdk_selection_owner_get"), 69)
    end
end

function clipboard_owner():
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gdk_selection_owner_get"), 69)
    end
end

# Schranka i vyber (PRIMARY = atom 1) pro Emoji a symboly: SELECTION_CLIPBOARD / SELECTION_PRIMARY
SELECTION_PRIMARY = 1
SELECTION_CLIPBOARD = 69

function selection_set_text(selection, value):
    unsafe:
        clip = __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), ptr(selection))
        call __lsl_qbe_call3(__lsl_symbol("gtk_clipboard_set_text"), clip, cstr(value), -1)
        return 0
    end
end

function selection_set_image(selection, pixbuf):
    unsafe:
        clip = __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), ptr(selection))
        call __lsl_qbe_call2(__lsl_symbol("gtk_clipboard_set_image"), clip, ptr(pixbuf))
        return 0
    end
end

# True kdyz vyber drzi tento proces (gdk_selection_owner_get vraci jen vlastni okna)
function selection_owned(selection):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gdk_selection_owner_get"), ptr(selection)) != 0
    end
end

# Asynchronni cteni textu vyberu: handler(bound, text) - text None, kdyz vyber text nema nebo je prazdny
function selection_request_text(selection, handler, bound):
    state = [handler, bound, 0]
    tracked = luxos_glib.track(selection_text_trampoline, 2, state)
    state[2] = tracked[1]
    unsafe:
        clip = __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), ptr(selection))
        call __lsl_qbe_call3(__lsl_symbol("gtk_clipboard_request_text"), clip, __lsl_symbol("lsl_arch_callback_u3"), ptr(tracked[0]))
    end
    return 0
end

function selection_text_trampoline(state, clip, address):
    call luxos_glib.release(state[2])
    value = None
    unsafe:
        if ptr(address) != 0:
            value = glib.from_c(address)
        end
    end
    handler = state[0]
    call handler(state[1], value)
    return 0
end

# Asynchronni cteni obrazku vyberu: handler(bound, pixbuf) - vlastni reference (glib.object_unref), 0 kdyz neni
function selection_request_image(selection, handler, bound):
    state = [handler, bound, 0]
    tracked = luxos_glib.track(selection_image_trampoline, 2, state)
    state[2] = tracked[1]
    unsafe:
        clip = __lsl_qbe_call1(__lsl_symbol("gtk_clipboard_get"), ptr(selection))
        call __lsl_qbe_call3(__lsl_symbol("gtk_clipboard_request_image"), clip, __lsl_symbol("lsl_arch_callback_u3"), ptr(tracked[0]))
    end
    return 0
end

function selection_image_trampoline(state, clip, pixbuf):
    call luxos_glib.release(state[2])
    value = 0
    unsafe:
        if ptr(pixbuf) != 0:
            value = __lsl_qbe_call1(__lsl_symbol("g_object_ref"), ptr(pixbuf))
        end
    end
    handler = state[0]
    call handler(state[1], value)
    return 0
end

# Cas serveru X (pro present_with_time / _NET_ACTIVE_WINDOW bez udalosti od uzivatele); 0 bez okna
function x11_server_time(widget):
    unsafe:
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        if window == 0:
            return 0
        end
        return __lsl_qbe_call1(__lsl_symbol("gdk_x11_get_server_time"), window) & 4294967295
    end
end

# Ikona okna 16-256 px z motivu ikon (GTK_ICON_LOOKUP_FORCE_SIZE): ostra i v Alt+Tab (xfwm4 jinak zvetsuje 48 px)
function window_set_icon_list(window, name):
    unsafe:
        theme = __lsl_qbe_call0(__lsl_symbol("gtk_icon_theme_get_default"))
        list = 0
        for size in [16, 24, 32, 48, 64, 128, 256]:
            pb = __lsl_qbe_call5(__lsl_symbol("gtk_icon_theme_load_icon"), theme, cstr(name), ptr(size), 16, 0)
            if pb != 0:
                list = __lsl_qbe_call2(__lsl_symbol("g_list_append"), list, pb)
            end
        end
        if list != 0:
            call __lsl_qbe_call2(__lsl_symbol("gtk_window_set_icon_list"), ptr(window), list)
            call __lsl_qbe_call2(__lsl_symbol("g_list_free_full"), list, __lsl_symbol("g_object_unref"))
            return True
        end
        call __lsl_qbe_call2(__lsl_symbol("gtk_window_set_icon_name"), ptr(window), cstr(name))
        return False
    end
end

# Image of a 16 px theme icon scaled to px. Icon themes such as WhiteSur draw their 22 and 24 px panel icons
# with a wide margin, so a bar icon looked up at 23 px stayed small. Symbolic icons keep their colours.
function image_set_icon_scaled(image, name, px):
    unsafe:
        theme = __lsl_qbe_call0(__lsl_symbol("gtk_icon_theme_get_default"))
        info = __lsl_qbe_call4(__lsl_symbol("gtk_icon_theme_lookup_icon"), theme, cstr(name), 16, 0)
        path = 0
        if info != 0:
            path = __lsl_qbe_call1(__lsl_symbol("gtk_icon_info_get_filename"), info)
        end
        if path != 0:
            file = __lsl_qbe_call1(__lsl_symbol("g_file_new_for_path"), path)
            icon = __lsl_qbe_call1(__lsl_symbol("g_file_icon_new"), file)
            call __lsl_qbe_call3(__lsl_symbol("gtk_image_set_from_gicon"), ptr(image), icon, ptr(ICON_MENU))
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), icon)
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), file)
        else:
            call __lsl_qbe_call3(__lsl_symbol("gtk_image_set_from_icon_name"), ptr(image), cstr(name), ptr(ICON_MENU))
        end
        if info != 0:
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), info)
        end
        call __lsl_qbe_call2(__lsl_symbol("gtk_image_set_pixel_size"), ptr(image), ptr(px))
    end
end

# ---- obrazky (GdkPixbuf) -------------------------------------------------------------------------------------

function object_unref(object):
    unsafe:
        if ptr(object) != 0:
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), ptr(object))
        end
        return 0
    end
end

# Cast korenoveho okna (logicke souradnice) v pixelech zarizeni; 0 pri chybe
function pixbuf_from_window(x, y, width, height):
    unsafe:
        root = __lsl_qbe_call0(__lsl_symbol("gdk_get_default_root_window"))
        return __lsl_qbe_call5(__lsl_symbol("gdk_pixbuf_get_from_window"), root, ptr(x), ptr(y), ptr(width), ptr(height))
    end
end

# Samostatna kopie vyrezu obrazku
function pixbuf_sub_copy(pixbuf, x, y, width, height):
    unsafe:
        sub = __lsl_qbe_call5(__lsl_symbol("gdk_pixbuf_new_subpixbuf"), ptr(pixbuf), ptr(x), ptr(y), ptr(width), ptr(height))
        if sub == 0:
            return 0
        end
        out = __lsl_qbe_call1(__lsl_symbol("gdk_pixbuf_copy"), sub)
        call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), sub)
        return out
    end
end

# GDK_INTERP_BILINEAR = 2
function pixbuf_scale(pixbuf, width, height):
    unsafe:
        return __lsl_qbe_call4(__lsl_symbol("gdk_pixbuf_scale_simple"), ptr(pixbuf), max(1, ptr(width)), max(1, ptr(height)), 2)
    end
end

function pixbuf_has_alpha(pixbuf):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gdk_pixbuf_get_has_alpha"), ptr(pixbuf)) != 0
    end
end

# Pruhlednost na bilem pozadi (JPEG); nova reference
function pixbuf_flatten(pixbuf):
    unsafe:
        w = __lsl_qbe_call1(__lsl_symbol("gdk_pixbuf_get_width"), ptr(pixbuf))
        h = __lsl_qbe_call1(__lsl_symbol("gdk_pixbuf_get_height"), ptr(pixbuf))
        return __lsl_qbe_call8(__lsl_symbol("gdk_pixbuf_composite_color_simple"), ptr(pixbuf), w, h, 0, 255, 8, 16777215, 16777215)
    end
end

# Ulozeni (savev); vraci "" pri uspechu, jinak zpravu chyby
function pixbuf_save(pixbuf, path, kind, keys, values):
    unsafe:
        key_array = glib.cstr_array(keys)
        value_array = glib.cstr_array(values)
        cell = __lsl_byte_zeros(8)
        ok = __lsl_qbe_call6(__lsl_symbol("gdk_pixbuf_savev"), ptr(pixbuf), cstr(path), cstr(kind), glib.array_data(key_array), glib.array_data(value_array), data(cell))
        if ok != 0:
            return ""
        end
        error = __lsl_qbe_load64(data(cell))
        message = "error"
        if error != 0:
            message = glib.from_c(__lsl_qbe_load64(error + 8))
            call __lsl_qbe_call1(__lsl_symbol("g_error_free"), error)
        end
        return message
    end
end

function pixbuf_save_png(pixbuf, path):
    return pixbuf_save(pixbuf, path, "png", [], [])
end

function pixbuf_save_jpeg(pixbuf, path):
    return pixbuf_save(pixbuf, path, "jpeg", ["quality"], ["92"])
end

# cairo_surface_t z obrazku (scale = HiDPI); volajici ho znici cairo_surface_destroy
function pixbuf_to_surface(pixbuf, scale):
    unsafe:
        return __lsl_qbe_call3(__lsl_symbol("gdk_cairo_surface_create_from_pixbuf"), ptr(pixbuf), ptr(scale), 0)
    end
end

function surface_to_pixbuf(surface, width, height):
    unsafe:
        return __lsl_qbe_call5(__lsl_symbol("gdk_pixbuf_get_from_surface"), ptr(surface), 0, 0, ptr(width), ptr(height))
    end
end

# ---- cairo navic k modulu cairo -------------------------------------------------------------------------------

function cairo_push_group(cr):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("cairo_push_group"), ptr(cr))
    end
end

function cairo_pop_group_to_source(cr):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("cairo_pop_group_to_source"), ptr(cr))
    end
end

# CAIRO_FILL_RULE_EVEN_ODD = 1
function cairo_set_fill_rule(cr, rule):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("cairo_set_fill_rule"), ptr(cr), ptr(rule))
    end
end

function surface_data(surface):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("cairo_image_surface_get_data"), ptr(surface))
    end
end

function surface_stride(surface):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("cairo_image_surface_get_stride"), ptr(surface)))
    end
end

function surface_flush(surface):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("cairo_surface_flush"), ptr(surface))
    end
end

function surface_mark_dirty(surface):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("cairo_surface_mark_dirty"), ptr(surface))
    end
end

# ==== Animace shellu na Waylandu (Dock): snimkove hodiny, prekresleni casti okna, meritko ======================
#   widget_add_tick_callback(widget, record) -> id; record = glib.record_new(f, 2), f(widget, hodiny) pri kazdem
#   snimku kompozitoru, dokud vraci True (jeden zaznam na proces, pridava se znovu pri kazde animaci);
#   widget_remove_tick_callback(widget, id), widget_queue_draw_area(widget, x, y, w, h),
#   widget_scale_factor(widget), cairo_source_filter(cr, CAIRO_FILTER_*) pro obrazek prave nastaveny jako zdroj,
#   menu_popup_above_rect(menu, widget, x, y, w, h) nabidka nad obdelnikem widgetu (ikona Docku),
#   event_coords(e) -> [x, y] v okne pro kazdou udalost se souradnicemi (event_x cte jen tlacitka a pohyb, ne vstup/odchod)

CAIRO_FILTER_FAST = 0
CAIRO_FILTER_GOOD = 1
CAIRO_FILTER_BILINEAR = 4

function widget_add_tick_callback(widget, record):
    unsafe:
        return __lsl_qbe_icall4(__lsl_symbol("gtk_widget_add_tick_callback"), ptr(widget), glib.callback_third(), ptr(record), 0)
    end
end

function widget_remove_tick_callback(widget, id):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_widget_remove_tick_callback"), ptr(widget), ptr(id))
    end
end

function widget_queue_draw_area(widget, x, y, width, height):
    unsafe:
        return __lsl_qbe_call5(__lsl_symbol("gtk_widget_queue_draw_area"), ptr(widget), ptr(x), ptr(y), ptr(width), ptr(height))
    end
end

function widget_scale_factor(widget):
    unsafe:
        return __lsl_qbe_icall1(__lsl_symbol("gtk_widget_get_scale_factor"), ptr(widget))
    end
end

function cairo_source_filter(cr, filter):
    unsafe:
        source = __lsl_qbe_call1(__lsl_symbol("cairo_get_source"), ptr(cr))
        return __lsl_qbe_call2(__lsl_symbol("cairo_pattern_set_filter"), source, ptr(filter))
    end
end

function event_coords(event):
    unsafe:
        cells = __lsl_byte_zeros(16)
        call __lsl_qbe_call3(__lsl_symbol("gdk_event_get_coords"), ptr(event), data(cells), data(cells) + 8)
        return [__lsl_float_from_bits(__lsl_qbe_load64(data(cells))), __lsl_float_from_bits(__lsl_qbe_load64(data(cells) + 8))]
    end
end

# GDK_GRAVITY_NORTH = 2 (horni hrana obdelniku), GDK_GRAVITY_SOUTH = 8 (spodni hrana nabidky)
function menu_popup_above_rect(menu, widget, x, y, width, height):
    unsafe:
        rect = __lsl_byte_zeros(16)
        call __lsl_qbe_store32(data(rect), ptr(x))
        call __lsl_qbe_store32(data(rect) + 4, ptr(y))
        call __lsl_qbe_store32(data(rect) + 8, ptr(width))
        call __lsl_qbe_store32(data(rect) + 12, ptr(height))
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        return __lsl_qbe_call6(__lsl_symbol("gtk_menu_popup_at_rect"), ptr(menu), window, data(rect), 2, 8, 0)
    end
end

# Nabidka u obdelniku s volbou stran (GdkGravity: 2 sever, 4 zapad, 6 vychod, 8 jih): svisly Dock ji otevre vedle ikony
function menu_popup_at_rect_gravity(menu, widget, x, y, width, height, rect_anchor, menu_anchor):
    unsafe:
        rect = __lsl_byte_zeros(16)
        call __lsl_qbe_store32(data(rect), ptr(x))
        call __lsl_qbe_store32(data(rect) + 4, ptr(y))
        call __lsl_qbe_store32(data(rect) + 8, ptr(width))
        call __lsl_qbe_store32(data(rect) + 12, ptr(height))
        window = __lsl_qbe_call1(__lsl_symbol("gtk_widget_get_window"), ptr(widget))
        return __lsl_qbe_call6(__lsl_symbol("gtk_menu_popup_at_rect"), ptr(menu), window, data(rect), ptr(rect_anchor), ptr(menu_anchor), 0)
    end
end

# ---- Kamera ---------------------------------------------------------------------------------------------------

MESSAGE_WARNING = 1
MESSAGE_QUESTION = 2
BUTTONS_NONE = 0
BUTTONS_OK = 1

# Gtk.MessageDialog bez formatovaciho retezce (text muze obsahovat %)
function message_dialog_new(parent, kind, buttons, text):
    unsafe:
        # GTK_DIALOG_MODAL | GTK_DIALOG_DESTROY_WITH_PARENT
        dialog = __lsl_qbe_call5(__lsl_symbol("gtk_message_dialog_new"), ptr(parent), 3, ptr(kind), ptr(buttons), 0)
        call __lsl_qbe_call4(__lsl_symbol("g_object_set"), dialog, cstr("text"), cstr(text), 0)
        return dialog
    end
end

function radio_button_new(group, text):
    unsafe:
        button = __lsl_qbe_call2(__lsl_symbol("gtk_radio_button_new_with_label_from_widget"), ptr(group), cstr(text))
        call __lsl_qbe_call2(__lsl_symbol("gtk_toggle_button_set_mode"), button, 0)
        return button
    end
end

function toggle_button_new_empty():
    unsafe:
        return __lsl_qbe_call0(__lsl_symbol("gtk_toggle_button_new"))
    end
end

function combo_box_text_remove_all(combo):
    unsafe:
        call __lsl_qbe_call1(__lsl_symbol("gtk_combo_box_text_remove_all"), ptr(combo))
    end
end

function combo_box_set_active_id(combo, id):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_combo_box_set_active_id"), ptr(combo), cstr(id)) != 0
    end
end

# ---- files in the clipboard (same formats as Thunar and Nautilus) ----

FILES_TARGETS = ["x-special/gnome-copied-files", "text/uri-list", "UTF8_STRING"]
files_clip = {"uris": [], "record": 0}

function files_clip_text(target):
    uris = files_clip["uris"]
    if target == 0:
        return "copy\n" + "\n".join(uris)
    elif target == 1:
        return "\r\n".join(uris) + "\r\n"
    end
    return "\n".join([glib.filename_from_uri(uri) for uri in uris])
end

function files_clip_get(unused, clip, selection, target):
    value = files_clip_text(s32(target))
    unsafe:
        kind = __lsl_qbe_call1(__lsl_symbol("gtk_selection_data_get_target"), ptr(selection))
        call __lsl_qbe_call5(__lsl_symbol("gtk_selection_data_set"), ptr(selection), kind, 8, cstr(value), __lsl_text_byte_length(value))
    end
    return 0
end

# Other programs can paste the files until something else is copied
function clipboard_set_files(uris):
    files_clip["uris"] = uris
    if files_clip["record"] == 0:
        files_clip["record"] = luxos_glib.track(files_clip_get, 3, 0)[0]
    end
    unsafe:
        # GtkTargetEntry: char *target, guint flags, guint info
        entries = __lsl_byte_zeros(16 * len(FILES_TARGETS))
        for i in range(len(FILES_TARGETS)):
            call __lsl_qbe_store64(data(entries) + 16 * i, cstr(FILES_TARGETS[i]))
            call __lsl_qbe_store32(data(entries) + 16 * i + 12, i)
        end
        return __lsl_qbe_icall6(__lsl_symbol("gtk_clipboard_set_with_data"), ptr(clipboard_object()), data(entries), len(FILES_TARGETS), __lsl_symbol("lsl_arch_callback_u4"), 0, ptr(files_clip["record"])) != 0
    end
end

# handler(bound, text of the clipboard in the given format, "" when it has none)
function clipboard_request(target, handler, bound):
    state = [handler, bound, 0]
    tracked = luxos_glib.track(clipboard_trampoline, 2, state)
    state[2] = tracked[1]
    unsafe:
        atom = __lsl_qbe_call2(__lsl_symbol("gdk_atom_intern"), cstr(target), 0)
        call __lsl_qbe_call4(__lsl_symbol("gtk_clipboard_request_contents"), ptr(clipboard_object()), atom, __lsl_symbol("lsl_arch_callback_u3"), ptr(tracked[0]))
    end
    return 0
end

function clipboard_trampoline(state, clip, selection):
    call luxos_glib.release(state[2])
    value = ""
    unsafe:
        content = __lsl_qbe_call1(__lsl_symbol("gtk_selection_data_get_data"), ptr(selection))
        if content != 0:
            value = glib.from_c(content)
        end
    end
    handler = state[0]
    call handler(state[1], value)
    return 0
end
