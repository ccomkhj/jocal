"""`jocal write`: what a spoken request asks for, as one JSON line, for the dictation app. The model is loaded before the
request is there, runs on this machine only, and nothing of the request or the reply shows up in a message."""

import json
import os
import shutil
import signal
import subprocess
import unittest

from harness import JOCAL, JocalTest, free_port

SECRET = "Zoë Müller owes 1234.50"


def asked(request, selection=None):
    return json.dumps({"request": request, "selection": selection})


class Write(JocalTest):
    def setUp(self):
        super().setUp()
        self.shared_port, self.port = self.port, free_port()   # its runtime is its own, and so is where that lives
        self.state = self.state / "write"
        self.write_conf()

    def write_conf(self, extra=""):
        super().write_conf(f"PORT={self.shared_port}\nWRITE_PORT={self.port}\n{extra}")

    def started(self, **env):
        """A `jocal write` whose stdin is still open, as while the user speaks."""
        proc = subprocess.Popen([str(JOCAL), "write"], env=self.env | env, cwd=self.project, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            self.addCleanup(stream.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        return proc

    def assert_gone(self):
        self.assertEqual(self.leases(), [])
        self.assertFalse(self.runtime_answers())

    def assert_failed(self, r, status, why):
        self.assertEqual(r.returncode, status, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn(why, r.stderr)
        self.assertNotIn("Müller", r.stderr)
        self.assertNotIn("fake reply", r.stderr)
        self.assert_gone()

    def test_the_model_is_loaded_while_the_request_is_still_awaited(self):
        proc = self.started()
        self.wait_for(self.messages, "the warm-up")
        [warm_up] = self.messages()
        self.assertEqual(warm_up["max_tokens"], 1)
        out, err = proc.communicate(asked("tell Anna hello"), timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(json.loads(out), {"text": "fake reply 2"})
        request = self.messages()[1]
        self.assertIn("tell Anna hello", request["messages"][0]["content"])
        self.assertNotIn("<selection>", request["messages"][0]["content"])
        self.assertTrue(request["system"])
        self.assert_gone()

    def test_the_reply_comes_before_the_runtime_is_stopped(self):
        proc = self.started(FAKE_OMLX_TERM_DELAY="3")
        proc.stdin.write(asked("hi"))
        proc.stdin.close()
        self.assertEqual(json.loads(proc.stdout.readline()), {"text": "fake reply 2"})
        self.assertIsNone(proc.poll())
        self.assertTrue(self.runtime_answers())

    def test_a_signal_while_the_runtime_is_stopped_does_not_leave_it_running(self):
        proc = self.started(FAKE_OMLX_TERM_DELAY="1")
        self.wait_for(self.messages, "the warm-up")
        runtime = self.omlx_pid()
        proc.stdin.close()
        self.wait_for(lambda: self.omlx_pid() is None, "the stop to begin")
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=20)
        with self.assertRaises(ProcessLookupError):   # jocal is gone only once the model is
            os.kill(runtime, 0)

    def test_the_selection_goes_along(self):
        for selection in (SECRET, "  two\nlines  "):
            r = self.jocal("write", input=asked("make it formal", selection))
            self.assertEqual(r.returncode, 0, r.stderr)
            prompt = self.messages()[-1]["messages"][0]["content"]
            self.assertIn(f"<selection>\n{selection}\n</selection>", prompt)
            self.assertIn("make it formal", prompt)

    def test_a_blank_selection_is_none(self):
        self.jocal("write", input=asked("hi", " \n"))
        self.assertNotIn("<selection>", self.messages()[-1]["messages"][0]["content"])

    def test_a_closed_stdin_is_a_cancelled_request(self):
        r = self.jocal("write", input="")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.assertEqual(len(self.messages()), 1)
        self.assert_gone()

    def test_a_failed_warm_up_is_not_the_end(self):
        r = self.jocal("write", input=asked("hi"), FAKE_MESSAGES_FAIL_AT="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"text": "fake reply 2"})

    def test_a_cut_reply_is_a_failure(self):
        self.assert_failed(self.jocal("write", input=asked(SECRET), FAKE_MESSAGES_STOP="max_tokens"), 1, "too long")

    def test_a_refusal_or_a_lost_runtime_quotes_nothing(self):
        r = self.jocal("write", input=asked("hi", SECRET), FAKE_MESSAGES_FAIL_AT="2")
        self.assert_failed(r, 1, "refused the request (500)")
        self.assertNotIn("fake failure", r.stderr)
        (self.record / "messages.jsonl").unlink()
        self.assert_failed(self.jocal("write", input=asked("hi", SECRET), FAKE_MESSAGES_DIE_AFTER="1"), 1, "can't reach")

    def test_what_it_cannot_use_is_refused_without_a_request(self):
        for text, why in ((asked("shorten", SECRET * 5000), "too long"), (asked(" "), "reads"), (SECRET, "reads"),
                          ('"Müller"', "reads"), ('{"selection": null}', "reads"), (asked("hi", 5), "reads")):
            (self.record / "messages.jsonl").unlink(missing_ok=True)
            self.assert_failed(self.jocal("write", input=text), 2, why)
            self.assertEqual(len(self.messages()), 1)

    def test_a_signal_releases_the_lease_and_stops_the_runtime(self):
        proc = self.started()
        self.wait_for(self.messages, "the warm-up")
        self.assertEqual(self.leases(), [str(proc.pid)])
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=20), 143)
        self.assertEqual(proc.stdout.read(), "")
        self.assert_gone()

    def test_it_stays_on_this_machine_whatever_remote_says(self):
        self.write_conf("REMOTE=studio")
        r = self.jocal("write", "--9b", input=asked("hi"), JOCAL_API_KEY="jk_secret")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("9B", self.messages()[-1]["model"])
        self.assertNotIn("jk_secret", (self.record / "auth.jsonl").read_text())
        self.assertEqual(self.jocal("write", "--remote", "studio", input=asked("hi")).returncode, 2)

    def test_it_never_thinks_first_whatever_the_config_says(self):
        self.write_conf('THINK_MODELS="4b"')
        self.jocal("write", input=asked("hi"))
        self.assertEqual([m["thinking"]["type"] for m in self.messages()], ["disabled"] * 2)

    def test_the_runtime_keeps_no_prompt_on_disk(self):
        self.jocal("write", input=asked("hi", SECRET))
        [serve] = self.omlx_calls()
        self.assertIn("--no-cache", serve["argv"])
        self.assertNotIn("--paged-ssd-cache-dir", serve["argv"])

    def test_a_session_keeps_its_own_runtime(self):
        session = self.start_session_elsewhere()
        r = self.jocal("write", input=asked("hi"))
        self.assertEqual(json.loads(r.stdout), {"text": "fake reply 2"}, r.stderr)
        self.assertEqual(len(self.omlx_calls()), 2)
        self.assert_gone()
        self.assertIsNone(session.poll())

    def start_session_elsewhere(self):
        mine, self.state = self.state, self.state.parent
        try:
            return self.start_session()
        finally:
            self.state = mine

    def test_a_request_while_the_last_one_still_stops_its_runtime(self):
        first = self.started(FAKE_OMLX_TERM_DELAY="1.5")
        first.stdin.write(asked("hi"))
        first.stdin.close()
        first.stdout.readline()
        self.wait_for(lambda: self.omlx_pid() is None, "the stop to begin")
        r = self.jocal("write", input=asked("hi again"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["text"])

    def test_another_program_on_its_port_gets_nothing(self):
        self.start_runtime()
        r = self.jocal("write", input=asked("hi", SECRET))
        self.assertEqual(r.returncode, 1)
        self.assertIn("WRITE_PORT", r.stderr)
        self.assertEqual(self.messages(), [])

    @unittest.skipUnless(shutil.which("sandbox-exec"), "needs macOS's sandbox-exec")
    def test_it_cannot_reach_the_network(self):
        probe = self.tmp / "omlx"
        probe.write_text('#!/bin/sh\n/usr/bin/nc -z -w 2 1.1.1.1 443; echo $? >"$FAKE_RECORD/nc"\n'
                         '/usr/bin/nc -v -z -w 2 1.1.1.1 443 2>>"$FAKE_RECORD/nc"\nexit 1\n')
        probe.chmod(0o755)
        self.jocal("write", input=asked("hi"), OMLX_BIN=str(probe))
        self.assertIn("Operation not permitted", (self.record / "nc").read_text())

    def test_an_argument_it_does_not_know_starts_nothing(self):
        for args in (["hi"], ["--explain"], ["--4b", "-x"]):
            r = self.jocal("write", *args, input=asked("hi"))
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("usage: jocal write", r.stderr)
        self.assertEqual(self.omlx_calls(), [])


if __name__ == "__main__":
    unittest.main()
