"""luxos-share-picker: the list of screens and windows offered to an app that records the screen."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PICKER = Path(__file__).parent.parent / "files/bin/luxos-share-picker"
SOURCES = """Monitor: eDP-1 Built-in screen
Window: Notes (draft) (b073a3c6a2a70eeac821c6db0e689492)
Window: Notes (draft) (00000000000000000000000000000001)
"""


class SharePicker(unittest.TestCase):
    def pick(self, answer):
        with tempfile.TemporaryDirectory() as tmp:
            rofi = Path(tmp) / "rofi"
            rofi.write_text(f"#!/bin/bash\ncat > {tmp}/list\n{answer}\n")
            rofi.chmod(0o755)
            env = {"PATH": f"{tmp}:/usr/bin", "LANG": "C.UTF-8", "HOME": tmp}
            done = subprocess.run([PICKER], input=SOURCES, env=env, capture_output=True, text=True, timeout=10)
            return done, (Path(tmp) / "list").read_text().splitlines()

    def test_shows_readable_names_and_returns_the_chosen_source(self):
        done, shown = self.pick("echo 2")
        self.assertEqual(shown, ["Screen: eDP-1 Built-in screen", "Window: Notes (draft)", "Window: Notes (draft)"])
        self.assertEqual(done.stdout, SOURCES.splitlines()[2] + "\n")

    def test_escape_shares_nothing(self):
        done, _ = self.pick("exit 1")
        self.assertEqual((done.returncode, done.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
