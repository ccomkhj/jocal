# Ajax-9B (experimental)

[Ajax-9B](https://huggingface.co/pewdsiepie/Ajax-9B-MLX-4bit) is Qwen3.5-9B fine-tuned for web research and tool use. It ships as the 4-bit/8-bit MLX weights (7.5 GB) plus a LoRA adapter (`ajax-adapter`, 0.35 GB) that carries the fine-tune. **Without the adapter, the model is plain Qwen3.5-9B**, so jocal never serves it without one.

```sh
uv tool install --python 3.13 mlx-vlm==0.8.6   # Ajax's runtime (see below); jocal doctor names it too
jocal fetch --ajax9b                            # ~7.9 GB into ~/models/mlx-vlm, at the pinned commit, checked against SHA256SUMS
jocal pi --ajax9b
```

**Why not oMLX:** oMLX 0.7.0 doesn't load adapters. Its model discovery logs "oMLX does not support LoRA/PEFT adapters" and skips them, so it would serve the base weights under Ajax's name. jocal checked the options in this order:

1. *Native adapter loading in oMLX:* not in 0.7.0. The pin stays.
2. *A merged checkpoint:* fusing means dequantizing the mixed 4/8-bit weights, adding the LoRA, then quantizing again. That moves every fused weight by quantization error, so the result is a different model from the one that was evaluated. It would also double the disk use. Not done.
3. *llama.cpp + GGUF + LoRA:* there is no GGUF of these weights, and converting the MLX mixed quant is lossy and unverified. Not done.
4. *An Ajax-specific MLX server:* **this is what jocal does.** `mlx_vlm_serve.py` runs mlx-vlm 0.8.6's server, which upstream Ajax uses with `--adapter-path`.

`mlx_vlm_serve.py` is jocal's own wrapper around that server. It follows upstream's `serve_ajax.py` (reviewed at the pinned commit, not run) and adds checks:

- **The adapter must load, whole.** mlx-vlm loads adapter weights with `strict=False`, so a mismatched adapter would silently load as a no-op. The wrapper checks the adapter's files before importing mlx. After loading, it checks that every one of the adapter's 496 tensors is in the model with the right shape and the stored values. A failure is a load failure: `jocal up` prints the reason, stops the server and starts no session. jocal waits for `/health` to report both the model and the adapter loaded, and `jocal status` shows the adapter. The adapter's tensor names were also checked against the checkpoint's header: all 248 adapted layers exist in `model.safetensors`.
- **One model.** A request naming any other model gets a 404. Otherwise mlx-vlm would load that model in Ajax's place and bring Ajax back later without its adapter.
- **Offline and local:** 127.0.0.1 only, `HF_HUB_OFFLINE`, and the prompt cache in memory only (1 GB). Each request without a seed gets a fresh one, because mlx-vlm's default seed 0 makes an agent repeat the same choice.

**One large model at a time.** Ajax's runtime uses the same `PORT` as oMLX, so only one of them runs. A Qwen session while Ajax is up, or an Ajax session while oMLX is up, is refused with the reason. With `STOP_RUNTIME=last-exit` (the default) the runtime stops with its last session, so switching is just ending one session and starting the other. A held runtime (`jocal up`) needs `jocal down` first.

**16 GB profile.** Model limits in the config override the global ones for Ajax only: `CTX_MODELS` and `MAX_OUT_MODELS`, with `RAM_GB` as mlx's memory limit. The window reaches mlx-vlm's KV cache (`--max-kv-size`), its answer cap, Pi's `models.json`, the read cap, the web page cap, compaction and Claude Code's limits. Measured on a 16 GB M4: 32K holds. A 30K-token prompt swapped nothing out, with 15% of memory free at the lowest, at 11.9 tok/s; loading the model can push other apps into swap. The price is the wait: a cold prompt is read at ~180 tok/s, so 14K tokens take 74 s to the first word and 30K take 175 s. This needs `PREFILL_STEP_SIZE=512`, which the wrapper sets: with mlx-vlm's 2048, any prompt past ~12K tokens ran out of GPU memory. Close other apps that use the GPU.

**Thinking** is on for Ajax as for every model, as in upstream's benchmarks: mlx-vlm's `--enable-thinking`, and `reasoning: true` in Pi. Take it out of `THINK_MODELS` to turn it off.

**Caveats.** Upstream says Ajax "was trained specifically for the tools in Odysseus" and doesn't recommend it in other apps. jocal's tools are Pi's plus `web_search`/`web_fetch`, not Odysseus's, so the fine-tune may help less here than its GAIA score suggests. Ajax Router and the MTP speculative decoder are not integrated: `jocal fetch` skips them. Ajax runs on Apple Silicon only (there is no GGUF for llama-server). `mlx_vlm_serve.py` patches mlx-vlm internals, so it is tied to `PIN_MLX_VLM=0.8.6`: try a new mlx-vlm in a real session before moving the pin. `jocal summarise` is slow on Ajax: a chunk of notes can take over a minute.

**Is it the default?** No, and it doesn't replace the 9B. On [the benchmark](#benchmarks) it is level with Qwen3.5-9B on the same tools, with thinking on or off, at two thirds of its speed. The 4B stays the default.

**Known issue.** When a tool's output overflows the window, mlx-vlm tries to shorten the conversation itself and fails on Ajax's chat template (`No user query found in messages`), which ends the session.

## Benchmarks

`bench/bench.py` compares models on identical tools, questions, windows and settings, always through `jocal pi --<key> -p`:

```sh
bench/bench.py research --models 4b,9b,ajax9b --runs 3   # frozen web research: fixture engine + pages on loopback
bench/bench.py coding   --models 4b,9b,ajax9b --runs 3   # small coding tasks, each checked by a command
bench/bench.py perf     --models 4b,9b,ajax9b --ctx 8192,16384,32768   # cold start, TTFT, tok/s, peak RSS, swap, free memory
bench/bench.py live     --models 9b,ajax9b               # the same loop against DuckDuckGo; grade the answers by hand
```

The research fixtures (`bench/research.json`) are fictional, so a model can only answer from the pages. They include a two-hop question, a stale-vs-current result, an unanswerable question and a distractor blog with wrong claims and an injected instruction. The bench scores success (all facts plus the required citations), citation accuracy, hallucination (a distractor's claim, or a citation to a page never shown), failed tool calls and whether the model searched *and* fetched. It reads Pi's session file for the tool calls. Results land in `bench/results/`.

**Results**, 2027-01-01, 16 GB M4, 3 runs of 6 research and 3 coding tasks (so 18 and 9 per row; a difference of one or two is noise):

| model | facts right | facts and required citations | research, median | coding | coding, mean |
|---|---|---|---|---|---|
| 4b | 18/18 | 5/18 | 8 s | 8/9 | 18 s |
| 9b | 15/18 | 6/18 | 16 s | 9/9 | 35 s |
| ajax9b | 15/18 | 7/18 | 27 s | 8/9 | 76 s |
| ajax9b, thinking | 18/18 | 6/18 | 35 s | 9/9 | 68 s |

Ajax ran with a 16K window here, and only the last row had thinking on. Every model often leaves out the citation when the question doesn't ask for one. The tasks are easy, so they can't separate the models on hard research. Two of the 9B's misses are runs over the 5-minute limit, spent searching the disk; one of Ajax's is the known issue above.

On macOS the bench runs each question in a sandbox: the model's tools write only to its own folder, jocal's state and temporary files, and can't read the answers in `bench/`. The coding trial behind the "4 of 7" in the README wasn't kept in the repo, so `bench/coding` holds a new, smaller set.
