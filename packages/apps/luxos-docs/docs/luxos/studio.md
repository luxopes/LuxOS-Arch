# LuxOS Studio: looks, menu bar, Dock and windows

**LuxOS Studio** (LuxOS 1.1, Wayland session) changes how the desktop looks in one place. Open it from
Launchpad, from **Settings › Appearance › Advanced Customization**, or run `luxos-studio`. Every change is
applied to the real desktop at once. **Revert** in the title bar takes back everything changed since the
Studio was opened.

## Built-in looks

The **Looks** page has complete looks. One click changes the menu bar, the Dock and the windows together:

| Look | What it does |
|---|---|
| LuxOS | the default look; puts the whole menu bar back, including the seconds, the workspaces and the order of items |
| Glass | see-through menu bar and Dock, stronger blur and shadows |
| Minimal | fewer items in the menu bar, the Dock appears at the bottom edge |
| Compact | smaller Dock and lighter shadows for small screens |
| Large Controls | larger menu bar, Dock icons and window buttons: easier to read and to touch |
| Windows Style | a larger taskbar at the bottom with Start, open windows, tray and clock; window buttons on the right |
| Performance | no blur and no animations, for older and slower computers |

Looks other than LuxOS keep the meters you turned on (CPU, Memory, Network Activity) and your order of
items. Pinned apps in the Dock never change. Under **My Looks** you can save the current look with a name.

### Share a look

The save button next to your look writes it to your Downloads folder as a `.luxlook` file. Send it to somebody
and they open it with **Add a look from a file**. The file holds the settings of the menu bar, Dock and windows
and the names of the icon and pointer sets, not the sets or the wallpaper. A set that is not installed is
skipped.

## Icons and pointer

The **Icons and Pointer** page shows the installed icon sets with a preview; click one to use it. The LuxOS
icons follow the light and dark mode. Built-in looks do not change your icons.

- **Add More** installs Papirus, Breeze and Tela Circle icons or Capitaine and Vimix pointers from the
  repositories, with updates like any other package.
- **Add from a file** adds a set you downloaded as ZIP or TAR to `~/.local/share/icons`. Only pictures and
  index files are kept. Sets added this way can be moved to the Trash on the same page.

Some open apps show the new icons only after they are opened again.

## Older and slower computers

Choose **Looks › Performance** on a computer with an older processor, weak integrated graphics or little
memory. It turns off the blur behind the menu bar and Dock, the window and workspace animations and the Dock
magnification, makes the menu bar and Dock opaque and the shadows lighter. The graphics card then has much
less to draw, so the desktop feels quicker, and a laptop runs longer on battery. Apps and files stay the same.

On the first start, the **Welcome** window checks the computer. With little memory (under about 3.5 GB),
at most two processor threads, or a low-power processor (Celeron, Atom, Pentium Silver, Intel N series,
AMD A4/A6/E, Athlon Silver/Gold) with at most four threads, it shows what it found and offers
**Use Performance Look**. One click turns it on; Studio can change it back any time.

To keep some of the effects, start with Performance and turn single ones back on in **Windows & Effects**. Blur
costs the most. For the power modes, memory and background services see
[Power, performance and memory](power-and-performance.md).

## Menu bar size

**Menu Bar › Menu bar size** has five sizes from Small (24 px) to Largest (48 px); Standard is 28 px. The text,
the icons and the space taken from windows grow with it, so it helps people who find the default text small.
The same choice is in **Settings › Desktop & Dock › Menu Bar**. In a terminal any height from 24 to 56 works:

```
luxos-appearance bar-size 40
```

The value is stored as `BAR_HEIGHT` in `~/.config/luxos/appearance.conf`. The Xorg session of LuxOS 1.0 keeps its
28 px bar.

## Other pages

- **Menu Bar**: position at the top or bottom, background, opacity, corners, clock, date and seconds, and which
  items are shown in which order. See [Top bar options and desktop widgets](bar-widgets.md).
- **Dock**: pinned apps, icon size, magnification, position and hiding.
- **Icons and Pointer**: see above.
- **Windows & Effects**: window buttons (size, side, style), shadows, animations and blur.

## Files

| File | Contents |
|---|---|
| `~/.config/luxos/appearance.conf` | menu bar (`BAR_*`), Dock opacity, window buttons (`WM_BUTTON*`) |
| `~/.config/luxos/dock.conf` | Dock |
| `~/.config/luxwm/luxwm.conf` | shadows, animations, blur |
| `~/.config/luxos/studio-profiles.json` | My Looks |
