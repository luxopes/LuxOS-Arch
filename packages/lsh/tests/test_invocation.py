"""Verify that the same binary runs in LSH, Bash, POSIX sh and restricted Bash modes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BINARY = os.environ.get("LSH_BUILD_BINARY")


@unittest.skipUnless(BINARY, "run via the LSH package's check function")
class Invocation(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin", "LC_ALL": "C", "TERM": "linux"}
        for name in ("lsh", "bash", "sh", "rbash"):
            (self.home / name).symlink_to(BINARY)

    def run_shell(self, name, *args):
        return subprocess.run([self.home / name, *args], env=self.env, cwd=self.home,
                              text=True, capture_output=True, check=True, timeout=15).stdout

    def test_selects_personality_by_name(self):
        self.assertIn("Lux Shell", self.run_shell("lsh", "--version"))
        for name in ("bash", "sh", "rbash"):
            self.assertTrue(self.run_shell(name, "--version").startswith("GNU bash, version "))
            self.assertEqual(self.run_shell(name, "-c", 'type about >/dev/null 2>&1 || echo absent'), "absent\n")
        self.assertEqual(self.run_shell("sh", "-c", '[[ -o posix ]] && echo posix'), "posix\n")
        self.assertEqual(self.run_shell("rbash", "-c", 'cd / 2>/dev/null || echo restricted'), "restricted\n")
        self.assertEqual(self.run_shell("bash", "-c", 'x=(one two); echo "${x[1]}"'), "two\n")

    def test_rc_keeps_existing_bash_and_lsh_settings_separate(self):
        for name in ("bash", "lsh"):
            (self.home / f".{name}rc").write_text(f"PERSONAL_RC={name}\n")
            self.assertEqual(self.run_shell(name, "-ic", 'printf "%s" "$PERSONAL_RC"'), name)

    def test_compatibility_modes_honor_script_interpreters(self):
        plain = self.home / "plain"
        plain.write_text("echo script\n")
        plain.chmod(0o755)
        self.assertEqual(self.run_shell("bash", "-c", "./plain"), "script\n")
        script = self.home / "script.lsl"
        script.write_text("#!/bin/sh\necho script\n")
        script.chmod(0o755)
        self.assertEqual(self.run_shell("bash", "-c", "./script.lsl"), "script\n")
        self.assertEqual(self.run_shell("sh", "-c", "./script.lsl"), "script\n")

    def test_bash_does_not_clean_up_lsh_session(self):
        session = self.home / "session.lsl"
        session.touch()
        self.run_shell("bash", "-ic", '_lsh_lsl_file="$HOME/session.lsl"')
        self.assertTrue(session.exists())
