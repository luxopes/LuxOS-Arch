# LuxOS - luxos-input: ovladani plochy na Waylandu pro agenta LuxAI (na X11 ma LuxAI xdotool a wmctrl).
# luxwm ho pousti na virtualni mys a klavesnici a na IPC oken jen podle cesty programu
# (packages/luxwm/privileged.conf: /usr/lib/luxos/luxos-input input ipc-windows); klient ze sandboxu nedostane nic.
#
#   luxos-input windows                     {"windows": [{"id", "app_id", "title", "x", "y", "width", "height",
#                                            "focused", "minimized", "workspace"}]}  (od naposledy zamereneho)
#   luxos-input focus ID | close ID         zamereni / zavreni okna (jako Alt+F4)
#   luxos-input move X Y                    ukazatel na X, Y (logicke souradnice = pixely snimku grim -s 1)
#   luxos-input click X Y [TLACITKO] [POCET]    tlacitko 1 leve, 2 prostredni, 3 prave; POCET 2 = dvojklik
#   luxos-input scroll KROKY [h]            kolecko: kladne dolu, zaporne nahoru; h = vodorovne
#   luxos-input type TEXT                   napise text do okna s fokusem
#   luxos-input key ZKRATKA...              napr. ctrl+l Return alt+Tab super
#   luxos-input screenshot CESTA [PID]      snimek vsech monitoru (grim -s 1); s PID bez oken toho procesu
#                                           (luxwm hide_windows: LuxAI na snimku sebe sama nevidi)
# Vystup JSON na stdout; konec 0 = hotovo, 1 = chyba (text na stderr), 2 = spatne argumenty.
load glib, json, time
load luxos_glib as lglib
load luxos_luxwm as wm
load luxos_wl as wl

USAGE = "usage: luxos-input windows | focus ID | close ID | move X Y | click X Y [BUTTON] [COUNT] | scroll STEPS [h]\n       | type TEXT | key COMBO... | screenshot PATH [PID]\n"
# Kolik ms pockat po skryti okna, nez ho kompozitor prestane kreslit (dalsi snimek obrazovky)
HIDE_WAIT_MS = 150
# Text po kouscich: jedna keymapa virtualni klavesnice unese nejvys 240 ruznych znaku
TYPE_CHUNK = 100

result = {"code": 1, "reply": None, "path": "", "pid": 0, "hidden": 0}

function usage():
    call glib.report(USAGE)
    exit(2)
end

function fail(text):
    call glib.report("luxos-input: " + text + chr(10))
    exit(1)
end

function number(text):
    value = None
    safe:
        value = Int(text)
    end
    if value == None:
        call usage()
    end
    return value
end

# ---- IPC luxwm (okna) ----

function on_reply(reply):
    result["reply"] = reply
    call glib.main_quit()
    return 0
end

function on_timeout():
    call glib.main_quit()
    return False
end

function on_state(up):
    if not up:
        call glib.main_quit()
    end
    return 0
end

function ignore(event):
    return 0
end

function connect_wm():
    if not wm.connect(ignore):
        call fail("luxwm is not running")
    end
    call wm.on_state(on_state)
end

# Jeden prikaz a odpoved (nejvys 5 s)
function ask(message):
    result["reply"] = None
    call wm.request(message, on_reply)
    timer = glib.timeout_add(5000, on_timeout)
    call glib.main()
    safe:
        call glib.source_remove(timer)
    end
    reply = result["reply"]
    if reply == None:
        call fail("no reply from luxwm")
    end
    if not reply.get("ok", False):
        call fail(String(reply.get("error", "failed")))
    end
    return reply
end

function windows():
    call connect_wm()
    reply = ask({"cmd": "list_windows"})
    out = []
    for w in reply.get("windows", []):
        f = w.get("frame", [])
        item = {"id": w["id"], "app_id": w.get("app_id", ""), "title": w.get("title", ""),
                "focused": w.get("focused", False), "minimized": w.get("minimized", False),
                "workspace": w.get("workspace", 0)}
        if len(f) == 4:
            item["x"] = f[0]
            item["y"] = f[1]
            item["width"] = f[2]
            item["height"] = f[3]
        end
        out.append(item)
    end
    print json.encode({"windows": out})
end

function window_command(cmd, id):
    call connect_wm()
    call ask({"cmd": cmd, "window": id})
    print json.encode({"ok": True})
end

# ---- snimek bez oken procesu ----

function shoot():
    status = lglib.spawn_sync_quiet(["grim", "-s", "1", result["path"]])
    if status != 0:
        result["code"] = 1
    else:
        result["code"] = 0
    end
end

function after_hide():
    call shoot()
    call glib.main_quit()
    return False
end

function screenshot(path, pid):
    result["path"] = path
    if pid > 0 and wm.connect(ignore):
        call wm.on_state(on_state)
        reply = ask({"cmd": "hide_windows", "pid": pid, "hidden": True})
        result["hidden"] = reply.get("windows", 0)
        if result["hidden"] > 0:
            call glib.timeout_add(HIDE_WAIT_MS, after_hide)
            call glib.main()
        else:
            call shoot()
        end
        # okna vraci i luxwm sam (odpojeni, nejpozdeji 5 s); tady hned
        call ask({"cmd": "hide_windows", "hidden": False})
    else:
        call shoot()
    end
    if result["code"] != 0 or not exists(path):
        call fail("could not capture the screen (grim)")
    end
    print json.encode({"path": path, "hidden_windows": result["hidden"]})
end

# ---- virtualni mys a klavesnice ----

function connect_input():
    call wl.bind_only(["wl_seat", "wl_output", "zxdg_output_manager_v1", "zwp_virtual_keyboard_manager_v1",
                       "zwlr_virtual_pointer_manager_v1"])
    if not wl.connect(""):
        call fail("cannot connect to the Wayland compositor")
    end
    # druhy roundtrip: polohy monitoru z xdg-output
    call wl.roundtrip()
    call wl.roundtrip()
end

function need(interface):
    if wl.has(interface) == 0:
        call fail("the compositor does not allow " + interface + " for this program")
    end
end

function settle(ms):
    call wl.roundtrip()
    call time.sleep(ms / 1000.0)
end

function move(x, y):
    call need("zwlr_virtual_pointer_manager_v1")
    if not wl.pointer_move(x, y):
        call fail("no monitor")
    end
    call settle(30)
end

function click(x, y, button, count):
    if button < 1 or button > 3 or count < 1 or count > 3:
        call usage()
    end
    call move(x, y)
    index = 0
    while index < count:
        call wl.pointer_button(button, True)
        call settle(15)
        call wl.pointer_button(button, False)
        call settle(80 if index + 1 < count else 15)
        index += 1
    end
end

function scroll(steps, horizontal):
    call need("zwlr_virtual_pointer_manager_v1")
    direction = 1 if steps > 0 else -1
    left = abs(steps)
    while left > 0:
        call wl.pointer_scroll(direction, horizontal)
        call settle(30)
        left -= 1
    end
end

function type_text(text):
    call need("zwp_virtual_keyboard_manager_v1")
    # prazdny text pripravi klavesnici: seat ji ohlasi aplikaci drive nez prvni klavesu
    call wl.type_text("")
    call settle(30)
    start = 0
    while start < len(text):
        if not wl.type_text(text[start:start + TYPE_CHUNK]):
            call fail("cannot type this text")
        end
        call settle(20)
        start += TYPE_CHUNK
    end
end

function keys(combos):
    call need("zwp_virtual_keyboard_manager_v1")
    call wl.type_text("")
    call settle(30)
    for combo in combos:
        if not wl.key(combo):
            call fail("unknown key: " + combo)
        end
        call settle(40)
    end
end

function main(words):
    if len(words) == 0:
        call usage()
    end
    cmd = words[0]
    if cmd == "windows" and len(words) == 1:
        call windows()
    elif (cmd == "focus" or cmd == "close") and len(words) == 2:
        call window_command("focus_window" if cmd == "focus" else "close_window", number(words[1]))
    elif cmd == "screenshot" and (len(words) == 2 or len(words) == 3):
        call screenshot(words[1], number(words[2]) if len(words) == 3 else 0)
    elif cmd == "move" and len(words) == 3:
        call connect_input()
        call move(number(words[1]), number(words[2]))
        print json.encode({"ok": True})
    elif cmd == "click" and len(words) >= 3 and len(words) <= 5:
        call connect_input()
        call click(number(words[1]), number(words[2]), number(words[3]) if len(words) > 3 else 1,
                   number(words[4]) if len(words) > 4 else 1)
        print json.encode({"ok": True})
    elif cmd == "scroll" and (len(words) == 2 or (len(words) == 3 and words[2] == "h")):
        call connect_input()
        call scroll(number(words[1]), len(words) == 3)
        print json.encode({"ok": True})
    elif cmd == "type" and len(words) == 2:
        call connect_input()
        call type_text(words[1])
        print json.encode({"ok": True, "typed_chars": len(words[1])})
    elif cmd == "key" and len(words) >= 2:
        call connect_input()
        call keys(words[1:])
        print json.encode({"ok": True})
    else:
        call usage()
    end
    if cmd != "windows" and cmd != "focus" and cmd != "close" and cmd != "screenshot":
        call wl.disconnect()
    end
end

call main(args[1:])
exit(0)
