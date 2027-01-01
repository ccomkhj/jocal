"""The dictation app's own code, with the real Swift compiler: its state machine and text rules, and that it compiles."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import REPO

SWIFTC, MACHINE = "/usr/bin/swiftc", REPO / "dictate" / "machine.swift"


def has_swiftc():
    try:
        return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode == 0 and Path(SWIFTC).exists()
    except FileNotFoundError:   # not a Mac
        return False


@unittest.skipUnless(has_swiftc(), "needs swiftc (xcode-select --install)")
class App(unittest.TestCase):
    def run_ok(self, *cmd):
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_the_machine_makes_every_transition(self):
        with tempfile.TemporaryDirectory(prefix="jocal-test-") as tmp:
            program = Path(tmp) / "machine_test"
            self.run_ok(SWIFTC, MACHINE, REPO / "tests" / "machine_test.swift", "-o", program)
            self.assertIn("ok:", self.run_ok(program).stdout)

    def test_the_app_compiles_without_a_warning(self):
        r = self.run_ok(SWIFTC, "-typecheck", MACHINE, REPO / "dictate" / "main.swift")
        self.assertEqual(r.stderr, "")
