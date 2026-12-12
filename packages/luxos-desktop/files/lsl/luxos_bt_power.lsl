# LuxOS - zapnuti a vypnuti Bluetooth, ktere vydrzi restart (Nastaveni > Bluetooth, Ovladaci centrum).
#
# BlueZ pri startu zapne kazdy adapter (AutoEnable) a vypnuti (Powered) si nepamatuje. Blokovani radia (rfkill)
# uklada a po startu obnovuje systemd-rfkill, zablokovany adapter BlueZ nezapne. Blokuje se jen radio adapteru
# (hciN), ne vypinac notebooku (acer-bluetooth, thinkpad...): ten by adapter odpojil a v okne by neslo zapnout.
#
#   block(adapter)    po vypnuti, adapter = "hci0"
#   unblock()         pred zapnutim (vsechno vcetne vypinace notebooku)
load env
load luxos_glib, glib as glib

function block(adapter):
    # LUXOS_RFKILL_DIR jen pro testy
    base = env.get("LUXOS_RFKILL_DIR", "/sys/class/rfkill")
    for entry in glib.list_dir(base):
        if entry.startswith("rfkill") and glib.read_text(base + "/" + entry + "/name").strip() == adapter:
            call glib.spawn_sync_quiet(["rfkill", "block", entry[6:]])
        end
    end
    return 0
end

function unblock():
    call glib.spawn_sync_quiet(["rfkill", "unblock", "bluetooth"])
    return 0
end
