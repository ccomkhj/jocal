"""Remotes: `jocal connect` and sessions on a model another machine shares, through a real key gate (share.py) in
front of the fake runtime, reached at http://127.0.0.1 the way a tailnet URL would be."""

import hashlib
import json
import os
import pty
import shutil
import subprocess
import sys
import unittest

from harness import REPO, JocalTest, free_port, make_invite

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

    def connect(self, key=KEY, name="box", url=None):
        """`jocal connect <name>` with the invite piped in, as from a script or a password manager."""
        return self.jocal("connect", name, input=make_invite(url or self.url, key) + "\n")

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
        self.assertIn("refused your key", r.stderr)
        self.assertFalse(self.remote_file.exists())


    def test_plain_http_outside_the_tailnet_is_refused(self):
        for url in ("http://example.com:8443", "http://192.168.1.5:8001"):
            r = self.connect(url=url)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unencrypted", r.stderr)

    def test_on_a_terminal_connect_prompts_for_the_invite_without_echoing_it(self):
        invite = make_invite(self.url, KEY)
        primary, secondary = pty.openpty()
        proc = subprocess.Popen([str(REPO / "jocal"), "connect", "box"], stdin=secondary, stdout=secondary,
                                stderr=secondary, cwd=self.project, env=self.env | {"PWD": str(self.project)})
        os.close(secondary)
        seen = b""
        while b"paste the invite" not in seen:
            seen += os.read(primary, 1024)
        os.write(primary, invite.encode() + b"\n")
        while True:   # read while it runs: macOS drops what is unread when the terminal closes
            try:
                chunk = os.read(primary, 1024)
            except OSError:   # the terminal closed with the process
                break
            if not chunk:
                break
            seen += chunk
        os.close(primary)
        self.assertEqual(proc.wait(timeout=20), 0)
        self.assertIn(b"connected to box", seen)
        self.assertNotIn(KEY.encode(), seen)
        self.assertNotIn(invite.encode(), seen)
        self.assertEqual(self.remote_file.read_text(), f"{self.url}\n{KEY}\n")

    def test_a_key_or_url_given_as_an_argument_is_refused_with_the_new_usage(self):
        for args in (("box", self.url, KEY), ("box", make_invite(self.url, KEY))):
            r = self.jocal("connect", *args)
            self.assertEqual(r.returncode, 2)
            self.assertIn("usage: jocal connect <name>", r.stderr)
            self.assertIn("paste", r.stderr)
            self.assertFalse(self.remote_file.exists())

    def test_a_malformed_invite_is_refused_as_such(self):
        for bad in ("", KEY, "jocal-invite-not!base64", make_invite(self.url, "jk bad key"),
                    make_invite("ftp://box", KEY)[:-3]):
            r = self.jocal("connect", "box", input=bad + "\n")
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("not an invite", r.stderr)
            self.assertNotIn("Tailscale", r.stderr)
            self.assertFalse(self.remote_file.exists())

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
        self.assertEqual(self.connect(other_key, name="other").returncode, 0)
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

    def test_the_key_is_in_no_process_arguments_at_connect_session_start_or_status(self):
        shims, log = self.tmp / "shims", self.tmp / "argv.log"
        shims.mkdir()
        for cmd in ("python3", "sed", "grep", "awk", "env", "curl", "cat", "cut", "tr", "mv", "cp", "rm", "mkdir",
                    "date", "head", "tail", "wc", "stty", "chmod", "touch", "sort", "id", "uname", "basename",
                    "dirname", "mkfifo", "ps", "readlink"):
            real = shutil.which(cmd, path=self.env["PATH"])
            if real:   # records every command line jocal and its helpers start, then runs the real one
                (shims / cmd).write_text(f'#!/bin/sh\nprintf "%s\\n" "{cmd} $*" >>"{log}"\nexec "{real}" "$@"\n')
                (shims / cmd).chmod(0o755)
        self.env["PATH"] = f"{shims}{os.pathsep}{self.env['PATH']}"
        self.write_conf("REMOTE=box")
        doc = self.project / "doc.txt"
        doc.write_text("Some text about cats.\n")
        for args, kw in ((("connect", "box"), {"input": make_invite(self.url, KEY) + "\n"}),
                         (("pi", "-p", "hi"), {}), (("claude", "-p", "hi"), {}), (("pi", "--explain"), {}),
                         (("summarise", str(doc), "what animal?"), {}), (("status",), {}), (("doctor",), {})):
            r = self.jocal(*args, **kw)
            self.assertIn(r.returncode, (0, 1), (args, r.stderr))
        self.assertIn("python3", log.read_text())   # the shims did see the helpers
        seen = [line for line in log.read_text().splitlines() if KEY in line]
        self.assertEqual(seen, [])
        self.assertNotIn(KEY, json.dumps(self.pi_run()["argv"]) + json.dumps(self.claude_run()["argv"]))

    # reach failures: each names what failed, who acts and the command, in the same words everywhere

    def connect_fails(self, url, key=KEY):
        r = self.connect(key, url=url)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.remote_file.exists())
        return r.stderr

    def stand_in(self, status):
        """A server at a free port that answers every request with `status`: what is in front of a share that isn't
        jocal's key gate (tailscale serve with nothing behind it answers 502)."""
        import http.server, threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def test_a_tailnet_name_that_does_not_answer_sends_you_to_tailscale(self):
        err = self.connect_fails("https://box.invalid")
        self.assertIn("jocal: https://box.invalid: can't reach its tailnet name", err)
        self.assertIn("you: check Tailscale here (tailscale status)", err)

    def test_a_refused_connection_says_the_key_gate_is_down_and_its_owner_runs_share(self):
        err = self.connect_fails(f"http://127.0.0.1:{free_port()}")
        self.assertIn("its key gate is down; the remote's owner: run jocal share", err)
        self.assertNotIn("tailscale status", err)

    def test_a_bad_gateway_in_front_of_the_key_gate_says_the_key_gate_is_down(self):
        err = self.connect_fails(self.stand_in(502))
        self.assertIn("its key gate is down; the remote's owner: run jocal share", err)

    def test_a_runtime_down_behind_the_key_gate_says_so_and_its_owner_runs_share(self):
        self.server.kill()
        self.server.wait()
        self.server = None
        err = self.connect_fails(self.url)
        self.assertIn(f"jocal: {self.url}: its key gate answers, but the runtime behind it is down; "
                      "the remote's owner: run jocal share", err)

    def test_a_refused_key_says_so_and_its_owner_rotates_it(self):
        err = self.connect_fails(self.url, "jk_not-the-key")
        self.assertIn(f"jocal: {self.url}: the remote refused your key; the remote's owner: run jocal key rotate", err)

    def test_an_answer_that_is_not_a_jocal_share_says_so(self):
        url = self.stand_in(404)
        err = self.connect_fails(url)
        self.assertIn(f"jocal: {url}: not a jocal share (404 for /jocal/info); you: check the URL", err)

    def test_session_start_connect_and_status_word_a_failure_the_same(self):
        self.connect()
        self.write_conf("REMOTE=box")
        self.server.kill()
        self.server.wait()
        self.server = None
        connect = self.connect(name="again").stderr.strip()
        session = self.jocal("pi")
        self.assertNotEqual(session.returncode, 0)
        self.assertIsNone(self.pi_run())
        status = self.jocal("status").stdout.splitlines()[0]
        self.assertIn("runtime behind it is down", connect)
        self.assertEqual(session.stderr.strip(), connect)
        self.assertEqual(status, "remote box (default): " + connect.removeprefix("jocal: "))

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
        self.assertIn("refused your key", r.stderr)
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
        self.assertIn(f"remote box (default): {self.url}: connection refused: its key gate is down",
                      self.jocal("status").stdout)

    def test_status_with_a_default_remote_leads_with_it_and_folds_local_model_pin_warnings(self):
        self.connect()
        self.connect(name="other")
        self.write_conf("REMOTE=box")
        lines = self.jocal("status").stdout.splitlines()
        self.assertEqual(lines[0], f"remote box (default): {self.url}: up, serves 4b 14b on llama-server")
        self.assertEqual(sum(line.startswith("remote box") for line in lines), 1)
        self.assertIn(f"remote other: {self.url}: up, serves 4b 14b on llama-server", lines)
        self.assertEqual([line for line in lines if "model 4b" in line or "model 9b" in line], [])
        self.assertIn("local model pins: 2 warnings, none about remote box (JOCAL_REMOTE= jocal status lists them)",
                      lines)

    def test_status_with_a_default_remote_not_connected_leads_with_it_naming_connect(self):
        self.write_conf("REMOTE=box")
        lines = self.jocal("status").stdout.splitlines()
        self.assertEqual(lines[0], "remote box (default): not connected; you: jocal connect box, with the invite its "
                                   "owner sent")
        self.assertEqual([line for line in lines if "model 4b" in line or "model 9b" in line], [])
        self.assertIn("local model pins: 2 warnings, none about remote box (JOCAL_REMOTE= jocal status lists them)",
                      lines)

    def test_status_without_a_default_remote_leads_with_the_runtime_and_lists_each_pin_warning(self):
        self.connect()
        lines = self.jocal("status").stdout.splitlines()
        self.assertEqual(lines[0], f"runtime: up (http://127.0.0.1:{self.port})")
        self.assertIn(f"remote box: {self.url}: up, serves 4b 14b on llama-server", lines)
        self.assertEqual(len([line for line in lines if line.startswith("warning: model ")]), 2)
        self.assertFalse(any(line.startswith("local model pins:") for line in lines))

    def test_doctor_with_a_remote_needs_no_runtime_or_model_here(self):
        self.connect()
        self.write_conf(f"REMOTE=box MODELS_DIR={self.tmp}/no-models")
        r = self.jocal("doctor", OMLX_BIN="/nonexistent/omlx")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ok: sessions use remote box", r.stdout)

    def test_doctor_with_a_default_remote_leads_with_it_and_fails_naming_what_is_down(self):
        self.connect()
        self.write_conf("REMOTE=box")
        self.gate_proc.kill()
        self.gate_proc.wait()
        r = self.jocal("doctor")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.splitlines()[0], f"missing: remote box: {self.url}: connection refused: its key gate "
                                                   "is down; the remote's owner: run jocal share")


if __name__ == "__main__":
    unittest.main()
