#!/usr/bin/env python3
"""LuxOS - Sporic dat (luxos-datasaver): rucni zapnuti a site, na kterych se Sporic dat zapne sam.

Falesny nmcli (PATH) vraci aktivni pripojeni ze souboru ACTIVE a zapisuje volani do LOG.

    python3 -m unittest packages/luxos-desktop/tests/test_luxos_datasaver.py -v
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "files", "bin", "luxos-datasaver")
I18N_SH = os.path.join(HERE, "..", "..", "luxos-i18n", "files", "i18n.sh")

FAKE_NMCLI = r'''#!/bin/bash
printf '%s\n' "nmcli $*" >>"$FAKE_DIR/log"
case "$*" in
  "-t -f UUID,TYPE connection show --active") cat "$FAKE_DIR/active" 2>/dev/null ;;
  "-t -f DEVICE,TYPE,STATE device") echo "wlan0:wifi:connected"; echo "lo:loopback:connected (externally)" ;;
  "-g GENERAL.METERED device show wlan0") cat "$FAKE_DIR/metered" 2>/dev/null || echo "no (guessed)" ;;
  "device modify wlan0 connection.metered "*) echo "${@: -1}" >"$FAKE_DIR/metered" ;;
esac
exit 0
'''


class DataSaver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="datasaver-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg = os.path.join(self.tmp, "config")
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "nmcli"), "w") as f:
            f.write(FAKE_NMCLI)
        os.chmod(os.path.join(bindir, "nmcli"), 0o755)
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read().replace("/usr/lib/luxos/i18n.sh", I18N_SH)
        self.script = os.path.join(bindir, "luxos-datasaver")
        with open(self.script, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(self.script, 0o755)
        self.env = {"PATH": bindir + ":/usr/bin:/bin", "HOME": self.tmp, "XDG_CONFIG_HOME": self.cfg,
                    "FAKE_DIR": self.tmp, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}

    def run_ds(self, *args):
        r = subprocess.run([self.script, *args], env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def connect(self, *uuids):
        with open(os.path.join(self.tmp, "active"), "w") as f:
            f.write("".join(f"{u}:802-11-wireless\n" for u in uuids))

    def state(self):
        p = os.path.join(self.cfg, "luxos", "datasaver")
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read().strip() or "manual"

    def metered(self):
        p = Path(self.tmp, "metered")
        return p.read_text().strip() if p.exists() else None

    def test_listed_network_turns_saver_on_and_off(self):
        self.connect("home-uuid")
        self.run_ds("network", "on", "phone-uuid")
        self.assertIsNone(self.state(), "jina sit: Sporic zustava vypnuty")
        self.assertEqual(self.run_ds("network", "status", "phone-uuid"), "on")
        self.assertEqual(self.run_ds("network", "status", "home-uuid"), "off")
        # pripojeni k hotspotu telefonu -> zapnuto samo, pripojeni merene
        self.connect("phone-uuid")
        self.run_ds("reapply")
        self.assertEqual(self.state(), "auto")
        self.assertEqual(self.run_ds("status"), "on")
        self.assertEqual(self.metered(), "yes")
        # zpet domu -> vypnuto, pripojeni uz neni merene
        self.connect("home-uuid")
        self.run_ds("reapply")
        self.assertIsNone(self.state())
        self.assertEqual(self.metered(), "no")

    def test_manual_saver_stays_after_leaving(self):
        self.run_ds("network", "on", "phone-uuid")
        self.connect("phone-uuid")
        self.run_ds("reapply")
        self.run_ds("on")                     # uzivatel ho zapnul sam -> uz neni "auto"
        self.connect("home-uuid")
        self.run_ds("reapply")
        self.assertEqual(self.state(), "manual")
        self.connect()
        self.run_ds("reapply")
        self.assertEqual(self.state(), "manual", "bez site se rucni Sporic nevypne")

    def test_turned_off_on_listed_network_stays_off_until_reconnect(self):
        self.run_ds("network", "on", "phone-uuid")
        self.connect("phone-uuid")
        self.run_ds("reapply")
        self.assertEqual(self.state(), "auto")
        self.run_ds("off")
        self.run_ds("reapply")                # napr. pripojena VPN: zadne nove zapnuti
        self.assertIsNone(self.state())
        self.connect("phone-uuid", "vpn-uuid")
        self.run_ds("reapply")
        self.assertIsNone(self.state())
        # odpojeni a nove pripojeni k teze siti -> znovu zapnuto
        self.connect("home-uuid")
        self.run_ds("reapply")
        self.connect("phone-uuid")
        self.run_ds("reapply")
        self.assertEqual(self.state(), "auto")

    def test_network_on_applies_now_and_off_restores(self):
        self.connect("phone-uuid")
        self.run_ds("network", "on", "phone-uuid")
        self.assertEqual(self.state(), "auto", "zapnuti pro aktivni sit plati hned")
        self.run_ds("network", "off", "phone-uuid")
        self.assertIsNone(self.state())
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "luxos", "datasaver-networks")))

    def test_list_keeps_other_networks_and_no_duplicates(self):
        self.run_ds("network", "on", "a-uuid")
        self.run_ds("network", "on", "b-uuid")
        self.run_ds("network", "on", "a-uuid")
        self.run_ds("network", "off", "b-uuid")
        with open(os.path.join(self.cfg, "luxos", "datasaver-networks")) as f:
            self.assertEqual(f.read().split(), ["a-uuid"])

    def test_no_list_keeps_old_behaviour(self):
        self.connect("home-uuid")
        self.run_ds("reapply")
        self.assertIsNone(self.state())
        log = Path(self.tmp, "log")
        self.assertNotIn("connection show --active", log.read_text() if log.exists() else "")
        self.run_ds("on")
        self.run_ds("reapply")
        self.assertEqual(self.state(), "manual")
        self.assertEqual(self.metered(), "yes")

    def test_rejects_bad_uuid(self):
        r = subprocess.run([self.script, "network", "on", "../x y"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "luxos", "datasaver-networks")))


if __name__ == "__main__":
    unittest.main()
