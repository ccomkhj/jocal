"""Remotes: `jocal connect` and sessions on a model another machine shares, through a real key gate (share.py) in
front of the fake runtime, reached at http://127.0.0.1 the way a tailnet URL would be."""

import hashlib
import json
import subprocess
import sys
import unittest

from harness import REPO, JocalTest, free_port

KEY = "jk_test-key_123"


class Remote(JocalTest):
    def setUp(self):
        super().setUp()
        self.write_conf()
        self.start_runtime()   # the server machine's runtime: up, started by someone else
        self.gate = free_port()
        self.url = f"http://127.0.0.1:{self.gate}"
        share = self.tmp / "server"
        share.mkdir()
        (share / "keys").write_text(f"me\t{hashlib.sha256(KEY.encode()).hexdigest()}\t2026-12-11\n")
        self.info = {"models": [["4b", "Remote-4B"], ["14b", "Remote-14B"]], "ctx": 65536, "max_out": 8192,
                     "runtime": "llama-server"}
        (share / "info.json").write_text(json.dumps(self.info))
        self.gate_proc = subprocess.Popen(
            [sys.executable, str(REPO / "share.py"), "--listen", str(self.gate), "--backend",
             f"http://127.0.0.1:{self.port}", "--keys", str(share / "keys"), "--info", str(share / "info.json"),
             "--log", str(share / "access.log")])
        self.addCleanup(self.gate_proc.wait)
        self.addCleanup(self.gate_proc.kill)
        self.wait_for(lambda: subprocess.run(["curl", "-sf", "--noproxy", "*", f"{self.url}/jocal/ping"],
                                             capture_output=True).returncode == 0, "the gate")
        self.remote_file = self.config.parent / "remotes" / "box"

    def connect(self, key=KEY):
        return self.jocal("connect", "box", self.url, key)

    # connect

    def test_connect_checks_the_key_and_saves_the_remote_privately(self):
        r = self.connect()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("connected to box", r.stdout)
        self.assertIn("4b, 14b on llama-server, 65536 token window", r.stdout)
        self.assertIn("jocal pi --remote box", r.stdout)
        self.assertEqual(self.remote_file.read_text(), f"{self.url}\n{KEY}\n")
        self.assertEqual(oct(self.remote_file.stat().st_mode & 0o777), "0o600")

    def test_a_refused_key_saves_nothing(self):
        r = self.connect("jk_not-the-key")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused the key", r.stderr)
        self.assertFalse(self.remote_file.exists())

    def test_an_unreachable_remote_saves_nothing_and_points_at_tailscale(self):
        r = self.jocal("connect", "box", f"http://127.0.0.1:{free_port()}", KEY)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tailscale status", r.stderr)
        self.assertFalse(self.remote_file.exists())

    def test_plain_http_outside_the_tailnet_is_refused(self):
        for url in ("http://example.com:8443", "http://192.168.1.5:8001"):
            r = self.jocal("connect", "box", url, KEY)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unencrypted", r.stderr)

    def test_disconnect_forgets_the_remote(self):
        self.connect()
        r = self.jocal("disconnect", "box")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.remote_file.exists())

    def test_disconnect_leaves_the_key_nowhere_but_keeps_pi_history_and_everything_else(self):
        other_key = "jk_other-key_456"
        keys = self.tmp / "server" / "keys"
        keys.write_text(keys.read_text() + f"you\t{hashlib.sha256(other_key.encode()).hexdigest()}\t2026-12-11\n")
        self.connect()
        self.assertEqual(self.jocal("connect", "other", self.url, other_key).returncode, 0)
        for remote in ("box", "other"):
            for harness in ("pi", "claude"):
                r = self.jocal(harness, "--remote", remote, "-p", "hi")
                self.assertEqual(r.returncode, 0, r.stderr)
        for harness in ("pi", "claude"):
            self.assertEqual(self.jocal(harness, "-p", "hi").returncode, 0)
        history = self.state / "pi@box" / "sessions" / "s.jsonl"   # Pi's own, as Pi writes it
        history.parent.mkdir()
        history.write_text('{"type": "session"}\n')
        before = self.files_under(self.state, self.config.parent)

        r = self.jocal("disconnect", "box")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = self.files_under(self.state, self.config.parent)
        self.assertEqual([p for p, text in after.items() if KEY in text], [])
        self.assertEqual(after[history], '{"type": "session"}\n')
        untouched = {p: t for p, t in before.items() if KEY not in t and "box" not in str(p.relative_to(self.tmp))}
        self.assertEqual({p: after.get(p) for p in untouched}, untouched)
        self.assertTrue(any(other_key in t for t in after.values()))

    def files_under(self, *dirs):
        return {p: p.read_text(errors="replace") for d in dirs for p in sorted(d.rglob("*")) if p.is_file()}

    # sessions

    def test_a_pi_session_on_a_remote_uses_its_url_key_and_models_and_starts_nothing_here(self):
        self.connect()
        r = self.jocal("pi", "--remote", "box", "-p", "hi")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.pi_run()
        self.assertEqual(run["env"]["PI_CODING_AGENT_DIR"], str(self.state / "pi@box"))
        self.assertEqual(run["argv"][:2], ["--model", "box/Remote-4B"])
        models = json.loads(run["files"]["models.json"])["providers"]["box"]
        self.assertEqual(models["baseUrl"], f"{self.url}/v1")
        self.assertEqual(models["apiKey"], KEY)
        self.assertEqual([(m["id"], m["contextWindow"], m["maxTokens"]) for m in models["models"]],
                         [("Remote-4B", 65536, 8192), ("Remote-14B", 65536, 8192)])
        self.assertEqual(run["env"]["JOCAL_READ_CAP_TOKENS"], str(65536 - 8192 - 8192))
        self.assertEqual(self.omlx_calls(), [])
        self.assertEqual(self.leases(), [])
        self.assertIn(f"JOCAL · pi · 4b (Remote-4B) @ box · remote box {self.url} · prompts go to box only", r.stderr)

    def test_a_model_key_the_remote_serves_is_accepted_and_one_it_does_not_is_refused(self):
        self.connect()
        self.assertEqual(self.jocal("pi", "--remote", "box", "--14b").returncode, 0)
        r = self.jocal("pi", "--remote", "box", "--9b")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("known keys on box: 4b 14b", r.stderr)

    def test_a_claude_session_on_a_remote_sends_the_key_and_pins_the_url(self):
        self.connect()
        r = self.jocal("claude", "--remote", "box", "-p", "hi")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = self.claude_run()["env"]
        self.assertEqual(env["ANTHROPIC_BASE_URL"], self.url)
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], KEY)
        self.assertEqual(env["ANTHROPIC_MODEL"], "Remote-4B")
        settings = self.state / "claude-settings-box-4b.json"
        self.assertEqual(json.loads(settings.read_text())["env"]["ANTHROPIC_AUTH_TOKEN"], KEY)
        self.assertEqual(oct(settings.stat().st_mode & 0o777), "0o600")

    def test_explain_never_prints_the_key(self):
        self.connect()
        for harness in ("pi", "claude"):
            r = self.jocal(harness, "--remote", "box", "--explain")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn(KEY, r.stdout + r.stderr)
            self.assertIn(f"<key from {self.config.parent}/remotes/box>", r.stdout)
            self.assertIn(f"remote: box at {self.url} (llama-server, 65536 token window)", r.stdout)

    def test_remote_in_the_config_is_the_default_and_local_overrides_it(self):
        self.connect()
        self.write_conf("REMOTE=box")
        self.assertEqual(self.jocal("pi").returncode, 0)
        self.assertEqual(self.pi_run()["argv"][:2], ["--model", "box/Remote-4B"])
        self.assertEqual(self.jocal("pi", "--local").returncode, 0)
        self.assertEqual(self.pi_run()["argv"][:2], ["--model", "local/Qwen3.5-4B-MLX-4bit"])

    def test_jocal_remote_in_the_env_beats_the_config(self):
        self.connect()
        self.assertEqual(self.jocal("pi", JOCAL_REMOTE="box").returncode, 0)
        self.assertEqual(self.pi_run()["argv"][:2], ["--model", "box/Remote-4B"])

    def test_an_unknown_remote_is_refused_naming_the_known_ones(self):
        self.connect()
        r = self.jocal("pi", "--remote", "nope")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no remote named 'nope' (known: box)", r.stderr)
        self.assertIsNone(self.pi_run())

    def test_a_revoked_key_stops_the_session_before_it_starts(self):
        self.connect()
        (self.tmp / "server" / "keys").write_text("")
        r = self.jocal("pi", "--remote", "box")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused the key", r.stderr)
        self.assertIsNone(self.pi_run())

    def test_summarise_on_a_remote_goes_through_the_gate_with_the_key(self):
        self.connect()
        doc = self.project / "doc.txt"
        doc.write_text("Some text about cats.\n")
        r = self.jocal("summarise", "--remote", "box", str(doc), "what animal?")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.messages()[0]["model"], "Remote-4B")
        self.assertEqual(self.omlx_calls(), [])

    # status and doctor

    def test_status_shows_each_remote_and_whether_it_answers(self):
        self.connect()
        self.write_conf("REMOTE=box")
        out = self.jocal("status").stdout
        self.assertIn(f"remote box (default): {self.url}: up, serves 4b 14b on llama-server", out)
        self.gate_proc.kill()
        self.gate_proc.wait()
        self.assertIn(f"remote box (default): {self.url}: unreachable", self.jocal("status").stdout)

    def test_doctor_with_a_remote_needs_no_runtime_or_model_here(self):
        self.connect()
        self.write_conf(f"REMOTE=box MODELS_DIR={self.tmp}/no-models")
        r = self.jocal("doctor", OMLX_BIN="/nonexistent/omlx")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ok: sessions use remote box", r.stdout)


if __name__ == "__main__":
    unittest.main()
