"""`jocal ask "<question>"`: one answer, about what is piped in. With --copy nothing of the input or the answer is
printed, on success or failure, as the caller may be a cloud session."""

import socket
import subprocess
import unittest

from harness import JOCAL, JocalTest

SECRET = "Zoë Müller owes 1234.50"


class Ask(JocalTest):
    def setUp(self):
        super().setUp()
        self.write_conf()

    def prompt(self):
        [request] = self.messages()
        return request["messages"][0]["content"]

    def clipboard(self):
        path = self.record / "clipboard"
        return path.read_text() if path.exists() else None

    def assert_usage(self, *args):
        r = self.jocal("ask", *args, input=SECRET)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("usage: jocal ask", r.stderr)
        self.assertEqual(self.omlx_calls(), [])

    def test_answers_about_what_is_piped_in(self):
        r = self.jocal("ask", "who owes money?", input=SECRET)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "fake reply 1\n")
        self.assertIn(SECRET, self.prompt())
        self.assertIn("who owes money?", self.prompt())

    def test_reads_a_redirected_file(self):
        path = self.project / "in.txt"
        path.write_text(SECRET)
        with open(path) as f:
            subprocess.run([str(JOCAL), "ask", "who?"], env=self.env, cwd=self.project, stdin=f, capture_output=True, timeout=20)
        self.assertIn(SECRET, self.prompt())

    def test_without_input_it_sends_the_question_alone(self):
        r = self.jocal("ask", "what is a monad?")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.prompt(), "what is a monad?")

    def test_a_socket_left_open_as_stdin_is_not_waited_for(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        r = subprocess.run([str(JOCAL), "ask", "hi"], env=self.env, cwd=self.project, stdin=theirs, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_copy_puts_the_answer_on_the_clipboard_and_prints_none_of_it(self):
        for args in (["--copy", "who?"], ["who?", "--copy"], ["--9b", "--copy", "who?"]):
            (self.record / "messages.jsonl").unlink(missing_ok=True)
            r = self.jocal("ask", *args, input=SECRET)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.clipboard(), "fake reply 1")
            self.assertNotIn("fake reply", r.stdout + r.stderr)
            self.assertNotIn("Müller", r.stdout + r.stderr)
            self.assertIn("answer copied", r.stdout)
        self.assertIn("9b on this Mac", r.stdout)

    def test_a_refusal_quotes_nothing_the_runtime_said(self):
        r = self.jocal("ask", "--copy", "who?", input=SECRET, FAKE_MESSAGES_FAIL_AT="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refused the request (500)", r.stderr)
        self.assertNotIn("fake failure", r.stderr)
        self.assertIsNone(self.clipboard())

    def test_a_failed_copy_fails_and_prints_no_answer(self):
        r = self.jocal("ask", "--copy", "who?", input=SECRET, FAKE_PBCOPY_EXIT="1")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("fake reply", r.stdout + r.stderr)

    def test_input_that_is_empty_too_big_or_not_text_is_refused_without_a_request(self):
        for text, says in (("", "is empty"), (" \n", "is empty"), ("é" * 90000, "jocal summarise"), ("x" * 900000, "jocal summarise")):
            r = self.jocal("ask", "who?", input=text)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn(says, r.stderr)
        r = subprocess.run([str(JOCAL), "ask", "who?"], env=self.env, cwd=self.project, input=b"%PDF \xff\xfe", capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"not UTF-8 text", r.stderr)
        self.assertEqual(self.messages(), [])

    def test_a_mistyped_flag_or_a_missing_question_starts_nothing(self):
        self.assert_usage()
        self.assert_usage("--copy")
        self.assert_usage("")
        self.assert_usage("--cpoy", "who?")
        self.assert_usage("--cpoy")
        self.assert_usage("who?", "what?")

    def test_web_flags_are_refused_as_ask_never_searches(self):
        for flag in ("--web", "--no-web"):
            r = self.jocal("ask", flag, "who?")
            self.assertEqual(r.returncode, 2)
            self.assertIn("never searches the web", r.stderr)
        self.assertEqual(self.messages(), [])

    def test_ask_leaves_thinking_to_the_config_and_summarise_turns_it_off(self):
        self.jocal("ask", "hi")
        doc = self.project / "doc.txt"
        doc.write_text("text")
        self.jocal("summarise", str(doc), "q")
        ask, *summarise = self.messages()
        self.assertNotIn("thinking", ask)
        self.assertTrue(summarise)
        for request in summarise:
            self.assertEqual(request["thinking"], {"type": "disabled"})

    def test_it_holds_a_lease_and_stops_the_runtime_it_started(self):
        r = self.jocal("ask", "hi", FAKE_LEASES_AT=str(self.state / "leases"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.messages()[0]["leases"])
        self.assertEqual(self.leases(), [])
        self.assertFalse(self.runtime_answers())


if __name__ == "__main__":
    unittest.main()
