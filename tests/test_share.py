"""`jocal share`, `unshare` and `key`: the runtime served to the tailnet through the key gate, one key per person."""

import json
import os
import socket
import urllib.error
import urllib.request

from harness import JocalTest, free_port, make_invite, read_invite

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Share(JocalTest):
    def setUp(self):
        super().setUp()
        self.gate = free_port()
        self.write_conf(f"SHARE_PORT={self.gate} SHARE_HTTPS_PORT=8443")

    def share(self, *args, **env):
        r = self.jocal("share", *args, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def key_from(self, out):
        """The key in the invite `out` prints, which also names the share's URL and the command to paste it into."""
        self.assertIn("jocal connect box", out)
        url, key = read_invite(out)
        self.assertEqual(url, "https://box.tail1234.ts.net:8443")
        return key

    def request(self, path, key=None, body=None, header="Authorization"):
        headers = {"Content-Type": "application/json"}
        if key:
            headers[header] = f"Bearer {key}" if header == "Authorization" else key
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.gate}{path}", data, headers)
        try:
            with NO_PROXY.open(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_share_holds_the_runtime_starts_the_gate_and_publishes_it_on_the_tailnet(self):
        r = self.share()
        self.assertTrue(self.runtime_answers())
        self.assertTrue((self.state / "omlx" / "held").exists())
        self.assertEqual(self.calls("tailscale.calls"),
                         [["serve", "--bg", "--https=8443", f"http://127.0.0.1:{self.gate}"]])
        self.assertIn("sharing 4b, 9b on oMLX at https://box.tail1234.ts.net:8443", r.stdout)
        self.assertEqual(self.request("/jocal/ping"), (200, b"jocal\n"))

    def test_the_first_share_makes_a_key_for_you_and_stores_only_its_hash(self):
        r = self.share()
        key = self.key_from(r.stdout)
        keys = (self.state / "share" / "keys").read_text()
        self.assertNotIn(key, keys)
        self.assertEqual(len(keys.splitlines()), 1)
        self.assertEqual(oct((self.state / "share" / "keys").stat().st_mode & 0o777), "0o600")
        self.assertNotIn("jocal-invite-", self.share().stdout)   # a second share makes no new key

    def test_the_key_the_first_share_makes_is_worded_as_yours(self):
        out = self.share().stdout
        self.assertIn("an invite for you", out)
        self.assertNotIn("their", out)

    def test_a_request_without_a_key_or_with_a_wrong_one_is_refused(self):
        self.share()
        self.assertEqual(self.request("/v1/models")[0], 401)
        status, body = self.request("/v1/models", key="jk_wrong")
        self.assertEqual(status, 401)
        message = json.loads(body)["error"]["message"]
        self.assertIn("unknown or revoked key", message)
        self.assertIn("the share's owner", message)   # glossary words: share, not server

    def test_a_good_key_reaches_the_runtime_which_never_sees_it(self):
        key = self.key_from(self.share().stdout)
        status, body = self.request("/v1/messages", key, {"model": "m", "messages": []})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["content"][0]["text"], "fake reply 1")
        status, _ = self.request("/v1/models", key, header="x-api-key")   # Claude Code's other way to send it
        self.assertEqual(status, 200)
        for seen in self.calls("auth.jsonl"):
            self.assertIsNone(seen["authorization"])
            self.assertIsNone(seen["x-api-key"])

    def test_a_stream_is_passed_through_whole(self):
        key = self.key_from(self.share().stdout)
        status, body = self.request("/v1/chat/completions", key, {"stream": True})
        self.assertEqual(status, 200)
        self.assertEqual(body, b'data: {"n": 0}\n\ndata: {"n": 1}\n\ndata: {"n": 2}\n\ndata: [DONE]\n\n')

    def test_only_v1_and_info_are_shared(self):
        key = self.key_from(self.share().stdout)
        self.assertEqual(self.request("/admin", key)[0], 404)
        status, body = self.request("/jocal/info", key)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"models": [["4b", "Qwen3.5-4B-MLX-4bit"], ["9b", "Qwen3.5-9B-MLX-4bit"]],
                                            "ctx": 32768, "max_out": 4096, "runtime": "omlx"})

    def test_requests_are_logged_by_person(self):
        key = self.key_from(self.share().stdout)
        self.request("/v1/models", key)
        self.request("/v1/models")
        lines = [line.split("\t") for line in (self.state / "share" / "access.log").read_text().splitlines()]
        self.assertEqual([(l[1], l[3], l[4]) for l in lines], [(self.whoami(), "/v1/models", "200"),
                                                                ("-", "/v1/models", "401")])

    def whoami(self):
        import pwd, os
        return pwd.getpwuid(os.getuid()).pw_name

    def test_a_teammate_gets_their_own_key_and_revoking_it_shuts_only_them_out(self):
        mine = self.key_from(self.share().stdout)
        r = self.jocal("key", "add", "alice")
        self.assertEqual(r.returncode, 0, r.stderr)
        alices = self.key_from(r.stdout)
        self.assertNotEqual(alices, mine)
        self.assertEqual(self.request("/v1/models", alices)[0], 200)
        self.assertIn("alice\tsince ", self.jocal("key", "list").stdout)
        r = self.jocal("key", "revoke", "alice")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.request("/v1/models", alices)[0], 401)
        self.assertEqual(self.request("/v1/models", mine)[0], 200)
        self.assertNotIn("alice", self.jocal("key", "list").stdout)

    def test_rotate_refuses_the_old_key_at_once_and_prints_a_fresh_invite(self):
        self.share()
        old = self.key_from(self.jocal("key", "add", "alice").stdout)
        keys_before = (self.state / "share" / "keys").read_text().splitlines()
        r = self.jocal("key", "rotate", "alice")
        self.assertEqual(r.returncode, 0, r.stderr)
        new = self.key_from(r.stdout)
        self.assertIn("an invite for alice", r.stdout)
        self.assertNotEqual(new, old)
        self.assertEqual(self.request("/v1/models", old)[0], 401)
        self.assertEqual(self.request("/v1/models", new)[0], 200)
        keys_after = (self.state / "share" / "keys").read_text().splitlines()
        self.assertEqual([l.split("\t")[0] for l in keys_after], [l.split("\t")[0] for l in keys_before])
        self.assertEqual(oct((self.state / "share" / "keys").stat().st_mode & 0o777), "0o600")

    def test_rotating_your_own_key_words_it_as_yours(self):
        self.share()
        out = self.jocal("key", "rotate", self.whoami()).stdout
        self.assertIn("an invite for you", out)

    def test_adding_a_key_for_yourself_words_it_as_yours(self):
        self.share()
        self.jocal("key", "revoke", self.whoami())
        out = self.jocal("key", "add", self.whoami()).stdout
        self.assertIn("an invite for you", out)
        self.assertNotIn("their", out)

    def test_rotate_for_a_person_with_no_key_is_an_error_and_adds_no_one(self):
        self.share()
        r = self.jocal("key", "rotate", "alcie")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no key for 'alcie'", r.stderr)
        self.assertNotIn("alcie", self.jocal("key", "list").stdout)

    def test_sharing_again_names_rotate_for_a_lost_key(self):
        self.share()
        self.assertIn("jocal key rotate <name>", self.share().stdout)

    def test_a_key_cannot_be_added_before_there_is_a_share_to_invite_to(self):
        r = self.jocal("key", "add", "alice")
        self.assertEqual(r.returncode, 2)
        self.assertIn("jocal share", r.stderr)
        self.assertNotIn("alice", self.jocal("key", "list").stdout)

    def test_a_name_with_a_key_already_is_refused(self):
        self.share()
        self.jocal("key", "add", "alice")
        r = self.jocal("key", "add", "alice")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("jocal key rotate alice", r.stderr)

    def test_revoking_matches_the_name_exactly(self):
        self.share()
        self.jocal("key", "add", "a.b")
        self.assertNotEqual(self.jocal("key", "revoke", "axb").returncode, 0)
        self.assertIn("a.b", self.jocal("key", "list").stdout)

    def key_list(self):
        r = self.jocal("key", "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        return {line.split("\t")[0]: line.split("\t")[1:] for line in r.stdout.splitlines()}

    def test_key_list_shows_when_each_key_was_created_last_used_and_how_many_requests_it_made(self):
        self.share()
        alices = self.key_from(self.jocal("key", "add", "alice").stdout)
        self.request("/v1/chat/completions", alices, {"model": "m", "messages": []})
        self.request("/v1/messages", alices, {"model": "m", "messages": []})
        listed = self.key_list()
        created, last, count = listed["alice"]
        self.assertRegex(created, r"^since \d{4}-\d{2}-\d{2}$")
        self.assertRegex(last, r"^last used \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
        self.assertEqual(count, "2 requests")
        self.assertEqual(listed[self.whoami()][1:], ["never used"])

    def test_refused_requests_are_counted_for_nobody(self):
        self.share()
        alices = self.key_from(self.jocal("key", "add", "alice").stdout)
        self.request("/v1/messages", alices, {"model": "m", "messages": []})
        self.request("/v1/messages", body={"model": "m", "messages": []})
        self.request("/v1/messages", "jk_wrong", {"model": "m", "messages": []})
        listed = self.key_list()
        self.assertEqual(listed["alice"][2], "1 request")
        self.assertEqual(listed[self.whoami()][1:], ["never used"])
        self.assertEqual(sorted(listed), sorted(["alice", self.whoami()]))

    def test_jocals_own_checks_of_a_remote_are_no_use_of_its_key(self):
        self.share()
        alices = self.key_from(self.jocal("key", "add", "alice").stdout)
        # alice connects and runs status and doctor: jocal asks the share for its info and probes the runtime
        self.assertEqual(self.jocal("connect", "box", input=make_invite(f"http://127.0.0.1:{self.gate}", alices) + "\n")
                         .returncode, 0)
        self.jocal("status")
        self.jocal("doctor", JOCAL_REMOTE="box")
        self.assertEqual(self.key_list()["alice"][1:], ["never used"])
        self.request("/v1/messages", alices, {"model": "m", "messages": []})
        self.assertEqual(self.key_list()["alice"][2], "1 request")

    def test_a_missing_or_empty_access_log_shows_every_key_as_never_used(self):
        self.share()
        self.jocal("key", "add", "alice")
        log = self.state / "share" / "access.log"
        self.assertFalse(log.exists())
        for _ in ("missing", "empty"):
            listed = self.key_list()
            self.assertEqual({name: rest[1:] for name, rest in listed.items()},
                             {"alice": ["never used"], self.whoami(): ["never used"]})
            log.write_text("")

    def test_a_revoked_person_no_longer_appears_in_key_list(self):
        self.share()
        alices = self.key_from(self.jocal("key", "add", "alice").stdout)
        self.request("/v1/models", alices)
        self.jocal("key", "revoke", "alice")
        self.request("/v1/models", alices)
        self.assertEqual(list(self.key_list()), [self.whoami()])

    def test_status_shows_the_share_and_its_keys(self):
        self.share()
        self.jocal("key", "add", "alice")
        out = self.jocal("status").stdout
        self.assertIn(f"sharing: https://box.tail1234.ts.net:8443 (keys: {self.whoami()} alice;", out)

    def test_down_refuses_while_shared_and_unshare_leaves_the_runtime_up(self):
        self.share()
        r = self.jocal("down")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("jocal unshare", r.stderr)
        r = self.jocal("unshare")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("tailscale.calls")[-1], ["serve", "--https=8443", "off"])
        self.wait_for(lambda: not self.gate_listening(), "the gate to stop")
        self.assertTrue(self.runtime_answers())
        self.assertEqual(self.jocal("down").returncode, 0)

    def gate_listening(self):
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", self.gate)) == 0

    def running(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    def test_on_macos_the_mac_stays_awake_while_it_shares_and_nothing_is_left_after_unshare(self):
        self.share()
        gate = int((self.state / "share" / "pid").read_text())
        self.wait_for(lambda: self.calls("caffeinate.calls"), "the Mac to be kept awake")
        [call] = self.calls("caffeinate.calls")
        self.assertRegex(call["argv"][0], r"^-\w*s")                # system sleep, not only the display's
        self.assertEqual(call["argv"][-2:], ["-w", str(gate)])     # for as long as the key gate lives
        self.assertTrue(self.running(call["pid"]))
        self.assertEqual(self.jocal("unshare").returncode, 0)
        self.wait_for(lambda: not self.running(call["pid"]), "the Mac to be let sleep")
        self.wait_for(lambda: not self.running(gate), "the gate to stop")

    def test_on_linux_share_and_unshare_never_touch_sleep(self):
        self.write_conf(f"SHARE_PORT={self.gate} SHARE_HTTPS_PORT=8443\nRUNTIME=omlx")
        self.share(JOCAL_UNAME="Linux x86_64")
        self.assertEqual(self.jocal("unshare", JOCAL_UNAME="Linux x86_64").returncode, 0)
        self.assertEqual(self.calls("caffeinate.calls"), [])

    def kill_gate(self):
        gate = int((self.state / "share" / "pid").read_text())
        os.kill(gate, 9)
        self.wait_for(lambda: not self.gate_listening(), "the gate to die")

    def kill_runtime(self):
        os.kill(self.omlx_pid(), 9)
        self.wait_for(lambda: not self.runtime_answers(), "the runtime to die")

    def test_status_says_when_the_share_is_published_but_its_key_gate_is_down_and_names_the_fix(self):
        self.share()
        self.kill_gate()   # as after a crash or a reboot: the tailnet URL stays published
        out = self.jocal("status").stdout
        self.assertIn("warning: the share at https://box.tail1234.ts.net:8443 is published, but its key gate is down;"
                      " jocal share brings it back", out)
        self.assertNotIn("sharing:", out)

    def test_status_says_when_the_key_gate_is_up_but_the_runtime_behind_it_is_down_and_names_the_fix(self):
        self.share()
        self.kill_runtime()
        out = self.jocal("status").stdout
        self.assertIn("warning: the share at https://box.tail1234.ts.net:8443 is published, but oMLX behind its key gate"
                      " is down; jocal share brings it back", out)

    def test_status_says_nothing_of_a_share_after_unshare(self):
        self.share()
        self.jocal("unshare")
        out = self.jocal("status").stdout
        self.assertNotIn("share", out)

    def test_doctor_reports_a_half_up_share_and_fails(self):
        models = self.tmp / "models"
        (models / "Qwen3.5-4B-MLX-4bit").mkdir(parents=True)
        (models / "Qwen3.5-4B-MLX-4bit" / "config.json").write_text("{}")
        self.write_conf(f"SHARE_PORT={self.gate} SHARE_HTTPS_PORT=8443\nMODELS_DIR={models}")
        self.share()
        r = self.jocal("doctor")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ok: share at https://box.tail1234.ts.net:8443", r.stdout)
        self.kill_runtime()
        r = self.jocal("doctor")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("missing: share at https://box.tail1234.ts.net:8443: oMLX behind its key gate is down;"
                      " jocal share brings it back", r.stdout)
        self.kill_gate()
        r = self.jocal("doctor")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("missing: share at https://box.tail1234.ts.net:8443: its key gate is down;"
                      " jocal share brings it back", r.stdout)

    def test_share_on_a_half_up_share_brings_it_fully_up(self):
        key = self.key_from(self.share().stdout)
        self.kill_gate()
        self.share()
        self.assertEqual(self.request("/v1/models", key)[0], 200)
        self.wait_for(lambda: len(self.calls("caffeinate.calls")) == 2, "the Mac to be kept awake again")
        gate = int((self.state / "share" / "pid").read_text())
        self.assertEqual(self.calls("caffeinate.calls")[-1]["argv"][-1], str(gate))
        self.kill_runtime()
        self.share()
        self.assertEqual(self.request("/v1/models", key)[0], 200)
        self.assertIn("sharing: https://box.tail1234.ts.net:8443", self.jocal("status").stdout)

    def test_without_tailscale_running_nothing_starts(self):
        r = self.jocal("share", FAKE_TS_DOWN="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tailscale up", r.stderr)
        self.assertFalse(self.runtime_answers())
        self.assertEqual(self.omlx_calls(), [])

    def test_a_tailscale_serve_failure_names_the_operator_fix(self):
        r = self.jocal("share", FAKE_TS_SERVE_FAIL="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sudo tailscale set --operator=$USER", r.stderr)

    def test_share_takes_no_remote(self):
        r = self.jocal("share", "--remote", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("runs on this machine only", r.stderr)


if __name__ == "__main__":
    import unittest
    unittest.main()
