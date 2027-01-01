"""Ajax-9B: a model that needs its LoRA adapter, served by mlx-vlm (mlx_vlm_serve.py) on PORT instead of oMLX, one
large model at a time. The fake mlx-vlm Python stands in for the server; mlx_vlm_serve.py's own checks, which need
no mlx, run under plain Python. Its per-model window, answer budget and thinking reach the runtime, Pi and the read cap."""

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness import FAKES, REPO, JocalTest, free_port

AJAX = "Ajax-9B-MLX-4bit"
sys.path.insert(0, str(REPO))
import mlx_vlm_serve  # noqa: E402


def safetensors(path, tensors):
    """A .safetensors file with a header naming `tensors` ({name: shape}) and no data worth reading."""
    header = json.dumps({n: {"dtype": "F16", "shape": s, "data_offsets": [0, 0]} for n, s in tensors.items()}).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header)


ADAPTER_CONFIG = {"fine_tune_type": "lora", "num_layers": 32,
                  "lora_parameters": {"rank": 32, "scale": 2.0, "dropout": 0.0, "keys": ["lm.layers.0.q", "lm.layers.0.v"]}}
ADAPTER_TENSORS = {"lm.layers.0.q.lora_a": [64, 32], "lm.layers.0.q.lora_b": [32, 64],
                   "lm.layers.0.v.lora_a": [64, 32], "lm.layers.0.v.lora_b": [32, 16]}


class AjaxTest(JocalTest):
    def setUp(self):
        super().setUp()
        self.mlx, self.vlm = self.tmp / "models" / "mlx", self.tmp / "models" / "mlx-vlm"
        self.write_conf()

    def write_conf(self, extra=""):
        super().write_conf(f"MODELS_DIR={self.mlx} MLX_VLM_MODELS_DIR={self.vlm} MLX_VLM_PYTHON={FAKES}/mlx-vlm-python "
                           f"CTX_MODELS=ajax9b=16384 MAX_OUT_MODELS=ajax9b=2048\n{extra}")

    def install_ajax(self, adapter=True):
        d = self.vlm / AJAX
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text("{}")
        if adapter:
            (d / "ajax-adapter").mkdir(exist_ok=True)
            (d / "ajax-adapter" / "adapter_config.json").write_text(json.dumps(ADAPTER_CONFIG))
            safetensors(d / "ajax-adapter" / "adapters.safetensors", ADAPTER_TENSORS)
        return d

    def mlx_vlm_calls(self):
        return self.calls("mlx-vlm.calls")

    def mlx_vlm_pid(self):
        path = self.state / "mlx-vlm" / "pid"
        return int(path.read_text()) if path.exists() else None

    def pi_models(self):
        return json.loads(self.pi_run()["files"]["models.json"])["providers"]["local"]["models"]


class Patches(unittest.TestCase):
    """main's patches against a stub mlx-vlm laid out like 0.8.6, whose server package exports the FastAPI object as
    `app`, the name of the submodule that holds the patched functions."""
    STUB = {
        "mlx/__init__.py": "",
        "mlx/core.py": "def set_memory_limit(n): pass",
        "mlx/utils.py": "def tree_flatten(t): return []",
        "fastapi.py": "class HTTPException(Exception):\n  def __init__(self, status_code, detail): self.status_code = status_code",
        "mlx_vlm/__init__.py": "",
        "mlx_vlm/utils.py": "def apply_lora_layers(m, p): return m",
        "mlx_vlm/tools/__init__.py": "",
        "mlx_vlm/tools/parsers/__init__.py": "",
        "mlx_vlm/tools/parsers/qwen3_coder.py": "import ast\ndef _convert_param_value(v, n, c): return ast.literal_eval(v)",
        "mlx_vlm/server/app.py": "app = object()\ndef discover_models(*a): return ['other']\n"
                                 "def _get_cached_model(*a, **k): return a, k",
        "mlx_vlm/server/request_normalization.py": "def _build_gen_args(request): return request",
        "mlx_vlm/server/__init__.py": """
import os, sys
from .app import app
from . import request_normalization as rn
class Request:
    def __init__(self, **k): self.seed = 0; self.temperature = 0.0; self.top_p = 1.0; self.__dict__.update(k); self.model_fields_set = set(k)
def main():
    mod = sys.modules["mlx_vlm.server.app"]
    (model, adapter), _ = mod._get_cached_model("Ajax", "someone-elses-adapter")
    assert model.endswith("/model") and adapter.endswith("/model/adapter"), (model, adapter)
    try: mod._get_cached_model("other")
    except Exception as e: assert e.status_code == 404
    else: raise AssertionError("served another model")
    assert mod.discover_models() == []
    assert rn._build_gen_args(Request(seed=7)).seed == 7
    assert len({rn._build_gen_args(Request()).seed for _ in range(5)}) > 1
    plain, sent = rn._build_gen_args(Request()), rn._build_gen_args(Request(temperature=0.0))
    assert (plain.temperature, plain.top_p, sent.temperature) == (1.0, 0.95, 0.0)
    assert os.environ["PREFILL_STEP_SIZE"] == "512"
    from mlx_vlm.tools.parsers import qwen3_coder
    assert [qwen3_coder._convert_param_value(v, "edits", {}) for v in ("[1]", "[{bad")] == [[1], "[{bad"]
    print("patched")
""",
    }

    def test_they_land_on_the_servers_own_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, text in self.STUB.items():
                (tmp / "lib" / name).parent.mkdir(parents=True, exist_ok=True)
                (tmp / "lib" / name).write_text(text)
            adapter = tmp / "model" / "adapter"
            adapter.mkdir(parents=True)
            (tmp / "model" / "config.json").write_text("{}")
            (adapter / "adapter_config.json").write_text(json.dumps(ADAPTER_CONFIG))
            safetensors(adapter / "adapters.safetensors", ADAPTER_TENSORS)
            r = subprocess.run([sys.executable, str(REPO / "mlx_vlm_serve.py"), "--model-path", str(tmp / "model"),
                                "--adapter-path", str(adapter), "--served-id", "Ajax", "--port", "1", "--max-kv-size", "1",
                                "--max-tokens", "1", "--memory-limit-gb", "1"],
                               env=os.environ | {"PYTHONPATH": str(tmp / "lib")}, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, "patched\n"), r.stderr)


class Runtime(AjaxTest):
    def test_up_starts_mlx_vlm_with_the_model_its_adapter_and_its_own_limits(self):
        d = self.install_ajax()
        r = self.jocal("up", "--ajax9b")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.runtime_answers())
        [call] = self.mlx_vlm_calls()
        self.assertEqual(call["argv"], [str(REPO / "mlx_vlm_serve.py"), "--model-path", str(d),
                                        "--adapter-path", f"{d}/ajax-adapter", "--served-id", AJAX,
                                        "--port", str(self.port), "--max-kv-size", "16384", "--max-tokens", "2048",
                                        "--memory-limit-gb", "10"])
        self.assertEqual(call["env"], {"HF_HUB_OFFLINE": "1"})
        self.assertEqual(self.omlx_calls(), [])
        self.assertEqual((self.state / "mlx-vlm" / "model").read_text(), "ajax9b\n")

    def test_without_its_adapter_folder_nothing_starts(self):
        self.install_ajax(adapter=False)
        r = self.jocal("pi", "--ajax9b")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"model ajax9b needs its adapter, and {self.vlm}/{AJAX}/ajax-adapter is missing or incomplete", r.stderr)
        self.assertIn("jocal fetch --ajax9b", r.stderr)
        self.assertEqual(self.mlx_vlm_calls(), [])
        self.assertIsNone(self.pi_run())

    def test_a_model_on_mlx_vlm_without_an_adapter_entry_is_refused(self):
        self.install_ajax()
        self.write_conf('ADAPTERS=""')
        r = self.jocal("up", "--ajax9b")
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no adapter in ADAPTERS", r.stderr)
        self.assertEqual(self.mlx_vlm_calls(), [])

    def test_a_model_that_is_not_fetched_names_the_fetch(self):
        r = self.jocal("up", "--ajax9b")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"no model in {self.vlm}/{AJAX}; fetch it with: jocal fetch --ajax9b", r.stderr)

    def test_a_failed_adapter_check_fails_the_start_with_the_reason_and_stops_the_server(self):
        self.install_ajax()
        r = self.jocal("pi", "--ajax9b", FAKE_MLX_VLM_HEALTH="fail")
        self.assertEqual(r.returncode, 1)
        self.assertIn("mlx-vlm did not come up", r.stderr)
        self.assertIn("adapter did not apply: 496 adapter tensors are not in the model", r.stderr)
        self.assertIsNone(self.pi_run())
        self.assertFalse(self.runtime_answers())
        self.assertIsNone(self.mlx_vlm_pid())

    def test_a_server_ready_without_the_adapter_is_never_used(self):
        self.install_ajax()
        r = self.jocal("pi", "--ajax9b", FAKE_MLX_VLM_HEALTH="no-adapter")
        self.assertEqual(r.returncode, 1)
        self.assertIn("the model loaded without its adapter", r.stderr)
        self.assertIsNone(self.pi_run())
        self.assertFalse(self.runtime_answers())

    def test_it_waits_for_the_model_to_load(self):
        self.install_ajax()
        r = self.jocal("pi", "--ajax9b", FAKE_MLX_VLM_DELAY="1.5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(self.pi_run())

    def test_missing_mlx_vlm_names_how_to_install_it(self):
        self.install_ajax()
        self.write_conf("MLX_VLM_PYTHON=/nonexistent/python")
        r = self.jocal("up", "--ajax9b")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uv tool install --python 3.13 mlx-vlm==0.8.6", r.stderr)

    def test_thinking_is_off_unless_the_model_is_in_think_models(self):
        self.install_ajax()
        self.jocal("pi", "--ajax9b")
        self.assertNotIn("--enable-thinking", self.mlx_vlm_calls()[0]["argv"])
        self.assertFalse(self.pi_models()[0]["reasoning"])
        self.write_conf('THINK_MODELS="ajax9b"')
        self.jocal("pi", "--ajax9b")
        self.assertEqual(self.mlx_vlm_calls()[1]["argv"][-1], "--enable-thinking")
        self.assertTrue(self.pi_models()[0]["reasoning"])


class OneModelAtATime(AjaxTest):
    def test_an_ajax_session_ends_and_stops_mlx_vlm_then_qwen_starts_omlx(self):
        self.install_ajax()
        self.assertEqual(self.jocal("pi", "--ajax9b").returncode, 0)
        self.assertFalse(self.runtime_answers())   # stopped at the last exit
        r = self.jocal("pi")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.omlx_calls()), 1)

    def test_a_qwen_session_is_refused_while_ajax_runs(self):
        self.install_ajax()
        session = self.start_session("--ajax9b")
        r = self.jocal("pi")
        self.assertEqual(r.returncode, 1)
        self.assertIn("mlx-vlm (ajax9b) holds", r.stderr)
        self.assertIn("one large model at a time", r.stderr)
        self.assertEqual(self.omlx_calls(), [])
        self.end_session(session)
        self.assertFalse(self.runtime_answers())

    def test_ajax_is_refused_while_omlx_is_held_and_starts_after_down(self):
        self.install_ajax()
        self.jocal("up")
        r = self.jocal("pi", "--ajax9b")
        self.assertEqual(r.returncode, 1)
        self.assertIn("oMLX holds", r.stderr)
        self.assertEqual(self.mlx_vlm_calls(), [])
        self.assertEqual(self.jocal("down").returncode, 0)
        self.assertEqual(self.jocal("pi", "--ajax9b").returncode, 0)

    def test_status_shows_the_adapter_and_down_stops_mlx_vlm(self):
        d = self.install_ajax()
        self.jocal("up", "--ajax9b")
        out = self.jocal("status").stdout
        self.assertIn("serving: ajax9b on mlx-vlm", out)
        self.assertIn(f"adapter: {d}/ajax-adapter", out)
        self.assertIn("held: by jocal up", out)
        self.assertEqual(self.jocal("down").returncode, 0)
        self.assertFalse(self.runtime_answers())
        self.assertIn("runtime: down", self.jocal("status").stdout)


class Limits(AjaxTest):
    def test_pi_on_ajax_gets_only_ajax_with_its_window_and_budgets(self):
        self.install_ajax()
        r = self.jocal("pi", "--ajax9b")
        self.assertEqual(r.returncode, 0, r.stderr)
        pi = self.pi_run()
        self.assertEqual([(m["id"], m["contextWindow"], m["maxTokens"]) for m in self.pi_models()], [(AJAX, 16384, 2048)])
        self.assertEqual(json.loads(pi["files"]["settings.json"])["compaction"], {"reserveTokens": 2048, "keepRecentTokens": 4096})
        self.assertEqual(pi["env"]["JOCAL_READ_CAP_TOKENS"], "6144")   # 16384 - 2048 - 8192
        self.assertIn(f"local/{AJAX}", pi["argv"])
        self.assertIn(f"JOCAL · pi · ajax9b ({AJAX}) · mlx-vlm http://127.0.0.1:{self.port} · prompts stay on this Mac", r.stderr)

    def test_pi_on_qwen_keeps_its_window_and_never_lists_ajax(self):
        self.jocal("pi")
        self.assertEqual([(m["id"], m["contextWindow"], m["maxTokens"]) for m in self.pi_models()],
                         [("Qwen3.5-4B-MLX-4bit", 32768, 4096), ("Qwen3.5-9B-MLX-4bit", 32768, 4096)])
        self.assertEqual(self.pi_run()["env"]["JOCAL_READ_CAP_TOKENS"], "20480")

    def test_omlx_never_sees_ajax_and_gets_each_models_own_window(self):
        self.write_conf('CTX_MODELS="9b=24576 ajax9b=16384"')
        self.jocal("up")
        [call] = self.omlx_calls()
        self.assertEqual(call["argv"][call["argv"].index("--model-dir") + 1], str(self.mlx))
        models = call["settings"]["models"]
        self.assertEqual(sorted(models), ["Qwen3.5-4B-MLX-4bit", "Qwen3.5-9B-MLX-4bit"])
        self.assertEqual(models["Qwen3.5-9B-MLX-4bit"]["max_context_window"], 24576)
        self.assertEqual(models["Qwen3.5-4B-MLX-4bit"]["max_context_window"], 32768)

    def test_a_model_window_at_8k_still_leaves_a_read_budget(self):
        self.install_ajax()
        self.write_conf('CTX_MODELS="ajax9b=8192" MAX_OUT_MODELS="ajax9b=1024"')
        self.jocal("pi", "--ajax9b")
        self.assertEqual(self.pi_run()["env"]["JOCAL_READ_CAP_TOKENS"], "3072")   # 8192 - 1024 - 4096
        self.assertEqual(json.loads(self.pi_run()["files"]["settings.json"])["compaction"]["keepRecentTokens"], 2048)

    def test_a_model_window_that_is_not_a_number_is_refused(self):
        self.write_conf('CTX_MODELS="ajax9b=big"')
        r = self.jocal("pi", "--ajax9b", "--explain")
        self.assertEqual(r.returncode, 2)
        self.assertIn("model ajax9b has CTX=big", r.stderr)

    def test_claude_on_ajax_gets_the_same_window(self):
        self.install_ajax()
        self.jocal("claude", "--ajax9b")
        env = self.claude_run()["env"]
        self.assertEqual((env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"],
                          env["CLAUDE_CODE_FILE_READ_MAX_OUTPUT_TOKENS"]), ("16384", "2048", "6144"))

    def test_explain_shows_the_window_and_the_runtime(self):
        r = self.jocal("pi", "--ajax9b", "--explain")
        self.assertIn("window: 16384 tokens, answers up to 2048, thinking off (mlx-vlm)", r.stdout)


class Commands(AjaxTest):
    def test_ask_is_pi_in_print_mode_and_continue_resumes(self):
        self.jocal("ask", "--web", "what is new in MLX?")
        argv = self.pi_run()["argv"]
        self.assertEqual(argv[-2:], ["-p", "what is new in MLX?"])
        self.assertIn("web_fetch", argv[argv.index("--tools") + 1])
        self.jocal("continue", "--9b")
        argv = self.pi_run()["argv"]
        self.assertEqual(argv[-1], "--continue")
        self.assertIn("local/Qwen3.5-9B-MLX-4bit", argv)

    def test_status_and_doctor_know_ajax(self):
        out = self.jocal("status").stdout
        self.assertIn("candidate under trial: ajax9b (Ajax-9B-MLX-4bit) challenges 9b", out)
        self.assertNotIn("mlx-vlm", out)   # not fetched: not checked
        d = self.install_ajax()
        (d / "REVISION").write_text("pewdsiepie/Ajax-9B-MLX-4bit@7658b6ee22dc472c60df5a4b22c12c61dd859425:*.json,*.jinja,"
                                    "model.safetensors,ajax-adapter/*,SHA256SUMS\n")
        out = self.jocal("status").stdout
        self.assertIn("mlx-vlm 0.8.6", out)
        self.assertIn("ajax9b pewdsiepie/Ajax-9B-MLX-4bit@7658b6ee", out)
        self.assertIn("models: 1 installed (MAX_MODELS=2 + 1 candidate)", out)
        self.assertIn("warning: mlx-vlm is 0.9.0, but PIN_MLX_VLM=0.8.6", self.jocal("status", FAKE_MLX_VLM_VERSION="0.9.0").stdout)
        doctor = self.jocal("doctor").stdout
        self.assertIn(f"ok: model ajax9b ({AJAX}) in {self.vlm}", doctor)
        self.assertIn("ok: mlx-vlm 0.8.6", doctor)
        (d / "ajax-adapter" / "adapters.safetensors").unlink()
        self.assertIn("missing: the adapter of ajax9b", self.jocal("doctor").stdout)

    def test_share_serves_ajax_alone_with_its_window(self):
        self.install_ajax()
        self.write_conf(f"SHARE_PORT={free_port()}")
        r = self.jocal("share", "--ajax9b")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sharing ajax9b on mlx-vlm", r.stdout)
        info = json.loads((self.state / "share" / "info.json").read_text())
        self.assertEqual(info, {"models": [["ajax9b", AJAX]], "ctx": 16384, "max_out": 2048, "runtime": "mlx-vlm"})
        self.jocal("unshare")
        self.jocal("down")

    def test_linux_servers_have_no_ajax(self):
        r = self.jocal("pi", "--ajax9b", "--explain", JOCAL_UNAME="Linux x86_64")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown model '--ajax9b'", r.stderr)


class Fetch(AjaxTest):
    PIN = "org/Ajax@c1:*.json,model.safetensors,ajax-adapter/*,SHA256SUMS"

    def setUp(self):
        super().setUp()
        self.write_conf(f'PIN_MODELS="4b=org/Four@c4 ajax9b={self.PIN}"')

    def files(self, sums=True, adapter=True, bad=False):
        files = {"model.safetensors": "weights"}
        if adapter:
            files |= {"ajax-adapter/adapter_config.json": "{}", "ajax-adapter/adapters.safetensors": "lora"}
        if sums:
            lines = [f"{hashlib.sha256(('x' if bad else t).encode()).hexdigest()}  ./{n}" for n, t in files.items()]
            files["SHA256SUMS"] = "\n".join(lines + ["0" * 64 + "  ./mtp.safetensors"]) + "\n"   # left out by the globs
        return json.dumps(files)

    def test_fetch_takes_the_pinned_files_into_mlx_vlms_folder_and_checks_them(self):
        r = self.jocal("fetch", "--ajax9b", FAKE_HF_FILES=self.files())
        self.assertEqual(r.returncode, 0, r.stderr)
        d = self.vlm / AJAX
        self.assertEqual(self.calls_hf()["argv"], ["download", "org/Ajax", "--include", "*.json", "--include",
                                                   "model.safetensors", "--include", "ajax-adapter/*",
                                                   "--include", "SHA256SUMS", "--revision", "c1", "--local-dir", str(d)])
        self.assertIn("3 files match SHA256SUMS", r.stderr)
        self.assertEqual((d / "REVISION").read_text(), f"{self.PIN}\n")

    def test_a_file_that_differs_from_sha256sums_records_no_revision(self):
        r = self.jocal("fetch", "--ajax9b", FAKE_HF_FILES=self.files(bad=True))
        self.assertEqual(r.returncode, 1)
        self.assertIn("differ from SHA256SUMS", r.stderr)
        self.assertFalse((self.vlm / AJAX / "REVISION").exists())

    def test_a_download_without_the_adapter_records_no_revision(self):
        r = self.jocal("fetch", "--ajax9b", FAKE_HF_FILES=self.files(adapter=False))
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no adapter in ajax-adapter/", r.stderr)
        self.assertFalse((self.vlm / AJAX / "REVISION").exists())

    def calls_hf(self):
        return json.loads((self.record / "hf.json").read_text())


class ServeChecks(unittest.TestCase):
    """mlx_vlm_serve.py's checks before mlx is imported, and its check of the adapter against the loaded model."""

    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp(prefix="jocal-adapter-"))

    def adapter(self, config=ADAPTER_CONFIG, tensors=ADAPTER_TENSORS):
        if config is not None:
            (self.dir / "adapter_config.json").write_text(config if isinstance(config, str) else json.dumps(config))
        if tensors is not None:
            safetensors(self.dir / "adapters.safetensors", tensors)
        return self.dir

    def test_a_lora_adapter_passes(self):
        self.assertEqual(mlx_vlm_serve.adapter_config(self.adapter())["lora_parameters"]["rank"], 32)
        self.assertEqual(mlx_vlm_serve.safetensors_shapes(self.dir / "adapters.safetensors"), ADAPTER_TENSORS)

    def test_missing_or_wrong_adapter_files_are_refused(self):
        cases = [({"config": None}, "no adapter_config.json"), ({"tensors": None}, "no adapters.safetensors"),
                 ({"config": "{nope"}, "is not JSON"), ({"config": {"fine_tune_type": "full"}}, "not a LoRA adapter"),
                 ({"config": {"fine_tune_type": "lora", "lora_parameters": {"keys": []}}}, "names no adapted layers")]
        for kwargs, why in cases:
            for f in self.dir.iterdir():
                f.unlink()
            with self.assertRaises(mlx_vlm_serve.AdapterError, msg=why) as e:
                mlx_vlm_serve.adapter_config(self.adapter(**kwargs))
            self.assertIn(why, str(e.exception))
        with self.assertRaises(mlx_vlm_serve.AdapterError):
            mlx_vlm_serve.adapter_config(self.dir / "nowhere")

    def test_an_adapter_that_fits_the_model_has_no_problems(self):
        model = {**ADAPTER_TENSORS, "lm.layers.0.q.weight": [64, 64]}
        self.assertEqual(mlx_vlm_serve.coverage_problems(ADAPTER_TENSORS, model, ADAPTER_CONFIG["lora_parameters"]["keys"]), [])

    def test_an_adapter_for_another_model_is_caught(self):
        keys = ADAPTER_CONFIG["lora_parameters"]["keys"]
        missing = mlx_vlm_serve.coverage_problems(ADAPTER_TENSORS, {"lm.layers.0.q.lora_a": [64, 32]}, keys)
        self.assertIn("3 adapter tensors are not in the model", missing[0])
        shaped = mlx_vlm_serve.coverage_problems(ADAPTER_TENSORS, {**ADAPTER_TENSORS, "lm.layers.0.v.lora_b": [32, 99]}, keys)
        self.assertIn("1 adapter tensors differ in shape (first: lm.layers.0.v.lora_b, [32, 16] in the adapter, [32, 99]", shaped[0])
        unweighted = mlx_vlm_serve.coverage_problems(ADAPTER_TENSORS, ADAPTER_TENSORS, keys + ["lm.layers.1.q"])
        self.assertIn("1 adapted layers in adapter_config.json have no weights (first: lm.layers.1.q)", unweighted[0])
        self.assertIn("holds no tensors", mlx_vlm_serve.coverage_problems({}, {}, [])[0])

    def test_the_server_refuses_to_start_without_a_usable_adapter_before_importing_mlx(self):
        model = self.dir / "model"
        model.mkdir()
        (model / "config.json").write_text("{}")
        r = subprocess.run([sys.executable, str(REPO / "mlx_vlm_serve.py"), "--model-path", str(model), "--adapter-path",
                            str(model / "ajax-adapter"), "--served-id", AJAX, "--port", "1", "--max-kv-size", "16384",
                            "--max-tokens", "2048", "--memory-limit-gb", "10"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"the adapter can't be used, so {AJAX} is not served: no adapter folder", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
