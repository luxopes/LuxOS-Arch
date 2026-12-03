# LuxOS - komprese neaktivnich aplikaci (jako App Nap / komprimovana pamet v macOS), luxos-memory.service.
#
# Jadro pri nedostatku pameti presouva stranky do zram podle toho, jak dlouho je nikdo nepouzil, ale nevi,
# kterou aplikaci mate prave v popredi: pri prepinani mezi oknem prohlizece a hrou nebo editorem tak
# komprimuje i aplikaci, se kterou pracujete, a ta pak pri kazdem kliknuti ceka na rozbaleni. Tahle sluzba
# sleduje aktivni okno (luxwm, udalost "window" s pid) a kdyz volne pameti ubude pod START_PCT %, zkomprimuje
# do zram nejdriv aplikace, ktere jste nejdeleji nepouzili (aspon IDLE_S), dokud neni volno TARGET_PCT %.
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
START_PCT = 30
TARGET_PCT = 40
STEP_MB = 128
MIN_MB = 64
TRACE = env.get("LUXOS_MEMORY_TRACE", "") == "1"

S = {"active": "", "last": {}, "start": 0, "apps": env.get("LUXOS_MEMORY_APPS", "")}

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

# [MemTotal, MemAvailable] v kB
function memory():
    total = 0
    avail = 0
    for line in lglib.read_text(MEMINFO).split("\n"):
        # /proc/meminfo zarovnava mezerami: prazdne kusy pryc
        parts = [x for x in line.replace("\t", " ").split(" ") if x != ""]
        if len(parts) >= 2 and parts[0] == "MemTotal:":
            total = Int(parts[1])
        elif len(parts) >= 2 and parts[0] == "MemAvailable:":
            avail = Int(parts[1])
        end
    end
    return [total, avail]
end

function low(target_pct):
    m = memory()
    return m[0] > 0 and m[1] * 100 < m[0] * target_pct
end

function read_int(path):
    value = 0
    safe:
        value = Int(lglib.read_text(path).strip())
    end
    return value
end

function tick():
    if not low(START_PCT):
        return True
    end
    base = apps_dir()
    t = now_s()
    candidates = []
    for name in lglib.list_dir(base):
        if not name.endswith(".scope"):
            continue
        end
        app = base + "/" + name
        idle = t - S["last"].get(app, S["start"])
        if app == S["active"] or idle < IDLE_S:
            continue
        end
        candidates.append([idle, app])
    end
    # nejdeleji nepouzite prvni (sorted v LSL radi jen cisla a texty)
    while len(candidates) > 0:
        best = 0
        for i in range(len(candidates)):
            if candidates[i][0] > candidates[best][0]:
                best = i
            end
        end
        c = candidates.pop(best)
        if not low(TARGET_PCT):
            break
        end
        current = read_int(c[1] + "/memory.current")
        if current < MIN_MB * 1048576:
            continue
        end
        amount = min(STEP_MB * 1048576, current // 4)
        ok = False
        safe:
            call writefile(c[1] + "/memory.reclaim", String(amount))
            ok = True
        end
        after = read_int(c[1] + "/memory.current")
        call trace("reclaim " + c[1].split("/")[-1] + " idle " + String(c[0]) + " s, " +
                   String(max(0, current - after) // 1048576) + " MiB" + ("" if ok else " (partial)"))
    end
    return True
end

S["start"] = now_s()
if apps_dir() == "":
    call luxos_sys.eprint("luxos-memory: no app.slice of the user (not in a systemd user session)")
    call exit(2)
end
call wm.connect(on_wm_event)
call wm.subscribe(["window"])
call glib.timeout_add_seconds(TICK_S, tick)
call glib.main()
