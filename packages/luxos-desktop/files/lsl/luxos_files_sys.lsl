# lsl: link libgtk-3.so.0 libgdk-3.so.0 libgio-2.0.so.0 libgobject-2.0.so.0 libglib-2.0.so.0
# LuxOS - nativni cast okna pro vyber souboru (luxos-file-chooser): soubory pres GIO jako URI (jmena souboru
# nemusi byt platne UTF-8) a seznam GtkTreeView, ktery zvladne i slozku s tisici soubory.
#
#   list_folder(uri, f, data)      polozky slozky na pozadi po davkach: f(data, polozky, hotovo, text chyby);
#                                  vraci uloha pro cancel(uloha)
#   info(uri) -> polozka nebo None    polozka = {"uri", "name", "dir", "size", "time", "type", "hidden", "icon", "key"}
#   parent(uri), child(uri, jmeno), path(uri), uri_of_bytes(cisla), exists(uri), make_folder(uri) -> text chyby
#   mounts() -> [[jmeno, uri]], recent_uris(max), matches(polozka, pravidla portalu)
#   table_new(titulky, f, data)    f(data, udalost), udalost "activate" | "select" | "sort 1" (klik na hlavicku)
#   table_sort(tabulka, sloupec, sestupne)   jen sipka v hlavicce, radky radi program
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk

TYPE_DIRECTORY = 2
ATTRIBUTES = "standard::name,standard::display-name,standard::type,standard::size,standard::is-hidden,standard::content-type,standard::icon,time::modified"
BATCH = 200
G_TYPE_STRING = 64
COLUMNS = 4

jobs = {"next": 1, "live": {}}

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

function unref(object):
    unsafe:
        if ptr(object) != 0:
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), ptr(object))
        end
    end
    return 0
end

# ---- soubory ----------------------------------------------------------------------------------------------

function file_of(uri):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("g_file_new_for_uri"), cstr(uri))
    end
end

function take_uri(file):
    unsafe:
        if ptr(file) == 0:
            return ""
        end
        uri = glib.take_c(__lsl_qbe_call1(__lsl_symbol("g_file_get_uri"), ptr(file)))
        call unref(file)
        return uri
    end
end

function parent(uri):
    unsafe:
        file = file_of(uri)
        up = __lsl_qbe_call1(__lsl_symbol("g_file_get_parent"), ptr(file))
        call unref(file)
        return take_uri(up)
    end
end

# Cesta pro zobrazeni a nahled ("" mimo mistni disky)
function path(uri):
    unsafe:
        file = file_of(uri)
        raw = __lsl_qbe_call1(__lsl_symbol("g_file_get_path"), ptr(file))
        call unref(file)
        if raw == 0:
            return ""
        end
        return glib.take_c(raw)
    end
end

function of_path(name):
    unsafe:
        return take_uri(__lsl_qbe_call1(__lsl_symbol("g_file_new_for_path"), cstr(name)))
    end
end

# "" kdyz jmeno nejde na disk zapsat
function child(uri, name):
    unsafe:
        file = file_of(uri)
        found = __lsl_qbe_call3(__lsl_symbol("g_file_get_child_for_display_name"), ptr(file), cstr(name), 0)
        call unref(file)
        return take_uri(found)
    end
end

function exists(uri):
    unsafe:
        file = file_of(uri)
        found = __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_file_query_exists"), ptr(file), 0)) != 0
        call unref(file)
        return found
    end
end

# Cesta z portalu (ay s nulou na konci) jako URI; neplatna UTF-8 nevadi
function uri_of_bytes(numbers):
    safe_marks = "/-_.~"
    digits = "0123456789ABCDEF"
    out = "file://"
    for n in numbers:
        if n == 0:
            break
        end
        if (n >= 48 and n <= 57) or (n >= 65 and n <= 90) or (n >= 97 and n <= 122) or (n < 128 and safe_marks.find(chr(n)) >= 0):
            out = out + chr(n)
        else:
            out = out + "%" + digits[n // 16] + digits[n % 16]
        end
    end
    return "" if out == "file://" else out
end

# Text GError a jeho uvolneni
function error_text(cell):
    unsafe:
        error = __lsl_qbe_load64(glib.data(cell))
        if error == 0:
            return ""
        end
        message = glib.from_c(__lsl_qbe_load64(error + 8))
        call __lsl_qbe_call1(__lsl_symbol("g_error_free"), error)
        return message
    end
end

function make_folder(uri):
    unsafe:
        cell = __lsl_byte_zeros(8)
        file = file_of(uri)
        call __lsl_qbe_call3(__lsl_symbol("g_file_make_directory"), ptr(file), 0, glib.data(cell))
        call unref(file)
        return error_text(cell)
    end
end

# Polozka z GFileInfo; icon = vlastni reference na GIcon (free_icons)
function entry(uri, data):
    unsafe:
        base = ptr(data)
        name = glib.from_c(__lsl_qbe_call1(__lsl_symbol("g_file_info_get_display_name"), base))
        icon = __lsl_qbe_call1(__lsl_symbol("g_file_info_get_icon"), base)
        if icon != 0:
            call __lsl_qbe_call1(__lsl_symbol("g_object_ref"), icon)
        end
        kind = __lsl_qbe_call1(__lsl_symbol("g_file_info_get_content_type"), base)
        folder = __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("g_file_info_get_file_type"), base)) == TYPE_DIRECTORY
        hidden = __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("g_file_info_get_is_hidden"), base)) != 0
        key = glib.take_c(__lsl_qbe_call2(__lsl_symbol("g_utf8_collate_key_for_filename"), cstr(name), -1))
        return {"uri": uri, "name": name, "dir": folder, "hidden": hidden or name.startswith("."),
                "size": __lsl_qbe_call1(__lsl_symbol("g_file_info_get_size"), base),
                "time": __lsl_qbe_call2(__lsl_symbol("g_file_info_get_attribute_uint64"), base, cstr("time::modified")),
                "type": glib.from_c(kind) if kind != 0 else "", "icon": icon, "key": key}
    end
end

function free_icons(items):
    for item in items:
        call unref(item["icon"])
        item["icon"] = 0
    end
    return 0
end

function info(uri):
    unsafe:
        file = file_of(uri)
        data = __lsl_qbe_call5(__lsl_symbol("g_file_query_info"), ptr(file), cstr(ATTRIBUTES), 0, 0, 0)
        call unref(file)
        if data == 0:
            return None
        end
        item = entry(uri, data)
        call unref(data)
        return item
    end
end

# ---- vypis slozky na pozadi ---------------------------------------------------------------------------------

function list_folder(uri, handler, bound):
    unsafe:
        job = {"handler": handler, "bound": bound, "cancel": __lsl_qbe_call0(__lsl_symbol("g_cancellable_new")),
               "enumerator": 0, "stopped": False}
        tracked = glib.track(on_opened, 2, job)
        job["track"] = tracked[1]
        file = file_of(uri)
        call __lsl_qbe_call7(__lsl_symbol("g_file_enumerate_children_async"), ptr(file), cstr(ATTRIBUTES), 0, 200,
                             ptr(job["cancel"]), __lsl_symbol("lsl_arch_callback_u3"), ptr(tracked[0]))
        call unref(file)
        return job
    end
end

function cancel(job):
    if job != None and not job["stopped"]:
        job["stopped"] = True
        unsafe:
            call __lsl_qbe_call1(__lsl_symbol("g_cancellable_cancel"), ptr(job["cancel"]))
        end
    end
    return 0
end

function close_job(job):
    call unref(job["enumerator"])
    call unref(job["cancel"])
    job["enumerator"] = 0
    job["cancel"] = 0
    job["stopped"] = True
    return 0
end

function on_opened(job, source, result):
    unsafe:
        cell = __lsl_byte_zeros(8)
        job["enumerator"] = __lsl_qbe_call3(__lsl_symbol("g_file_enumerate_children_finish"), ptr(source), ptr(result), glib.data(cell))
        call glib.release(job["track"])
        message = error_text(cell)
        if ptr(job["enumerator"]) == 0 or job["stopped"]:
            stopped = job["stopped"]
            call close_job(job)
            if not stopped:
                call job["handler"](job["bound"], [], True, message)
            end
            return 0
        end
    end
    return next_batch(job)
end

function next_batch(job):
    unsafe:
        tracked = glib.track(on_batch, 2, job)
        job["track"] = tracked[1]
        call __lsl_qbe_call6(__lsl_symbol("g_file_enumerator_next_files_async"), ptr(job["enumerator"]), ptr(BATCH), 200,
                             ptr(job["cancel"]), __lsl_symbol("lsl_arch_callback_u3"), ptr(tracked[0]))
        return 0
    end
end

function on_batch(job, source, result):
    unsafe:
        cell = __lsl_byte_zeros(8)
        head = __lsl_qbe_call3(__lsl_symbol("g_file_enumerator_next_files_finish"), ptr(source), ptr(result), glib.data(cell))
        call glib.release(job["track"])
        message = error_text(cell)
        items = []
        node = head
        while node != 0:
            data = __lsl_qbe_load64(node)
            if not job["stopped"]:
                uri = take_uri(__lsl_qbe_call2(__lsl_symbol("g_file_enumerator_get_child"), ptr(source), data))
                items.append(entry(uri, data))
            end
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), data)
            node = __lsl_qbe_load64(node + 8)
        end
        call __lsl_qbe_call1(__lsl_symbol("g_list_free"), head)
        if job["stopped"]:
            return close_job(job)
        end
        done = head == 0
        if done:
            call close_job(job)
        end
        call job["handler"](job["bound"], items, done, message)
        if not done:
            if job["stopped"]:
                return close_job(job)
            end
            call next_batch(job)
        end
        return 0
    end
end

# ---- disky a nedavne soubory ----------------------------------------------------------------------------------

function mounts():
    out = []
    unsafe:
        monitor = __lsl_qbe_call0(__lsl_symbol("g_volume_monitor_get"))
        head = __lsl_qbe_call1(__lsl_symbol("g_volume_monitor_get_mounts"), monitor)
        node = head
        while node != 0:
            mount = __lsl_qbe_load64(node)
            if __lsl_qbe_s32(__lsl_qbe_call1(__lsl_symbol("g_mount_is_shadowed"), mount)) == 0:
                name = glib.take_c(__lsl_qbe_call1(__lsl_symbol("g_mount_get_name"), mount))
                out.append([name, take_uri(__lsl_qbe_call1(__lsl_symbol("g_mount_get_default_location"), mount))])
            end
            call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), mount)
            node = __lsl_qbe_load64(node + 8)
        end
        call __lsl_qbe_call1(__lsl_symbol("g_list_free"), head)
        call __lsl_qbe_call1(__lsl_symbol("g_object_unref"), monitor)
    end
    return out
end

# Naposledy pouzite mistni soubory od nejnovejsiho
function recent_uris(limit):
    keyed = {}
    unsafe:
        manager = __lsl_qbe_call0(__lsl_symbol("gtk_recent_manager_get_default"))
        head = __lsl_qbe_call1(__lsl_symbol("gtk_recent_manager_get_items"), manager)
        node = head
        while node != 0:
            record = __lsl_qbe_load64(node)
            uri = glib.from_c(__lsl_qbe_call1(__lsl_symbol("gtk_recent_info_get_uri"), record))
            if uri.startswith("file://"):
                stamp = __lsl_qbe_call1(__lsl_symbol("gtk_recent_info_get_modified"), record)
                keyed[String(100000000000 - stamp) + "\t" + uri] = uri
            end
            call __lsl_qbe_call1(__lsl_symbol("gtk_recent_info_unref"), record)
            node = __lsl_qbe_load64(node + 8)
        end
        call __lsl_qbe_call1(__lsl_symbol("g_list_free"), head)
    end
    out = []
    for key in sorted(keyed.keys()):
        if len(out) < limit:
            out.append(keyed[key])
        end
    end
    return out
end

# Pravidla filtru portalu: [0, "*.png"] vzor jmena, [1, "image/*"] typ. Velikost pismen nerozhoduje.
function matches(item, rules):
    unsafe:
        for rule in rules:
            pattern = rule[1]
            if rule[0] == 0:
                if pattern == "*" or __lsl_qbe_s32(__lsl_qbe_call3(__lsl_symbol("fnmatch"), cstr(pattern), cstr(item["name"]), 16)) == 0:
                    return True
                end
            elif pattern == "*/*" or pattern == "application/octet-stream":
                return True
            elif item["type"] != "" and __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("g_content_type_is_mime_type"), cstr(item["type"]), cstr(pattern))) != 0:
                return True
            elif pattern.endswith("/*") and item["type"].startswith(pattern[0:len(pattern) - 1]):
                return True
            end
        end
    end
    return False
end

# ---- tabulka -------------------------------------------------------------------------------------------------

# {"view", "store", "selection"}; sloupce ikona, nazev, velikost, zmeneno
function table_new(titles, handler, bound):
    unsafe:
        types = __lsl_qbe_call1(__lsl_symbol("g_malloc0"), 8 * ptr(COLUMNS))
        __lsl_qbe_store64(types, __lsl_qbe_call0(__lsl_symbol("g_icon_get_type")))
        for i in [1, 2, 3]:
            __lsl_qbe_store64(types + 8 * ptr(i), ptr(G_TYPE_STRING))
        end
        store = __lsl_qbe_call2(__lsl_symbol("gtk_list_store_newv"), ptr(COLUMNS), types)
        # hodnoty radku: jedno pole GValue pro cely zivot tabulky
        values = __lsl_qbe_call1(__lsl_symbol("g_malloc0"), 24 * ptr(COLUMNS))
        columns = __lsl_qbe_call1(__lsl_symbol("g_malloc0"), 4 * ptr(COLUMNS))
        for i in [0, 1, 2, 3]:
            call __lsl_qbe_call2(__lsl_symbol("g_value_init"), values + 24 * ptr(i), __lsl_qbe_load64(types + 8 * ptr(i)))
            __lsl_qbe_store32(columns + 4 * ptr(i), ptr(i))
        end
        call __lsl_qbe_call1(__lsl_symbol("g_free"), types)
        view = __lsl_qbe_call1(__lsl_symbol("gtk_tree_view_new_with_model"), store)
        call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_set_enable_search"), view, 0)
        for i in [1, 2, 3]:
            column = __lsl_qbe_call0(__lsl_symbol("gtk_tree_view_column_new"))
            call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_column_set_title"), column, cstr(titles[i - 1]))
            if i == 1:
                image = __lsl_qbe_call0(__lsl_symbol("gtk_cell_renderer_pixbuf_new"))
                call gtk.object_set_int(image, "stock-size", 5)
                call __lsl_qbe_call3(__lsl_symbol("gtk_cell_renderer_set_padding"), image, 8, 2)
                call __lsl_qbe_call3(__lsl_symbol("gtk_tree_view_column_pack_start"), column, image, 0)
                call __lsl_qbe_call4(__lsl_symbol("gtk_tree_view_column_add_attribute"), column, image, cstr("gicon"), 0)
                call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_column_set_expand"), column, 1)
            end
            cell = __lsl_qbe_call0(__lsl_symbol("gtk_cell_renderer_text_new"))
            if i == 1:
                # dlouhe jmeno se zkrati uprostred, pripona zustane videt
                call gtk.object_set_int(cell, "ellipsize", 2)
            else:
                call __lsl_qbe_call3(__lsl_symbol("gtk_cell_renderer_set_padding"), cell, 10, 5)
            end
            call __lsl_qbe_call3(__lsl_symbol("gtk_tree_view_column_pack_start"), column, cell, 1)
            call __lsl_qbe_call4(__lsl_symbol("gtk_tree_view_column_add_attribute"), column, cell, cstr("text"), ptr(i))
            call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_append_column"), view, column)
        end
        selection = __lsl_qbe_call1(__lsl_symbol("gtk_tree_view_get_selection"), view)
        heads = []
        table = {"heads": heads, "view": view, "store": store, "selection": selection, "values": values, "columns": columns,
                 "handler": handler, "bound": bound, "quiet": False}
        for i in [1, 2, 3]:
            head = __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_get_column"), view, ptr(i) - 1)
            call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_column_set_clickable"), head, 1)
            call gtk.connect_data(head, "clicked", 0, on_head, [table, i])
            heads.append(head)
        end
        call gtk.connect_data(view, "row-activated", 2, on_activated, table)
        call gtk.connect_data(selection, "changed", 0, on_changed, table)
        return table
    end
end

function table_free(table):
    table["handler"] = None
    unsafe:
        for i in [0, 1, 2, 3]:
            call __lsl_qbe_call1(__lsl_symbol("g_value_unset"), ptr(table["values"]) + 24 * ptr(i))
        end
        call __lsl_qbe_call1(__lsl_symbol("g_free"), ptr(table["values"]))
        call __lsl_qbe_call1(__lsl_symbol("g_free"), ptr(table["columns"]))
    end
    call unref(table["store"])
    return 0
end

function on_activated(table, tree_path, column, view):
    if table["handler"] != None:
        call table["handler"](table["bound"], "activate")
    end
    return 0
end

function on_head(target, head):
    if target[0]["handler"] != None:
        call target[0]["handler"](target[0]["bound"], "sort " + String(target[1]))
    end
    return 0
end

function table_sort(table, chosen, down):
    unsafe:
        for i in [1, 2, 3]:
            head = table["heads"][i - 1]
            call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_column_set_sort_indicator"), ptr(head), 1 if i == chosen else 0)
            call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_column_set_sort_order"), ptr(head), 1 if down else 0)
        end
    end
    return 0
end

function on_changed(table, selection):
    if table["handler"] != None and not table["quiet"]:
        call table["handler"](table["bound"], "select")
    end
    return 0
end

function table_multiple(table, on):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_tree_selection_set_mode"), ptr(table["selection"]), 3 if on else 1)
    end
end

# rows = [[GIcon, nazev, velikost, zmeneno]]
function table_fill(table, rows):
    table["quiet"] = True
    unsafe:
        store = ptr(table["store"])
        values = ptr(table["values"])
        # model mimo pohled: tisice radku bez prepoctu rozlozeni po kazdem
        call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_set_model"), ptr(table["view"]), 0)
        call __lsl_qbe_call1(__lsl_symbol("gtk_list_store_clear"), store)
        for row in rows:
            call __lsl_qbe_call2(__lsl_symbol("g_value_set_object"), values, ptr(row[0]))
            for i in [1, 2, 3]:
                call __lsl_qbe_call2(__lsl_symbol("g_value_set_string"), values + 24 * ptr(i), cstr(row[i]))
            end
            call __lsl_qbe_call6(__lsl_symbol("gtk_list_store_insert_with_valuesv"), store, 0, -1, ptr(table["columns"]), values, ptr(COLUMNS))
        end
        call __lsl_qbe_call2(__lsl_symbol("gtk_tree_view_set_model"), ptr(table["view"]), store)
    end
    table["quiet"] = False
    return 0
end

# Poradi vybranych radku
function table_selected(table):
    out = []
    unsafe:
        head = __lsl_qbe_call2(__lsl_symbol("gtk_tree_selection_get_selected_rows"), ptr(table["selection"]), 0)
        node = head
        while node != 0:
            row = __lsl_qbe_load64(node)
            out.append(__lsl_qbe_s32(__lsl_qbe_load32(__lsl_qbe_call1(__lsl_symbol("gtk_tree_path_get_indices"), row))))
            call __lsl_qbe_call1(__lsl_symbol("gtk_tree_path_free"), row)
            node = __lsl_qbe_load64(node + 8)
        end
        call __lsl_qbe_call1(__lsl_symbol("g_list_free"), head)
    end
    return out
end

function table_select(table, index):
    unsafe:
        row = __lsl_qbe_call1(__lsl_symbol("gtk_tree_path_new_from_string"), cstr(String(index)))
        call __lsl_qbe_call4(__lsl_symbol("gtk_tree_view_set_cursor"), ptr(table["view"]), row, 0, 0)
        call __lsl_qbe_call1(__lsl_symbol("gtk_tree_path_free"), row)
    end
    return 0
end

# ---- okno ------------------------------------------------------------------------------------------------------

# Rodic z jine aplikace ("wayland:JMENO" z portalu); volat po realize, pred zobrazenim
function set_foreign_parent(window, handle):
    unsafe:
        surface = gtk.widget_get_window(window)
        if handle.startswith("wayland:") and len(handle) > 8 and ptr(surface) != 0:
            return __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("gdk_wayland_window_set_transient_for_exported"), ptr(surface), cstr(handle[8:len(handle)]))) != 0
        end
        return False
    end
end

function show_title(window):
    unsafe:
        return __lsl_qbe_call1(__lsl_symbol("gtk_widget_show_all"), __lsl_qbe_call1(__lsl_symbol("gtk_window_get_titlebar"), ptr(window)))
    end
end

# Psani do seznamu rovnou hleda
function search_event(entry_widget, event):
    unsafe:
        return __lsl_qbe_s32(__lsl_qbe_call2(__lsl_symbol("gtk_search_entry_handle_event"), ptr(entry_widget), ptr(event))) != 0
    end
end

function select_name(entry_widget, count):
    unsafe:
        return __lsl_qbe_call3(__lsl_symbol("gtk_editable_select_region"), ptr(entry_widget), 0, ptr(count))
    end
end

# Kurzor na konec textu
function select_end(entry_widget):
    unsafe:
        return __lsl_qbe_call2(__lsl_symbol("gtk_editable_set_position"), ptr(entry_widget), -1)
    end
end
