"""The tool and MCP allowlist: extra tools and MCP servers widen a session; a server off this Mac joins only by name in
MCP_REMOTE, and the banner names each server that may send off this Mac."""

import json
import unittest

from harness import JocalTest


class ExtraTools(JocalTest):
    def setUp(self):
        super().setUp()
        self.write_conf('PI_EXTRA_TOOLS="grep,find" CLAUDE_EXTRA_TOOLS="Grep,Glob"')
        self.start_runtime()

    def test_extra_tools_join_each_harness_tool_list(self):
        self.jocal("pi")
        argv = self.pi_run()["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "read,edit,write,bash,grep,find")
        self.jocal("claude")
        argv = self.claude_run()["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Edit,Write,Bash,Grep,Glob")

    def test_explain_shows_the_extra_tools(self):
        self.assertIn("--tools read,edit,write,bash,grep,find ", self.jocal("pi", "--explain").stdout)
        self.assertIn("--tools Read,Edit,Write,Bash,Grep,Glob ", self.jocal("claude", "--explain").stdout)


SERVERS = {
    "files": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},
    "ocr": {"type": "http", "url": "http://localhost:9000/mcp"},
    "ocr6": {"type": "http", "url": "http://[::1]:9001/mcp"},
    "my-notes": {"command": "/usr/local/bin/notes-mcp"},
    "slack": {"type": "http", "url": "https://mcp.slack.com/mcp"},
    "linear": {"url": "https://mcp.linear.app/mcp", "headers": {"Authorization": "Bearer ${LINEAR_TOKEN}"}},
    "plain": {"type": "http", "url": "http://mcp.example.com/mcp"},
    "sneaky": {"type": "http", "url": "http://127.0.0.1.evil.example/mcp"},
}


class McpAllowlist(JocalTest):
    def setUp(self):
        super().setUp()
        self.mcp_file = self.tmp / "config" / "mcp.json"
        self.mcp_file.parent.mkdir(parents=True)
        self.mcp_file.write_text(json.dumps({"mcpServers": SERVERS}))
        self.start_runtime()

    def allow(self, servers, remote=""):
        self.write_conf(f'MCP_FILE={self.mcp_file} MCP_SERVERS="{servers}" MCP_REMOTE="{remote}"')

    def banner(self, r):
        return next(line for line in r.stderr.splitlines() if "\x1b[7m JOCAL" in line)

    def pi_servers(self):
        return list(json.loads(self.pi_run()["files"]["mcp.json"])["mcpServers"])

    def test_claude_gets_only_the_allowed_servers_and_no_mcp_ban(self):
        self.allow("files ocr ocr6")
        r = self.jocal("claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.claude_run()
        self.assertEqual(json.loads(run["files"]["--mcp-config"]),
                         {"mcpServers": {k: SERVERS[k] for k in ["files", "ocr", "ocr6"]}})
        self.assertIn("--strict-mcp-config", run["argv"])
        self.assertNotIn("--disallowedTools", run["argv"])

    def test_pi_gets_the_allowed_servers_with_their_tools_declared_and_no_project_servers(self):
        self.allow("files ocr my-notes")
        r = self.jocal("pi")
        self.assertEqual(r.returncode, 0, r.stderr)
        pi = self.pi_run()
        direct = {k: SERVERS[k] | {"exposure": "direct"} for k in ["files", "ocr", "my-notes"]}
        self.assertEqual(json.loads(pi["files"]["mcp.json"]), {"mcpServers": direct})
        argv = pi["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1],
                         "read,edit,write,bash,mcp__files__*,mcp__ocr__*,mcp__my_notes__*")
        self.assertNotIn("--no-mcp", argv)
        self.assertIn("--no-approve", argv)   # a trusted project's .pi/mcp.json would connect under --tools

    def test_with_no_server_allowed_both_harnesses_get_the_no_mcp_flags_again(self):
        self.allow("files")
        self.jocal("pi")
        self.jocal("claude")
        self.allow("")
        self.jocal("pi")
        pi = self.pi_run()
        self.assertEqual(json.loads(pi["files"]["mcp.json"]), {"mcpServers": {}})
        self.assertIn("--no-mcp", pi["argv"])
        self.assertNotIn("--no-approve", pi["argv"])
        self.jocal("claude")
        claude = self.claude_run()
        self.assertEqual(json.loads(claude["files"]["--mcp-config"]), {"mcpServers": {}})
        self.assertEqual(claude["argv"][-2:], ["--disallowedTools", "mcp__*"])

    def test_explain_names_the_allowed_servers(self):
        self.allow("files ocr")
        for harness in ["pi", "claude"]:
            out = self.jocal(harness, "--explain").stdout
            self.assertIn(f"MCP servers: files, ocr (from {self.mcp_file})", out)
        self.allow("")
        self.assertIn("MCP servers: none", self.jocal("pi", "--explain").stdout)

    def test_a_localhost_server_keeps_the_plain_banner(self):
        self.allow("ocr ocr6")
        for harness in ["pi", "claude"]:
            r = self.jocal(harness)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(self.banner(r).endswith(" · prompts stay on this Mac \x1b[0m"), harness)

    def test_the_banner_names_each_stdio_server_as_unchecked(self):
        self.allow("files ocr my-notes")
        for harness in ["pi", "claude"]:
            r = self.jocal(harness)
            self.assertTrue(self.banner(r).endswith(" · prompts stay on this Mac, except MCP files (stdio, unchecked), "
                                                    "MCP my-notes (stdio, unchecked) \x1b[0m"), harness)

    def test_mcp_remote_lets_a_server_off_this_mac_join_both_harnesses(self):
        self.allow("files", remote="linear slack")
        r = self.jocal("pi")
        self.assertEqual(r.returncode, 0, r.stderr)
        pi = self.pi_run()
        direct = {k: SERVERS[k] | {"exposure": "direct"} for k in ["files", "linear", "slack"]}
        self.assertEqual(json.loads(pi["files"]["mcp.json"]), {"mcpServers": direct})
        argv = pi["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1],
                         "read,edit,write,bash,mcp__files__*,mcp__linear__*,mcp__slack__*")
        self.assertIn("--no-approve", argv)
        r = self.jocal("claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.claude_run()["files"]["--mcp-config"]),
                         {"mcpServers": {k: SERVERS[k] for k in ["files", "linear", "slack"]}})

    def test_the_banner_names_each_remote_host(self):
        self.allow("ocr", remote="linear slack")
        for harness in ["pi", "claude"]:
            r = self.jocal(harness)
            self.assertTrue(self.banner(r).endswith(" · prompts stay on this Mac, except MCP linear (mcp.linear.app), "
                                                    "MCP slack (mcp.slack.com) \x1b[0m"), harness)

    def test_a_remote_host_joins_web_searches_in_the_banner(self):
        self.write_conf(f'MCP_FILE={self.mcp_file} MCP_REMOTE="slack" WEB_SEARCH=duckduckgo')
        r = self.jocal("pi")
        self.assertIn(" · prompts stay on this Mac, except MCP slack (mcp.slack.com), "
                      "web searches (html.duckduckgo.com) and the pages it fetches \x1b[0m", self.banner(r))

    def test_explain_says_where_each_server_may_send(self):
        self.allow("files ocr", remote="slack")
        for harness in ["pi", "claude"]:
            out = self.jocal(harness, "--explain").stdout
            self.assertIn(f"MCP servers: files, ocr, slack (from {self.mcp_file})", out)
            self.assertIn("MCP slack: the model's calls to its tools leave this Mac for mcp.slack.com (MCP_REMOTE)", out)
            self.assertIn("MCP files: a local command (stdio) that jocal can't see past; netcut.sb shows what it reaches",
                          out)
            self.assertNotIn("MCP ocr:", out)
        self.assertIsNone(self.pi_run())

    def test_the_env_turns_a_remote_server_on_for_one_session(self):
        self.allow("files")
        self.jocal("pi", MCP_REMOTE="slack")
        self.assertEqual(self.pi_servers(), ["files", "slack"])
        self.jocal("pi")
        self.assertEqual(self.pi_servers(), ["files"])

    def test_an_empty_env_turns_remote_servers_off_for_one_session(self):
        self.allow("", remote="slack")
        self.jocal("pi", MCP_REMOTE="")
        pi = self.pi_run()
        self.assertEqual(self.pi_servers(), [])
        self.assertIn("--no-mcp", pi["argv"])
        r = self.jocal("claude", MCP_REMOTE="")
        self.assertIn("prompts stay on this Mac \x1b[0m", self.banner(r))
        self.assertEqual(self.claude_run()["argv"][-2:], ["--disallowedTools", "mcp__*"])

    def assert_refused(self, name, says, servers="", remote=""):
        self.allow(servers, remote)
        for harness in ["pi", "claude"]:
            r = self.jocal(harness)
            self.assertNotEqual(r.returncode, 0, harness)
            self.assertIn(f"'{name}'", r.stderr, harness)
            self.assertIn(says, r.stderr, harness)
        self.assertIsNone(self.pi_run())
        self.assertIsNone(self.claude_run())
        self.assertEqual(self.leases(), [])

    def test_a_remote_server_in_mcp_servers_is_refused_and_sent_to_mcp_remote(self):
        self.assert_refused("slack", "MCP_REMOTE takes a server off this Mac", servers="files slack")

    def test_a_host_that_only_starts_like_localhost_is_refused(self):
        self.assert_refused("sneaky", "not on this Mac", servers="sneaky")
        self.assert_refused("sneaky", "needs an https URL", remote="sneaky")

    def test_a_remote_server_without_https_is_refused(self):
        self.assert_refused("plain", "needs an https URL", remote="plain")

    def test_a_server_on_this_mac_in_mcp_remote_is_refused_and_sent_to_mcp_servers(self):
        self.assert_refused("ocr", "MCP_SERVERS takes it", remote="ocr")
        self.assert_refused("files", "a local command (stdio), not a URL; MCP_SERVERS takes it", remote="files")

    def test_a_server_named_in_both_lists_is_refused(self):
        self.assert_refused("files", "named twice", servers="files", remote="files")

    def test_a_name_missing_from_the_mcp_file_is_refused(self):
        self.assert_refused("jira", "not in MCP_FILE", servers="files jira")
        self.assert_refused("jira", "MCP_REMOTE is not in MCP_FILE", remote="jira")

    def test_a_missing_mcp_file_is_refused_naming_the_server(self):
        self.mcp_file.unlink()
        self.assert_refused("files", "can't be read", servers="files")


if __name__ == "__main__":
    unittest.main()
