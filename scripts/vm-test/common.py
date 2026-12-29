"""The virtual machine and the steps shared by the scenarios of run.py and thorough.py."""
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
    def __init__(self, out, iso, options, environment):
        self.out = out
        self.iso = iso
        self.options = options
        self.environment = environment
        self.process = None
        self.shots = 0
        vmctl.T = str(out)

    def start(self, mode, touch=False, clock=""):
        step(f"starting the machine from the {'ISO' if mode == 'live' else 'disk'}")
        env = dict(os.environ, LUXOS_VM_DIR=str(self.out), LUXOS_VM_ISO=str(self.iso),
                   LUXOS_VM_SERIAL=str(self.out / f"serial-{mode}.log"), LUXOS_VM_CLOCK=clock, **self.environment)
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

    def status(self):
        return vmctl.qmp("query-status")["status"]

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


def install(vm, autologin, extra="", prepare=None):
    vm.start("live")
    vm.wait()
    wait_until(lambda: vm.run("curl -fsS -o /dev/null https://luxos.lux-ai.cz/")[0] == 0, 120, "no network in the live system")
    vm.shot("live")
    if prepare:
        prepare(vm)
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


def update(vm, channel):
    step(f"updating from {channel}")
    vm.must_run(f"/usr/lib/lux/lux-config set-channel {channel}")
    code, output = vm.run("lux update -y", timeout=2400)
    (vm.out / "update.log").write_text(output)
    if code != 0:
        raise Failed(f"lux update ended with {code}:\n{output[-4000:]}")
    vm.shut_down()
