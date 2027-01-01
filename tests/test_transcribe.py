"""`jocal transcribe`: an audio file's words as one line on stdout, from a whisper-cli that ends with it."""

import json
import os
import signal
import subprocess

from harness import JOCAL, JocalTest


class Transcribe(JocalTest):
    def setUp(self):
        super().setUp()
        self.speech = self.tmp / "sp eech"   # a space, as a home folder may have
        self.speech.mkdir()
        (self.speech / "tiny.bin").write_text("weights")
        self.conf()
        self.audio = self.project / "a clip.wav"
        self.audio.write_text("sound")

    def conf(self, extra=""):
        self.write_conf(f'SPEECH_DIR="{self.speech}"\nPIN_SPEECH="org/whisper@c1:tiny.bin"\n{extra}')

    def whisper(self):
        path = self.record / "whisper.json"
        return json.loads(path.read_text()) if path.exists() else None

    def test_the_words_are_printed_as_one_line(self):
        r = self.jocal("transcribe", str(self.audio))
        self.assertEqual((r.returncode, r.stdout), (0, "Call Anna on Friday.\n"), r.stderr)
        self.assertEqual(self.whisper()["argv"], ["-m", str(self.speech / "tiny.bin"), "-f", str(self.audio),
                                                  "-l", "auto", "-nt", "-np"])

    def test_words_outside_ascii_and_glob_characters_survive(self):
        text = " voil\u00e0 * \uc548\ub155\ud558\uc138\uc694 "
        r = self.jocal("transcribe", str(self.audio), FAKE_WHISPER_TEXT=text, LANG="en_US.UTF-8")
        self.assertEqual(r.stdout, text.strip() + "\n")

    def test_no_words_are_an_empty_line(self):
        r = self.jocal("transcribe", str(self.audio), FAKE_WHISPER_TEXT="")
        self.assertEqual((r.returncode, r.stdout), (0, "\n"))

    def test_the_language_and_the_words_to_know_come_from_the_config(self):
        self.conf('DICTATE_LANGUAGE=de\nDICTATE_WORDS="Jocal, Qwen 3"')
        self.jocal("transcribe", str(self.audio))
        self.assertEqual(self.whisper()["argv"][4:], ["-l", "de", "-nt", "-np", "--prompt", "Jocal, Qwen 3"])

    def test_it_starts_no_runtime_and_takes_no_lease(self):
        self.jocal("transcribe", str(self.audio))
        self.assertEqual(self.omlx_calls(), [])
        self.assertEqual(self.leases(), [])

    def test_a_missing_file_or_a_wrong_call_is_exit_2(self):
        r = self.jocal("transcribe", "nope.wav")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no such file: nope.wav", r.stderr)
        for args in ([], ["--4b"], [str(self.audio), "more"]):
            r = self.jocal("transcribe", *args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("usage: jocal transcribe", r.stderr)

    def test_a_missing_whisper_cli_or_model_names_the_command_that_fixes_it(self):
        r = self.jocal("transcribe", str(self.audio), WHISPER_BIN="/nonexistent/whisper-cli")
        self.assertEqual(r.returncode, 1)
        self.assertIn("brew install whisper-cpp", r.stderr)
        (self.speech / "tiny.bin").unlink()
        r = self.jocal("transcribe", str(self.audio))
        self.assertEqual(r.returncode, 1)
        self.assertIn("jocal fetch speech", r.stderr)
        self.assertIsNone(self.whisper())

    def test_a_failed_run_says_why_and_prints_no_words(self):
        r = self.jocal("transcribe", str(self.audio), FAKE_WHISPER_EXIT="3",
                       FAKE_WHISPER_STDERR="error: failed to read audio file\nerror: 1 input file(s) failed")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr.splitlines()[-1], "jocal: whisper-cli failed: failed to read audio file")

    def test_an_argument_whisper_cli_refuses_is_a_failure_though_it_exits_0(self):
        r = self.jocal("transcribe", str(self.audio), FAKE_WHISPER_TEXT="",
                       FAKE_WHISPER_STDERR="error: unknown language 'klingon'\n\nusage: whisper-cli\n  options")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.splitlines()[-1], "jocal: whisper-cli failed: unknown language 'klingon'")

    def test_a_signal_ends_whisper_cli_too(self):
        proc = subprocess.Popen([str(JOCAL), "transcribe", str(self.audio)], cwd=self.project,
                                env=self.env | {"FAKE_WHISPER_WAIT": "1"}, stdout=subprocess.DEVNULL)
        self.wait_for(self.whisper, "whisper-cli to start")
        pid = self.whisper()["pid"]
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=10), 143)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
