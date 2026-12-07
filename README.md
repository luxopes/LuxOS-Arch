<p align="center">
  <img src="site/assets/icon-192.png" alt="LuxOS logo" width="96" height="96">
</p>

<h1 align="center">LuxOS</h1>

<p align="center">
  A fast, lightweight Linux distribution based on Arch Linux, with a macOS-like desktop.<br>
  <a href="https://luxos.lux-ai.cz/"><b>Website</b></a> ·
  <a href="https://luxos.lux-ai.cz/#download"><b>Download</b></a> ·
  <a href="https://luxos.lux-ai.cz/docs/">Documentation</a> ·
  <a href="https://luxos.lux-ai.cz/changes/">Changelog</a> ·
  <a href="https://luxos.lux-ai.cz/cs/">Česky</a>
</p>

<p align="center">
  <a href="https://luxos.lux-ai.cz/changes/"><img alt="Version 1.0.3 Sirius" src="https://img.shields.io/badge/version-1.0.3%20%22Sirius%22-3b82f6"></a>
  <img alt="Status: stable" src="https://img.shields.io/badge/status-stable-16a34a">
  <img alt="Based on Arch Linux" src="https://img.shields.io/badge/based%20on-Arch%20Linux-1793d1">
  <img alt="x86_64, UEFI and BIOS" src="https://img.shields.io/badge/platform-x86__64%20%C2%B7%20UEFI%20%26%20BIOS-64748b">
  <a href="LICENSES/README.md"><img alt="License: GPL-3.0-or-later, some apps proprietary" src="https://img.shields.io/badge/license-GPL--3.0--or--later%20%2B%20proprietary%20apps-16a34a"></a>
</p>

![LuxOS 1.1 Vega Wayland desktop with Clock and Calculator](docs/screenshots/wayland/desktop.webp)

> LuxOS is a young project (public since October 2026, first stable release 1.0.3 in November 2026).
> Back up your data before installing.

> **This is the `wayland-1.1` branch** - the development line of **LuxOS 1.1**, the release that moves the
> desktop from Xfce/X11 to Wayland. It is not a stable release yet: 1.1 content is published to the
> `staging` update channel first (see "Coming soon" in the [changelog](CHANGELOG.md)). The badge above shows
> the latest stable release; the branch's packaged version file (`packages/luxos-branding/files/version`)
> may be ahead of it.

## What is LuxOS?

LuxOS is Arch Linux set up as a polished, macOS-style desktop that maintains itself. Under the hood
it is Xfce (the xfwm4 compositor and panel), not a heavy shell; on top are a top bar, the Plank dock,
Launchpad, Search and a Control Center. It is a rolling release: installed systems update with
`lux update`, usually automatically in the background.

## LuxOS 1.1: Wayland desktop

The 1.1 line replaces the Xfce session with an own Wayland desktop, designed in
[docs/proposals/wayland-desktop-1.1.0.md](docs/proposals/wayland-desktop-1.1.0.md):

- **`luxcomp`** (`packages/luxcomp`) - `libluxcomp`, a thin C core on wlroots 0.20 that owns rendering,
  blur, shadows, input and Xwayland.
- **`luxwm`** (`packages/luxwm`) - the window manager policy on top of it, written in LSL.
- **Shell in LSL** - top bar, Dock, notifications, lock screen, Launchpad and Search, desktop widgets and
  the greeter (`luxos-greetd`) in `packages/luxos-desktop` and `packages/luxos-greetd`.
- **Settings, Control Center and apps** reworked for the new session; many former Python tools were
  rewritten in LSL, so `luxos-desktop` no longer needs Python at runtime.
- **Documentation:** [docs/developers/wayland-session.md](docs/developers/wayland-session.md),
  [docs/developers/luxwm-ipc.md](docs/developers/luxwm-ipc.md),
  [docs/developers/luxcomp-api.md](docs/developers/luxcomp-api.md).

The sections below describe LuxOS as a whole; the stable 1.0.x releases still use the Xfce (X11) session.

## Features

- **macOS-like desktop** – top bar with the active app and Control Center, Dock, Launchpad
  (`Super+A`), Search (`Super+Space`), Cmd-style shortcuts, light/dark/automatic appearance. Own
  icons, no Apple logos or icons.
- **`lux` package manager** – no `pacman` command; `lux` uses libalpm with its own TOML configuration
  (`/etc/lux/lux.conf`) and installs from the Arch and signed LuxOS repositories, Flathub, the AUR
  (checked and built in a sandbox) and LuxOS's own `.lux` app format. Graphical **LuxOS Store** on top.
- **Own kernel build** – `linux-luxos`: vanilla stable kernel.org Linux with Arch's configuration plus
  LuxOS settings, no out-of-tree patches, built and QEMU-tested automatically
  ([luxopes/luxos-kernel](https://github.com/luxopes/luxos-kernel)); `scx_lavd` scheduler on desktops.
- **LuxOS Care** – background updates, a read-only Btrfs snapshot before every update with
  `luxos-care rollback`, previous kernel kept in the boot menu, read-only `/usr` and a weekly
  integrity check, self-repair.
- **Security** – firewall on by default (nftables, Allow/Keep Blocked prompts), **Lux Guard** checks
  programs from downloads/USB when they start and offers the sandbox, hourly `/home` snapshots,
  **Safe** (encrypted folder), **Sandbox** for untrusted apps, signed packages.
- **Hassle-free drivers** – Intel, AMD and NVIDIA (including legacy branches and hybrid laptops), Intel
  SOF audio, IPU6 cameras, Broadcom Wi‑Fi, fingerprint readers, VM guest tools; detected at install
  and afterwards (Drivers app, `lux drivers`).
- **LuxOS apps** – Store, Software Update, Control Center, Weather, Maps, Calculator, Terminal, Text
  Editor, LuxDrop (LocalSend-compatible file sharing), Backups, Printers & Scanners and more.
- **LuxAI** (optional) – an assistant with Chat and Agent modes that asks before risky actions;
  needs a LuxAI account (20 000 credits per month, shared by all models). Answers are processed by third-party model providers
  ([privacy policy](https://luxos.lux-ai.cz/privacy/)).
- **LSL** – several system tools are written in [LSL](https://lsl.lux-ai.cz), a small compiled
  language by the same author; the `lsh` shell (a GNU bash fork) runs LSL statements directly.
- **13 languages**, including English, Czech, Slovak, German and Polish.

## Screenshots

Captured in the LuxOS 1.1.0-x2 Vega Wayland live session with the default wallpaper.

| | |
|---|---|
| ![Launchpad on Wayland](docs/screenshots/wayland/launchpad.webp) | ![Control Center on Wayland](docs/screenshots/wayland/control-center.webp) |
| ![LuxOS Studio](docs/screenshots/wayland/studio.webp) | ![Alt+Tab window switcher](docs/screenshots/wayland/switcher.webp) |
| ![LuxOS Store](docs/screenshots/wayland/store.webp) | ![LuxAI](docs/screenshots/wayland/luxai.webp) |

See the [LuxOS 1.1 beta page](https://luxos.lux-ai.cz/beta/) for more screenshots and the live ISO.

## Install

1. Download the ISO from <https://luxos.lux-ai.cz/#download> and verify it
   (`sha256sum -c SHA256SUMS`, then `gpg --verify` with the LuxOS key – instructions on the page).
2. Write it to a USB drive (4 GB+) with Fedora Media Writer, balenaEtcher or `dd`.
3. Boot it, try LuxOS live, then start **Install LuxOS**. The installer offers the whole disk, free
   space next to Windows, an existing partition or manual partitioning with LVM and LUKS2 encryption.

Requirements: 64-bit PC (x86_64), UEFI or BIOS, at least 20 GB disk, internet connection during
installation (about 10 minutes). Details: [Installing LuxOS](https://luxos.lux-ai.cz/docs/luxos/installer.html),
[Hardware support](https://luxos.lux-ai.cz/docs/luxos/hardware.html).

## Build from source

You only need `podman` (or `docker`); everything else runs in an Arch Linux container.

```bash
./build.sh            # LuxOS packages + ISO -> out/luxos-*.iso
./build.sh packages   # packages only (out/repo)
./build.sh iso        # ISO from built packages
scripts/test-vm.sh live   # boot the ISO in QEMU/KVM (UEFI)
```

The full developer guide (repositories, signing, `lux` internals, project layout) is in Czech:
[docs/README.cs.md](docs/README.cs.md).

### Tests

```bash
scripts/wl-test/run-all            # all package and script tests, each module isolated in its own namespaces
scripts/wl-test/run-all -j 4       # same, four modules in parallel
scripts/wl-test/run-all --help     # options: selected modules, -k filter, --no-build
scripts/wl-preview/start.sh        # try the LuxOS 1.1 Wayland desktop in a QEMU VM (see scripts/wl-preview/README.txt)
```

`scripts/wl-test` is the headless Wayland test harness (see [scripts/wl-test/README.md](scripts/wl-test/README.md));
it downloads a pinned sysroot (`fetch-sysroot.sh`), runs compositors only headless or nested and does not touch your real session. `vm-image.sh` uses `podman` to build the VM image.
Other checks live next to the code: `packages/*/tests`, `scripts/tests` and `drivers/tests`.

## Repository layout

| Path | Contents |
|---|---|
| `packages/` | PKGBUILDs and sources of the LuxOS packages (`luxos-desktop`, `luxos-installer`, `luxcomp`, `luxwm`, `luxos-greetd`, `lux`, `luxos-care`, `luxos-guard`, ...) |
| `lux-packages/` | apps in the `.lux` format (see [docs/lux-package-format.md](docs/lux-package-format.md)) |
| `archiso/` | live ISO profile (package list, boot configuration, `airootfs`) |
| `drivers/` | driver detection and the verified driver repository tooling |
| `desktop-standalone/` | LuxOS desktop for other distributions |
| `scripts/` | build, publishing, test and VM tools (`container-build.sh`, `test-vm.sh`, `wl-test/`, `wl-preview/`, ...) |
| `server/` | server-side parts (countme, geocoder, mail OAuth, Discord bot) |
| `site/` | sources of the website <https://luxos.lux-ai.cz/> (built by `scripts/build-site.py`) |
| `docs/` | documentation, release notes, proposals and developer pages |
| `build.sh` | entry point for building packages and the ISO in a container |

## Changelog

The release history is in [CHANGELOG.md](CHANGELOG.md) (written in Czech, newest first; unreleased
content is under "Připravuje se") and, in English, on <https://luxos.lux-ai.cz/changes/>.

## Contributing and support

- How LuxOS is developed (AI-assisted, every change reviewed by the maintainer) and how to send
  changes: [CONTRIBUTING.md](CONTRIBUTING.md).
- Bugs and ideas: [GitHub issues](https://github.com/luxopes/LuxOS-Arch/issues), or the Feedback app
  in LuxOS.
- Contact: Antonín Tomeček – <info@lux-ai.cz>
- Anonymous usage counts (opt-out): <https://luxos.lux-ai.cz/usage/>

## License

LuxOS's own open code (the `luxos-*` packages, `lux`, `luxdrop`, scripts and the installer) is licensed
**GPL-3.0-or-later** – see [LICENSE](LICENSE) and the [additional permission](LICENSES/LuxOS-GPL-exception.md).
Third-party packages and patches (kernel, NVIDIA drivers, WhiteSur themes, ble.sh, LSL, …) keep their
own licenses, listed in their `PKGBUILD`s.

A few components are **proprietary** and are not in this repository: LuxAI, Lux Code, LSL IDE and
the Organization network (Active Directory, `luxos-domain`). They are free to use on LuxOS and ship
as signed binary packages from the LuxOS repository – see [LICENSES/README.md](LICENSES/README.md).
Versions published here before the license change stay under the license they were published with.
