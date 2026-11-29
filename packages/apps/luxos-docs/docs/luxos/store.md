# LuxOS Store

LuxOS Store (`luxos-store`, Czech name "Obchod LuxOS") is the graphical app store: browse,
install with one click, open, remove and update apps from the LuxOS and Arch Linux repositories.

- Launch: Launchpad/Search "LuxOS Store", or `luxos-store [search text]` (the optional argument
  pre-fills the search box).
- Package: `luxos-store` in `[luxos]` (`/usr/bin/luxos-store`, Python + GTK 3; the code is the precompiled
  module `/usr/lib/luxos/python/luxos_store_app.py`).
- Root actions: `/usr/lib/luxos/luxos-store-helper` through `pkexec`
  (polkit action `org.luxos.store.manage`, admin password, remembered for a short time).

## What the Store shows

| Source | How it appears |
|---|---|
| Arch Linux repositories (`[core]`, `[extra]`, …) | desktop apps described by AppStream metadata (`archlinux-appstream-data`) whose package exists in the synced databases (not packages that come from `[luxos]`/`[luxos-apps]`, e.g. the adopted libraries vte3/vte4) |
| LuxOS apps (`[luxos]`, `[luxos-apps]`) | the LuxOS app catalog `apps.json` (see below): every user-facing app of a LuxOS package, also when it is not installed |
| `.lux` repository | packages from the signed index (`lux __index`), labelled "LuxOS package (.lux)" |

| Flathub | **search results only**: section "From Flathub" under the search results (Flathub API through `/usr/lib/lux/lux_community.py`, max 12, apps already in the repositories are skipped, not with Data Saver on), badge "Flathub", detail with size incl. a shared runtime that is not installed yet; installed Flatpak apps also appear in Installed |

Flathub apps are installed and removed with `lux -y install|remove <app ID>` (no Store helper:
flatpak asks for permission itself; progress is a pulsing bar). Removing also deletes Flatpak
runtimes nothing uses. The Store does **not** show community (AUR) packages: the search page says
to use `lux install <name>` in Terminal, which installs them into the sandbox
(see [package-management.md](package-management.md)). Command-line tools without a desktop app
are also not listed (search them with `lux search`).

## LuxOS app catalog

The section **LuxOS Apps** (and "From LuxOS" on Discover) comes from the catalog
`https://luxos.lux-ai.cz/repo/apps.json` (icons in `app-icons/` next to it; staging channel
`/staging/apps.json`). It is generated from the signed packages when the repositories are published
(`scripts/publish-repo.sh`; for the ISO `scripts/container-build.sh` writes `/opt/luxos-repo/apps.json`)
by `/usr/lib/luxos/python/luxos_app_catalog.py generate REPO_ROOT`.

- An app is every `.desktop` file of type Application in `/usr/share/applications` of a LuxOS package:
  all of `[luxos-apps]`, from `[luxos]` only LuxOS's own `lux*` packages (packages adopted from Arch
  such as vte3, rofi or xfwm4 are never listed; libraries and documentation have no `.desktop`).
- Not listed: hidden entries (`NoDisplay=true`, `Hidden=true`), Settings panels (`Categories=Settings`)
  and the Launchpad copies `*-launchpad.desktop`.
- A package decides with a key in its `.desktop`: `X-LuxOS-Store=show` lists a Settings panel or hidden
  app anyway (LuxAI Account, Phone, Printers & Scanners, Profile Picture, Firewall, Drivers, What's New),
  `X-LuxOS-Store=hide` hides a part of the system (Launchpad, About This Computer, Welcome, Install LuxOS,
  the Store itself).
- Name and summary are shown in the user's language (`Name[cs]`/`Comment[cs]` from the `.desktop`,
  otherwise the `luxos-i18n` translation of `Name`/`Comment`).
- Long description: each package ships `/usr/share/metainfo/<desktop-id>.metainfo.xml` (AppStream format,
  `<description>` with a lead paragraph and a feature list, every `<p>`/`<li>` translated with `xml:lang`
  into all 12 LuxOS languages). The catalog carries it per language (`"description": {"en": [...],
  "cs": [...]}`); a language whose translation is incomplete falls back to English.
- Screenshots: `scripts/store-screenshots/store-screenshots.sh` starts every LuxOS app from the sources
  under a virtual display (xvfb 1280×800, LuxOS theme, demo data only, never real accounts or files) and
  writes WebP files (at most 1280 px wide and 150 KB) to `packages/luxos-store/screens/<desktop-id>/`
  with `manifest.json`. `publish-repo.sh` publishes them as `app-screens/` next to `apps.json`
  (`"screenshots": [{"url", "width", "height", "dark"}]`). The ISO catalog has no screenshots.
- Featured apps come first (LuxAI, Terminal, Text Editor, Maps, Weather, Mail, Calculator, LuxDrop,
  Backups, Safe, Screenshot, LSL IDE, Lux Code), then the rest by name. Each app is in the Store category
  of its `Categories` (Settings panels go to System).
- Apps of `luxos-desktop` and its dependencies are part of the system: always installed, the Store offers
  no Remove for them.
- Button: **Open** (installed), **Get**, or **Update** when the package has a known update or the app
  arrived in a newer package version than the installed one (its `.desktop` is not on the system yet) –
  Update opens the Updates page.
- The Store keeps the catalog in `~/.cache/luxos-store/apps.json`; an older copy (6 hours) is used
  immediately and refreshed in the background (conditional download with ETag – an unchanged catalog is
  not downloaded again); a changed catalog updates the open page in place. Without any catalog (first
  start offline) the same selection is built from the `.desktop` files of the installed LuxOS packages.

## Start-up

- The app list appears immediately: the Store shows the list from its last run
  (`~/.cache/luxos-store/store-snapshot.json`, per language and catalog channel) and loads everything
  in the background – repository databases, installed packages and AppStream at the same time. When the
  load finishes, the open page only gets the new state (buttons, icons, new or removed apps) without
  jumping back to the top; an app page opened from the quick list fills in its description and
  screenshots. Nothing waits for the network: the catalog, missing icons (all in one parallel download)
  and the `.lux` index arrive later and are added as they come.
- First start (no list from a previous run): placeholder cards, LuxOS apps as soon as the repository
  databases are read, Arch apps when AppStream has loaded (building the AppStream cache after an update of
  `archlinux-appstream-data` takes a few seconds).
- Long lists (a category with hundreds of apps) show the first screen at once and add the rest in
  batches; icons are decoded in the background at display size and kept in memory.

## Layout

- Sidebar: **Discover**, **LuxOS Apps**, CATEGORIES (Internet, Office, Graphics, Music & Video,
  Developer Tools, Games, Education & Science, Utilities, Drivers, System), LIBRARY (**Installed**, **Updates**).
- Drivers: packages without an app window, so AppStream does not list them – virtual machine guest tools
  (SPICE agent `spice-vdagent` for GNOME Boxes/virt-manager, `qemu-guest-agent`, VirtualBox
  `virtualbox-guest-utils`, VMware `open-vm-tools`, Hyper-V `hyperv`), HP printers (`hplip`), Gutenprint,
  network scanners (`sane-airscan`) and Intel laptop sound (`sof-firmware`), plus the Drivers app.
  "Recommended for this computer" lists what `luxos-hwdetect --packages` suggests. Installing VirtualBox,
  VMware or Hyper-V tools also enables their services (`luxos-store-helper`, fixed list, like `lux drivers`).
  Installed drivers show **Installed** instead of **Open**. Graphics (NVIDIA) and Broadcom Wi-Fi stay
  in the Drivers app ([drivers.md](drivers.md)).
- Discover: a welcome banner ("Welcome to the LuxOS Store"), "From LuxOS" (the first 6 featured LuxOS apps) and
  "Popular apps" (Firefox, Chromium, Thunderbird, LibreOffice, GIMP, Inkscape, Krita, VLC,
  OBS Studio, Kdenlive, Audacity, Blender, Telegram, Signal, Discord, Code - OSS, …).
- LuxOS Apps: "Apps made for LuxOS, signed by the LuxOS team." – all apps of the LuxOS app catalog.
- Search box "Search apps" (at least 2 characters; matches name, package name and summary,
  LuxOS apps ranked first). **Ctrl+F** jumps to it; **Ctrl+W** or **Ctrl+Q** closes the window.
- App detail: icon, name, **Get** / **Open** / **Update** button, **Remove** for installed apps (not for parts of the system), Version, Size,
  Package, screenshots, About (description: paragraphs and a bullet list of features) and Website.
- Screenshots: a horizontal strip of thumbnails with arrow buttons; Tab/arrow keys move between them, a
  click or Enter opens a large view ("2 / 3", Left/Right/Home/End to switch, Esc closes). Dark
  screenshots are used with a dark theme when the app has them. LuxOS apps use the catalog screenshots,
  Arch apps their AppStream screenshots. They are downloaded only when the detail page opens and kept
  in `~/.cache/luxos-store/screens`; offline only cached ones are shown ("Screenshots are not available
  offline."), with Data Saver on they load after **Show screenshots**.

## Install, open, remove

- **Get** installs: repository packages via `luxos-store-helper install <pkg>` (lux in machine mode,
  `--needed`); `.lux` packages via `luxos-store-helper lux-install <name>`.
- **Open** launches the installed app (if it has no window: "X is installed, but has no window to open.").
- **Remove** asks "Remove X?" — "The app will be removed from this computer. Your files stay untouched."
  Repository packages are removed like `lux remove` (with unneeded dependencies).
- A status bar shows progress: Downloading…, Checking…, Installing X…, Finishing…, and retries
  ("Download failed, trying again (attempt N)…").

## Updates page

- **Check for Updates** runs `lux_alpm.py check-updates` (no root needed, does not touch the system databases).
- **Update All** (only enabled when updates exist) runs `luxos-store-helper upgrade` = full
  `lux update` of repository packages ("Updating system…").
- With Data Saver on, updates are not checked automatically when the page opens
  ("Data Saver is on - updates are not checked automatically.").
- A failed check shows "Could not check for updates. Check your internet connection and try again."
- Automatic background updates are handled by LuxOS Care / Software Update, see
  [care-updates.md](care-updates.md).

## Error messages

| Message | Meaning / fix |
|---|---|
| The internet connection is too slow or unavailable. Try it again later. | network |
| Another app is installing software right now. Try it again in a moment. | database locked (LuxOS Care or lux running); if it persists: `lux fix` |
| Not enough free disk space. | `lux clean` or free space |
| A package signature could not be verified. Run in Terminal: lux fix | keyring |
| The app conflicts with files of another package. / … with an installed package. | conflict |
| Some required packages are not available. | dependencies; run a full update first |
| The app is no longer available in the repository. | removed upstream |

## Helper interface

```
luxos-store-helper install|remove PACKAGE...   # repository packages (lux_alpm.py --machine -y)
luxos-store-helper upgrade                     # full system update
luxos-store-helper lux-install|lux-remove NAME # .lux packages
```

Package names are validated (`^[a-z0-9@._+][a-z0-9@._+-]*$`). Without a usable `pyalpm` the
helper falls back to the internal tool `lux-engine` with up to 3 retries on network errors.
