# LuxOS - komprese neaktivnich aplikaci (jako App Nap / komprimovana pamet v macOS), luxos-memory.service.
#
# Jadro pri nedostatku pameti presouva stranky do zram podle toho, jak dlouho je nikdo nepouzil, ale nevi,
# kterou aplikaci mate prave v popredi: pri prepinani mezi oknem prohlizece a hrou nebo editorem tak
# komprimuje i aplikaci, se kterou pracujete, a ta pak pri kazdem kliknuti ceka na rozbaleni. Tahle sluzba
# sleduje aktivní okno. Při tlaku na RAM zpracuje nejvýše jednu neaktivní aplikaci za kolo, pokud má swap rezervu.
#
# Aplikace = jeji cgroup v app.slice uzivatele (app-*.scope, spousti je Launchpad, Dock a nabidky).
# memory.reclaim jejich cgroup je zapisovatelny uzivatelem (delegovany radic memory), heslo neni potreba.
# Na jednu aplikaci za kolo nejvys STEP_MB a ctvrtina jeji pameti; aktivni aplikace se nikdy nekomprimuje.
# Sluzby sezeni (lista, Dock, zvuk...) bezi v session.slice a background.slice, ty se netykaji.
#
# Testy: LUXOS_MEMORY_PROC, LUXOS_MEMORY_MEMINFO, LUXOS_MEMORY_CGROUP, LUXOS_MEMORY_APPS (adresar app.slice), LUXOS_MEMORY_TICK_S,
# LUXOS_MEMORY_IDLE_S; LUXOS_MEMORY_TRACE=1 vypisuje kazdou kompresi a zmenu aktivni aplikace.
load env
load glib
load luxos_glib as lglib
load luxos_luxwm as wm
load luxos_sys

PROC = env.get("LUXOS_MEMORY_PROC", "/proc")
MEMINFO = env.get("LUXOS_MEMORY_MEMINFO", "/proc/meminfo")
CGROUP = env.get("LUXOS_MEMORY_CGROUP", "/sys/fs/cgroup")
TICK_S = Int(env.get("LUXOS_MEMORY_TICK_S", "20"))
IDLE_S = Int(env.get("LUXOS_MEMORY_IDLE_S", "300"))
START_PCT = 20
SWAP_RESERVE_MB = 512
SWAP_RESERVE_PCT = 15
STEP_MB = 64
MIN_MB = 64
TRACE = env.get("LUXOS_MEMORY_TRACE", "") == "1"

S = {"active": "", "focus_known": False, "last": {}, "reclaimed": {}, "start": 0,
     "apps": env.get("LUXOS_MEMORY_APPS", "")}

function now_s():
    return glib.monotonic_time() // 1000000
end

function trace(line):
    if TRACE:
        print line
    end
    return 0
end

# "0::/user.slice/.../app.slice/app-luxos-firefox-123.scope" -> cesta v /sys/fs/cgroup
function cgroup_of(pid):
    for line in lglib.read_text(PROC + "/" + String(pid) + "/cgroup").split("\n"):
        if line.startswith("0::/"):
            return CGROUP + line[3:].strip()
        end
    end
    return ""
end

# app.slice tohoto uzivatele: z vlastni cgroup sluzby (user@UID.service/session.slice/luxos-memory.service)
function apps_dir():
    if S["apps"] == "":
        parts = cgroup_of("self").split("/")
        index = 0
        for part in parts:
            if part.startswith("user@") and part.endswith(".service"):
                S["apps"] = "/".join(parts[:index + 1]) + "/app.slice"
                break
            end
            index += 1
        end
    end
    return S["apps"]
end

# aplikace = primy potomek app.slice (app-*.scope), i kdyz ma okno ve vnorene cgroup
function app_of(cgroup):
    base = apps_dir()
    if base == "" or not cgroup.startswith(base + "/"):
        return ""
    end
    return base + "/" + cgroup[len(base) + 1:].split("/")[0]
end

function on_wm_event(event):
    if event.get("event", "") != "window":
        return 0
    end
    S["focus_known"] = True
    pid = event.get("pid", 0)
    app = app_of(cgroup_of(pid)) if pid > 0 else ""
    if app == S["active"]:
        return 0
    end
    t = now_s()
    if S["active"] != "":
        S["last"][S["active"]] = t
    end
    S["active"] = app
    if app != "":
        S["last"][app] = t
        call trace("active " + app.split("/")[-1])
    end
    return 0
end

function on_state_reply(reply):
    window = reply.get("state", {}).get("window", {})
    call on_wm_event(window)
    return 0
end

function on_connection(connected):
    S["focus_known"] = False
    if connected:
        call wm.request({"cmd": "get_state"}, on_state_reply)
    end
    return 0
end

function can_reclaim():
    info = {}
    for line in lglib.read_text(MEMINFO).split("\n"):
        # /proc/meminfo zarovnava mezerami: prazdne kusy pryc
        parts = [x for x in line.replace("\t", " ").split(" ") if x != ""]
        if len(parts) >= 2:
            info[parts[0]] = Int(parts[1])
        end
    end
    total = info.get("MemTotal:", 0)
    available = info.get("MemAvailable:", total)
    swap = info.get("SwapTotal:", 0)
    free = info.get("SwapFree:", 0)
    return (total > 0 and available * 100 < total * START_PCT
            and free >= max(SWAP_RESERVE_MB * 1024, swap * SWAP_RESERVE_PCT // 100))
end

function read_int(path):
    value = 0
    safe:
        value = Int(lglib.read_text(path).strip())
    end
    return value
end

function tick():
    if not S["focus_known"] or not can_reclaim():
        return True
    end
    base = apps_dir()
    t = now_s()
    best = ""
    best_idle = -1
    amount = 0
    for name in lglib.list_dir(base):
        if not name.endswith(".scope"):
            continue
        end
        app = base + "/" + name
        idle = t - S["last"].get(app, S["start"])
        if (app == S["active"] or idle < IDLE_S or idle <= best_idle
                or t - S["reclaimed"].get(app, -IDLE_S) < IDLE_S):
            continue
        end
        current = read_int(app + "/memory.current")
        if current < MIN_MB * 1048576:
            continue
        end
        best = app
        best_idle = idle
        amount = min(STEP_MB * 1048576, current // 4)
    end
    if best != "":
        S["reclaimed"][best] = t
        ok = False
        safe:
            call writefile(best + "/memory.reclaim", String(amount))
            ok = True
        end
        call trace("reclaim " + best.split("/")[-1] + " idle " + String(best_idle) + " s, requested " +
                   String(amount // 1048576) + " MiB" + ("" if ok else " (partial)"))
    end
    return True
end

S["start"] = now_s()
if apps_dir() == "":
    call luxos_sys.eprint("luxos-memory: no app.slice of the user (not in a systemd user session)")
    call exit(2)
end
call wm.on_state(on_connection)
call wm.connect(on_wm_event)
call wm.subscribe(["window"])
call glib.timeout_add_seconds(TICK_S, tick)
call glib.main()
