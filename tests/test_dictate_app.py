"""The dictation app's own code, with the real Swift compiler: its state machine and text rules, the writer it starts and
the clipboard it lends, and that it compiles."""

import subprocess
import unittest
from pathlib import Path

from harness import JOCAL, REPO, JocalTest

SWIFTC, SOURCES, TESTS = "/usr/bin/swiftc", REPO / "dictate", REPO / "tests"


def has_swiftc():
    try:
        return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode == 0 and Path(SWIFTC).exists()
    except FileNotFoundError:   # not a Mac
        return False


@unittest.skipUnless(has_swiftc(), "needs swiftc (xcode-select --install)")
class App(JocalTest):
    def run_ok(self, *cmd, env=None):
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=180, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def built(self, *sources):
        program = self.tmp / "checks"
        self.run_ok(SWIFTC, *sources, "-o", program)
        return program

    def test_the_machine_makes_every_transition(self):
        program = self.built(SOURCES / "machine.swift", TESTS / "machine_test.swift")
        self.assertIn("ok:", self.run_ok(program).stdout)

    def test_the_writer_and_the_clipboard(self):
        self.write_conf()
        program = self.built(*(SOURCES / f"{name}.swift" for name in ("machine", "writer", "clipboard")), TESTS / "app_test.swift")
        self.run_ok(program, JOCAL, env=self.env | {"FAKE_OMLX_DELAY": "1.5"})   # a model that takes a while
        self.assertEqual(self.leases(), [])
        self.assertFalse(self.runtime_answers())

    def test_the_app_compiles_without_a_warning(self):
        r = self.run_ok(SWIFTC, "-typecheck", *SOURCES.glob("*.swift"))
        self.assertEqual(r.stderr, "")


if __name__ == "__main__":
    unittest.main()
