#!/bin/bash
# LuxOS - konfigurace nainstalovaneho systemu (bezi uvnitr arch-chroot)
set -Eeuo pipefail
. /root/luxos-setup.env

# Jine systemy se zavadecem EFI na stejnem ESP (Debian, Ubuntu, Fedora...) do nabidky systemd-boot.
# Windows najde systemd-boot sam; existujici polozky (i rucne psane) se nikdy neprepisuji.
other_systems_entries() {  # other_systems_entries ESP -> pocet systemu v nabidce na stdout
    local esp=$1 d name file f title id count=0 lower
    mkdir -p "$esp/loader/entries"
    for d in "$esp"/[Ee][Ff][Ii]/*/; do
        [[ -d $d ]] || continue
        name=${d%/}; name=${name##*/}
        lower=${name,,}
        case $lower in boot|systemd|luxos|linux|microsoft) continue ;; esac
        file=""
        for f in shimx64.efi grubx64.efi; do
            file=$(find "$d" -maxdepth 1 -iname "$f" -printf '%f\n' 2>/dev/null | head -n1)
            [[ -n $file ]] && break
        done
        [[ -n $file ]] || continue
        # Uz v nabidce (jakakoli polozka se stejnym adresarem zavadece)?
        if grep -qisF "/EFI/$name/" "$esp"/loader/entries/*.conf 2>/dev/null; then
            count=$((count + 1)); continue
        fi
        case $lower in
            debian) title=Debian ;; ubuntu) title=Ubuntu ;; fedora) title=Fedora ;;
            opensuse) title=openSUSE ;; kali) title="Kali Linux" ;; *) title=${name^} ;;
        esac
        id=$(printf '%s' "$lower" | tr -c 'a-z0-9-' '-')
        # bez sort-key: radi se za LuxOS (polozky se sort-key maji prednost, pak podle nazvu souboru)
        [[ -e $esp/loader/entries/other-$id.conf ]] || printf 'title   %s\nefi     /EFI/%s/%s\n' \
            "$title" "$name" "$file" >"$esp/loader/entries/other-$id.conf"
        count=$((count + 1))
    done
    echo "$count"
}

loader_conf() {  # loader_conf ESP POLOZKA TIMEOUT: cizi loader.conf se neprepisuje, jen default po drivejsim LuxOS
    local f=$1/loader/loader.conf
    if [[ ! -e $f ]]; then
        printf 'default %s\ntimeout %s\nconsole-mode max\neditor no\n' "$2" "$3" >"$f"
    elif grep -qE '^default[[:space:]]+luxos' "$f"; then
        # Preinstalace: stara polozka LuxOS muze vest na smazany oddil - vychozi je nova instalace
        sed -i -E "s/^default[[:space:]]+luxos.*/default $2/" "$f"
    fi
}

# Secure Boot: shim (Microsoft) + systemd-boot podepsany klicem LuxOS do EFI/LuxOS a zalozni EFI/BOOT
# (luxos-secureboot). Polozku UEFI "LuxOS" -> shim zapise luxos-install z live systemu (v chrootu ne).
# Bez baliku nebo s nepodepsanym systemd-boot zustava start primo pres systemd-boot jako driv.
secureboot_loader() {  # secureboot_loader ESP
    command -v luxos-secureboot >/dev/null || return 0
    luxos-secureboot sync --esp "$1" --no-nvram || echo "   (Secure Boot loader not installed - LuxOS starts with Secure Boot off)"
}

# Anglictina (en_US) mimo USA: datum, cas, papir a jednotky britske (en_GB: 24 h, den/mesic, A4, metry).
# Mena a cisla zustavaji podle jazyka. Zeme podle casoveho pasma; nezname pasmo (UTC) = beze zmeny.
US_FORMAT_COUNTRIES=" US PR GU VI AS MP UM CA MX PH CL CO VE CR GT PA SV DO NI BZ "
region_formats() {  # region_formats LOCALE TIMEZONE [ZONE_TAB] -> "LC_TIME=en_GB.UTF-8 ..." nebo nic
    local cc
    [[ $1 == en_US.UTF-8 ]] || return 0
    cc=$(awk -v tz="$2" '$1 !~ /^#/ && $3 == tz {print $1; exit}' "${3:-/usr/share/zoneinfo/zone.tab}" 2>/dev/null || true)
    [[ -n $cc && $US_FORMAT_COUNTRIES != *" $cc "* ]] || return 0
    printf 'LC_TIME=en_GB.UTF-8 LC_PAPER=en_GB.UTF-8 LC_MEASUREMENT=en_GB.UTF-8'
}

echo "--> Locale ($LOCALE)"
formats=$(region_formats "$LOCALE" "$TIMEZONE")
sed -i -E "s/^#\s*(${LOCALE//./\\.}\s)/\1/; s/^#\s*(en_US\.UTF-8\s)/\1/" /etc/locale.gen
[[ -z $formats ]] || sed -i -E "s/^#\s*(en_GB\.UTF-8\s)/\1/" /etc/locale.gen
# OEM: vsechny jazyky LuxOS predem - majitel si jazyk vybere v Pruvodci nastavenim bez cekani
for l in ${OEM_LOCALES-}; do
    sed -i -E "s/^#\s*(${l//./\\.}\s)/\1/" /etc/locale.gen
done
locale-gen
# shellcheck disable=SC2086  # formats = slova KLIC=hodnota
{ echo "LANG=$LOCALE"; [[ -z $formats ]] || printf '%s\n' $formats; } > /etc/locale.conf

echo "--> Keyboard ($XKB_LAYOUT ${XKB_VARIANT})"
# Rozlozeni pro cely system ve formatu systemd-localed (localectl): XKB_LAYOUT/XKB_VARIANT jsou seznamy
# oddelene carkou (prvni = vychozi, pripravi luxos-install xkb_normalize), XKB_OPTIONS prepinani.
# X server (relace i prihlasovaci obrazovka) cte 00-keyboard.conf, localed (systemd >= 255) i vconsole.conf.
XKB_OPTIONS=${XKB_OPTIONS-}
{
    echo "KEYMAP=$CONSOLE_KEYMAP"
    echo "XKBLAYOUT=$XKB_LAYOUT"
    if [[ -n ${XKB_VARIANT//,/} ]]; then echo "XKBVARIANT=$XKB_VARIANT"; fi
    if [[ -n $XKB_OPTIONS ]]; then echo "XKBOPTIONS=$XKB_OPTIONS"; fi
} > /etc/vconsole.conf
mkdir -p /etc/X11/xorg.conf.d
{
    echo "# Written by systemd-localed(8), read by systemd-localed and Xorg. It's"
    echo "# probably wise not to edit this file manually. Use localectl(1) to"
    echo "# update this file."
    echo 'Section "InputClass"'
    echo '        Identifier "system-keyboard"'
    echo '        MatchIsKeyboard "on"'
    echo "        Option \"XkbLayout\" \"$XKB_LAYOUT\""
    if [[ -n ${XKB_VARIANT//,/} ]]; then echo "        Option \"XkbVariant\" \"$XKB_VARIANT\""; fi
    if [[ -n $XKB_OPTIONS ]]; then echo "        Option \"XkbOptions\" \"$XKB_OPTIONS\""; fi
    echo "EndSection"
} > /etc/X11/xorg.conf.d/00-keyboard.conf

echo "--> Time zone ($TIMEZONE)"
ln -sf "/usr/share/zoneinfo/$TIMEZONE" /etc/localtime
hwclock --systohc || true

echo "--> Hostname ($HOSTNAME_SEL)"
echo "$HOSTNAME_SEL" > /etc/hostname
cat > /etc/hosts <<H
127.0.0.1   localhost
::1         localhost
127.0.1.1   $HOSTNAME_SEL.localdomain $HOSTNAME_SEL
H

echo "--> User (${USERNAME:-none})"
# OEM zapeceteny hned: zadny ucet, zalozi ho majitel v Pruvodci nastavenim (luxos-oem finish)
if [[ -n $USERNAME ]]; then
    groups=wheel
    for g in video audio input lp storage scanner network rfkill sys; do
        getent group "$g" >/dev/null && groups+=",$g"
    done
    # Systemovy ucet z baliku cile (luxos-install zna jen ucty live systemu): heslo by dostal on
    uid=$(id -u "$USERNAME" 2>/dev/null || true)
    if [[ -n $uid ]] && ((uid < 1000 || uid == 65534)); then
        echo "User name $USERNAME belongs to a system account" >&2; exit 1
    fi
    [[ -n $uid ]] || useradd -m -G "$groups" -s /usr/bin/lsh -c "$FULLNAME" "$USERNAME"
fi
usermod -s /usr/bin/lsh root
passwd -l root >/dev/null
install -Dm440 /dev/stdin /etc/sudoers.d/10-luxos <<S
%wheel ALL=(ALL:ALL) ALL
Defaults pwfeedback
Defaults timestamp_timeout=15
S
if ((AUTOLOGIN)) && [[ -n $USERNAME ]]; then
    groupadd -rf autologin
    gpasswd -a "$USERNAME" autologin >/dev/null
    install -Dm644 /dev/stdin /etc/lightdm/lightdm.conf.d/60-autologin.conf <<A
[Seat:*]
autologin-user=$USERNAME
autologin-session=luxos
A
    # greetd (luxos-greetd): automaticke prihlaseni po startu do relace na Waylandu, po odhlaseni greeter
    if [[ -f /etc/greetd/luxos.toml ]] && ! grep -q '^\[initial_session\]' /etc/greetd/luxos.toml; then
        printf '\n[initial_session]\ncommand = "/usr/bin/luxos-wayland-session"\nuser = "%s"\n' "$USERNAME" >>/etc/greetd/luxos.toml
    fi
fi

echo "--> Initramfs"
modules=""
# Rane nacteni NVIDIA jen bez integrovane grafiky (u hybridni jen zpomaluje start)
engine=/usr/lib/lux/alpm/bin/lux-engine   # jadro lux (lux-engine), mimo PATH
if ((${NVIDIA_EARLY:-1})) && "$engine" -Qq 2>/dev/null | grep -xE 'nvidia-open-dkms|nvidia-[0-9]+xx-dkms' >/dev/null; then
    modules="nvidia nvidia_modeset nvidia_uvm nvidia_drm"
fi
# Sifrovany / (sd-encrypt: rd.luks.* + /etc/crypttab.initramfs) a / na LVM (lvm2); poradi: block sd-encrypt lvm2
storage_hooks=""
((ENCRYPT || ${ENCRYPT_HOOK:-0})) && storage_hooks="sd-encrypt"
((${LVM_HOOK:-0})) && storage_hooks+=" lvm2"
cat > /etc/mkinitcpio.conf.d/luxos.conf <<M
# LuxOS - systemd initramfs s Plymouth (boot splash)
MODULES=($modules)
HOOKS=(base systemd plymouth autodetect microcode modconf kms keyboard sd-vconsole block ${storage_hooks# } filesystems fsck)
COMPRESSION="zstd"
M
/usr/lib/luxos/apply-branding
# ESP v /efi (vedle jinych systemu nebo rucne): jadro zustava v /boot a kopiruje se na ESP
[[ -n ${ESP_MOUNT-} ]] || { [[ ${DISK_MODE:-erase} == freespace ]] && ESP_MOUNT=/efi || ESP_MOUNT=/boot; }
if [[ $ESP_MOUNT == /efi && ${BOOTLOADER:-auto} != none ]]; then
    # Sdileny ESP: fallback initramfs by z /boot (btrfs) stejne nesel spustit - jen zdrzuje
    sed -i "s/^PRESETS=.*/PRESETS=('default')/" /etc/mkinitcpio.d/linux-luxos.preset
    rm -f /boot/initramfs-linux-luxos-fallback.img
fi
mkinitcpio -P

echo "--> Boot loader ($BOOTMODE, ${BOOTLOADER:-auto})"
kernel=linux-luxos
if [[ ${BOOTLOADER:-auto} == none ]]; then
    echo "   (skipped - the kernel stays in /boot)"
elif [[ $BOOTMODE == uefi && $ESP_MOUNT == /efi ]]; then
    # ESP sdileny s jinymi systemy (/efi): cizi soubory, polozky ani loader.conf se neprepisuji.
    # Jadro a initramfs se kopiruji do vlastniho adresare EFI/LuxOS/<id> (zadna kolize nazvu).
    esp=/efi
    dir=EFI/LuxOS/$ESP_ID
    install -Dm644 /dev/stdin /etc/luxos/esp.conf <<C
# LuxOS - kopie jadra na sdileny ESP (luxos-esp-sync)
ESP_DIR=$esp/$dir
KERNEL=$kernel
C
    install -Dm755 /dev/stdin /usr/local/sbin/luxos-esp-sync <<'S'
#!/bin/bash
# LuxOS - zkopiruje jadro a initramfs z /boot na sdileny ESP (jen pri zmene)
set -eu
. /etc/luxos/esp.conf
mountpoint -q "${ESP_DIR%%/EFI/*}" || { echo "luxos-esp-sync: ESP is not mounted" >&2; exit 0; }
mkdir -p "$ESP_DIR"
# Jadro a initramfs patri k sobe: nejdriv obe kopie (.new, fsync, kontrola obsahu), az pak obe prejmenovat.
# Plny ESP (No space left on device): .new pryc, funkcni par na ESP zustava, chyba (kod 1).
todo=()
for f in "vmlinuz-$KERNEL" "initramfs-$KERNEL.img"; do
    [[ -e /boot/$f ]] || continue
    cmp -s "/boot/$f" "$ESP_DIR/$f" || todo+=("$f")
done
((${#todo[@]})) || exit 0
for f in "${todo[@]}"; do
    rm -f "$ESP_DIR/$f.new"
    if ! cp "/boot/$f" "$ESP_DIR/$f.new" || ! sync "$ESP_DIR/$f.new" || ! cmp -s "/boot/$f" "$ESP_DIR/$f.new"; then
        for g in "${todo[@]}"; do rm -f "$ESP_DIR/$g.new"; done
        echo "luxos-esp-sync: copying $f to the EFI system partition failed (not enough space?) - the previous kernel there was kept" >&2
        exit 1
    fi
done
for f in "${todo[@]}"; do mv -f "$ESP_DIR/$f.new" "$ESP_DIR/$f"; done
sync "$ESP_DIR" 2>/dev/null || true
S
    # Po kazde transakci spravce baliku (po mkinitcpio) a po rucnim mkinitcpio
    install -Dm644 /dev/stdin /etc/lux/hooks/99-luxos-esp-sync.hook <<'H'
[Trigger]
Type = Package
Operation = Install
Operation = Upgrade
Target = *

[Action]
Description = Copying the LuxOS kernel to the EFI system partition...
When = PostTransaction
Exec = /usr/local/sbin/luxos-esp-sync
H
    mkdir -p /etc/initcpio/post
    ln -sf /usr/local/sbin/luxos-esp-sync /etc/initcpio/post/luxos-esp-sync
    /usr/local/sbin/luxos-esp-sync
    [[ -e $esp/$dir/vmlinuz-$kernel && -e $esp/$dir/initramfs-$kernel.img ]] || { echo "Kernel copy to ESP failed" >&2; exit 1; }

    # systemd-boot jen pokud na ESP jeste neni (jiny systemd-boot se neprepisuje)
    mkdir -p "$esp/EFI/systemd" "$esp/loader/entries"
    sdboot=/usr/lib/systemd/boot/efi/systemd-bootx64.efi
    [[ -e $esp/EFI/systemd/systemd-bootx64.efi ]] || install -m644 "$sdboot" "$esp/EFI/systemd/systemd-bootx64.efi"
    # Zalozni zavadec jen kdyz zadny neni (napr. Windows ho nema)
    if ! compgen -G "$esp/[Ee][Ff][Ii]/[Bb][Oo][Oo][Tt]/[Bb][Oo][Oo][Tt][Xx]64.[Ee][Ff][Ii]" >/dev/null; then
        install -Dm644 "$sdboot" "$esp/EFI/BOOT/BOOTX64.EFI"
    fi
    # Jine systemy na disku: menu s odpoctem 3 s (Windows systemd-boot najde sam)
    loader_conf "$esp" "luxos-$ESP_ID.conf" 3
    cat > "$esp/loader/entries/luxos-$ESP_ID.conf" <<E
title   LuxOS
linux   /$dir/vmlinuz-$kernel
initrd  /$dir/initramfs-$kernel.img
options $CMDLINE
E
    others=$(other_systems_entries "$esp")
    ((others == 0)) || echo "   other systems in the boot menu: $others"
    secureboot_loader "$esp"
    systemctl enable systemd-boot-update.service
elif [[ $BOOTMODE == uefi ]]; then
    if ((${ESP_KEEP:-0})); then
        # Zachovany ESP v /boot (rucni rozdeleni): cizi zavadece a loader.conf se neprepisuji
        sdboot=/usr/lib/systemd/boot/efi/systemd-bootx64.efi
        install -Dm644 "$sdboot" /boot/EFI/systemd/systemd-bootx64.efi
        if ! compgen -G "/boot/[Ee][Ff][Ii]/[Bb][Oo][Oo][Tt]/[Bb][Oo][Oo][Tt][Xx]64.[Ee][Ff][Ii]" >/dev/null; then
            install -Dm644 "$sdboot" /boot/EFI/BOOT/BOOTX64.EFI
        fi
        mkdir -p /boot/loader/entries
        loader_conf /boot luxos.conf 3
    else
        bootctl install --esp-path=/boot
        mkdir -p /boot/loader/entries
        cat > /boot/loader/loader.conf <<L
default luxos.conf
timeout 0
console-mode max
editor no
L
    fi
    cat > /boot/loader/entries/luxos.conf <<E
title   LuxOS
linux   /vmlinuz-$kernel
initrd  /initramfs-$kernel.img
options $CMDLINE
E
    if ((${ESP_KEEP:-0})); then
        others=$(other_systems_entries /boot)
        ((others == 0)) || echo "   other systems in the boot menu: $others"
    fi
    if [[ -e /boot/initramfs-$kernel-fallback.img ]]; then
        cat > /boot/loader/entries/luxos-fallback.conf <<E
title   LuxOS (safe mode)
linux   /vmlinuz-$kernel
initrd  /initramfs-$kernel-fallback.img
options ${CMDLINE/quiet splash/}
E
    fi
    secureboot_loader /boot
    systemctl enable systemd-boot-update.service
else
    # Skryta nabidka bez cekani (jako systemd-boot timeout 0): drzet Shift nebo mackat Esc pri startu
    sed -i \
        -e 's/^GRUB_DISTRIBUTOR=.*/GRUB_DISTRIBUTOR="LuxOS"/' \
        -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=0/' \
        -e 's/^GRUB_TIMEOUT_STYLE=.*/GRUB_TIMEOUT_STYLE=hidden/' \
        -e "s|^GRUB_CMDLINE_LINUX_DEFAULT=.*|GRUB_CMDLINE_LINUX_DEFAULT=\"${CMDLINE//|/\\|}\"|" \
        /etc/default/grub
    grub-install --target=i386-pc "$DISK"
    grub-mkconfig -o /boot/grub/grub.cfg
fi

echo "--> Services"
mapfile -t svcs < <(grep -vE '^\s*(#|$)' /usr/lib/luxos/services)
for s in "${svcs[@]}" $HW_SERVICES; do
    # s luxos-greetd je display-manager.service uz greetd (zapnul ho balik); LightDM by alias prepsal
    if [[ $s == lightdm.service ]] && systemctl is-enabled -q luxos-greetd.service 2>/dev/null; then
        echo "   (skip $s: greetd)"; continue
    fi
    if systemctl cat "$s" &>/dev/null; then systemctl enable "$s"; else echo "   (skip $s)"; fi
done
systemctl set-default graphical.target

echo "--> Done"
