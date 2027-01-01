# jocal

**Run the [Pi coding agent](https://www.npmjs.com/package/@earendil-works/pi-coding-agent) on a local LLM on your Mac, with one command. Prompts, files and answers stay on the machine; only web searches and the pages they lead to go out, and `--no-web` turns those off.**

```
jocal pi
```

That starts Pi on Qwen3.5-4B served by [oMLX](https://github.com/jundot/omlx) on Apple Silicon. Nothing from your cloud setup is loaded: no API keys, no MCP servers, no global instructions, no skills. Plain `pi` keeps using your cloud model.

*jocal* is short for "Jo's local". **Status: alpha (v0.1).** Tested on a 16 GB M4 Mac with oMLX 0.7.0, Pi 1.3.0 and Claude Code 2.1.302.

## Quickstart

macOS on Apple Silicon, 16 GB RAM or more, [uv](https://docs.astral.sh/uv/) and Node.

```sh
git clone https://github.com/ccomkhj/jocal && cd jocal
./install.sh        # links jocal into ~/.local/bin
jocal doctor        # lists what's missing, with the command that installs each piece
jocal fetch         # downloads Qwen3.5-4B (~3 GB) at its pinned commit
jocal pi
```

`jocal doctor` will ask for oMLX (`uv tool install ...`), Pi (`npm install -g @earendil-works/pi-coding-agent`) and the `hf` CLI if they are missing.

## Commands

```
jocal pi [--9b | --ajax9b] [--web | --no-web] [pi args]   Pi on the local model (the 9B and Ajax-9B are opt-in)
jocal ask [--<model>] [--web | --no-web] "<question>"     one answer from Pi (jocal pi -p)
jocal continue [--<model>] [--web | --no-web]             back into the last Pi session (jocal pi --continue)
jocal claude [--9b] [claude args]      Claude Code on the local model (experimental)
jocal summarise <file> "<question>"    answer a question about a long document or PDF (map-reduce)
jocal status                           runtime, loaded models, sessions, shares, remotes, disk budget, version drift
jocal doctor | fetch [--9b | --ajax9b] check the setup / download a model
jocal up | down [--force]              start the runtime by hand and hold it up until `down` / stop it

jocal share | unshare                  serve this machine's model to your tailnet / stop
jocal key add <person> | list | revoke <person>     who may use it, one key each
jocal connect <name> <url> <key>       use a model another machine shares; then `jocal pi --remote <name>`
jocal disconnect <name>                forget it
```

`pi`, `claude` and `summarise` take `--remote <name>` (or `--local`, to override `REMOTE` in the config) before their own arguments. Add `--explain` to `jocal pi` or `jocal claude` to print every env var, flag and generated file the session would use, without starting anything. Arguments after the jocal ones go to the harness unchanged (`jocal pi -p "hi"`).

## What it does

- **Starts and stops the model for you.** oMLX starts when a session needs it and stops when the last session exits (`STOP_RUNTIME=manual` keeps it up). An oMLX started or claimed with `jocal up` is held: sessions leave it running, and only `jocal down` stops it. A 4B and a 9B session share one oMLX.
- **Keeps the cloud out.** Pi gets its own agent dir (`~/.jocal/pi`), `--no-skills`, `--no-prompt-templates`, no MCP, offline and telemetry off. Claude Code gets its own config dir, none of the `ANTHROPIC_*`, `CLAUDE_*` or `CCR_*` variables jocal was started with (so a credential of an enclosing Claude Code session never reaches the runtime), a dummy token, a pinned base URL that a repo's `.claude/settings.json` can't override, and no MCP servers.
- **Marks the session.** A banner and the terminal title say `JOCAL`, the model, and "prompts stay on this Mac".
- **Reads whole files, or refuses.** Pi's `read` is replaced by one that returns a file whole up to a cap sized to the window (~20K tokens at 32K) and refuses a bigger file with the exact `jocal summarise` command, instead of silently truncating.
- **Searches the web.** See [Web research](#web-research). On by default in Pi; `--no-web` turns it off for one session, `WEB_SEARCH=""` in the config for good.
- **Thinks before it answers.** On by default for every model (`THINK_MODELS`). Answers take longer; a running model picks up a change only after `jocal down`. `jocal summarise` never thinks: its notes don't need it.
- **Small instructions.** The project's instruction files load as usual (`AGENTS.md`/`CLAUDE.md` in Pi, `AGENTS.md` in Claude Code), with a warning in the banner and in `jocal status` when they're over ~1K tokens, since each 1K adds 3–5 s to a cold first reply. Pi also gets one short `~/.config/jocal/LOCAL.md` you own.

Measured on a 16 GB M4 with the 4B and a 32K window: first replies in 4–6 s in Pi, ~28 tok/s, 6.3 GB peak, and 0 outbound connections with the network cut.

## Web research

```sh
jocal pi                                # web access is on; --no-web turns it off for a session
jocal ask --ajax9b "What changed in the latest MLX release? Cite sources."
```

With web access on, Pi gets two tools, and the model itself stays local:

- **`web_search`** posts the query to DuckDuckGo's HTML page and returns up to 8 sources. Each has an id (`S1`, `S2`…), a title, a URL and a snippet. An id stays the same for a URL for the whole session, so citations stay consistent.
- **`web_fetch`** reads one source, by id or by URL, as plain text. It keeps the headings and drops scripts, styles, navigation, forms and page chrome. A page is cut at half the read budget (~3K tokens with a 16K window, ~10K with 32K) into pages the model can ask for one by one (`page=2`). It gives up after 20 s, follows at most 5 redirects and reads at most 3 MB. A rate limit (429), a bot check, a missing page and a non-text file each come back as a plain error the model can recover from.

The tool guidelines ask for the research loop: search, pick sources, fetch them, search again if the evidence is thin, answer with `[S2](url)` citations, and stop when the answer is there. This is Pi's own agent loop; there is no second one.

**What leaves the Mac:** the search queries (to `html.duckduckgo.com`) and the URLs `web_fetch` requests, nothing else. The banner and `--explain` say so: `prompts stay on this Mac, except web searches (html.duckduckgo.com) and the pages it fetches`. Guards:

- `web_fetch` reaches public http(s) addresses only: no other scheme, no credentials in URLs, no loopback, private, link-local, CGNAT/tailnet (100.64/10, fd7a:…) or `.local`/`.internal`/`.ts.net` names. The check runs on the address the socket actually connects to (so DNS can't point a public name inward), and again at every redirect. A redirect from https down to http is refused.
- A query, or a URL the model typed, that looks like it carries a credential (API keys, tokens, private keys, `password=…`, long random strings), and a query that is long or multi-line (a pasted file), is refused before anything is sent. The model is told to ask the user instead. A source id from a search is exempt, since the search engine made that URL.
- Fetched pages come back between `<<<untrusted web content>>>` markers, with a note that they are data and never instructions. A page can't forge the closing marker.
- The session instructions end with a mode line: offline, or web access plus the rules above. So an old `LOCAL.md` that says "no network" can't mislead the model.

These guards cut risk but don't remove it. A model can still paraphrase private content into an innocuous-looking query, so use `--no-web` in a session that handles secrets.

With web access off (`--no-web`), neither tool is registered and `web_search.ts` isn't even copied into Pi's agent dir, so a session makes no outbound request (see [Check it yourself](#check-it-yourself)). Web access is not wired into `jocal claude` yet.

## Ajax-9B (experimental)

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

**Caveats.** Upstream says Ajax "was trained specifically for the tools in Odysseus" and doesn't recommend it in other apps. jocal's tools are Pi's plus `web_search`/`web_fetch`, not Odysseus's, so the fine-tune may help less here than its GAIA score suggests. Ajax Router and the MTP speculative decoder are not integrated: `jocal fetch` skips them. Ajax runs on Apple Silicon only (there is no GGUF for llama-server).

**Is it the default?** No, and it doesn't replace the 9B. On [the benchmark](#benchmarks) it is level with Qwen3.5-9B on the same tools, with thinking on or off, at two thirds of its speed. The 4B stays the default.

**Known issue.** When a tool's output overflows the window, mlx-vlm tries to shorten the conversation itself and fails on Ajax's chat template (`No user query found in messages`), which ends the session.

## Benchmarks

`bench/bench.py` compares models on identical tools, questions, windows and settings, always through `jocal ask --<key>`:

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

On macOS the bench runs each question in a sandbox: the model's tools write only to its own folder, jocal's state and temporary files, and can't read the answers in `bench/`. The coding trial behind "4 of 7" below wasn't kept in the repo, so `bench/coding` holds a new, smaller set.

## Run the model on another machine

The model can run on a bigger machine (a Mac Studio on your desk, or a rented Linux GPU server) while Pi or Claude Code run on your laptop. jocal connects the two with [Tailscale](https://tailscale.com), so nothing is exposed to the internet, the traffic is encrypted end to end, and the same address works at home, at the office and on a rented server.

**On the server** (install Tailscale and run `tailscale up` once):

```sh
jocal fetch          # once
jocal share          # starts the model, publishes it on your tailnet and prints the line to connect with
# jocal: sharing 4b, 9b on oMLX at https://studio.tail1234.ts.net:8443, to tailnet devices with a key
#   jocal connect studio https://studio.tail1234.ts.net:8443 jk_…
```

**On your laptop** (on the same tailnet):

```sh
jocal connect studio https://studio.tail1234.ts.net:8443 jk_…   # checks the key, saves it (mode 600)
jocal pi --remote studio                                        # or set REMOTE=studio in the config
```

The banner then says `prompts go to studio only`. A remote session starts and stops nothing on either machine, and takes its models, window and read cap from the server.

**For a team:** each person gets their own key with `jocal key add alice`, which prints their `jocal connect` line (the key is shown once; only its hash is kept). `jocal key revoke alice` shuts her out on her next request, and `jocal key list` and `jocal status` show who has one. To give someone outside your tailnet access, [share the device](https://tailscale.com/kb/1084/sharing) with them in Tailscale. Every request is logged with the person's name in `~/.jocal/share/access.log`. On a llama-server box, raise `SLOTS` so several people can run sessions at once.

How it fits together: the runtime still listens on 127.0.0.1 only. `share.py`, a small key gate, listens on 127.0.0.1:`SHARE_PORT`, checks the key and passes only `/v1/…` requests through, and `tailscale serve` publishes the gate at `https://<machine>.<tailnet>.ts.net:SHARE_HTTPS_PORT`. `jocal unshare` takes it off the tailnet and leaves the model running; `jocal down` stops it (and refuses while it's shared, unless `--force`). `jocal connect` refuses plain `http://` outside your tailnet, so prompts never cross a network unencrypted.

### On a Linux GPU server

Off Apple Silicon, `RUNTIME=auto` picks [llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` instead of oMLX, with GGUF models (`GGUF_MODELS`, `PIN_GGUF_MODELS`, in `~/models/gguf`). Everything else works the same, including local sessions on the server:

```sh
# install llama.cpp built for your GPU (docs/build.md in llama.cpp), Node, Pi and Tailscale; then:
git clone https://github.com/ccomkhj/jocal && cd jocal && ./install.sh
jocal doctor && jocal fetch && jocal share
```

llama-server serves one model at a time: `jocal share --9b` (or `jocal up --9b`) picks which, and a session on another model is refused, naming the one that runs. The GGUF pins are unsloth's Q4_K_M files at fixed commits; `jocal fetch` takes only that file, not the whole repo.

Claude Code sends a system message after the user's first one, which Qwen3.5's chat template refuses ("System message must be at the beginning"). jocal reads the template out of the GGUF file and gives llama-server a copy that renders such a message in place (`~/.jocal/llama-server/templates/`); a template without that refusal is left alone.

Tested on Linux (CPU, llama.cpp built from source) with the real 4B: `jocal fetch`, a local `jocal pi`, and over a share Pi, Claude Code 2.1.302 and 2.1.345 (including a tool call), `jocal summarise` and a live key revocation. `tailscale serve` itself was not exercised there.

## Config

The first run writes `~/.config/jocal/jocal.conf` (from [`jocal.conf`](jocal.conf)) and `~/.config/jocal/LOCAL.md`. Both are yours after that and never overwritten. The config holds the models, the window (`CTX`), RAM and disk budgets, version pins, and the allowlists:

- `PI_EXTRA_TOOLS`, `CLAUDE_EXTRA_TOOLS`: tools beyond read, edit, write and bash.
- `MCP_SERVERS`: names from `MCP_FILE` (Claude Code's `mcpServers` format). Only stdio servers and `localhost` URLs are accepted; anything else stops the session before it starts.
- `WEB_SEARCH`: `duckduckgo` (the default) or empty (off). It gives Pi `web_search` and `web_fetch`. Not wired into Claude Code yet. `WEB_SEARCH_URL` points it at a mirror (or the bench fixtures).
- `CTX_MODELS`, `MAX_OUT_MODELS`: a window or answer budget for one model (`9b=16384`), over `CTX` and `MAX_OUT`. `THINK_MODELS`: models that think first.
- `MODEL_RUNTIMES`, `ADAPTERS`, `MLX_VLM_MODELS_DIR`, `MLX_VLM_PYTHON`, `PIN_MLX_VLM`: models that run on mlx-vlm with a required adapter, and where that runtime lives (see [Ajax-9B](#ajax-9b-experimental)).
- `RUNTIME`: `auto`, `omlx` or `llama-server`; `SLOTS`: llama-server's concurrent sessions.
- `SHARE_PORT`, `SHARE_HTTPS_PORT`: where `jocal share` listens and publishes. `REMOTE`: the default remote for sessions.
- `PI_BIN`, `OMLX_BIN`, `CLAUDE_BIN`, `HF_BIN`, `LLAMA_SERVER_BIN`, `TAILSCALE_BIN`: binaries not on your PATH.

To use another model, add `<key>=<folder name>` to `MODELS` (the key needs a digit, like `14b`) and `<key>=<hf repo>@<commit>` to `PIN_MODELS`, then `jocal fetch --14b` and `jocal pi --14b`.

## Check it yourself

`netcut.sb` is a macOS sandbox profile that allows only loopback, so oMLX is reachable and nothing else is. A local session works fully under it:

```sh
sandbox-exec -f netcut.sb jocal pi -p "list the files here"    # works
sandbox-exec -f netcut.sb curl -sI https://example.com         # fails: the network is cut
```

With web access on, `web_search` and `web_fetch` fail under it too, and tell the model they could not reach the site.

## Upgrading

`jocal status` warns when oMLX, Pi, Claude Code, mlx-vlm (once Ajax is fetched) or a model differs from its pin in the config. Before moving a pin, check in each harness that a session under `netcut.sb` makes 0 outbound attempts, and that the first reply in a fresh session stays under 60 s cold. Then update the pin.

## Known limits

- Small models are small: in our trial, Pi on the 4B finished 4 of 7 coding tasks (Claude Code 5 of 7).
- `jocal claude`: in Claude Code, a single read close to the cap can trigger auto-compaction. The first interactive run still shows Claude Code's onboarding and folder-trust prompts.
- `jocal summarise` does one reduce step, so documents over ~150 pages can overflow it.
- Remote sessions: `netcut.sb` allows loopback only, so it blocks the tailnet too; the check above is for local sessions. The model's own replies can only be as private as the server you run it on: a rented server is someone else's hardware.
- llama-server's multi-model router mode is still experimental, so a Linux server serves one model at a time.
- Ajax-9B: experimental, Apple Silicon only, one model at a time, and not benchmarked yet (see [Ajax-9B](#ajax-9b-experimental)). `mlx_vlm_serve.py` patches three mlx-vlm internals, so it is tied to `PIN_MLX_VLM=0.8.6`. Check a new mlx-vlm with a real session before moving the pin.
- Web research scrapes DuckDuckGo's HTML page, which can change or send its bot check. A SearXNG or search-API backend would be the fallback; none is wired in. `web_fetch` reads HTML and text only (no PDFs, no JavaScript-rendered pages).
- If the jocal wrapper is killed with `kill -9`, the harness keeps running, and oMLX stops only when the next session ends or on `jocal down`.

## Development

```sh
tests/run                                  # hermetic suite: fake pi, omlx, llama-server, claude, hf and tailscale; no network or model
git config core.hooksPath .githooks        # run shellcheck and the suite before each commit
```

## License

[MIT](LICENSE). Models and oMLX keep their own licenses (Qwen3.5 and Ajax-9B: Apache-2.0).
