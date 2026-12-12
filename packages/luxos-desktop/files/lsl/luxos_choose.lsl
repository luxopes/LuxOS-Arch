# lsl: link libgtk-3.so.0 libgdk-3.so.0 libgio-2.0.so.0 libgobject-2.0.so.0 libglib-2.0.so.0
# LuxOS - vyber souboru v programech LuxOS oknem luxos-file-chooser (primo jeho sluzba D-Bus, bez portalu: program
# kvuli tomu nemusi pri startu nic cekat).
#
#   choose.open(rodic, titulek, nazev filtru, pravidla, slozka) -> cesta, "" = zruseno, None = sluzba neni (X11,
#   testy) a volajici ukaze okno GTK. pravidla jako v portalu: [[0, "*.conf"], [1, "image/*"]], slozka "" = posledni
load env, gio
load luxos_gio as lgio
load luxos_glib, glib as glib
load luxos_gtk, gtk as gtk

NAME = "org.freedesktop.impl.portal.desktop.luxos"
PATH = "/org/freedesktop/portal/desktop"
counter = {"n": 0}

function open(parent, title, filter_name, rules, folder):
    if env.get("WAYLAND_DISPLAY", "") == "" or env.get("DBUS_SESSION_BUS_ADDRESS", "") == "":
        return None
    end
    call counter.update({"n": counter["n"] + 1})
    options = {"modal": ["b", True]}
    if len(rules) > 0:
        options["filters"] = ["a(sa(us))", [[filter_name, rules]]]
    end
    if folder != "":
        options["current_folder"] = ["ay", path_bytes(folder) + [0]]
    end
    job = {"title": title, "options": options, "answer": None, "parent": parent, "track": 0, "waiting": True, "timer": 0,
           "handle": "/org/freedesktop/portal/desktop/request/luxos/p" + String(glib.getpid()) + "_" + String(counter["n"])}
    surface = gtk.widget_get_window(parent) if parent != 0 else 0
    exported = False
    if surface != 0:
        # jmeno okna pro cizi proces: vyber se pripoji k oknu programu
        tracked = glib.track(on_exported, 2, job)
        job["track"] = tracked[1]
        unsafe:
            exported = __lsl_qbe_s32(__lsl_qbe_call4(__lsl_symbol("gdk_wayland_window_export_handle"), glib.ptr(surface),
                                                      __lsl_symbol("lsl_arch_callback_u3"), glib.ptr(tracked[0]), 0)) != 0
        end
    end
    if exported:
        # kompozitor neodpovedel: otevrit bez rodice
        job["timer"] = glib.timeout_add_data(500, on_late, job)
        call gtk.widget_set_sensitive(parent, False)
    else:
        call request(job, "")
    end
    if job["waiting"]:
        call gtk.main()
    end
    if exported:
        call gtk.widget_set_sensitive(parent, True)
        unsafe:
            call __lsl_qbe_call1(__lsl_symbol("gdk_wayland_window_unexport_handle"), glib.ptr(surface))
        end
    end
    call glib.release(job["track"])
    return job["answer"]
end

function path_bytes(path):
    out = []
    unsafe:
        at = glib.cstr(path)
        value = __lsl_qbe_load8(at)
        while value != 0:
            out.append(__lsl_qbe_u8(value))
            at += 1
            value = __lsl_qbe_load8(at)
        end
    end
    return out
end

function on_late(job):
    job["timer"] = 0
    call request(job, "")
    return False
end

function on_exported(job, surface, handle):
    if job["timer"] != 0:
        call glib.source_remove(job["timer"])
        job["timer"] = 0
        call request(job, "wayland:" + glib.from_c(handle))
    end
    return 0
end

function request(job, parent):
    try:
        call lgio.call_async(gio.session_bus(), NAME, PATH, "org.freedesktop.impl.portal.FileChooser", "OpenFile",
                             [job["handle"], "", parent, job["title"], job["options"]], "(osssa{sv})", 2147483647, on_answer, job)
    else:
        call done(job, None)
    end
    return 0
end

function on_answer(job, values, message):
    if values == None:
        return done(job, None)
    end
    uris = values[1].get("uris", [])
    if values[0] != 0 or len(uris) == 0:
        return done(job, "")
    end
    return done(job, glib.filename_from_uri(uris[0]))
end

function done(job, answer):
    job["answer"] = answer
    if job["waiting"]:
        job["waiting"] = False
        call gtk.idle_add(gtk.main_quit)
    end
    return 0
end
