"""Long scenarios of run.py for big releases: every one has its own machine and takes up to a few hours.

    upgrade-bios, upgrade-encrypted   update from the previous version on other kinds of computers
    power-loss                        the power goes off three times during the update from the previous version
    gift                              the Christmas gift appears on 24 December at 15:00 and opens with the mouse
    gift-new                          the first sign-in on 26 December: the gift comes after the tour
    apps                              opens and closes every program, nothing may crash
    suspend                           ten times to sleep and back
    restarts                          fifteen starts, each one has to reach the desktop
    small                             2.5 GB of memory: installation, update and programs
    cyrillic                          installation in Ukrainian
    unit                              every test module of the repository, inside the installed system
    soak                              three hours of work, the memory of the desktop must not grow
"""
import json
import os
import time

from common import DISK_PASSWORD, PASSWORD, USER, Failed, check, install, log_in, session_runs, step, update, wait_until, windows

GIFT = f"/home/{USER}/.config/luxos/gift-2026-opened"
OPENS = "2026-12-24 15:00:00"
SESSION_PROGRAMS = ("luxwm", "luxos-bar", "luxos-backdrop", "luxos-dock", "luxos-launchpad", "luxos-hub")


def start(vm, **options):
    vm.start("disk", **options)
    vm.wait()


def installed_and_updated(vm, arguments, **options):
    install(vm, autologin=True, **options)
    start(vm)
    update(vm, arguments.channel)


def find_window(vm, app_id):
    return next((w for w in windows(vm) if w["app_id"] == app_id), None)


def close_window(vm, window):
    vm.run(vm.user_command(f"/usr/lib/luxos/luxos-input close {window['id']}"))


# ---- update from the previous version -------------------------------------------------------------------------------

def old_version(vm, arguments, extra=""):
    install(vm, autologin=True, extra=extra)
    start_unlocked(vm, extra)
    time.sleep(40)


def start_unlocked(vm, extra):
    vm.start("disk")
    if extra:
        time.sleep(40)
        vm.type(DISK_PASSWORD)
    vm.wait()


def upgrade(vm, arguments, extra=""):
    old_version(vm, arguments, extra)
    update(vm, arguments.channel)
    for name in ("after-update", "second-start"):
        start_unlocked(vm, extra)
        check(vm, arguments.version, name)
        vm.shut_down()


def scenario_upgrade_bios(vm, arguments):
    upgrade(vm, arguments)


def scenario_upgrade_encrypted(vm, arguments):
    upgrade(vm, arguments, extra=f"ENCRYPT=1\nLUKS_PASS={DISK_PASSWORD}\n")


def installed_packages(vm):
    """Changes with every package the running update installs."""
    return vm.run("ls -t /var/lib/lux/local /var/lib/pacman/local 2>/dev/null | md5sum")[1]


SAME_KERNEL = ('modules=$(dirname "$(grep -lx linux-luxos /usr/lib/modules/*/pkgbase | sort -V | tail -n 1)");'
               ' cmp "$modules/vmlinuz" /boot/vmlinuz-linux-luxos')


def lose_power(vm, name, moment, seconds):
    """Switches the computer off during an update, some seconds after the moment."""
    step(f"power loss: {name}")
    vm.must_run("systemd-run --unit=update --collect sh -c 'lux update -y >>/root/update.log 2>&1'")
    running = lambda: vm.run("systemctl is-active update")[0] == 0  # noqa: E731
    wait_until(lambda: moment() or not running(), 1800, "the moment does not come")
    time.sleep(seconds)
    step("the update was running" if running() else "the update was finished already")
    vm.shot(f"power-loss-{name}")
    vm.kill()
    start(vm)
    time.sleep(30)
    vm.shot(f"start-after-{name}")


def scenario_power_loss(vm, arguments):
    old_version(vm, arguments)
    update(vm, "stable")
    start(vm)
    time.sleep(40)
    vm.must_run(f"/usr/lib/lux/lux-config set-channel {arguments.channel}")
    lose_power(vm, "download", lambda: True, 25)
    # from here on the kernel in /boot has no modules, until the end of the update; 40 seconds write it to the disk
    lose_power(vm, "kernel", lambda: vm.run("test -e /usr/lib/modules/$(uname -r)/vmlinuz")[0] != 0, 40)
    before = installed_packages(vm)
    lose_power(vm, "middle", lambda: installed_packages(vm) != before, 15)
    update(vm, arguments.channel)
    for name in ("after-update", "second-start"):
        start(vm)
        check(vm, arguments.version, name)
        # LuxOS Care finishes what the update did not
        wait_until(lambda: vm.run(SAME_KERNEL)[0] == 0, 900, "the new kernel is not in /boot")
        vm.shut_down()


# ---- gift ------------------------------------------------------------------------------------------------------------

def open_gift(vm):
    window = find_window(vm, "luxos-gift")
    time.sleep(3)
    vm.shot("gift")
    # the button in the lower middle of the window, a real click of the mouse
    vm.vmctl("click", str(window["x"] + window["width"] // 2), str(window["y"] + window["height"] - 54))
    wait_until(lambda: vm.run(f"test -e {GIFT}")[0] == 0, 20, "the gift does not open with the mouse")
    time.sleep(6)
    vm.shot("gift-open")
    # the fourth wallpaper: Christmas Lantern
    vm.vmctl("click", str(window["x"] + 641), str(window["y"] + 199))
    settings = f"/home/{USER}/.config/luxos/appearance.conf"
    wait_until(lambda: vm.run(f"grep -q luxos-christmas-lantern {settings}")[0] == 0, 20, "the wallpaper does not change")
    close_window(vm, find_window(vm, "luxos-gift"))
    time.sleep(5)
    vm.shot("gift-wallpaper")


def scenario_gift(vm, arguments):
    installed_and_updated(vm, arguments)
    # the clock of the computer is in UTC
    start(vm, clock="2026-12-24T13:50:00")
    vm.must_run("timedatectl set-ntp false")
    check(vm, arguments.version, "before-the-gift")
    if find_window(vm, "luxos-gift"):
        raise Failed("the gift came too early")
    vm.must_run("date -s '2026-12-24 14:59:30'")
    time.sleep(10)
    if find_window(vm, "luxos-gift"):
        raise Failed("the gift came before 15:00")
    wait_until(lambda: find_window(vm, "luxos-gift"), 60, "the gift does not come at 15:00")
    step(vm.must_run("date"))
    open_gift(vm)
    vm.shut_down()

    step("the opened gift does not come again")
    start(vm, clock="2026-12-25T09:00:00")
    check(vm, arguments.version, "next-day")
    if find_window(vm, "luxos-gift"):
        raise Failed("the opened gift came again")
    vm.shut_down()


def scenario_gift_new(vm, arguments):
    install(vm, autologin=True)
    start(vm)
    # as if the ISO already had the newest packages: the user signs in for the first time on 26 December
    vm.must_run("timedatectl set-ntp false")
    vm.must_run(f"/usr/lib/lux/lux-config set-channel {arguments.channel}")
    vm.must_run("lux update -y", timeout=2400)
    vm.must_run(f"systemctl stop user@1000; rm -rf /home/{USER}/.config/luxos")
    vm.shut_down()
    start(vm, clock="2026-12-26T09:00:00")
    wait_until(lambda: session_runs(vm, "luxwm"), 120, "no desktop after the first sign-in")
    time.sleep(10)
    wait_until(lambda: find_window(vm, "luxos-tour") or find_window(vm, "luxos-welcome"), 180, "no tour after the first sign-in")
    if find_window(vm, "luxos-gift"):
        raise Failed("the gift covers the tour")
    for _ in range(20):
        if find_window(vm, "luxos-gift"):
            break
        for app_id in ("luxos-tour", "luxos-welcome"):
            window = find_window(vm, app_id)
            if window:
                step(f"closing {app_id}")
                close_window(vm, window)
        time.sleep(5)
    else:
        raise Failed("the gift does not come after the tour")
    open_gift(vm)
    check(vm, arguments.version, "after-the-gift")
    vm.shut_down()


# ---- programs --------------------------------------------------------------------------------------------------------

LIST_PROGRAMS = r"""
import glob, os
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio
for path in sorted(glob.glob("/usr/share/applications/*.desktop")):
    try:
        app = Gio.DesktopAppInfo.new_from_filename(path)
    except TypeError:
        continue
    if app and app.should_show() and not app.get_boolean("Terminal"):
        print(os.path.basename(path))
"""


def open_every_program(vm):
    vm.put(LIST_PROGRAMS, "/tmp/list-programs.py")
    vm.must_run("chmod 644 /tmp/list-programs.py")
    names = vm.must_run(vm.user_command("env XDG_CURRENT_DESKTOP=LuxOS:XFCE python3 /tmp/list-programs.py")).split()
    names = [name for name in names if name.endswith(".desktop")]
    if len(names) < 20:
        raise Failed(f"only {len(names)} programs found")
    silent = []
    for name in names:
        before = {w["id"] for w in windows(vm)}
        vm.run(vm.user_command(f"systemd-run --user --quiet --collect -p KillMode=process gio launch /usr/share/applications/{name}"))
        opened = []
        for _ in range(12):
            time.sleep(2)
            opened = [w for w in windows(vm) if w["id"] not in before]
            if opened:
                break
        step(f"{name}: {opened[0]['app_id'] if opened else 'no window'}")
        if not opened:
            silent.append(name)
        time.sleep(3)
        vm.shot(name.removesuffix(".desktop"))
        for _ in range(3):
            for window in [w for w in windows(vm) if w["id"] not in before]:
                close_window(vm, window)
            time.sleep(1)
        # a surface without a window, like Launchpad or Control Center
        vm.vmctl("key", "esc")
    step(f"{len(names)} programs, without a window: {', '.join(silent) or 'none'}")
    if len(silent) > len(names) / 3:
        raise Failed("too many programs do not open")
    crashes = vm.run("coredumpctl list --no-legend")[1].strip()
    if "/" in crashes:
        raise Failed("crashed programs:\n" + crashes)


def scenario_apps(vm, arguments):
    installed_and_updated(vm, arguments)
    start(vm)
    check(vm, arguments.version, "desktop")
    open_every_program(vm)
    check(vm, arguments.version, "after-programs")
    vm.shut_down()


def scenario_small(vm, arguments):
    installed_and_updated(vm, arguments)
    start(vm)
    check(vm, arguments.version, "desktop")
    for program in ("luxos-text", "luxos-settings", "luxos-store", "luxos-clock-app"):
        vm.must_run(vm.user_command(f"systemd-run --user --quiet {program}"))
        time.sleep(15)
    vm.shot("four-programs")
    step(vm.must_run("free -m"))
    killed = vm.run("journalctl -b -k --no-pager | grep -i 'out of memory'")[1].strip()
    if killed:
        raise Failed("out of memory:\n" + killed)
    check(vm, arguments.version, "after-programs")
    vm.shut_down()


def scenario_cyrillic(vm, arguments):
    language = "LOCALE=uk_UA.UTF-8\nXKB_LAYOUT=ua\nTIMEZONE=Europe/Kyiv\n"
    installed_and_updated(vm, arguments, extra=language)
    start(vm)
    check(vm, arguments.version, "desktop")
    vm.must_run("grep -q uk_UA /etc/locale.conf")
    vm.must_run(vm.user_command("systemd-run --user --quiet luxos-settings"))
    time.sleep(15)
    vm.shot("settings")
    check(vm, arguments.version, "after-settings")
    vm.shut_down()


# ---- tests of the repository -----------------------------------------------------------------------------------------

TOOLS = ("base-devel git lsl meson ninja cmake python-gobject python-cairo python-pillow python-numpy python-dbus python-yaml "
         "nodejs npm gtk3 gtk4 gtk-layer-shell wayland-protocols xorg-server-xvfb xdotool xorg-xprop xorg-xwininfo "
         "xorg-xauth xorg-xinput imagemagick ffmpeg shellcheck bubblewrap rsync jq")


def scenario_unit(vm, arguments):
    installed_and_updated(vm, arguments)
    start(vm)
    check(vm, arguments.version, "desktop")
    vm.must_run(f"lux install -y {TOOLS}", timeout=2400)
    commit = os.environ.get("GITHUB_SHA", "wayland-1.1")
    home = f"/home/{USER}"
    vm.must_run(f"runuser -u {USER} -- sh -c 'cd {home} && git clone -q https://github.com/luxopes/LuxOS-Arch t"
                f" && cd t && git fetch -q origin {commit} && git checkout -q FETCH_HEAD'", timeout=1200)
    step("running every test module")
    vm.must_run(vm.user_command(f"systemd-run --user --unit=unit --collect --working-directory={home}/t -E RUN_ALL_TOTAL=9G"
                                f" sh -c 'scripts/wl-test/run-all -j 3 >{home}/unit.log 2>&1; echo finished >>{home}/unit.log'"))
    try:
        wait_until(lambda: vm.run(f"tail -n 1 {home}/unit.log")[1].strip() == "finished", 5 * 3600, "the tests do not finish")
    finally:
        log = vm.run(f"cat {home}/unit.log")[1]
        (vm.out / "unit.log").write_text(log)
        failed = vm.run(f"cd {home}/t/out/rt/logs && for f in *; do grep -qE '^(FAILED|ERROR)|Error' $f && echo \"##### $f\" && tail -n 60 $f; done")[1]
        (vm.out / "unit-failed.log").write_text(failed)
        print(log[-6000:], flush=True)
    if "failed 0;" not in log:
        raise Failed("some test modules failed, see unit.log")
    vm.shut_down()


# ---- long run --------------------------------------------------------------------------------------------------------

def scenario_suspend(vm, arguments):
    installed_and_updated(vm, arguments)
    start(vm)
    check(vm, arguments.version, "desktop")
    for turn in range(1, 11):
        step(f"sleep {turn}")
        # a moment later, so that the machine can still answer
        vm.must_run("systemd-run --quiet --on-active=2 systemctl suspend")
        wait_until(lambda: vm.status() == "suspended", 60, "the system does not go to sleep")
        time.sleep(5)
        vm.vmctl("wakeup")
        wait_until(vm.answers, 60, "the system does not wake up")
        wait_until(lambda: vm.run("curl -fsS -o /dev/null https://luxos.lux-ai.cz/")[0] == 0, 60, "no network after waking up")
        time.sleep(3)
        vm.shot(f"awake-{turn}")
        # the lock screen, when it is there
        vm.type(PASSWORD)
        time.sleep(3)
    vm.shot("unlocked")
    check(vm, arguments.version, "after-sleeping")
    vm.shut_down()


def scenario_restarts(vm, arguments):
    install(vm, autologin=False)
    start(vm)
    update(vm, arguments.channel)
    for turn in range(1, 16):
        step(f"start {turn}")
        start(vm)
        log_in(vm)
        check(vm, arguments.version, f"start-{turn}")
        vm.shut_down()


def session_memory(vm):
    """Private memory of the desktop programs in MB."""
    memory = {}
    for name in SESSION_PROGRAMS:
        total = vm.run(f"for p in $(pgrep -u {USER} -x {name[:15]}); do grep -h ^Private_Dirty /proc/$p/smaps_rollup; done"
                       " | awk '{s += $2} END {print int(s / 1024)}'")[1].strip()
        memory[name] = int(total or 0)
    return memory


def work(vm):
    """A few minutes of a user: programs, workspaces, Launchpad, notifications, the wheel over the volume."""
    for program in ("luxos-text", "luxos-settings", "luxos-calculator", "luxos-clock-app"):
        vm.run(vm.user_command(f"systemd-run --user --quiet {program}"))
        time.sleep(8)
    for arrow in ("right", "right", "left", "left"):
        vm.vmctl("key", f"ctrl-meta_l-{arrow}")
        time.sleep(2)
    for _ in range(4):
        vm.run(vm.user_command("luxos-launchpad"))
        time.sleep(2)
        vm.vmctl("key", "esc")
        vm.run(vm.user_command("notify-send Test 'A message'"))
        time.sleep(3)
    for window in windows(vm):
        close_window(vm, window)
    time.sleep(10)


def scenario_soak(vm, arguments):
    installed_and_updated(vm, arguments)
    start(vm)
    check(vm, arguments.version, "desktop")
    for _ in range(3):
        work(vm)
    first = session_memory(vm)
    step(f"memory at the beginning: {json.dumps(first)}")
    end = time.monotonic() + 3 * 3600
    while time.monotonic() < end:
        work(vm)
        step(json.dumps(session_memory(vm)))
    vm.shot("after-three-hours")
    last = session_memory(vm)
    grown = [f"{name}: {first[name]} -> {last[name]} MB" for name in first if last[name] > first[name] * 1.5 + 20]
    if grown:
        raise Failed("the memory grows: " + ", ".join(grown))
    check(vm, arguments.version, "after-three-hours")
    vm.shut_down()


SCENARIOS = {
    "upgrade-bios": (scenario_upgrade_bios, ["--bios"], {}),
    "upgrade-encrypted": (scenario_upgrade_encrypted, [], {}),
    # the fast mode of the disk would lose also what the system saved properly
    "power-loss": (scenario_power_loss, [], {"LUXOS_VM_CACHE": "writeback"}),
    "gift": (scenario_gift, [], {}),
    "gift-new": (scenario_gift_new, [], {}),
    "apps": (scenario_apps, [], {}),
    # virtio-vga hangs after waking up
    "suspend": (scenario_suspend, [], {"LUXOS_VM_VGA": "VGA"}),
    "restarts": (scenario_restarts, [], {}),
    "small": (scenario_small, [], {"LUXOS_VM_MEM": "2560"}),
    "cyrillic": (scenario_cyrillic, [], {}),
    "unit": (scenario_unit, [], {"LUXOS_VM_MEM": "12288"}),
    "soak": (scenario_soak, [], {}),
}
