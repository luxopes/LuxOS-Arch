"""Check that installing LSH lists its shells in /etc/shells, which pkexec needs before it asks for a password."""
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parent.parent


class Shells(unittest.TestCase):
    def test_bash_package_runs_the_script(self):
        # lsh is installed before bash, so only the bash package is sure to have /bin/sh for its script
        body = (PACKAGE / "PKGBUILD").read_text().split("package_bash() {")[1].split("\n}\n")[0]
        self.assertIn("install=lsh.install", body)

    def test_script_adds_each_shell_once(self):
        with tempfile.TemporaryDirectory() as work:
            shells = Path(work) / "shells"
            shells.write_text("/bin/sh\n/usr/bin/bash\n")
            script = (PACKAGE / "lsh.install").read_text().replace("/etc/shells", str(shells))
            # no programs in PATH: a new system does not have grep yet
            subprocess.run(["/bin/sh", "-c", script + "\npost_install; post_upgrade"], check=True, env={"PATH": ""})

            lines = shells.read_text().splitlines()
            self.assertEqual(len(lines), len(set(lines)))
            self.assertIn("/usr/bin/lsh", lines)


if __name__ == "__main__":
    unittest.main()
