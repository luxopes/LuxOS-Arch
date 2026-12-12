"""luxos-realtime: spoustec kompozitoru, Docku a prepinace oken s prednosti na procesoru (bez opravneni, jako v CI)."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

PKG = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("gcc"), "chybi gcc")
class Realtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        # nahradni cile v docasne slozce: skutecny luxwm ani Dock se nikdy nespusti
        source = (PKG / "files/src/luxos-realtime.c").read_text()
        cls.allowed = re.findall(r'^\t"(/usr/[^"]+)",$', source, re.M)
        for path in cls.allowed:
            fake = cls.tmp / path.lstrip("/")
            if not path.endswith("luxos-switcher"):
                fake.parent.mkdir(parents=True, exist_ok=True)
                fake.write_text('#!/bin/sh\necho "started $0 $*"\n')
                fake.chmod(0o755)
            source = source.replace(f'"{path}"', f'"{fake}"')
        (cls.tmp / "rt.c").write_text(source)
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-o", str(cls.tmp / "rt"), str(cls.tmp / "rt.c")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def run_rt(self, *args):
        return subprocess.run([str(self.tmp / "rt"), *args], capture_output=True, text=True, timeout=10)

    def test_starts_allowed_program_without_capability(self):
        luxwm = str(self.tmp / "usr/bin/luxwm")
        r = self.run_rt(luxwm, "--intro", "x y")
        self.assertEqual((r.returncode, r.stdout), (0, f"started {luxwm} --intro x y\n"), r.stderr)

    def test_refuses_everything_else(self):
        for args in (("/usr/bin/id",), ("luxwm",), ()):
            r = self.run_rt(*args)
            self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertEqual(self.run_rt(str(self.tmp / "usr/lib/luxos/luxos-switcher")).returncode, 127, "chybejici program")
        self.assertEqual(self.run_rt("--check").returncode, 0)

    def test_everything_started_through_it_is_allowed(self):
        used = re.findall(r"^ExecStart=/usr/lib/luxos/luxos-realtime (\S+)", "\n".join(
            p.read_text() for p in (PKG / "files/systemd-user").glob("*.service")), re.M)
        session = (PKG / "files/bin/luxos-wayland-session").read_text()
        used += re.findall(r'^"\$\{rt\[@\]\}" (/\S+)', session, re.M)
        self.assertEqual(sorted(used), sorted(self.allowed))
        install = (PKG / "luxos-desktop.install").read_text()
        # jen permitted: s effective by spoustec bez opravneni v kontejneru vubec nesel spustit
        self.assertIn("setcap cap_sys_nice=p /usr/lib/luxos/luxos-realtime", install)
        for hook in ("post_install", "post_upgrade"):
            self.assertRegex(install, hook + r"\(\) \{.*_luxos_realtime;")


if __name__ == "__main__":
    unittest.main()
