#!/usr/bin/env python3
"""Run in a disposable Podman container with greetd, Python and Linux-PAM."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile


def authenticate(binary, user, reply):
    parent, child = socket.socketpair(type=socket.SOCK_DGRAM)
    with parent, child:
        parent.settimeout(4)
        worker = subprocess.Popen([binary, "--session-worker", str(child.fileno())],
                                  pass_fds=(child.fileno(),), stderr=subprocess.DEVNULL)
        try:
            parent.send(json.dumps({"InitiateLogin": {
                "service": "luxos-test-cancel", "class": "User", "user": user,
                "authenticate": True, "tty": "Stdin", "source_profile": False, "listener_path": "",
            }}).encode())
            result = json.loads(parent.recv(4096))
            if "PamMessage" in result:
                assert result["PamMessage"]["style"] == "Secret", result
                parent.send(json.dumps(reply).encode())
                if reply == "Cancel":
                    worker.wait(timeout=4)
                    return None
                result = json.loads(parent.recv(4096))
            return result
        finally:
            if worker.poll() is None:
                worker.terminate()
            worker.wait(timeout=4)


def failures(directory, user):
    result = subprocess.check_output(["faillock", "--dir", directory, "--user", user], text=True)
    return sum(line.rstrip().endswith(" V") for line in result.splitlines())


def main(baseline, fixed):
    if os.geteuid() != 0 or not Path("/run/.containerenv").exists():
        raise SystemExit("Run only inside a disposable Podman container")
    users = ["luxpam-a", "luxpam-b"]
    for user in users:
        subprocess.run(["useradd", "--no-create-home", "--shell", "/bin/sh", user], check=True)
    subprocess.run(["chpasswd"], input="".join(f"{user}:fixture-password\n" for user in users),
                   text=True, check=True)
    with tempfile.TemporaryDirectory() as directory:
        Path("/etc/pam.d/luxos-test-cancel").write_text(
            f"auth requisite pam_faillock.so preauth silent dir={directory} deny=3\n"
            "auth [success=1 default=bad] pam_unix.so\n"
            f"auth [default=die] pam_faillock.so authfail dir={directory} deny=3\n"
            f"auth sufficient pam_faillock.so authsucc dir={directory} deny=3\n"
            "auth required pam_deny.so\naccount required pam_permit.so\n"
        )
        authenticate(baseline, users[0], "Cancel")
        assert failures(directory, users[0]) == 1, "baseline must record the unwanted failure"
        subprocess.run(["faillock", "--dir", directory, "--user", users[0], "--reset"], check=True)

        for user in users * 5:
            authenticate(fixed, user, "Cancel")
        assert all(failures(directory, user) == 0 for user in users)

        wrong = {"PamResponse": {"resp": "wrong"}}
        right = {"PamResponse": {"resp": "fixture-password"}}
        assert "Error" in authenticate(fixed, users[0], wrong)
        assert failures(directory, users[0]) == 1
        assert authenticate(fixed, users[0], right) == "Success"
        assert failures(directory, users[0]) == 0
        for _ in range(3):
            assert "Error" in authenticate(fixed, users[0], wrong)
        assert "Error" in authenticate(fixed, users[0], right)
        assert failures(directory, users[0]) == 3
        assert authenticate(fixed, users[1], right) == "Success"
        print("PAM: cancellation is uncounted, password failures and lockout are enforced")


if __name__ == "__main__":
    main(*sys.argv[1:])
