#!/usr/bin/env python3
"""Tests whole LuxOS in a QEMU virtual machine: installation, first start, update from the previous version.

    scripts/vm-test/run.py install   --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py bios      --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py encrypted --iso luxos-1.1.0.iso --version 1.1
    scripts/vm-test/run.py upgrade   --iso luxos-1.0.7.iso --version 1.1 --channel staging

GitHub Actions runs all of them (.github/workflows/vm-test.yml). Every scenario has to pass before a
release, see CONTRIBUTING.md. Needs KVM and about 4 GB of free memory; the disk, screenshots and logs
stay in --out.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))
import vmctl  # noqa: E402

USER = "tester"
PASSWORD = "luxos"
DISK_PASSWORD = "secret"
WIDTH, HEIGHT = 1280, 800
INSTALL_CONFIG = f"""LOCALE=cs_CZ.UTF-8
XKB_LAYOUT=cz
TIMEZONE=Europe/Prague
DISK=/dev/vda
DISK_MODE=erase
BOOTLOADER=auto
USERNAME={USER}
FULLNAME="Test User"
PASSWORD={PASSWORD}
HOSTNAME_SEL=luxos-test
CARE_MODE=classic
COUNTME=0
SECUREBOOT_ENROLL=no
"""


class Failed(Exception):
    pass


def step(text):
    print(f"==> {text}", flush=True)


def wait_until(condition, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(3)
    raise Failed(f"timeout after {seconds} s: {what}")


class Machine:
    def __init__(self, out, iso, options):
        self.out = out
        self.iso = iso
        self.options = options
        self.process = None
        self.shots = 0
        vmctl.T = str(out)

    def start(self, mode, touch=False):
        step(f"starting the machine from the {'ISO' if mode == 'live' else 'disk'}")
        env = dict(os.environ, LUXOS_VM_DIR=str(self.out), LUXOS_VM_ISO=str(self.iso),
                   LUXOS_VM_SERIAL=str(self.out / f"serial-{mode}.log"))
        if touch:
            env["LUXOS_VM_TOUCH"] = "1"
        with open(self.out / "qemu.log", "a") as log:
            self.process = subprocess.Popen([str(SCRIPTS / "test-vm.sh"), mode, "--headless", *self.options],
                                            env=env, stdout=log, stderr=log)

    def answers(self):
        if self.process.poll() is not None:
            raise Failed("QEMU ended, see qemu.log")
        try:
            vmctl.qga("guest-ping", timeout=5)
        except Exception:
            return False
        return True

    def wait(self, seconds=300):
        wait_until(self.answers, seconds, "the system does not start")

    def run(self, command, timeout=600):
        code, output, errors = vmctl.gexec(command, timeout=timeout)
        return code, output + errors

    def must_run(self, command, timeout=600):
        code, output = self.run(command, timeout)
        if code != 0:
            raise Failed(f"{command!r} ended with {code}:\n{output[-4000:]}")
        return output

    def user_command(self, command, display="WAYLAND_DISPLAY=wayland-0"):
        return (f"runuser -u {USER} -- env HOME=/home/{USER} XDG_RUNTIME_DIR=/run/user/1000 {display} "
                f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus {command}")

    def put(self, text, path):
        source = self.out / "put.tmp"
        source.write_text(text)
        self.vmctl("put", str(source), path)
        source.unlink()

    def vmctl(self, *arguments):
        env = dict(os.environ, LUXOS_VM_DIR=str(self.out))
        subprocess.run([str(SCRIPTS / "vmctl.py"), *arguments], env=env, check=True, stdout=subprocess.DEVNULL)

    def type(self, text):
        self.vmctl("keys", text)
        self.vmctl("key", "ret")

    def shot(self, name):
        self.shots += 1
        self.vmctl("shot", str(self.out / f"{self.shots:02}-{name}.png"))

    def shut_down(self):
        step("shutting down")
        try:
            self.run("systemctl poweroff", timeout=10)
        except Exception:
            pass        # the machine may turn off before it answers
        try:
            self.process.wait(120)
        except subprocess.TimeoutExpired:
            self.shot("does-not-turn-off")
            raise Failed("the system does not turn off")

    def kill(self):
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()


def install(vm, autologin, extra=""):
    vm.start("live")
    vm.wait()
    wait_until(lambda: vm.run("curl -fsS -o /dev/null https://luxos.lux-ai.cz/")[0] == 0, 120, "no network in the live system")
    vm.shot("live")
    step("installing")
    vm.put(INSTALL_CONFIG + f"AUTOLOGIN={int(autologin)}\n{extra}", "/root/install.conf")
    code, output = vm.run("luxos-install --config /root/install.conf --yes", timeout=2400)
    (vm.out / "install.log").write_text(output)
    if code != 0:
        raise Failed(f"the installer ended with {code}:\n{output[-4000:]}")
    vm.shut_down()


def session_runs(vm, compositor):
    return vm.run(f"pgrep -u {USER} -x {compositor}")[0] == 0


def log_in(vm):
    """The sign-in screen: the user is selected already, so only the password is needed."""
    wait_until(lambda: vm.run("pgrep -f luxos-greeter")[0] == 0, 120, "no sign-in screen")
    time.sleep(8)
    vm.shot("sign-in")
    vm.type(PASSWORD)


def check(vm, version, name):
    wait_until(lambda: session_runs(vm, "luxwm"), 120, "no desktop after signing in")
    # services of the session and the welcome window need a while on a slow machine
    time.sleep(40)
    vm.shot(name)
    vm.put((HERE / "check-system.sh").read_text(), "/root/check-system.sh")
    code, output = vm.run(f"bash /root/check-system.sh {version} {USER}")
    print(output, flush=True)
    if code != 0:
        raise Failed(f"checks failed ({name})")


def windows(vm):
    return json.loads(vm.must_run(vm.user_command("/usr/lib/luxos/luxos-input windows")))["windows"]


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


def update(vm, channel):
    step(f"updating from {channel}")
    vm.must_run(f"/usr/lib/lux/lux-config set-channel {channel}")
    code, output = vm.run("lux update -y", timeout=2400)
    (vm.out / "update.log").write_text(output)
    if code != 0:
        raise Failed(f"lux update ended with {code}:\n{output[-4000:]}")
    vm.shut_down()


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
    vm.shut_down()


def scenario_bios(vm, arguments):
    install(vm, autologin=True)
    vm.start("disk")
    vm.wait()
    check(vm, arguments.version, "desktop")
    vm.shut_down()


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


SCENARIOS = {"install": (scenario_install, []), "bios": (scenario_bios, ["--bios"]),
             "encrypted": (scenario_encrypted, []), "upgrade": (scenario_upgrade, [])}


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

    scenario, options = SCENARIOS[arguments.scenario]
    out = (arguments.out / arguments.scenario).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "disk.qcow2").unlink(missing_ok=True)
    (out / "OVMF_VARS.fd").unlink(missing_ok=True)
    vm = Machine(out, arguments.iso.resolve(), options)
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
