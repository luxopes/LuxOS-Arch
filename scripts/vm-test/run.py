#!/usr/bin/env python3
"""Tests whole LuxOS in a QEMU virtual machine: installation, first start, update from the previous version.

    scripts/vm-test/run.py install   --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py bios      --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py encrypted --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py unplugged --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py old-system --iso luxos-1.1.0.iso --version 1.1 --channel staging
    scripts/vm-test/run.py upgrade   --iso luxos-1.0.7.iso --version 1.1 --channel staging

The long scenarios for big releases are in thorough.py.

GitHub Actions runs all of them (.github/workflows/vm-test.yml). Every scenario has to pass before a
release, see CONTRIBUTING.md. Needs KVM and about 4 GB of free memory; the disk, screenshots and logs
stay in --out.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from common import (DISK_PASSWORD, USER, Failed, Machine, check, install, log_in, session_runs, step, update, wait_until,
                    windows)
import thorough
import vmctl


def text_window(vm):
    for window in windows(vm):
        if "text" in window["app_id"].lower():
            return window
    return None


def workspace(vm):
    reply = json.loads(vm.must_run(vm.user_command("luxwm-msg get-state")))
    return reply["state"]["workspace"]["current"]


def test_touch(vm):
    """Fingers on a touch screen: keyboard on the screen, moving a window, gestures."""
    keyboard = "test -e /run/user/1000/luxos-osk-visible"
    step("touch: opening a text editor")
    vm.must_run(vm.user_command("systemd-run --user --quiet luxos-text"))
    wait_until(lambda: text_window(vm), 60, "the text editor does not open")
    time.sleep(3)

    step("touch: a tap into the text shows the keyboard")
    window = text_window(vm)
    vm.vmctl("tap", str(window["x"] + window["width"] // 2), str(window["y"] + window["height"] // 2))
    wait_until(lambda: vm.run(keyboard)[0] == 0, 20, "no keyboard on the screen after a tap into the text")
    vm.shot("touch-keyboard")
    vm.must_run(vm.user_command("luxos-touch osk hide"))
    time.sleep(2)

    step("touch: a finger moves the window by its title bar")
    before = text_window(vm)
    x, y = before["x"] + before["width"] // 2, before["y"] + 12
    vm.vmctl("swipe", str(x), str(y), str(x + 80), str(y + 60))
    time.sleep(2)
    after = text_window(vm)
    if (after["x"], after["y"]) == (before["x"], before["y"]):
        raise Failed("the window did not move with the finger")

    step("touch: three fingers switch the workspace")
    vm.vmctl("swipe", "800", "400", "300", "400", "3")
    wait_until(lambda: workspace(vm) == 2, 10, "three fingers did not switch the workspace")
    vm.vmctl("swipe", "300", "400", "800", "400", "3")
    wait_until(lambda: workspace(vm) == 1, 10, "three fingers did not switch back")
    vm.shot("touch-done")


def test_lost_session(vm, version):
    """When systemd of the user ends, the sign-in screen has to come back and signing in has to work again."""
    step("ending systemd of the user")
    vm.must_run(f"pkill -u {USER} -x systemd")
    wait_until(lambda: not session_runs(vm, "luxwm"), 60, "the desktop stayed without its session")
    log_in(vm)
    check(vm, version, "after-lost-session")


def scenario_install(vm, arguments):
    """The ISO alone first, then with the newest packages of the channel."""
    install(vm, autologin=False)
    vm.start("disk")
    vm.wait()
    log_in(vm)
    check(vm, arguments.version, "desktop")
    update(vm, arguments.channel)

    vm.start("disk", touch=True)
    vm.wait()
    log_in(vm)
    check(vm, arguments.version, "after-update")
    test_touch(vm)
    test_lost_session(vm, arguments.version)
    vm.shut_down()


def scenario_bios(vm, arguments):
    install(vm, autologin=True)
    vm.start("disk")
    vm.wait()
    check(vm, arguments.version, "desktop")
    vm.shut_down()


# Debian with LVM, open like after the start of the live system
OLD_SYSTEM = """set -e
printf 'label: dos\\nsize=976M,type=83\\ntype=5\\ntype=8e\\n' | sfdisk /dev/vda
udevadm settle
mkfs.ext4 -qF /dev/vda1
pvcreate -y /dev/vda5
vgcreate oldvg /dev/vda5
lvcreate -y -L 2G -n root oldvg
lvcreate -y -L 1G -n swap oldvg
mkfs.ext4 -qF /dev/oldvg/root
lsblk /dev/vda
"""


def scenario_old_system(vm, arguments):
    """The whole disk is installed over another Linux whose LVM is open; with the installer of this source."""
    def prepare(vm):
        step("creating the old system")
        installer = Path(__file__).parents[2] / "packages/luxos-installer/files"
        for name, path in (("luxos-install", "/usr/bin/luxos-install"),
                           ("layout.sh", "/usr/share/luxos/installer/layout.sh")):
            vm.put((installer / name).read_text(), path)
        vm.put(OLD_SYSTEM, "/root/old-system.sh")
        vm.must_run("bash /root/old-system.sh")

    install(vm, autologin=True, prepare=prepare)
    vm.start("disk")
    vm.wait()
    check(vm, arguments.version, "desktop")
    vm.shut_down()


def scenario_unplugged(vm, arguments):
    """The live system finishes the restart and shutdown without its USB drive; with the watcher of this source."""
    live = Path(__file__).parents[2] / "archiso/airootfs"
    watcher = "/usr/local/bin/luxos-live-unplugged"
    service = "/etc/systemd/system/luxos-live-unplugged@.service"
    for action in ("reboot", "poweroff"):
        vm.start("live")
        vm.wait()
        time.sleep(15)
        for path in (watcher, service):
            vm.put((live / path[1:]).read_text(), path)
        vm.must_run(f"chmod 755 {watcher} && systemctl daemon-reload && "
                    "systemctl restart luxos-live-unplugged@reboot luxos-live-unplugged@poweroff")
        step(f"unplugging the drive during {action}")
        # An empty cache: nothing of the drive stays in memory, as on a computer with little of it
        vm.must_run("systemd-run --on-active=1 bash -c 'systemctl --no-block " + action +
                    "; for i in {1..8}; do echo 3 > /proc/sys/vm/drop_caches; sleep 0.2; done'")
        time.sleep(2.2)
        vmctl.qmp("device_del", {"id": "stick"})
        try:
            vm.process.wait(10)
        except subprocess.TimeoutExpired:
            raise Failed(f"{action} did not finish without the USB drive")


def scenario_encrypted(vm, arguments):
    install(vm, autologin=True, extra=f"ENCRYPT=1\nLUKS_PASS={DISK_PASSWORD}\n")
    vm.start("disk")
    time.sleep(40)
    vm.shot("disk-password")
    vm.type(DISK_PASSWORD)
    vm.wait()
    check(vm, arguments.version, "desktop")
    vm.shut_down()


def scenario_upgrade(vm, arguments):
    """The previous version with a changed setting and a file of the user, updated like a user does it."""
    install(vm, autologin=True)
    vm.start("disk")
    vm.wait()
    wait_until(lambda: vm.run(f"pgrep -u {USER} -x 'xfwm4|luxwm'")[0] == 0, 180, "no desktop in the old version")
    time.sleep(40)
    vm.shot("old-version")
    wallpaper = "/usr/share/backgrounds/luxos/luxos-sunrise.jpg"
    vm.must_run(vm.user_command(f"bash -c 'echo kept > ~/note.txt && luxos-appearance wallpaper {wallpaper}'",
                                 display="DISPLAY=:0"))
    update(vm, arguments.channel)

    vm.start("disk")
    vm.wait()
    check(vm, arguments.version, "after-update")
    step("checking the files and settings of the user")
    vm.must_run(f"grep -x kept /home/{USER}/note.txt")
    vm.must_run(f"grep {wallpaper} /home/{USER}/.config/luxos/appearance.conf")
    vm.shut_down()

    step("second start after the update")
    vm.start("disk")
    vm.wait()
    check(vm, arguments.version, "second-start")
    vm.shut_down()


# name: (function, options of test-vm.sh, its environment)
SCENARIOS = {"install": (scenario_install, [], {}), "bios": (scenario_bios, ["--bios"], {}),
             "encrypted": (scenario_encrypted, [], {}), "old-system": (scenario_old_system, [], {}),
             "unplugged": (scenario_unplugged, [], {"LUXOS_VM_USB": "1"}),
             "upgrade": (scenario_upgrade, [], {}), **thorough.SCENARIOS}


def save_logs(vm):
    """The journal of the machine for a failed run."""
    try:
        vm.shot("failed")
        _, journal = vm.run("journalctl -b --no-pager -p warning | tail -n 800; systemctl --failed --no-pager", timeout=60)
        (vm.out / "journal.log").write_text(journal)
    except Exception as error:
        print(f"no journal: {error}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("--iso", required=True, type=Path)
    parser.add_argument("--version", required=True, help="expected version after the scenario, for example 1.1")
    parser.add_argument("--channel", default="staging", help="update channel for the upgrade")
    parser.add_argument("--out", type=Path, default=Path("out/vm-test"))
    arguments = parser.parse_args()

    scenario, options, environment = SCENARIOS[arguments.scenario]
    out = (arguments.out / arguments.scenario).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "disk.qcow2").unlink(missing_ok=True)
    (out / "OVMF_VARS.fd").unlink(missing_ok=True)
    vm = Machine(out, arguments.iso.resolve(), options, environment)
    try:
        scenario(vm, arguments)
    except Exception as error:
        print(f"FAILED: {error}", file=sys.stderr, flush=True)
        save_logs(vm)
        return 1
    finally:
        vm.kill()
    step(f"{arguments.scenario}: passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
