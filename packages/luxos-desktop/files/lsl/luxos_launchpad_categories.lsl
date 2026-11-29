# LuxOS - kategorie Launchpadu (bez GTK): standardni kategorie razeni "Podle kategorie" a vlastni kategorie
# uzivatele z Nastaveni > Launchpad. V tomto razeni ukazuje Launchpad misto aplikaci slozky: nejdriv vlastni
# kategorie v poradi uzivatele, pak standardni (Internet, Kancelar, ...), nakonec Nastaveni a Nastroje.
# Aplikace ve vlastni kategorii ve sve standardni slozce chybi (je jen v jedne slozce).
#
#   STANDARD                                   [klic, anglicky nazev (preklad i18n), kategorie freedesktop]
#   standard_key(categories)                   klic standardni slozky pro text Categories z .desktop ("other" = Ostatni)
#   path()                                     ~/.config/luxos/launchpad-categories.json
#   parse(text) -> [{"name", "apps": [desktop id]}]    neplatne polozky vynecha (prazdny nazev, duplicity)
#   text_of(categories) -> JSON                 zapis (glib.write_atomic)
#   load(), save(categories)
load json
load luxos_glib, glib as glib

MAX_CATEGORIES = 30
MAX_NAME = 40
MAX_APPS = 200

# Stejne nazvy jako kategorie Obchodu (preklady uz v luxos-i18n)
STANDARD = [["internet", "Internet", ["Network"]], ["office", "Office", ["Office"]],
    ["graphics", "Graphics", ["Graphics"]], ["multimedia", "Music & Video", ["AudioVideo", "Audio", "Video"]],
    ["development", "Developer Tools", ["Development"]], ["games", "Games", ["Game"]],
    ["education", "Education & Science", ["Education", "Science"]], ["utilities", "Utilities", ["Utility"]],
    ["system", "System", ["System"]], ["other", "Other apps", []]]

function standard_key(categories):
    cats = [c for c in String(categories).split(";") if c != ""]
    for item in STANDARD:
        for c in item[2]:
            if c in cats:
                return item[0]
            end
        end
    end
    return "other"
end

function standard_label(key):
    for item in STANDARD:
        if item[0] == key:
            return item[1]
        end
    end
    return "Other apps"
end

function path():
    return glib.user_config_dir() + "/luxos/launchpad-categories.json"
end

function parse(content):
    out = []
    data = None
    safe:
        data = json.decode(content)
    end
    if type(data) != "Dictionary" or type(data.get("categories")) != "List":
        return out
    end
    names = {}
    for item in data["categories"]:
        if len(out) >= MAX_CATEGORIES:
            break
        end
        if type(item) != "Dictionary" or type(item.get("name")) != "String":
            continue
        end
        name = item["name"].strip()[0:MAX_NAME]
        if name == "" or name.lower() in names:
            continue
        end
        names[name.lower()] = True
        ids = []
        if type(item.get("apps")) == "List":
            for a in item["apps"]:
                if type(a) == "String" and a.endswith(".desktop") and not (a in ids) and len(ids) < MAX_APPS:
                    ids.append(a)
                end
            end
        end
        out.append({"name": name, "apps": ids})
    end
    return out
end

function text_of(categories):
    items = []
    for c in categories:
        items.append({"name": c["name"], "apps": c["apps"]})
    end
    return json.encode({"version": 1, "categories": items}) + "\n"
end

function load():
    return parse(glib.read_text(path()))
end

function save(categories):
    call glib.mkdir_p(glib.user_config_dir() + "/luxos")
    call glib.write_atomic(path(), text_of(categories))
    return 0
end
