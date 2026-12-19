# luxwm - Wine prefixes of windows. A Windows app leaves helper processes and wineserver running in its prefix.
#
#   prefix(pid)      Wine prefix of the process, "" when it does not run in Wine
#   stop(prefix)     ends every process in the prefix
load luxos_glib as lglib

function environment(pid):
    values = {}
    for line in lglib.read_text("/proc/" + String(pid) + "/environ").split(chr(0)):
        cut = line.find("=")
        if cut > 0:
            values[line[:cut]] = line[cut + 1:]
        end
    end
    return values
end

function prefix(pid):
    program = lglib.readlink("/proc/" + String(pid) + "/exe").split("/")[-1]
    if not program.startswith("wine"):
        return ""
    end
    env = environment(pid)
    return env.get("WINEPREFIX", env.get("HOME", "") + "/.wine").rstrip("/")
end

function stop(path):
    return lglib.spawn_quiet(["env", "WINEPREFIX=" + path, "wineserver", "-k"])
end
