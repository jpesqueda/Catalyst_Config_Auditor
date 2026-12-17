"""Lightweight offline release tests for v1.5.0."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from catalyst_config_auditor import __version__, cli

RUNNING = """version 17.12
hostname TEST-SW
!
interface GigabitEthernet1/0/1
 description EXISTING
 switchport access vlan 10
 ip arp inspection trust
!
vlan 10
 name USERS
!
"""
STATUS = """Port      Name               Status       Vlan       Duplex  Speed Type
Gi1/0/1   WORKSTATION        connected    10         a-full  a-1000 10/100/1000BaseTX
Gi1/0/2   --                 notconnect   1          auto    auto 10/100/1000BaseTX
"""

class ReleaseValidation(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.back = self.root / "TEST-SW" / "Backups"
        self.back.mkdir(parents=True)
        self.config = self.back / "TEST-SW_running_Config.txt"
        self.config.write_text(RUNNING, encoding="utf-8")
        self.outputs = self.back / "Commands_Output.txt"
        self.outputs.write_text(
            "\n" + "=" * 68 + "\nshow interfaces status\n" + "=" * 68 + "\n" + STATUS,
            encoding="utf-8"
        )

    def run_cli(self, *flags):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(list(flags))

    def test_version(self):
        self.assertEqual(__version__, "1.5.0")
        with self.assertRaises(SystemExit) as observed:
            self.run_cli("--version")
        self.assertEqual(observed.exception.code, 0)

    def test_excel_offline_without_logs(self):
        self.assertEqual(self.run_cli("--excel", "--input", str(self.outputs), "--parser", "custom"), 0)
        self.assertEqual(len(list(self.back.glob("*.xlsx"))), 1)
        self.assertFalse(list(self.root.rglob("*.log")))

    def test_create_full_includes_unconfigured_port(self):
        self.assertEqual(self.run_cli("--create-full", "--from-config", str(self.config)), 0)
        folder = self.root / "TEST-SW" / "Variables"
        data = yaml.safe_load((folder / "var_interfaces.yaml").read_text(encoding="utf-8"))
        ports = {x["name"]: x for x in data["interfaces"]}
        self.assertEqual(ports["GigabitEthernet1/0/2"]["description"], "Change Me!")
        self.assertEqual(ports["GigabitEthernet1/0/2"]["access_vlan"], 1)
        self.assertEqual(ports["GigabitEthernet1/0/2"]["voice_vlan"], 2)
        self.assertTrue(ports["GigabitEthernet1/0/1"]["arp_trust"])
        self.assertNotIn("arp_limit_rate", str(data))
        self.assertTrue((folder / "TEST-SW_NEW_CONFIG.txt").exists())

    def test_logs_opt_in(self):
        self.assertEqual(self.run_cli("--excel", "--input", str(self.outputs), "--parser", "raw", "--logs"), 0)
        self.assertTrue(list(self.root.rglob("*.log")))

if __name__ == "__main__":
    unittest.main()
