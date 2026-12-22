#!/bin/bash
# LuxOS - sestaveni baliku a ISO (bezi uvnitr Arch kontejneru, viz build.sh)
# Pouziti: container-build.sh [all|packages|apps|drivers|iso|iso-test|one BALIK...]
set -euo pipefail

ROOT=/luxos
OUT=$ROOT/out
REPO=$OUT/repo
SOURCES=$OUT/sources
BUILD=/tmp/luxos-build
WORK=/tmp/luxos-work
PROFILE=/tmp/luxos-profile
target=${1:-all}

# Repozitar [luxos]: system LuxOS, poradi = zavislosti vlastnich baliku prvni
# (lux-engine = jadro lux: libalpm a nastroje z pacmanu Arch Linuxu, bez prikazu pacman; potrebuji ho lux, pyalpm i base;
#  gdk-pixbuf2 = nahrada baliku z Archu bez glycinu, obrazky se dekoduji v procesu, luxos-pixbuf-svg = zavadec SVG,
#  cups = CUPS from Arch with the upstream fix for drivers that read several lines at once (until 2.4.22),
#  vte3 = VTE z Archu s obrazky SIXEL pro luxos-terminal,
#  xfwm4 = xfwm4 z Archu s okny LuxOS (umisteni, Alt+`, prechod ploch) - luxos-desktop ho vyzaduje,
#  adcli + realmd = overene kopie z AUR pro luxos-domain - pripojeni k domene Active Directory,
#  plank = Dock z Archu s opravami LuxOS - zamrzla animace, hlidac, pady Loggeru,
#  touchegg = gesta z Archu s opravami LuxOS - tahy a sevreni na dotykove obrazovce)
PACKAGES=(lux-engine wlroots0.20 luxcomp luxwm gdk-pixbuf2 luxos-pixbuf-svg libfprint cups xfce4-genmon-plugin rofi vte3 xfwm4 xfce4-notifyd xfce4-screensaver xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin plank touchegg luxos-keyring luxos-i18n blesh lsh luxos-themes luxos-branding luxos-shell luxos-terminal luxos-text luxos-tweaks luxos-drivers lux luxos-account luxos-sandbox luxos-safe luxos-store luxos-greeter luxdrop luxos-secureboot luxos-care luxos-guard luxos-backup luxos-firewall luxos-printing adcli realmd luxos-domain luxos-weather luxos-maps luxos-companion wvkbd luxos-desktop greetd luxos-greetd luxos-installer
          # Legacy ovladace NVIDIA z AUR (Maxwell/Pascal/Volta 580xx, Kepler 470xx) - jen online, ne v ISO
          nvidia-580xx-utils lib32-nvidia-580xx-utils nvidia-470xx-utils lib32-nvidia-470xx-utils)
# Baliky, ktere se nekopiruji do mistniho repozitare v ISO (velke, potrebuje je jen malo pocitacu;
# instalator je stahuje z online [luxos], viz install_online_drivers v luxos-install)
# Hlavicky jadra (linux-luxos-headers, ~90 MB) v ISO byt MUSI: luxos-hwdetect je pridava do prvni
# instalace pro ovladace DKMS (nvidia-open-dkms, broadcom-wl-dkms) a [luxos] je v live systemu jen
# mistni repozitar - bez nich instalace skoncila "target not found: linux-luxos-headers" (0.9.7-0.9.11).
ISO_ONLINE_ONLY=('*nvidia-[0-9]*xx*')
# Repozitar [luxos-apps]: aplikace s PKGBUILDem a proprietarni aplikace se znackou PROPRIETARY (LuxAI, Lux Code,
# LSL IDE: podepsany balik z repozitare LuxOS) - bez nich ISO skoncilo "target not found: luxai";
# adresare bez obojiho (luxos-vela: zdroje balicku .lux) ne
mapfile -t APPS < <(find "$ROOT/packages/apps" -mindepth 2 -maxdepth 2 -type f \( -name PKGBUILD -o -name PROPRIETARY \) \
    -printf '%h\n' 2>/dev/null | sed 's!.*/!!' | sort -u)
ARCH=x86_64

msg() { printf '\n\e[1;38;2;167;123;255m==> %s\e[0m\n' "$*"; }

# Podpisovy klic (build.sh pripoji /safe/$USER/luxos-signing nebo ~/.local/share/luxos/signing do /signing).
# Pracovni kopie GnuPG v tmpfs (build.sh: --tmpfs /run/luxos-gnupg), jinak v /tmp kontejneru.
GPGKEY=
GNUPG_TMP=${LUXOS_GNUPG_TMP:-/tmp/luxos-gnupg}
setup_signing() {
    [[ -d /signing ]] || { msg "No signing key - packages will be unsigned"; return; }
    export GNUPGHOME=$GNUPG_TMP
    rm -rf "$GNUPGHOME"
    cp -a /signing "$GNUPGHOME"
    chmod 700 "$GNUPGHOME"
    GPGKEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
    [[ -n $GPGKEY ]] || { echo "No secret key in /signing" >&2; exit 1; }
    msg "Signing with key $GPGKEY"
}

# TEST sestaveni (./build.sh iso-test, GitHub Actions target iso-test): baliky a ISO podepsane
# jednorazovym klicem vytvorenym v tomto behu (soukromy klic po skonceni kontejneru zanika).
# Upravene kopie luxos-keyring (klic LuxOS + testovaci klic) a luxos-branding (VARIANT="TEST build")
# vznikaji jen v /tmp - packages/ ani produkcni baliky se nemeni.
TEST_SRC=/tmp/luxos-test-src
setup_test_signing() {
    export GNUPGHOME=$GNUPG_TMP
    rm -rf "$GNUPGHOME"
    mkdir -m700 "$GNUPGHOME"
    gpg --batch --quiet --passphrase '' --quick-gen-key \
        "LuxOS TEST key - not for production (${LUXOS_TEST_SHA:-local}) <test@luxos.invalid>" ed25519 sign 30d
    GPGKEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
    [[ -n $GPGKEY ]] || { echo "Test key generation failed" >&2; exit 1; }
    msg "TEST build: signing with throwaway key $GPGKEY (expires in 30 days)"
    gpg --batch --armor --export "$GPGKEY" >"$OUT/luxos-test-key.asc"

    rm -rf "$TEST_SRC"
    mkdir -p "$TEST_SRC"
    # luxos-keyring: jeden blok ASCII armor s obema klici (lux pack overuje "gpg --dearmor" = jen prvni blok)
    local k=$TEST_SRC/luxos-keyring tmpg
    cp -r "$ROOT/packages/luxos-keyring" "$k"
    tmpg=$(mktemp -d)
    gpg --homedir "$tmpg" --batch --quiet --import "$ROOT/packages/luxos-keyring/files/luxos.gpg" "$OUT/luxos-test-key.asc"
    gpg --homedir "$tmpg" --batch --armor --export >"$k/files/luxos.gpg"
    rm -rf "$tmpg"
    echo "$GPGKEY:4:" >>"$k/files/luxos-trusted"
    sed -i 's/^pkgdesc=.*/pkgdesc="LuxOS package signing keys (TEST build: also trusts the throwaway TEST key)"/' "$k/PKGBUILD"
    # luxos-branding: os-release s VARIANT (zive i nainstalovane systemy z tohoto ISO)
    local b=$TEST_SRC/luxos-branding
    cp -r "$ROOT/packages/luxos-branding" "$b"
    sed -i "/^BUILD_ID=@BUILD@\$/a VARIANT=\"TEST build\"\nVARIANT_ID=test" "$b/files/apply-branding"
    grep -q '^VARIANT="TEST build"$' "$b/files/apply-branding" || { echo "os-release VARIANT not added" >&2; exit 1; }
    # Secure Boot: jednorazovy TESTOVACI klic (zanika s kontejnerem), certifikat do kopie luxos-secureboot
    # a vedle ISO (out/luxos-test-secureboot.cer - MokManager "Enroll key from disk")
    rm -rf /tmp/luxos-test-sb
    bash "$ROOT/scripts/sb-sign.sh" test-key /tmp/luxos-test-sb >/dev/null
    export LUXOS_SB_DIR=/tmp/luxos-test-sb
    local s=$TEST_SRC/luxos-secureboot
    cp -r "$ROOT/packages/luxos-secureboot" "$s"
    cp /tmp/luxos-test-sb/luxos-secureboot.crt "$s/files/luxos-secureboot.pem"
    cp /tmp/luxos-test-sb/luxos-secureboot.cer "$OUT/luxos-test-secureboot.cer"
    msg "TEST build: Secure Boot signing with a throwaway key (out/luxos-test-secureboot.cer)"
}

# Klic Secure Boot (build.sh pripoji /safe/$USER/luxos-signing-sb nebo ~/.local/share/luxos/signing-sb
# do /sb-signing; TEST sestaveni ma vlastni jednorazovy klic). Bez klice zustane jadro a systemd-boot
# nepodepsane - publish-repo.sh takove baliky odmitne zverejnit.
setup_sb_signing() {
    [[ -n ${LUXOS_TEST:-} ]] && return 0
    if [[ -f /sb-signing/luxos-secureboot.key ]]; then
        export LUXOS_SB_DIR=/sb-signing
        msg "Secure Boot: signing the kernel and systemd-boot ($(openssl x509 -in /sb-signing/luxos-secureboot.crt -noout -subject))"
    else
        msg "WARNING: no Secure Boot key - kernel and systemd-boot stay unsigned (scripts/sb-sign.sh init)"
    fi
}

sb_sign_packages() {  # sb_sign_packages ADRESAR_BALIKU - jadro a systemd-boot klicem LuxOS (pred podpisem GPG)
    [[ -n ${LUXOS_SB_DIR:-} ]] || return 0
    local -a pkgs=()
    shopt -s nullglob
    pkgs=("$1"/linux-luxos-[0-9]*.pkg.tar.zst "$1"/luxos-secureboot-[0-9]*.pkg.tar.zst)
    shopt -u nullglob
    ((${#pkgs[@]})) || return 0
    msg "Secure Boot: signing EFI binaries in ${pkgs[*]##*/}"
    bash "$ROOT/scripts/sb-sign.sh" package "${pkgs[@]}"
    LUXOS_SB_CERT=$LUXOS_SB_DIR/luxos-secureboot.crt bash "$ROOT/scripts/sb-sign.sh" verify "${pkgs[@]}"
}

pkg_src() {  # pkg_src NAZEV|apps/NAZEV -> adresar se zdroji (v TEST sestaveni pripadne upravena kopie),
              # prazdne = proprietarni soucast bez zdroju (soubor PROPRIETARY, viz use_prebuilt)
    if [[ -n ${LUXOS_TEST:-} && -d $TEST_SRC/$1 ]]; then echo "$TEST_SRC/$1"
    elif [[ -f $ROOT/packages/$1/PKGBUILD ]]; then echo "$ROOT/packages/$1"
    elif [[ -n $PRIVATE && -f $PRIVATE/packages/$1/PKGBUILD ]]; then echo "$PRIVATE/packages/$1"
    elif [[ ! -f $ROOT/packages/$1/PROPRIETARY ]]; then echo "$ROOT/packages/$1"   # chybu ohlasi build_one
    fi
}

# Proprietarni soucasti LuxOS (LuxAI, Lux Code, LSL IDE, luxos-domain): ve verejnem repozitari je misto
# zdroju jen README.md a PROPRIETARY (repo=..., pkgnames=...). Zdroje jsou v soukromem repozitari
# luxos-private: build.sh ho pripoji do /luxos-private (LUXOS_PRIVATE_DIR=cesta), pak se stavi jako ostatni
# baliky. Bez nej se vezme podepsany balik ze zverejneneho repozitare LuxOS (podpis overi
# scripts/fetch-published-repo.sh klicem z packages/luxos-keyring) - verejne CI zdroje nikdy nepotrebuje.
PRIVATE=${LUXOS_PRIVATE:-}
published_url() {
    if [[ -n ${LUXOS_REPO_URL:-} ]]; then echo "$LUXOS_REPO_URL"
    elif [[ ${LUXOS_CHANNEL:-stable} == staging ]]; then echo https://luxos.lux-ai.cz/staging
    elif [[ ${LUXOS_CHANNEL:-stable} == development ]]; then echo https://luxos.lux-ai.cz/development
    else echo https://luxos.lux-ai.cz/repo; fi
}
use_prebuilt() {  # use_prebuilt NAZEV|apps/NAZEV CIL_PKGDEST
    local marker=$ROOT/packages/$1/PROPRIETARY dest=$2 repo names
    [[ -f $marker ]] || { echo "packages/$1: no PKGBUILD and no PROPRIETARY marker" >&2; exit 1; }
    repo=$(sed -n 's/^repo=//p' "$marker")
    names=$(sed -n 's/^pkgnames=//p' "$marker")
    [[ $repo == @(luxos|luxos-apps) && -n $names ]] || { echo "Bad marker $marker" >&2; exit 1; }
    msg "Proprietary package(s) $names: signed binary from the LuxOS repository ($(published_url))"
    rm -rf "$BUILD/prebuilt"
    LUXOS_FETCH_OUT=$BUILD/prebuilt LUXOS_FETCH_REPOS=$repo LUXOS_FETCH_ONLY=$names \
        bash "$ROOT/scripts/fetch-published-repo.sh" "$(published_url)" >/dev/null
    install -m644 "$BUILD/prebuilt/$repo/$ARCH"/*.pkg.tar.zst "$dest/"
    rm -rf "$BUILD/prebuilt"
}
build_or_fetch() {  # build_or_fetch NAZEV|apps/NAZEV CIL_PKGDEST
    local src
    src=$(pkg_src "$1")
    if [[ -n $src ]]; then build_one "$src" "$2"; else use_prebuilt "$1" "$2"; fi
}

build_one() {  # build_one ADRESAR_BALIKU CIL_PKGDEST
    local src=$1 dest=$2 p=${1##*/}
    msg "Building package $p"
    rm -rf "${BUILD:?}/$p"
    cp -r "$src" "$BUILD/$p"
    # testy v check() nekterych baliku ctou zdroje sousednich baliku (../luxos-i18n/files,
    # ../luxos-desktop/files/lsl): odkaz jen pro cteni, do balicku se nedostane
    local sib
    for sib in luxos-i18n luxos-desktop; do
        [[ $sib != "$p" && ! -e $BUILD/$sib && -d $ROOT/packages/$sib ]] && ln -s "$ROOT/packages/$sib" "$BUILD/$sib"
    done
    # mezipameti Pythonu z testu (py_compile, import skriptu) do balicku nepatri - a "install -t dir/*" na nich selze
    find "$BUILD/$p" -name __pycache__ -type d -prune -exec rm -rf {} +
    chown -R builder: "$BUILD/$p"
    # makepkg bezi s --nodeps (zavislosti na vlastnich balicich), makedepends a checkdepends instalujeme zvlast.
    # Zavislost z vlastniho repozitare (napr. lsl z [luxos-apps] pro luxos-desktop) neni v repozitarich
    # Archu: nainstaluje se balik sestaveny drive v tomto behu (aplikace se stavi pred [luxos]).
    (set +u; depends=(); makedepends=(); checkdepends=(); source "$BUILD/$p/PKGBUILD"
     sync=(); local_pkgs=()
     # depends z repozitaru Archu taky: baliky prevzate z Archu (libfprint, gdk-pixbuf2) proti nim linkuji.
     # pacman -Sp (ne -Si) najde i poskytovane nazvy jako libvulkan.so (wlroots0.20)
     # (balik sestaveny drive v tomto behu se ze zverejneneho repozitare nestahuje - starsi verze by ho nahradila)
     for d in "${depends[@]}"; do
         f=("$BUILD"/pkgs/*/"${d%%[<>=]*}"-[0-9]*.pkg.tar.zst)
         if [[ -e ${f[0]} ]]; then local_pkgs+=("${f[0]}"); continue; fi
         pacman -Sp "${d%%[<>=]*}" &>/dev/null && sync+=("$d")
     done
     for d in "${makedepends[@]}" "${checkdepends[@]}"; do
         n=${d%%[<>=]*}
         # balik sestaveny drive v tomto behu ma prednost (napr. novejsi lsl, nez je ve zverejnenem repozitari)
         f=("$BUILD"/pkgs/*/"$n"-[0-9]*.pkg.tar.zst)
         if [[ -e ${f[0]} ]]; then local_pkgs+=("${f[0]}"); continue; fi
         if pacman -Sp "$n" &>/dev/null; then sync+=("$d"); else echo "WARNING: build dependency $d of $p not found" >&2; fi
     done
     # Jedna nedostupna verze (napr. novejsi balik LuxOS jeste ve staging) nesmi shodit instalaci
     # ostatnich zavislosti: pri chybe po jedne, verzi pripadne bez omezeni verze
     if ((${#sync[@]})) && ! pacman -S --needed --noconfirm "${sync[@]}" >/dev/null 2>&1; then
         for d in "${sync[@]}"; do
             pacman -S --needed --noconfirm "$d" >/dev/null 2>&1 \
                 || pacman -S --needed --noconfirm "${d%%[<>=]*}" >/dev/null 2>&1 \
                 || echo "WARNING: could not install build dependency $d of $p" >&2
         done
     fi
     # a package in both depends and makedepends only once, pacman refuses duplicates
     mapfile -t local_pkgs < <(printf '%s\n' "${local_pkgs[@]}" | grep . | sort -u)
     ((${#local_pkgs[@]})) && { pacman -U --needed --noconfirm "${local_pkgs[@]}" >/dev/null || true; }
     true)   # bez zavislosti by posledni (( )) vratilo 1 a set -e ukoncil sestaveni
    # Podepsane zdroje (source=...?signed, validpgpkeys): verejne klice z keys/pgp jako v Arch devtools
    if compgen -G "$BUILD/$p/keys/pgp/*.asc" >/dev/null; then
        sudo -u builder env -u GNUPGHOME gpg --batch --quiet --import "$BUILD/$p"/keys/pgp/*.asc
    fi
    (cd "$BUILD/$p" && sudo -u builder env -u GNUPGHOME SRCDEST="$SOURCES" PKGDEST="$dest" \
        makepkg --force --nodeps --noconfirm --cleanbuild)
}

make_repo() {  # make_repo NAZEV ADRESAR_S_BALIKY
    local name=$1 pkgs=$2 dir=$REPO/$1/$ARCH f
    rm -rf "$dir"
    mkdir -p "$dir"
    shopt -s nullglob
    local files=("$pkgs"/*.pkg.tar.zst)
    shopt -u nullglob
    if ((${#files[@]})); then
        install -m644 "${files[@]}" "$dir/"
        if [[ -n $GPGKEY ]]; then
            for f in "$dir"/*.pkg.tar.zst; do
                gpg --batch --yes --detach-sign --no-armor -u "$GPGKEY" "$f"
            done
            repo-add -q -n -s -k "$GPGKEY" "$dir/$name.db.tar.gz" "$dir"/*.pkg.tar.zst
        else
            repo-add -q -n "$dir/$name.db.tar.gz" "$dir"/*.pkg.tar.zst
        fi
    else
        # Prazdny repozitar (zatim bez aplikaci) - pacman ho musi umet synchronizovat
        for f in db files; do
            bsdtar -czf "$dir/$name.$f.tar.gz" -T /dev/null
            ln -sf "$name.$f.tar.gz" "$dir/$name.$f"
            [[ -n $GPGKEY ]] && gpg --batch --yes --detach-sign --no-armor -u "$GPGKEY" "$dir/$name.$f.tar.gz" \
                && ln -sf "$name.$f.tar.gz.sig" "$dir/$name.$f.sig"
        done
    fi
    # Ikony aplikaci pro Obchod LuxOS (aplikace jeste neni nainstalovana): icons/<balik>.png|svg
    local pkgname icon
    mkdir -p "$dir/icons"
    for f in "${files[@]}"; do
        pkgname=$(tar --zstd -xOf "$f" .PKGINFO | awk -F' = ' '$1 == "pkgname" {print $2}' | head -1)
        icon=$(tar --zstd -tf "$f" | grep -E "^usr/share/icons/hicolor/(scalable|512x512|256x256|128x128)/apps/$pkgname\.(svg|png)$" |
               sort | head -1 || true)
        [[ -n $icon ]] && tar --zstd -xOf "$f" "$icon" >"$dir/icons/$pkgname.${icon##*.}"
    done
    msg "Repository [$name]: ${#files[@]} packages in out/repo/$name/$ARCH"
}

# Balicky ve vlastnim formatu LuxOS (.lux): kazdy adresar v lux-packages s lux.json.
# Vystup out/repo/lux: balicky, podpisy, ikony a podepsany index.json pro lux a Obchod.
make_lux_repo() {
    local dir=$REPO/lux d f name icon
    rm -rf "$dir"
    mkdir -p "$dir"
    for d in "$ROOT"/lux-packages/*/; do
        [[ -f $d/lux.json ]] || continue
        msg "Packing ${d%/}"
        if [[ -f $d/prepare.sh ]]; then
            if ! command -v npm >/dev/null || ! command -v rsvg-convert >/dev/null; then
                pacman -S --needed --noconfirm npm librsvg
            fi
            (
                stage=$(mktemp -d "$BUILD/.lux-package.XXXXXX")
                trap 'rm -rf -- "$stage"' EXIT
                chown builder: "$stage"
                sudo -H -u builder bash "$d/prepare.sh" "$stage"
                bash "$ROOT/packages/lux/lux" pack "$stage" "$dir" >/dev/null
            )
        else
            bash "$ROOT/packages/lux/lux" pack "${d%/}" "$dir" >/dev/null
        fi
        # ikona pro Obchod: SVG, jinak nejvetsi PNG ze share/icons
        name=$(jq -r .name "$d/lux.json")
        # (bez "| head": s pipefail by chybejici share/icons nebo SIGPIPE ukoncily cele sestaveni)
        icon=$(find "$d/share/icons" -name '*.svg' -print -quit 2>/dev/null || true)
        [[ -z $icon ]] && icon=$( { find "$d/share/icons" -name '*.png' 2>/dev/null || true; } | sort -V | tail -1)
        [[ -n $icon ]] && cp "$icon" "$dir/$name.icon.${icon##*.}"
    done
    python3 - "$dir" <<'PY'
import hashlib, json, os, subprocess, sys, time
d = sys.argv[1]
pkgs = []
for f in sorted(os.listdir(d)):
    if not f.endswith(".lux"):
        continue
    meta = json.loads(subprocess.run(["tar", "--zstd", "-xOf", os.path.join(d, f), "lux.json"],
                                     capture_output=True, check=True).stdout)
    data = open(os.path.join(d, f), "rb").read()
    entry = {k: meta.get(k) for k in ("name", "title", "version", "release", "arch", "summary", "description", "depends",
                                      "license", "url", "categories") if meta.get(k) is not None}
    entry.update(file=f, size=len(data), sha256=hashlib.sha256(data).hexdigest())
    for ext in ("svg", "png"):
        if os.path.exists(os.path.join(d, f"{meta['name']}.icon.{ext}")):
            entry["icon"] = f"{meta['name']}.icon.{ext}"
    pkgs.append(entry)
# generated: lux odmitne starsi podepsany index, nez uz ma (podvrzena stara kopie)
json.dump({"format": 1, "generated": int(time.time()), "packages": pkgs}, open(os.path.join(d, "index.json"), "w"),
          indent=1, ensure_ascii=False)
PY
    if [[ -n $GPGKEY ]]; then
        for f in "$dir"/*.lux "$dir/index.json"; do
            [[ -e $f ]] && gpg --batch --yes --detach-sign --no-armor -u "$GPGKEY" "$f"
        done
    fi
    msg "Repository [lux]: $(find "$dir" -name '*.lux' | wc -l) packages in out/repo/lux"
}

# lux-engine musi drzet krok s pacmanem Arch Linuxu: pyalpm a dalsi baliky z Archu se sestavuji
# proti jeho libalpm.so. Kontejner je po -Syu aktualni Arch, takze jeho [core]/pacman je Arch.
check_pacman_version() {
    local arch ours
    arch=$(LC_ALL=C pacman -Si core/pacman 2>/dev/null | awk -F': ' '/^Version/ {print $2; exit}')
    ours=$(set +u; source "$ROOT/packages/lux-engine/PKGBUILD"; echo "$pkgver-$pkgrel")
    [[ -n $arch ]] || { msg "WARNING: cannot read the Arch Linux pacman version"; return 0; }
    if (($(vercmp "$arch" "$ours") > 0)); then
        msg "WARNING: Arch Linux has pacman $arch, lux-engine is $ours"
        printf '    Update packages/lux-engine/PKGBUILD from the Arch tag (see its header) before publishing.\n' >&2
    fi
}

build_packages() {
    msg "Updating build container"
    pacman -Syu --noconfirm --needed >/dev/null
    check_pacman_version

    if [[ -n ${LUXOS_TEST:-} ]]; then setup_test_signing; else setup_signing; fi
    setup_sb_signing
    rm -rf "$BUILD"
    mkdir -p "$SOURCES" "$BUILD/pkgs/luxos" "$BUILD/pkgs/luxos-apps"
    chown -R builder: "$SOURCES" "$BUILD"
    rm -rf "$REPO"
    mkdir -p "$REPO"

    local p
    for p in "${APPS[@]}"; do
        build_or_fetch "apps/$p" "$BUILD/pkgs/luxos-apps"
    done
    for p in "${PACKAGES[@]}"; do
        build_or_fetch "$p" "$BUILD/pkgs/luxos"
    done
    chown -R root: "$SOURCES"
    # Jadro LuxOS se stavi na GitHub Actions (luxopes/luxos-kernel); build.sh ho stahne a overi
    # (scripts/fetch-kernel.sh: SHA256SUMS + attestace puvodu) do out/kernel, tady se jen podepise.
    compgen -G "$OUT/kernel/linux-luxos-[0-9]*.pkg.tar.zst" >/dev/null ||
        { echo "Missing out/kernel/linux-luxos-*.pkg.tar.zst (scripts/fetch-kernel.sh)" >&2; exit 1; }
    install -m644 "$OUT"/kernel/linux-luxos-*.pkg.tar.zst "$BUILD/pkgs/luxos/"
    sb_sign_packages "$BUILD/pkgs/luxos"

    make_repo luxos "$BUILD/pkgs/luxos"
    make_repo luxos-apps "$BUILD/pkgs/luxos-apps"
    make_lux_repo
    # Katalog aplikaci LuxOS pro Obchod (out/repo/apps.json; v ISO /opt/luxos-repo/apps.json),
    # pri zverejneni ho scripts/publish-repo.sh vytvori znovu ze zverejnovanych baliku
    python3 "$ROOT/packages/luxos-store/files/luxos_app_catalog.py" generate "$REPO"
}

# Jen repozitar [luxos-apps] (packages/apps/*): [luxos] v out/repo zustava, jak je
build_apps() {
    msg "Updating build container"
    pacman -Syu --noconfirm --needed >/dev/null

    setup_signing
    rm -rf "$BUILD"
    mkdir -p "$SOURCES" "$BUILD/pkgs/luxos-apps" "$REPO"
    chown -R builder: "$SOURCES" "$BUILD"

    local p
    for p in "${APPS[@]}"; do
        build_or_fetch "apps/$p" "$BUILD/pkgs/luxos-apps"
    done
    chown -R root: "$SOURCES"

    make_repo luxos-apps "$BUILD/pkgs/luxos-apps"
    python3 "$ROOT/packages/luxos-store/files/luxos_app_catalog.py" generate "$REPO"
}

# Repozitar [luxos-drivers]: overene ovladace tiskaren a skeneru z AUR (drivers/luxdrv.py verify).
# Stavi se jen zapichnuty commit z drivers/state/manifest.json (z mistniho zrcadla out/drivers/aur.git),
# zdroje jsou uz stazene a overene (out/drivers/src) a makepkg bezi BEZ SITE. Hotove baliky zustavaji v out/drivers-repo (build_packages
# maze out/repo), znovu se stavi jen balik, jehoz overeny commit se zmenil.
drv_pkgfiles() {  # drv_pkgfiles ADRESAR NAZEV -> soubory presne tohoto baliku (ne "nazev-dalsi")
    local f rest
    for f in "$1/$2"-*.pkg.tar.zst; do
        [[ -e $f ]] || continue
        rest=${f##*/}; rest=${rest#"$2"-}
        [[ $rest =~ ^[^-]+-[^-]+-[^-]+\.pkg\.tar\.zst$ ]] && echo "$f"
    done
    return 0
}

# Kod z AUR (cteni PKGBUILD, makepkg) bezi jako builder bez site a bez moznosti ziskat prava roota:
# no_new_privs vypne setuid (sudo builderu z Containerfile tu nefunguje) - kontejner ma --privileged,
# /luxos pro zapis a klic repozitare (/signing, kopie v GNUPGHOME). Prostredi prazdne (bez GNUPGHOME).
drv_sandbox() {
    unshare -n setpriv --no-new-privs --reuid=builder --regid=builder --init-groups -- \
        env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/bin HOME=/home/builder USER=builder LOGNAME=builder "$@"
}

build_drivers() {
    local DREPO=$OUT/drivers-repo manifest=$ROOT/drivers/state/manifest.json
    [[ -f $manifest ]] || { echo "No drivers/state/manifest.json (drivers/luxdrv.py verify)" >&2; exit 1; }
    # 32bitove knihovny (lib32-*) potrebuji nektere starsi ovladace - jen v kontejneru
    grep -q '^\[multilib\]' /etc/pacman.conf || printf '\n[multilib]\nInclude = /etc/pacman.d/mirrorlist\n' >>/etc/pacman.conf
    msg "Updating build container"
    pacman -Syu --noconfirm --needed >/dev/null
    setup_signing
    mkdir -p "$DREPO/pkgs" "$DREPO/built" "$OUT/drivers/src" "$BUILD"
    # zdroje jen ke cteni (makepkg je nestahuje - bez site); vlastnika v out/ nemenit
    chown -R builder: "$BUILD"
    # Stary C kod vyrobcu: GCC 14+ dela z techto varovani chyby (implicitni deklarace, int, ukazatele),
    # C23 (vychozi od GCC 15) zase meni bool/prototypy - pro ovladace standard C17 jako driv.
    # Jen pro sestaveni ovladacu (~builder/.makepkg.conf), baliky [luxos] se stavi beze zmeny.
    # Nektere Makefile vyrobcu CFLAGS ignoruji - proto i v CC (-fpermissive = tyto chyby jen jako varovani);
    # PKGBUILD s vlastnim CC (gcc -m32) dostane aspon CFLAGS.
    cat >/home/builder/.makepkg.conf <<'EOF'
CFLAGS+=" -std=gnu17 -Wno-error=implicit-function-declaration -Wno-error=implicit-int -Wno-error=incompatible-pointer-types -Wno-error=int-conversion"
export CC="gcc -std=gnu17 -fpermissive"
EOF
    # Prava v balicich ovladacu: setuid/setgid a zapis pro vsechny odebere krok tidy makepkg (jen pro ovladace:
    # kopie /usr/share/makepkg + drivers/makepkg-tidy-luxos-perms.sh), hotovy balik pak zkontroluje luxdrv.py perms
    local mklib=$BUILD/makepkg-luxdrv
    rm -rf "$mklib"
    cp -a /usr/share/makepkg "$mklib"
    install -m644 "$ROOT/drivers/makepkg-tidy-luxos-perms.sh" "$mklib/tidy/95-luxos-perms.sh"
    python3 "$ROOT/drivers/luxdrv.py" perms-allow-tsv "$BUILD/perms-allow.tsv" ||
        { echo "drivers/perms-allow.json is invalid" >&2; exit 1; }
    chmod -R a+rX "$mklib" "$BUILD/perms-allow.tsv"
    # klic sestaveni (commit + zaplaty LuxOS + verze pravidel prav): zmena = balik se sestavi znovu
    local -A bkey=()
    local kb kv
    while IFS=$'\t' read -r kb kv; do bkey[$kb]=$kv; done < <(python3 "$ROOT/drivers/luxdrv.py" build-keys)
    local base commit dir n=0 failed=() rest progress f line
    rm -f "$BUILD"/drvmiss-*
    mapfile -t rest < <(jq -r 'to_entries[] | "\(.key) \(.value.commit)"' "$manifest" | sort)
    # jen vybrane (./build.sh drivers BALIK...) i s overenymi baliky, na kterych zavisi; jinak vsechny overene
    if (($#)); then
        local want sel=()
        want=" $(python3 "$ROOT/drivers/luxdrv.py" closure "$@" | tr '\n' ' ') "
        for line in "${rest[@]}"; do [[ $want == *" ${line%% *} "* ]] && sel+=("$line"); done
        rest=("${sel[@]}")
    fi
    # zapichnute commity z AUR a zdroje, ktere tu jeste nejsou (napr. GitHub Actions); kazdy zdroj
    # musi mit sha256 z manifestu - co nesedi, se zahodi a balik pak skonci s "verified source missing"
    msg "Fetching verified AUR commits and sources"
    python3 "$ROOT/drivers/luxdrv.py" fetch "${rest[@]%% *}" || msg "Fetch failed - building what is here"
    # zavislosti: kdo co poskytuje mezi uz sestavenymi ovladaci (nazev i provides)
    drv_provider() {  # drv_provider NAZEV -> soubor baliku
        local f
        f=$(drv_pkgfiles "$DREPO/pkgs" "$1" | head -1)
        [[ -n $f ]] && { echo "$f"; return; }
        for f in "$DREPO"/pkgs/*.pkg.tar.zst; do
            [[ -e $f ]] || continue
            tar --zstd -xOf "$f" .PKGINFO | awk -F' = ' -v n="$1" '$1 == "provides" { sub(/[<>=].*/, "", $2)
                if ($2 == n) found = 1 } END { exit !found }' && { echo "$f"; return; }
        done
        return 0
    }
    drv_install() {  # drv_install NAZEV - sestaveny ovladac/knihovnu i s jejimi zavislostmi z [luxos-drivers]
        local f d
        f=$(drv_provider "$1")
        [[ -n $f ]] || return 1
        while read -r d; do
            [[ -n $d ]] || continue
            pacman -T "$d" &>/dev/null && continue
            pacman -S --needed --noconfirm "$d" &>/dev/null && continue
            drv_install "$d" || return 1
        done < <(tar --zstd -xOf "$f" .PKGINFO | awk -F' = ' '$1 == "depend" { sub(/[<>=].*/, "", $2); print $2 }')
        pacman -U --needed --noscriptlet --noconfirm --ask 4 "$f" &>/dev/null
    }
    # ovladace, ktere uz nejsou overene (odebrane z manifestu), z repozitare pryc
    for f in "$DREPO"/built/*; do
        base=${f##*/}
        [[ -e $f && $base != luxos-drivers-index ]] || continue
        jq -e --arg b "$base" 'has($b)' "$manifest" >/dev/null && continue
        msg "Removing driver $base (no longer verified)"
        tail -n +2 "$f" | while read -r nm; do drv_pkgfiles "$DREPO/pkgs" "$nm" | xargs -r rm -f; done
        rm -f "$f"
    done
    while ((${#rest[@]})); do
        progress=0
        local next=()
        for line in "${rest[@]}"; do
            read -r base commit <<<"$line"
            # balik se stejnym jmenem jako v Archu by ho v systemu nahradil - takovy se nestavi (a pryc)
            local clash=
            while read -r nm; do
                pacman -Si "$nm" &>/dev/null && { clash=$nm; break; }
            done < <(jq -r --arg b "$base" '.[$b].pkgnames[]' "$manifest")
            if [[ -n $clash ]]; then
                if [[ -f $DREPO/built/$base ]]; then
                    tail -n +2 "$DREPO/built/$base" | while read -r nm; do drv_pkgfiles "$DREPO/pkgs" "$nm" | xargs -r rm -f; done
                    rm -f "$DREPO/built/$base"
                fi
                failed+=("$base (package $clash already exists in Arch Linux)"); continue
            fi
            [[ $(head -1 "$DREPO/built/$base" 2>/dev/null) == "${bkey[$base]}" ]] && continue
            dir=$BUILD/drv/$base
            rm -rf "$dir"
            # soubory presne overeneho commitu z mistniho zrcadla AUR (drivers/luxdrv.py verify)
            mkdir -p "$dir"
            git -c safe.directory='*' --git-dir="$OUT/drivers/aur.git" archive "$commit" | tar -x -C "$dir" ||
                { failed+=("$base (commit $commit not in out/drivers/aur.git)"); continue; }
            # zaplaty LuxOS (drivers/patches/BALIK) - presne ty, ktere prosly overenim (sha256 v manifestu)
            local pf ph patchok=1
            while IFS=$'\t' read -r pf ph; do
                [[ -n $pf ]] || continue
                if [[ $(sha256sum <"$ROOT/drivers/patches/$base/$pf" 2>/dev/null | cut -d' ' -f1) != "$ph" ]] ||
                        ! patch -p1 -N -s --no-backup-if-mismatch -r - -d "$dir" -i "$ROOT/drivers/patches/$base/$pf" >/dev/null; then
                    patchok=0; break
                fi
            done < <(jq -r --arg b "$base" '.[$b].patches // {} | to_entries[] | "\(.key)\t\(.value)"' "$manifest")
            ((patchok)) || { failed+=("$base (LuxOS patch $pf differs from the verified one or does not apply)"); continue; }
            chown -R builder: "$dir"
            # zavislosti: z Archu (i virtualni - provides), nebo jiny overeny ovladac (musi byt sestaveny driv)
            local missing=0 nm why=
            # (PKGBUILD cte uzivatel builder bez site a bez sudo, ne root)
            # shellcheck disable=SC2016  # promenne rozvine az bash uzivatele builder
            (cd "$dir" && drv_sandbox bash -c 'set +u; depends=(); makedepends=(); CARCH=x86_64
                depends_x86_64=(); makedepends_x86_64=()
                source ./PKGBUILD >/dev/null 2>&1
                for d in "${depends[@]}" "${makedepends[@]}" "${depends_x86_64[@]}" "${makedepends_x86_64[@]}"; do
                    echo "${d%%[<>=]*}"; done') >"$dir/.deps"
            # ovladace vedle sebe casto nejdou (stejne soubory bez conflicts=) - drive nainstalovane
            # ovladace (cizi baliky, ne z Archu) pryc, kazdy balik dostane jen sve zavislosti
            # (--noscriptlet: skripty .install ovladacu z AUR v kontejneru s klicem nespoustet)
            pacman -Qqm | xargs -r pacman -Rdd --noscriptlet --noconfirm &>/dev/null || true
            while read -r nm; do
                [[ -n $nm ]] || continue
                pacman -T "$nm" &>/dev/null && continue
                pacman -S --needed --noconfirm "$nm" &>/dev/null && continue
                f=$(drv_provider "$nm")
                if [[ -n $f ]]; then drv_install "$nm" || { missing=1; why+=" $nm(install)"; }
                else missing=1; why+=" $nm"; fi
            done <"$dir/.deps"
            if ((missing)); then next+=("$line"); echo "$why" >"$BUILD/drvmiss-$base"; continue; fi

            msg "Building driver $base ($commit)"
            # SRCDEST (makepkg ho chce zapisovatelny): odkazy na overene zdroje out/drivers/src/SHA256/NAZEV
            rm -rf "$BUILD/drvsrc"; mkdir -p "$BUILD/drvsrc" "$BUILD/drvout"
            local srcok=1 sf sh
            # (tabulator: nazvy zdroju muzou obsahovat mezery, napr. "Kyocera ECOSYS P5021cdw.PPD")
            while IFS=$'\t' read -r sf sh; do
                [[ -f $dir/$sf ]] && continue      # soubor primo v AUR (zaplata) - je v overenem commitu
                [[ -f $OUT/drivers/src/$sh/$sf ]] || { srcok=0; break; }
                cp "$OUT/drivers/src/$sh/$sf" "$BUILD/drvsrc/$sf"   # kopie: prepare() smi menit prava zdroju
            done < <(jq -r --arg b "$base" '.[$b].sources | to_entries[] | "\(.key)\t\(.value)"' "$manifest")
            ((srcok)) || { failed+=("$base (verified source $sf missing - run drivers/luxdrv.py verify)"); continue; }
            chown -R builder: "$BUILD/drvsrc" "$BUILD/drvout"
            if (cd "$dir" && drv_sandbox SRCDEST="$BUILD/drvsrc" \
                    PKGDEST="$BUILD/drvout" MAKEPKG_LIBRARY="$mklib" LUXDRV_PERMS_ALLOW_TSV="$BUILD/perms-allow.tsv" \
                    makepkg --force --nodeps --noconfirm --cleanbuild >"$dir/.log" 2>&1) &&
                    rm -f "$BUILD"/drvout/*-debug-*.pkg.tar.zst &&
                    # zbyl setuid/setgid nebo zapis pro vsechny (i v .INSTALL) bez vyjimky -> nezverejnit
                    { python3 "$ROOT/drivers/luxdrv.py" perms "$BUILD"/drvout/*.pkg.tar.zst >"$dir/.perms" 2>&1 ||
                      { echo "LUXOS-PERMS" >>"$dir/.log"; false; }; }; then
                # stare verze baliku z tohoto pkgbase pryc, nove dovnitr (znacka: klic sestaveni + nazvy baliku)
                echo "${bkey[$base]}" >"$DREPO/built/$base.new"
                for f in "$BUILD"/drvout/*.pkg.tar.zst; do
                    nm=$(tar --zstd -xOf "$f" .PKGINFO | awk -F' = ' '$1=="pkgname"{print $2; exit}')
                    drv_pkgfiles "$DREPO/pkgs" "$nm" | xargs -r rm -f
                    echo "$nm" >>"$DREPO/built/$base.new"
                done
                mv "$BUILD"/drvout/*.pkg.tar.zst "$DREPO/pkgs/"
                mv "$DREPO/built/$base.new" "$DREPO/built/$base"
                n=$((n + 1)); progress=1
            elif grep -qx LUXOS-PERMS "$dir/.log"; then
                # starsi zverejnena verze muze mit stejny problem - pryc z repozitare, dokud se neopravi
                mkdir -p "$DREPO/logs"; cat "$dir/.log" "$dir/.perms" >"$DREPO/logs/$base.log"
                if [[ -f $DREPO/built/$base ]]; then
                    tail -n +2 "$DREPO/built/$base" | while read -r nm; do drv_pkgfiles "$DREPO/pkgs" "$nm" | xargs -r rm -f; done
                    rm -f "$DREPO/built/$base"
                fi
                failed+=("$base (forbidden permissions: $(grep -m1 -v '^perms:' "$dir/.perms"))")
            else
                mkdir -p "$DREPO/logs"; cp "$dir/.log" "$DREPO/logs/$base.log"
                { echo "--- zdroje (SRCDEST, src):"; ls -la "$BUILD/drvsrc" "$dir/src" 2>&1 | head -40; } >>"$DREPO/logs/$base.log"
                failed+=("$base (makepkg: $(grep -m1 -E 'error:|ERROR' "$dir/.log" || tail -1 "$dir/.log"))")
            fi
            rm -rf "$dir" "$BUILD/drvout"
        done
        rest=("${next[@]}")
        ((progress)) || { for line in "${rest[@]}"; do
            failed+=("${line%% *} (missing dependency:$(cat "$BUILD/drvmiss-${line%% *}" 2>/dev/null))"); done; break; }
    done
    # luxos-drivers-index: ktere zarizeni potrebuje ktery balik (luxos-printing, luxos-hwdetect)
    local idx=$BUILD/luxos-drivers-index sum
    rm -rf "$idx"; mkdir -p "$idx"
    python3 "$ROOT/drivers/luxdrv.py" index "$DREPO/pkgs" "$idx"
    sum=$(cat "$idx"/drivers-index.json "$idx"/drivers-usb.tsv | sha256sum | cut -d' ' -f1)
    if [[ $(cat "$DREPO/built/luxos-drivers-index" 2>/dev/null) != "$sum" ]] ||
            ! compgen -G "$DREPO/pkgs/luxos-drivers-index-[0-9]*.pkg.tar.zst" >/dev/null; then
        cat >"$idx/PKGBUILD" <<EOF
pkgname=luxos-drivers-index
pkgver=$(date -u +%Y%m%d.%H%M)
pkgrel=1
pkgdesc='LuxOS - which printer or scanner needs which verified driver from [luxos-drivers]'
arch=(any)
license=(MIT)
source=(drivers-index.json drivers-usb.tsv)
sha256sums=(SKIP SKIP)
package() {
    install -Dm644 -t "\$pkgdir/usr/share/luxos" drivers-index.json drivers-usb.tsv
}
EOF
        chown -R builder: "$idx"
        rm -f "$DREPO"/pkgs/luxos-drivers-index-[0-9]*.pkg.tar.zst
        (cd "$idx" && sudo -u builder env -u GNUPGHOME PKGDEST="$idx/out" makepkg --force --nodeps --noconfirm >/dev/null)
        mv "$idx"/out/*.pkg.tar.zst "$DREPO/pkgs/"
        echo "$sum" >"$DREPO/built/luxos-drivers-index"
    fi
    rm -f "$DREPO"/pkgs/*.sig
    REPO=$DREPO make_repo luxos-drivers "$DREPO/pkgs"
    rm -f /home/builder/.makepkg.conf
    printf '%s\n' "${failed[@]}" >"$DREPO/failed.txt"
    msg "Drivers: $n built, ${#failed[@]} failed (out/drivers-repo/failed.txt)"
}

build_iso() {
    [[ -f $REPO/luxos/$ARCH/luxos.db.tar.gz ]] || { echo "Build packages first" >&2; exit 1; }
    msg "Preparing archiso profile"
    cleanup_work
    rm -rf "$PROFILE"
    cp -a "$ROOT/archiso" "$PROFILE"
    # pacman.conf profilu = konfigurace mkarchiso na tomto hostiteli (ne live system)
    sed -i "s|@LUXOS_REPO@|$REPO|" "$PROFILE/pacman.conf"
    # ISO pojmenovane podle verze LuxOS (packages/luxos-branding/files/version): luxos-0.9.0-x86_64.iso,
    # testovaci sestaveni s PRERELEASE: luxos-1.1.0-x1-x86_64.iso
    local VERSION
    VERSION=$(. "$ROOT/packages/luxos-branding/files/version" && echo "$VERSION${PRERELEASE:+-$PRERELEASE}")
    # TEST sestaveni: luxos-0.9.0-TEST-abc1234-x86_64.iso
    [[ -n ${LUXOS_TEST:-} ]] && VERSION+="-TEST-${LUXOS_TEST_SHA:-local}"
    sed -i "s|^iso_version=.*|iso_version=\"$VERSION\"|" "$PROFILE/profiledef.sh"
    iso_channel "$PROFILE/airootfs/etc/lux/lux.conf"
    # Starsi sestaveni vlastnich baliku (stejna verze, jiny obsah) z cache pacmanu pryc
    local f
    for f in "$REPO"/*/"$ARCH"/*.pkg.tar.zst; do
        rm -f "/var/cache/pacman/pkg/${f##*/}" "/var/cache/pacman/pkg/${f##*/}.sig"
    done
    # Lokalni repozitar i v live systemu (instalator z nej instaluje baliky LuxOS)
    mkdir -p "$PROFILE/airootfs/opt/luxos-repo"
    cp -a "$REPO"/. "$PROFILE/airootfs/opt/luxos-repo/"
    iso_drop_online_only "$PROFILE/airootfs/opt/luxos-repo/luxos/$ARCH"
    rsvg-convert "$ROOT/packages/luxos-branding/files/syslinux/splash.svg" -o "$PROFILE/syslinux/splash.png"

    iso_secureboot "$PROFILE"
    msg "Building ISO (mkarchiso)"
    "$MKARCHISO" -v -w "$WORK" -o "$OUT" "$PROFILE"
    cleanup_work
    ls -lh "$OUT"/*.iso
}

# Secure Boot v ISO: kopie mkarchiso s doplnkem scripts/mkarchiso-secureboot.sh (shim, podepsany
# systemd-boot, MokManager, certifikat LuxOS na EFI oddilu). Repozitar bez luxos-secureboot (napr.
# zverejneny pred prvnim vydanim se Secure Boot) = ISO bez nej, jako driv.
MKARCHISO=mkarchiso
iso_secureboot() {  # iso_secureboot PROFIL
    # Doplnky do kopie mkarchiso pred posledni volani (_read_profile ... _build) - funkce mkarchiso uz
    # jsou definovane: vzdy scripts/mkarchiso-luxos.sh (bez ldconfig pri startu, popisek EFI LUXOS),
    # se Secure Boot navic mkarchiso-secureboot.sh
    local -a add=("$ROOT/scripts/mkarchiso-luxos.sh")
    # (bez grep -q: pri pipefail by predcasne ukonceny tar znamenal "neni v repozitari")
    if [[ $(tar -tzf "$REPO/luxos/$ARCH/luxos.db.tar.gz" | grep -c '^luxos-secureboot-[0-9]') == 0 ]]; then
        msg "WARNING: luxos-secureboot is not in [luxos] - ISO without Secure Boot support"
        sed -i '/^luxos-secureboot$/d' "$1/packages.x86_64"
    else
        add+=("$ROOT/scripts/mkarchiso-secureboot.sh")
    fi
    MKARCHISO=/tmp/mkarchiso-luxos
    local src
    src=$(command -v mkarchiso)
    awk -v add="${add[*]}" '
        /^_read_profile$/ && !done { n = split(add, a, " "); for (i = 1; i <= n; i++) print "source \"" a[i] "\""; done = 1 }
        { print }
        END { if (!done) exit 1 }' "$src" >"$MKARCHISO" || { echo "mkarchiso: cannot add the LuxOS steps" >&2; exit 1; }
    chmod 755 "$MKARCHISO"
}

# Kanal aktualizaci live systemu (LUXOS_CHANNEL=stable|staging|development, vychozi stable = soubor
# z repozitare). Testovaci ISO ze staging nebo vyvojove z development (GitHub Actions: channel): live system ma
# channel = "<kanal>" a instalator ho podle toho zapise i do nainstalovaneho systemu (luxos-install
# install_engine_config).
iso_channel() {  # iso_channel LUX.CONF_LIVE_SYSTEMU
    local channel=${LUXOS_CHANNEL:-stable}
    case $channel in
        stable) return 0 ;;
        staging|development) ;;
        *) echo "LUXOS_CHANNEL must be stable, staging or development, not '$channel'" >&2; exit 2 ;;
    esac
    sed -i "s/^channel = \"stable\"\$/channel = \"$channel\"/" "$1"
    grep -qx "channel = \"$channel\"" "$1" || { echo "Could not set channel $channel in $1" >&2; exit 1; }
    msg "ISO: update channel $channel (live and installed system)"
}

# Z kopie repozitaru [luxos] v ISO odebere baliky jen pro online instalaci (ISO_ONLINE_ONLY).
# Live system ma pro [luxos] SigLevel Optional: neplatny podpis databaze se smaze.
iso_drop_online_only() {  # iso_drop_online_only ADRESAR_REPOZITARE
    local dir=$1 f n pat
    local -a names=() files=()
    shopt -s nullglob
    for pat in "${ISO_ONLINE_ONLY[@]}"; do files+=("$dir"/$pat.pkg.tar.zst); done
    for f in "${files[@]}"; do
        n=$(tar --zstd -xOf "$f" .PKGINFO | awk -F' = ' '$1 == "pkgname" {print $2; exit}')
        [[ -n $n ]] && names+=("$n")
        rm -f "$f" "$f.sig" "$dir/icons/$n".*
    done
    shopt -u nullglob
    ((${#names[@]})) || return 0
    repo-remove -q "$dir/luxos.db.tar.gz" "${names[@]}"
    rm -f "$dir"/luxos.db.sig "$dir"/luxos.db.tar.gz.sig "$dir"/luxos.files.sig "$dir"/luxos.files.tar.gz.sig
    msg "ISO: left out of the local [luxos] repository (installed online): ${names[*]}"
}

# Jeden balik z packages/ (nebo packages/apps/) do out/single bez prestavby repozitare - na zkousku
# Zverejnene repozitare LuxOS jako zdroj zavislosti (rofi, lsl, lux-engine...) pro sestaveni
# jednoho baliku bez stavby celeho [luxos] (GitHub Actions: target one). Podpisy povinne,
# klic LuxOS z packages/luxos-keyring. LUXOS_PUBLISHED_REPO=0 vypne.
use_published_repos() {
    [[ ${LUXOS_PUBLISHED_REPO:-1} == 1 ]] || return 0
    grep -q '^\[luxos\]' /etc/pacman.conf && return 0
    local key=$ROOT/packages/luxos-keyring/files/luxos.gpg fpr
    pacman-key --init >/dev/null 2>&1 || true
    pacman-key --add "$key" >/dev/null
    fpr=$(gpg --show-keys --with-colons "$key" | awk -F: '/^fpr/{print $10; exit}')
    pacman-key --lsign-key "$fpr" >/dev/null
    # [luxos] pred [core]/[extra] jako v LuxOS (vlastni rofi, gdk-pixbuf2...)
    local conf
    conf=$(mktemp)
    awk -v url="${LUXOS_REPO_URL:-https://luxos.lux-ai.cz/repo}" '
        /^\[core\]/ && !done { printf "[luxos]\nSigLevel = Required\nServer = %s/$repo/$arch\n\n[luxos-apps]\nSigLevel = Required\nServer = %s/$repo/$arch\n\n", url, url; done=1 }
        { print }' /etc/pacman.conf >"$conf"
    cat "$conf" >/etc/pacman.conf
    rm -f "$conf"
    # pacman kontejneru nikdy nenahradit balikem lux-engine (replaces=pacman)
    sed -i 's/^#\?IgnorePkg *=.*/IgnorePkg = pacman lux-engine/' /etc/pacman.conf
    pacman -Sy --noconfirm >/dev/null
    msg "Dependencies also from the published LuxOS repositories"
}

build_single() {  # build_single BALIK... (poradi = zavislosti: pozdejsi vidi drive sestavene jako makedepends)
    (($#)) || { echo "package name required" >&2; exit 2; }
    local p src srcs=()
    for p; do
        src=$(pkg_src "$p")
        [[ -f $src/PKGBUILD ]] || src=$(pkg_src "apps/$p")
        if [[ ! -f $src/PKGBUILD ]]; then
            if [[ -f $ROOT/packages/$p/PROPRIETARY || -f $ROOT/packages/apps/$p/PROPRIETARY ]]; then
                echo "$p is a proprietary component: build it with LUXOS_PRIVATE_DIR=<luxos-private checkout> ./build.sh one $p" >&2
            else
                echo "No package $p" >&2
            fi
            exit 2
        fi
        srcs+=("$src")
    done
    msg "Updating build container"
    pacman -Syu --noconfirm --needed >/dev/null
    # az po aktualizaci kontejneru: lux-engine z [luxos] nahrazuje pacman (ten kontejner potrebuje)
    use_published_repos
    rm -rf "$BUILD"
    mkdir -p "$SOURCES" "$BUILD/pkgs/single" "$OUT/single"
    chown -R builder: "$SOURCES" "$BUILD"
    for src in "${srcs[@]}"; do
        build_one "$src" "$BUILD/pkgs/single"
    done
    chown -R root: "$SOURCES"
    install -m644 "$BUILD"/pkgs/single/*.pkg.tar.zst "$OUT/single/"
    ls -lh "$OUT"/single/
}

# Pripadne zbyle pripojeni (dev, proc...) odpojit pred mazanim pracovniho adresare
cleanup_work() {
    findmnt -rno TARGET | grep "^$WORK/" | sort -r | xargs -r umount -l || true
    rm -rf --one-file-system "$WORK"
}

case $target in
    packages) build_packages ;;
    apps)     build_apps ;;
    iso)      build_iso ;;
    all)      build_packages; build_iso ;;
    # TEST ISO z baliku teto vetve, podepsane jednorazovym klicem (nic se nezverejnuje)
    iso-test) [[ ${LUXOS_TEST_SHA:-} =~ ^[0-9a-f]{4,40}$ ]] || LUXOS_TEST_SHA=local
              export LUXOS_TEST=1 LUXOS_TEST_SHA
              build_packages; build_iso ;;
    drivers)  shift; build_drivers "$@" ;;
    one)      shift; build_single "$@" ;;
    *) echo "Usage: $0 [all|packages|apps|drivers [PKGBASE...]|iso|iso-test|one PACKAGE...]" >&2; exit 2 ;;
esac
