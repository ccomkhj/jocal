#!/usr/bin/env python3
"""jocal's server for a model that needs a LoRA adapter, such as Ajax-9B: mlx-vlm's OpenAI-compatible server, started
by `jocal up` when MODEL_RUNTIMES gives the model to mlx-vlm (oMLX 0.7.0 skips adapters: it would serve the base
weights under the model's name). Run with the Python of a pinned mlx-vlm (PIN_MLX_VLM), never by hand:

  mlx_vlm_serve.py --model-path <folder> --adapter-path <folder>/<adapter> --served-id <id> --port <port>
                   --max-kv-size <ctx> --max-tokens <max out> --memory-limit-gb <gb> [--enable-thinking]

It serves one model, with its adapter, and never without it:
- the adapter's files are checked before mlx is imported, and after loading every tensor in the adapter file must be
  in the model, with its shape and its values. mlx-vlm loads adapter weights with strict=False, so a mismatched
  adapter would otherwise load silently as a no-op and the base model would answer. A failure is a preload failure
  in /health, which `jocal up` reports and then stops the server.
- a request naming any other model is refused. mlx-vlm would otherwise load that model in place of this one, and the
  started model would come back later without its adapter. It lists no other models.
- it listens on 127.0.0.1 only, offline, with its prompt cache in memory only.
- a request without a seed gets a new one, not mlx-vlm's fixed seed 0 (an agent would repeat the same choice).
- a request without a temperature or top_p gets oMLX's defaults, so models on either runtime sample alike. mlx-vlm's
  is greedy, which would also make the seed moot.
- a malformed tool argument goes to the agent, which tells the model to try again. mlx-vlm fails the whole request.
All but the first and the last two follow Ajax's own serve_ajax.py (pewdsiepie/Ajax-9B-MLX-4bit), reviewed at the pinned commit.

The checks before `main` need no mlx, so the suite runs them with plain Python.
"""
import argparse
import importlib
import json
import os
import secrets
import struct
import sys
from pathlib import Path


OMLX_SAMPLING = {"temperature": 1.0, "top_p": 0.95}   # oMLX 0.7.0's defaults


class AdapterError(Exception):
    pass


def args_from(argv):
    p = argparse.ArgumentParser(prog="mlx_vlm_serve.py")
    p.add_argument("--model-path", required=True)
    p.add_argument("--adapter-path", required=True)
    p.add_argument("--served-id", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--max-kv-size", type=int, required=True)
    p.add_argument("--max-tokens", type=int, required=True)
    p.add_argument("--memory-limit-gb", type=float, required=True)
    p.add_argument("--enable-thinking", action="store_true")
    return p.parse_args(argv)


def adapter_config(adapter):
    """The adapter's config, checked: a LoRA with its parameters and its weights file beside it."""
    adapter = Path(adapter)
    config_file, weights = adapter / "adapter_config.json", adapter / "adapters.safetensors"
    if not adapter.is_dir():
        raise AdapterError(f"no adapter folder at {adapter}")
    for f in (config_file, weights):
        if not f.is_file() or f.stat().st_size == 0:
            raise AdapterError(f"the adapter has no {f.name} in {adapter}")
    try:
        config = json.loads(config_file.read_text())
    except (OSError, ValueError) as e:
        raise AdapterError(f"{config_file} is not JSON ({e})")
    if config.get("fine_tune_type") != "lora" or not isinstance(config.get("lora_parameters"), dict):
        raise AdapterError(f"{config_file} is not a LoRA adapter jocal knows (fine_tune_type lora, lora_parameters)")
    if not config["lora_parameters"].get("keys"):
        raise AdapterError(f"{config_file} names no adapted layers (lora_parameters.keys)")
    return config


def safetensors_shapes(path):
    """{tensor name: shape} from a .safetensors file's header, without reading the tensors."""
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n > 100_000_000:
                raise ValueError("header too large")
            header = json.loads(f.read(n))
    except (OSError, ValueError, struct.error) as e:
        raise AdapterError(f"{path} is not a safetensors file ({e})")
    header.pop("__metadata__", None)
    return {name: list(t["shape"]) for name, t in header.items()}


def coverage_problems(adapter_shapes, model_shapes, keys):
    """What keeps the adapter from applying whole: tensors the model lacks or holds in another shape, and adapted
    layers of the config with no weights. Empty when every adapter tensor has its place."""
    problems = []
    missing = sorted(n for n in adapter_shapes if n not in model_shapes)
    if missing:
        problems.append(f"{len(missing)} adapter tensors are not in the model (first: {missing[0]})")
    shaped = sorted(n for n in adapter_shapes if n in model_shapes and list(model_shapes[n]) != list(adapter_shapes[n]))
    if shaped:
        n = shaped[0]
        problems.append(f"{len(shaped)} adapter tensors differ in shape (first: {n}, {adapter_shapes[n]} in the "
                        f"adapter, {list(model_shapes[n])} in the model)")
    modules = {n.rsplit(".", 1)[0] for n in adapter_shapes}
    unweighted = sorted(k for k in keys if k not in modules)
    if unweighted:
        problems.append(f"{len(unweighted)} adapted layers in adapter_config.json have no weights (first: {unweighted[0]})")
    if not adapter_shapes:
        problems.append("the adapter file holds no tensors")
    return problems


def main(argv):
    a = args_from(argv)
    model, adapter = str(Path(a.model_path).resolve()), str(Path(a.adapter_path).resolve())
    if not (Path(model) / "config.json").is_file():
        sys.exit(f"jocal: no model at {model} (no config.json)")
    try:
        config = adapter_config(adapter)
        file_shapes = safetensors_shapes(Path(adapter) / "adapters.safetensors")
    except AdapterError as e:
        sys.exit(f"jocal: the adapter can't be used, so {a.served_id} is not served: {e}")
    keys = config["lora_parameters"]["keys"]

    # Before mlx-vlm is imported: it reads these when it loads. Offline, the prompt cache in memory only.
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      APC_ENABLED="1", APC_DISK_ENABLED="0")
    os.environ.setdefault("APC_MEMORY_MAX_GB", "1")
    os.environ.setdefault("APC_CHECKPOINT_INTERVAL_TOKENS", "512")
    # mlx-vlm's 2048 runs a 16 GB Mac out of GPU memory about 10K tokens into a prompt; 512 reads it just as fast.
    os.environ.setdefault("PREFILL_STEP_SIZE", "512")

    import mlx.core as mx
    from mlx.utils import tree_flatten
    import mlx_vlm.utils as vlm_utils
    import mlx_vlm.server as server
    from mlx_vlm.server import request_normalization
    from mlx_vlm.tools.parsers import qwen3_coder
    from fastapi import HTTPException

    app = importlib.import_module("mlx_vlm.server.app")   # `import ... as app` gives the FastAPI object of that name

    mx.set_memory_limit(int(a.memory_limit_gb * 2**30))

    apply_lora_layers = vlm_utils.apply_lora_layers

    def checked_apply(model_obj, adapter_path):
        """mlx-vlm's adapter loader, then proof that every adapter tensor landed: name, shape and values."""
        out = apply_lora_layers(model_obj, adapter_path)
        params = dict(tree_flatten(out.parameters()))
        problems = coverage_problems(file_shapes, {n: list(v.shape) for n, v in params.items()}, keys)
        if not problems:
            stored = mx.load(str(Path(adapter) / "adapters.safetensors"))
            differ = sorted(n for n, v in stored.items() if not mx.array_equal(params[n], v).item())
            if differ:
                problems.append(f"{len(differ)} adapter tensors did not load (first: {differ[0]})")
        if problems:
            raise RuntimeError(f"jocal: adapter {adapter_path} did not apply to {a.served_id}: " + "; ".join(problems))
        print(f"jocal: adapter {adapter_path} applied to {a.served_id}: {len(file_shapes)} tensors, "
              f"{len(keys)} layers, all checked", flush=True)
        return out

    vlm_utils.apply_lora_layers = checked_apply

    get_cached_model = app._get_cached_model

    def one_model(model_path, *args, model_kind="auto", **kwargs):
        """Every text request gets the started model with its adapter; a request for another model is refused."""
        if model_kind in ("auto", "text_generation"):
            if model_path not in (a.served_id, model):
                raise HTTPException(status_code=404, detail=f"this server serves only {a.served_id}, with its adapter")
            kwargs.pop("adapter_path", None)
            return get_cached_model(model, adapter, model_kind=model_kind, **kwargs)
        raise HTTPException(status_code=404, detail=f"this server serves only {a.served_id}, with its adapter")

    app._get_cached_model = one_model
    app.discover_models = lambda *args, **kwargs: []

    build = request_normalization._build_gen_args

    def seeded(request, *args, **kwargs):
        built = build(request, *args, **kwargs)
        sent = getattr(request, "model_fields_set", ())
        if "seed" not in sent:
            built.seed = secrets.randbits(31)
        for name, default in OMLX_SAMPLING.items():
            if name not in sent:
                setattr(built, name, default)
        return built

    request_normalization._build_gen_args = seeded

    convert = qwen3_coder._convert_param_value

    def lenient(value, name, config):
        """A tool argument that isn't what its schema asks for, as the text the model wrote, like oMLX does."""
        try:
            return convert(value, name, config)
        except (ValueError, SyntaxError, TypeError):
            return value

    qwen3_coder._convert_param_value = lenient

    sys.argv = ["mlx_vlm.server", "--host", "127.0.0.1", "--port", str(a.port), "--model", model,
                "--adapter-path", adapter, "--max-kv-size", str(a.max_kv_size), "--max-tokens", str(a.max_tokens),
                "--max-num-seqs", "1", "--log-level", "INFO"]
    if a.enable_thinking:
        sys.argv.append("--enable-thinking")
    server.main()


if __name__ == "__main__":
    main(sys.argv[1:])
