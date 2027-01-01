"""The llama-server runtime, which RUNTIME=auto picks off Apple Silicon (a Linux GPU box): GGUF models, one served at a
time, and the same sessions, leases and sharing as with oMLX."""

import struct
import unittest

from harness import JocalTest

REFUSAL = "{{- raise_exception('System message must be at the beginning.') }}"
QWEN_LIKE = ("{%- for message in messages %}{%- if message.role == 'system' %}{%- if not loop.first %}"
             + REFUSAL + "{%- endif %}{%- endif %}{%- endfor %}<|im_start|>assistant\\n")


def gguf_bytes(template):
    """A GGUF header holding a string array (as the tokenizer's tokens are), a u32, then the chat template."""
    def s(text):
        b = text.encode()
        return struct.pack("<Q", len(b)) + b
    kvs = [s("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + s("a") + s("bc"),
           s("general.alignment") + struct.pack("<II", 4, 32),
           s("tokenizer.chat_template") + struct.pack("<I", 8) + s(template)]
    return b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(kvs)

LINUX = {"JOCAL_UNAME": "Linux x86_64"}


class Llama(JocalTest):
    def setUp(self):
        super().setUp()
        self.env |= LINUX
        self.models = self.tmp / "gguf"
        self.write_conf(f"GGUF_MODELS_DIR={self.models} CTX=16384 SLOTS=3")

    def gguf(self, folder="Qwen3.5-4B-GGUF", name="Qwen3.5-4B-Q4_K_M.gguf"):
        d = self.models / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / "mmproj-F16.gguf").write_text("")   # a vision projector, never the model
        (d / name).write_text("")
        return d / name

    def llama_calls(self):
        return self.calls("llama.calls")

    def test_a_model_in_think_models_thinks(self):
        self.gguf()
        self.write_conf(f"GGUF_MODELS_DIR={self.models} THINK_MODELS=4b")
        self.jocal("up")
        self.assertEqual(self.llama_calls()[0]["argv"][-1], '{"enable_thinking": true}')

    def test_up_serves_the_default_gguf_on_loopback_with_a_window_per_slot_and_thinking_off(self):
        model = self.gguf()
        r = self.jocal("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.runtime_answers())
        [call] = self.llama_calls()
        self.assertEqual(call["argv"], ["--model", str(model), "--alias", "Qwen3.5-4B-GGUF", "--host", "127.0.0.1",
                                        "--port", str(self.port), "--ctx-size", str(16384 * 3), "--parallel", "3",
                                        "--n-gpu-layers", "999", "--jinja",
                                        "--chat-template-kwargs", '{"enable_thinking": false}'])
        self.assertEqual(call["env"], {"LLAMA_OFFLINE": "1"})
        self.assertEqual(self.omlx_calls(), [])
        self.assertEqual(self.jocal("down").returncode, 0)
        self.assertFalse(self.runtime_answers())

    def test_a_template_that_refuses_a_later_system_message_is_replaced_by_one_that_renders_it(self):
        self.gguf().write_bytes(gguf_bytes(QWEN_LIKE))
        self.assertEqual(self.jocal("up").returncode, 0)
        argv = self.llama_calls()[0]["argv"]
        path = argv[argv.index("--chat-template-file") + 1]
        patched = open(path).read()
        self.assertNotIn("raise_exception", patched)
        self.assertIn("{{- '<|im_start|>system\\n' + content + '<|im_end|>\\n' }}", patched)
        self.assertEqual(patched.replace("{{- '<|im_start|>system\\n' + content + '<|im_end|>\\n' }}", REFUSAL), QWEN_LIKE)

    def test_a_template_without_the_refusal_is_left_to_llama_server(self):
        self.gguf().write_bytes(gguf_bytes("{{ messages }}"))
        self.jocal("up")
        self.assertNotIn("--chat-template-file", self.llama_calls()[0]["argv"])

    def test_a_missing_gguf_names_the_fetch_command(self):
        r = self.jocal("pi")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("jocal fetch --4b", r.stderr)
        self.assertEqual(self.llama_calls(), [])

    def test_a_session_starts_it_and_the_banner_says_this_machine(self):
        self.gguf()
        r = self.jocal("pi")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"llama-server http://127.0.0.1:{self.port} · prompts stay on this machine", r.stderr)
        self.assertEqual(self.pi_run()["argv"][:2], ["--model", "local/Qwen3.5-4B-GGUF"])
        self.assertFalse(self.runtime_answers())   # stopped on the last exit, as with oMLX

    def test_a_session_on_another_model_than_the_one_served_is_refused(self):
        self.gguf()
        self.gguf("Qwen3.5-9B-GGUF", "Qwen3.5-9B-Q4_K_M.gguf")
        self.jocal("up")
        r = self.jocal("pi", "--9b")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("llama-server is serving 4b", r.stderr)
        self.assertIsNone(self.pi_run())
        self.jocal("down")
        self.assertEqual(self.jocal("up", "--9b").returncode, 0)
        self.assertEqual(self.jocal("pi", "--9b").returncode, 0)
        self.assertIn("serving: 9b on llama-server", self.jocal("status").stdout)

    def test_share_offers_only_the_served_model(self):
        self.gguf("Qwen3.5-9B-GGUF", "Qwen3.5-9B-Q4_K_M.gguf")
        self.write_conf(f"GGUF_MODELS_DIR={self.models} SHARE_PORT={self.port + 1}")
        r = self.jocal("share", "--9b")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sharing 9b on llama-server", r.stdout)

    def test_fetch_takes_only_the_files_the_pin_names(self):
        self.write_conf(f'GGUF_MODELS_DIR={self.models} PIN_GGUF_MODELS="4b=org/Four-GGUF@abc123:*Q4_K_M.gguf"')
        r = self.jocal("fetch")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.calls_json("hf.json")["argv"]
        self.assertEqual(argv, ["download", "org/Four-GGUF", "--include", "*Q4_K_M.gguf", "--revision", "abc123",
                                "--local-dir", str(self.models / "Qwen3.5-4B-GGUF")])
        self.assertEqual((self.models / "Qwen3.5-4B-GGUF" / "REVISION").read_text(), "org/Four-GGUF@abc123:*Q4_K_M.gguf\n")

    def calls_json(self, name):
        import json
        return json.loads((self.record / name).read_text())

    def test_status_flags_a_pin_on_a_branch(self):
        self.write_conf(f'GGUF_MODELS_DIR={self.models} PIN_GGUF_MODELS="4b=unsloth/Qwen3.5-4B-GGUF@main:*Q4_K_M.gguf"')
        self.gguf().with_name("REVISION").write_text("unsloth/Qwen3.5-4B-GGUF@main:*Q4_K_M.gguf\n")
        out = self.jocal("status").stdout
        self.assertIn("warning: model 4b (Qwen3.5-4B-GGUF) is pinned to main, not a commit", out)
        self.assertNotIn("omlx", out)

    def test_doctor_asks_for_llama_server_and_a_gguf_not_omlx_or_macos(self):
        r = self.jocal("doctor", LLAMA_SERVER_BIN="/nonexistent/llama-server")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing: llama-server: build llama.cpp", r.stdout)
        self.assertIn("missing: model 4b (Qwen3.5-4B-GGUF): jocal fetch", r.stdout)
        self.assertNotIn("macOS", r.stdout)
        self.assertNotIn("oMLX", r.stdout)
        self.gguf()
        r = self.jocal("doctor")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ok: llama-server found", r.stdout)


if __name__ == "__main__":
    unittest.main()
