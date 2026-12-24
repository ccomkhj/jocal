"""`jocal continue`: Pi with a handoff made from the last Claude Code session saved for this folder."""

import json
import os
import re
import unittest

from harness import JocalTest


def user(text, **extra):
    return {"type": "user", "message": {"role": "user", "content": text}} | extra


def assistant(*blocks):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def said(text):
    return {"type": "text", "text": text}


def used(tool, **args):
    return {"type": "tool_use", "name": tool, "input": args}


class Continue(JocalTest):
    def setUp(self):
        super().setUp()
        self.write_conf()
        self.start_runtime()
        self.root = os.path.realpath(self.project)

    def transcript(self, *records, name="a", age=0, config=None):
        folder = (config or self.home / ".claude") / "projects" / re.sub(r"[^A-Za-z0-9]", "-", self.root)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        when = path.stat().st_mtime - age
        os.utime(path, (when, when))
        return path

    def handoff(self, *args, **env):
        """The handoff Pi was started with."""
        r = self.jocal("continue", *args, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        pi = self.pi_run()
        self.assertIn(str(self.state / "pi" / "handoff.md"), pi["argv"])
        return pi["files"]["handoff.md"]

    def test_pi_gets_the_requests_files_and_last_turns(self):
        self.transcript(
            {"type": "ai-title", "aiTitle": "Fix the invoice parser"},
            user("Fix the invoice parser"),
            assistant({"type": "thinking", "thinking": "SECRET-THOUGHT"}, said("Looking at it."),
                      used("Read", file_path=f"{self.root}/src/parse.py"), used("Read", file_path=f"{self.root}/README.md")),
            user([{"type": "tool_result", "content": "TOOL-OUTPUT"}]),
            assistant(used("Edit", file_path=f"{self.root}/src/parse.py"), said("Fixed the date format.")),
            user([said("Now add a test")]))
        text = self.handoff()
        self.assertIn("- Fix the invoice parser\n- Now add a test", text)
        self.assertIn("Files it changed\n- src/parse.py", text)
        self.assertIn("Files it read\n- README.md", text)
        self.assertIn("Assistant: Fixed the date format.\n\nUser: Now add a test", text)
        self.assertNotIn("SECRET-THOUGHT", text)
        self.assertNotIn("TOOL-OUTPUT", text)

    def test_it_says_which_session_and_keeps_the_local_instructions(self):
        self.transcript({"type": "ai-title", "aiTitle": "Fix the parser"}, user("hi"), age=7200)
        r = self.jocal("continue")
        self.assertIn('continuing "Fix the parser", last active 2 hours ago', r.stderr)
        self.assertEqual(self.pi_run()["argv"].count("--append-system-prompt"), 2)

    def test_the_newest_session_with_a_turn_wins(self):
        self.transcript(user("yesterday"), name="old", age=100)
        self.transcript(user("newer"), name="new", age=50)
        self.transcript({"type": "mode"}, user("caveat", isMeta=True), name="blank")
        text = self.handoff()
        self.assertIn("- newer", text)
        self.assertNotIn("yesterday", text)

    def test_what_claude_code_wrote_itself_is_no_request(self):
        self.transcript(
            user("<command-message>x</command-message>\n<command-name>/plan</command-name>\n<command-args>the export</command-args>"),
            user("<command-name>/clear</command-name><command-args></command-args>"),
            user("<bash-stdout>BASH-OUT</bash-stdout>"), user("<task-notification>NEWS</task-notification>"),
            user("[Request interrupted by user]"), user("side work", isSidechain=True),
            user("<system-reminder>RULES</system-reminder>go on"))
        text = self.handoff()
        self.assertIn("- /plan the export\n- go on\n", text)
        for dropped in ("/clear", "BASH-OUT", "NEWS", "interrupted", "side work", "RULES"):
            self.assertNotIn(dropped, text)

    def test_after_a_compaction_its_summary_stands_for_the_earlier_turns(self):
        self.transcript(user("BEFORE"), user("we built the importer", isCompactSummary=True), user("AFTER"))
        text = self.handoff()
        self.assertIn("we built the importer", text)
        self.assertIn("- AFTER", text)
        self.assertNotIn("BEFORE", text)

    def test_a_long_session_is_cut_to_the_first_and_the_latest(self):
        turns = [r for i in range(300) for r in (user(f"request {i} " + "x" * 2000), assistant(
            said(f"reply {i} " + "y" * 3000), used("Edit", file_path=f"{self.root}/dir/file{i}.py")))]
        self.transcript(user("s" * 9000, isCompactSummary=True), *turns)
        text = self.handoff()
        self.assertLess(len(text), 9000)
        for kept in ("- request 0 ", "- request 299 ", "Assistant: reply 299 ", "file299.py"):
            self.assertIn(kept, text)
        self.assertNotIn("request 100 ", text)

    def test_a_half_written_last_line_is_skipped(self):
        path = self.transcript(user("hello there"))
        with open(path, "a") as f:
            f.write('{"type": "assist')
        self.assertIn("- hello there", self.handoff())

    def test_claude_config_dir_is_followed(self):
        other = self.tmp / "claude-elsewhere"
        self.transcript(user("from elsewhere"), config=other)
        self.assertIn("from elsewhere", self.handoff(CLAUDE_CONFIG_DIR=str(other)))

    def test_pi_args_and_the_model_key_pass_through(self):
        self.transcript(user("hi"))
        self.handoff("--9b", "-p", "go on")
        argv = self.pi_run()["argv"]
        self.assertEqual(argv[-2:], ["-p", "go on"])
        self.assertIn("local/Qwen3.5-9B-MLX-4bit", argv)

    def test_explain_shows_the_handoff_and_starts_nothing(self):
        self.transcript(user("the task at hand"))
        out = self.jocal("continue", "--explain").stdout
        self.assertIn("handoff: ", out)
        self.assertIn("- the task at hand", out)
        self.assertIsNone(self.pi_run())

    def test_plain_pi_gets_no_handoff(self):
        self.transcript(user("hi"))
        self.jocal("continue")
        self.jocal("pi")
        self.assertNotIn(str(self.state / "pi" / "handoff.md"), self.pi_run()["argv"])

    def test_with_no_session_for_the_folder_nothing_starts(self):
        r = self.jocal("continue")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"no Claude Code session to continue for {self.root}", r.stderr)
        self.assertIsNone(self.pi_run())
        self.assertEqual(self.leases(), [])


if __name__ == "__main__":
    unittest.main()
