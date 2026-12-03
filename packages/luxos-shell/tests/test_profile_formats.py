"""/etc/profile.d/luxos.sh: systemove formaty z /etc/locale.conf (LC_TIME/LC_PAPER... en_GB od instalatoru)
dostane relace i pres LightDM, ktery predava jen LANG - ne uzivatel s vlastnim jazykem nebo locale.conf."""
import os
import subprocess
import tempfile
import unittest

PROFILE = os.path.join(os.path.dirname(__file__), "..", "files", "profile.sh")


class ProfileFormats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.conf = os.path.join(t, "locale.conf")
        with open(self.conf, "w") as f:
            f.write('LANG=en_US.UTF-8\nLC_TIME=en_GB.UTF-8\nLC_PAPER="en_GB.UTF-8"\nLC_MEASUREMENT=en_GB.UTF-8\n')
        with open(PROFILE) as f:
            text = f.read().replace("/etc/locale.conf", self.conf)
        self.profile = os.path.join(t, "profile.sh")
        with open(self.profile, "w") as f:
            f.write(text)
        self.home = os.path.join(t, "home")
        os.makedirs(os.path.join(self.home, ".config"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_profile(self, lang, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "LANG": lang, **extra}
        out = subprocess.run(["sh", "-c", '. "$0"; for v in LC_TIME LC_PAPER LC_MEASUREMENT LC_MONETARY; do '
                              'eval "printf \'%s=%s\\n\' $v \\"\\${$v:-}\\""; done', self.profile],
                             env=env, capture_output=True, text=True, check=True).stdout
        return dict(line.split("=", 1) for line in out.splitlines())

    def test_system_formats(self):
        self.assertEqual(self.run_profile("en_US.UTF-8"), {"LC_TIME": "en_GB.UTF-8", "LC_PAPER": "en_GB.UTF-8",
                                                           "LC_MEASUREMENT": "en_GB.UTF-8", "LC_MONETARY": ""})

    def test_inherited_value_kept(self):
        self.assertEqual(self.run_profile("en_US.UTF-8", LC_TIME="C.UTF-8")["LC_TIME"], "C.UTF-8")

    def test_other_language_than_system(self):
        self.assertEqual(set(self.run_profile("cs_CZ.UTF-8").values()), {""})

    def test_user_locale_conf(self):
        with open(os.path.join(self.home, ".config", "locale.conf"), "w") as f:
            f.write("LANG=en_US.UTF-8\n")
        self.assertEqual(set(self.run_profile("en_US.UTF-8").values()), {""})

    def test_no_system_formats(self):
        with open(self.conf, "w") as f:
            f.write("LANG=en_US.UTF-8\n")
        self.assertEqual(set(self.run_profile("en_US.UTF-8").values()), {""})


if __name__ == "__main__":
    unittest.main()
