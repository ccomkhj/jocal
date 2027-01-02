"""`jocal dictate`: builds the dictation app when its sources changed, and starts it with the config as it is now."""

import os
import plistlib
import shutil
import signal
import subprocess

from harness import FAKES, REPO, JocalTest


class DictateTest(JocalTest):
    def setUp(self):
        super().setUp()
        for name in ("tccutil", "open", "codesign"):   # the real ones would change this Mac's settings and screen
            self.assertEqual(shutil.which(name, path=self.env["PATH"]), str(FAKES / name))
        speech = self.tmp / "speech"
        speech.mkdir()
        (speech / "tiny.bin").write_text("weights")
        self.speech_conf = f'SPEECH_DIR={speech}\nPIN_SPEECH="org/whisper@c1:tiny.bin"\n'
        self.conf()
        self.dir = self.state / "dictate"
        self.app = self.dir / "jocal-dictate.app"

    def tearDown(self):
        for pid in self.pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        super().tearDown()

    def conf(self, extra=""):
        self.write_conf(self.speech_conf + extra)

    def pids(self):
        path = self.record / "app.pids"
        return [int(line) for line in path.read_text().splitlines()] if path.exists() else []

    def running(self):
        """The started apps that still run."""
        states = {pid: subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
                  for pid in self.pids()}
        return [pid for pid, state in states.items() if state.strip() and not state.startswith("Z")]

    def started_with(self):
        """What the last start passed: the app's environment and its arguments."""
        argv = self.calls("open.calls")[-1]
        env = dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "--env")
        args = argv[argv.index("--args") + 1:]
        return env, dict(zip(args[::2], args[1::2]))


class Start(DictateTest):
    def test_the_app_is_built_signed_and_started(self):
        r = self.jocal("dictate")
        self.assertEqual(r.returncode, 0, r.stderr)
        sources = [a for a in self.calls("swiftc.calls")[0] if a.endswith(".swift")]
        self.assertEqual(sorted(sources), sorted(str(p) for p in (REPO / "dictate").iterdir()))
        self.assertEqual(self.calls("codesign.calls")[0][:3], ["--force", "--sign", "-"])
        self.assertIn(str(self.app), self.calls("open.calls")[0])
        self.assertEqual(len(self.running()), 1)
        self.assertIn("hold right-command", r.stdout)
        self.assertIn("Accessibility", r.stderr)
        plist = plistlib.loads((self.app / "Contents" / "Info.plist").read_bytes())
        self.assertTrue(plist["LSUIElement"] and plist["NSMicrophoneUsageDescription"])
        self.assertEqual(self.dir.stat().st_mode & 0o777, 0o700)

    def test_it_gets_what_an_app_has_no_shell_to_give_it_and_the_config(self):
        self.conf('DICTATE_KEY=right-option\nDICTATE_NEVER="com.a.one\n  com.b.two"\nDICTATE_ALWAYS="com.c.three\n  com.d.four"')
        self.jocal("dictate", WHISPER_BIN="whisper-cli")
        env, args = self.started_with()
        self.assertEqual(env, {"PATH": self.env["PATH"], "JOCAL_CONFIG": str(self.config), "JOCAL_STATE": str(self.state),
                               "WHISPER_BIN": "whisper-cli"})
        self.assertEqual(args, {"--key": "right-option", "--never": "com.a.one com.b.two",
                                "--always": "com.c.three com.d.four", "--jocal": str(REPO / "jocal")})

    def test_by_default_it_types_in_terminals_and_holds_back_nowhere(self):
        self.jocal("dictate")
        args = self.started_with()[1]
        self.assertEqual(args["--never"], "")
        for app in ("com.apple.Terminal", "com.googlecode.iterm2", "net.kovidgoyal.kitty"):
            self.assertIn(app, args["--always"].split(" "))

    def test_a_second_run_restarts_it_with_the_new_config_and_builds_nothing(self):
        self.jocal("dictate")
        first = self.running()
        (self.record / "tccutil.calls").unlink()
        self.conf("DICTATE_KEY=right-control")
        r = self.jocal("dictate")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.started_with()[1]["--key"], "right-control")
        self.assertEqual(len(self.running()), 1)
        self.assertNotEqual(self.running(), first)
        self.assertEqual(len(self.calls("swiftc.calls")), 1)
        self.assertEqual(self.calls("tccutil.calls"), [])
        self.assertNotIn("Accessibility", r.stderr)

    def test_it_starts_at_login_only_when_asked(self):
        plist = self.home / "Library" / "LaunchAgents" / "io.github.ccomkhj.jocal-dictate.plist"
        self.jocal("dictate")
        self.assertFalse(plist.exists())
        self.conf("DICTATE_AT_LOGIN=yes")
        r = self.jocal("dictate")
        self.assertEqual(r.returncode, 0, r.stderr)
        job = plistlib.loads(plist.read_bytes())
        self.assertEqual(job["ProgramArguments"], [str(REPO / "jocal"), "dictate"])
        self.assertTrue(job["RunAtLoad"])
        self.assertEqual(job["EnvironmentVariables"], {"PATH": self.env["PATH"], "JOCAL_CONFIG": str(self.config), "JOCAL_STATE": str(self.state)})
        self.conf()
        self.jocal("dictate")
        self.assertFalse(plist.exists())
        self.conf("DICTATE_AT_LOGIN=maybe")
        self.assertEqual(self.jocal("dictate").returncode, 2)

    def test_a_recording_a_crash_left_behind_is_deleted(self):
        self.jocal("dictate")
        (self.dir / "1.wav").write_text("sound")
        self.jocal("dictate", "off")
        self.assertEqual(list(self.dir.glob("*.wav")), [])


class Rebuild(DictateTest):
    """A copy of jocal whose app sources the test can change."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        for name in ("jocal", "jocal.conf", "LOCAL.md"):
            shutil.copy(REPO / name, self.repo)
        shutil.copytree(REPO / "dictate", self.repo / "dictate")
        self.dictate()

    def dictate(self, **env):
        return subprocess.run([str(self.repo / "jocal"), "dictate"], env=self.env | env, cwd=self.project,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)

    def change(self):
        with open(self.repo / "dictate" / "main.swift", "a") as f:
            f.write("// changed\n")

    def test_changed_sources_are_built_and_only_our_accessibility_grant_is_reset(self):
        (self.record / "tccutil.calls").unlink()
        self.change()
        r = self.dictate()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.calls("swiftc.calls")), 2)
        plist = plistlib.loads((self.app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(self.calls("tccutil.calls"), [["reset", "Accessibility", plist["CFBundleIdentifier"]]])
        self.assertIn("Accessibility again", r.stderr)
        self.assertEqual(len(self.running()), 1)

    def test_a_grant_that_could_not_be_reset_is_to_be_removed_by_hand(self):
        self.change()
        r = self.dictate(FAKE_TCCUTIL_EXIT="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("First remove the old jocal-dictate", r.stderr)

    def test_a_failed_build_leaves_the_running_app_and_its_permission_alone(self):
        (self.record / "tccutil.calls").unlink()
        before = self.running()
        self.change()
        for broken in ({"FAKE_SWIFTC_EXIT": "1"}, {"FAKE_CODESIGN_EXIT": "1"}):
            r = self.dictate(**broken)
            self.assertEqual(r.returncode, 1)
            self.assertIn("did not build", r.stderr)
            self.assertEqual(self.running(), before)
            self.assertEqual(self.calls("tccutil.calls"), [])
        self.assertEqual(self.dictate().returncode, 0)   # and the next run builds again
        self.assertNotEqual(self.running(), before)


class Off(DictateTest):
    def test_off_quits_it_and_status_says_which(self):
        self.assertIn("dictation: off", self.jocal("status").stdout.splitlines())
        self.jocal("dictate")
        self.assertIn("dictation: on", self.jocal("status").stdout.splitlines())
        r = self.jocal("dictate", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.running(), [])
        self.assertIn("dictation: off", self.jocal("status").stdout.splitlines())

    def test_off_when_it_is_not_running_succeeds(self):
        r = self.jocal("dictate", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.state.joinpath("dictate").exists())


class Refused(DictateTest):
    def refused(self, r, status, *why):
        self.assertEqual(r.returncode, status, r.stderr)
        for text in why:
            self.assertIn(text, r.stderr)
        self.assertEqual(self.calls("swiftc.calls") + self.calls("open.calls"), [])

    def test_any_other_argument_is_a_usage_error(self):
        for args in (["on"], ["off", "now"], ["--4b"]):
            self.refused(self.jocal("dictate", *args), 2, "usage: jocal dictate [off]")

    def test_an_unknown_key(self):
        self.conf("DICTATE_KEY=f5")
        self.refused(self.jocal("dictate"), 2, "DICTATE_KEY=f5", "right-option")

    def test_off_a_mac(self):
        self.refused(self.jocal("dictate", JOCAL_UNAME="Linux x86_64"), 2, "macOS")

    def test_everything_missing_is_named_at_once_with_its_command(self):
        self.write_conf(f"SPEECH_DIR={self.tmp}/none")
        r = self.jocal("dictate", WHISPER_BIN="/nonexistent/whisper-cli", FAKE_NO_XCODE="1")
        self.refused(r, 1, "brew install whisper-cpp", "jocal fetch speech", "xcode-select --install")
