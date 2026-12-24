# jocal

**Run the [Pi coding agent](https://www.npmjs.com/package/@earendil-works/pi-coding-agent) on a local LLM on your Mac, with one command. Prompts, files and answers stay on the machine.**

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
jocal pi [--9b] [pi args]              Pi on the local model (the 9B is opt-in)
jocal claude [--9b] [claude args]      Claude Code on the local model (experimental)
jocal continue [--9b] [pi args]        Pi, knowing what your last Claude Code session in this folder was about
jocal ask [--copy] "<question>"        one answer, about whatever you pipe in; --copy puts it on the clipboard
jocal summarise <file> "<question>"    answer a question about a long document or PDF (map-reduce)
jocal status                           runtime, loaded models, sessions, shares, remotes, disk budget, version drift
jocal doctor | fetch [--9b]            check the setup / download a model
jocal up | down [--force]              start the runtime by hand and hold it up until `down` / stop it

jocal share | unshare                  share this machine's model on your tailnet / stop
jocal key add | rotate <person>        a key for a person (new, or in place of a lost one), printed as their invite
jocal key list | revoke <person>       who may use it / shut someone out
jocal connect <name>                   paste an invite to add another machine's share as a remote; then `jocal pi --remote <name>`
jocal disconnect <name>                forget the remote and its key
```

`pi`, `claude`, `continue`, `ask` and `summarise` take `--remote <name>` (or `--local`, to override `REMOTE` in the config) before their own arguments. Add `--explain` to `jocal pi`, `jocal claude` or `jocal continue` to print every env var, flag and generated file the session would use, without starting anything. Arguments after the jocal ones go to the harness unchanged (`jocal pi -p "hi"`).

## Next to Claude Code

**Ask about data Claude shouldn't see.** At the Claude Code prompt, `!` runs a shell command and shows Claude the command and everything it prints. `--copy` keeps the answer out of that:

```
! jocal ask --copy "which customers are overdue?" < customers.csv
```

Claude sees that line and `jocal: answer copied (4b on this Mac)`, and errors never quote the input or the answer. The question is part of the line, so keep names and numbers out of it. Pasting the answer into the chat sends it to Claude, and Universal Clipboard or a clipboard manager may pick it up too.

Without `--copy` the answer is printed, for use in a terminal: `git diff | jocal ask "write a commit message"`. Input over the read cap (~20K tokens at 32K) is refused; `jocal summarise` takes longer files. Each `ask` starts and stops the model unless a session or `jocal up` keeps it running.

**Move a task to the local model.** In a second terminal, in the folder you started `claude` in:

```
jocal continue
```

It opens Pi with a handoff of ~2K tokens at most: what you asked, the files Claude Code's own tools read or changed, and the last turns of the newest session. The handoff is cut from the transcript Claude Code keeps in `~/.claude`, with no model involved. Nothing goes back to Claude, but Claude can still read any file the local session writes in the project.

## What it does

- **Starts and stops the model for you.** oMLX starts when a session needs it and stops when the last session exits (`STOP_RUNTIME=manual` keeps it up). An oMLX started or claimed with `jocal up` is held: sessions leave it running, and only `jocal down` stops it. A 4B and a 9B session share one oMLX.
- **Keeps the cloud out.** Pi gets its own agent dir (`~/.jocal/pi`), `--no-skills`, `--no-prompt-templates`, no MCP, offline and telemetry off. Claude Code gets its own config dir, a dummy token, a pinned base URL that a repo's `.claude/settings.json` can't override, and no MCP servers.
- **Marks the session.** A banner and the terminal title say `JOCAL`, the model, and "prompts stay on this Mac".
- **Reads whole files, or refuses.** Pi's `read` is replaced by one that returns a file whole up to a cap sized to the window (~20K tokens at 32K) and refuses a bigger file with the exact `jocal summarise` command, instead of silently truncating.
- **Searches the web, if you turn it on.** With `WEB_SEARCH=duckduckgo`, Pi gets a `web_search` tool that returns the titles, links and snippets of the top results. The queries go to DuckDuckGo, and the banner says so (`prompts stay on this Mac, except web searches (html.duckduckgo.com)`). It is off by default; `WEB_SEARCH=duckduckgo jocal pi` turns it on for one session.
- **Uses the MCP servers you name.** Servers on this Mac go in `MCP_SERVERS`, servers elsewhere in `MCP_REMOTE`, which is empty by default; `MCP_REMOTE=linear jocal pi` adds one for one session. The banner names each host a remote server's calls go to (`except MCP linear (mcp.linear.app)`). It names each stdio server too (`MCP files (stdio, unchecked)`), since a local command can reach the network and jocal can't see whether it does. Sign in to an OAuth server with `/mcp` inside the session; Pi keeps the token in `~/.jocal/pi`.
- **Small instructions.** The project's instruction files load as usual (`AGENTS.md`/`CLAUDE.md` in Pi, `AGENTS.md` in Claude Code), with a warning in the banner and in `jocal status` when they're over ~1K tokens, since each 1K adds 3–5 s to a cold first reply. Pi also gets one short `~/.config/jocal/LOCAL.md` you own.

Measured on a 16 GB M4 with the 4B and a 32K window: first replies in 4–6 s in Pi, ~28 tok/s, 6.3 GB peak, and 0 outbound connections with the network cut.

## Run the model on another machine

The model can run on a bigger machine (a Mac Studio on your desk, or a rented Linux GPU server) while Pi or Claude Code run on your laptop. jocal connects the two with [Tailscale](https://tailscale.com), so nothing is exposed to the internet, the traffic is encrypted end to end, and the same address works at home, at the office and on a rented server.

**On the machine that shares** (install Tailscale and run `tailscale up` once):

```sh
jocal fetch          # once
jocal share          # starts the model, puts the key gate in front of it on your tailnet and prints your invite
# jocal: sharing 4b, 9b on oMLX at https://studio.tail1234.ts.net:8443, to tailnet devices with a key
# jocal: an invite for you (me), shown once. On another of your machines on this tailnet, run: jocal connect studio
# jocal: and paste it when asked:
#   jocal-invite-eyJ1cmwiOi…
```

**On your laptop** (on the same tailnet):

```sh
jocal connect studio        # paste the invite at the prompt (it doesn't echo); checks the key, saves it (mode 600)
jocal pi --remote studio    # or set REMOTE=studio in the config
```

An invite is one string carrying the share's URL and your key. The key is never a command-line argument, so it stays out of shell history and the process list; to connect from a script or a password manager, pipe the invite in (`pbpaste | jocal connect studio`).

`studio` is now a remote: your name for that share. The banner then says `prompts go to studio only`. A session on a remote starts and stops nothing on either machine, and takes its models, window and read cap from the share.

When a remote can't be reached, connect, a session, `jocal status` and `jocal doctor` all say why in one line, and who acts: you (check Tailscale here, or the URL) or the remote's owner (`jocal share` for a key gate or model that is down, `jocal key rotate <you>` for a refused key). With `REMOTE` set, `jocal status` leads with that remote (or says it isn't connected, naming `jocal connect`), and folds the local model pin warnings its sessions don't need into one line.

**For a team:** each person gets their own key with `jocal key add alice`, which prints her invite to send her (the key is shown once; only its hash is kept). A lost or leaked key is replaced with `jocal key rotate alice`: the old key is refused from her next request, and she connects again with the fresh invite. `jocal key revoke alice` shuts her out on her next request, and `jocal status` shows who has one, and `jocal key list` also when each key was last used and how many requests it made. To give someone outside your tailnet access, [share the device](https://tailscale.com/kb/1084/sharing) with them in Tailscale. Every request is logged with the person's name in `~/.jocal/share/access.log`. On a llama-server box, raise `SLOTS` so several people can run sessions at once.

How it fits together: the runtime still listens on 127.0.0.1 only. `share.py`, a small key gate, listens on 127.0.0.1:`SHARE_PORT`, checks the key and passes only `/v1/…` requests through, and `tailscale serve` publishes the gate at `https://<machine>.<tailnet>.ts.net:SHARE_HTTPS_PORT`. `jocal unshare` takes it off the tailnet and leaves the model running; `jocal down` stops it (and refuses while it's shared, unless `--force`). `jocal connect` refuses plain `http://` outside your tailnet, so prompts never cross a network unencrypted.

A Mac stays awake while it shares (`caffeinate`, held for as long as the key gate runs), so `jocal unshare` or a reboot lets it sleep again. After a reboot or a crash the share is still published on the tailnet with nothing behind it; `jocal status` and `jocal doctor` say so, and `jocal share` brings it back.

### On a Linux GPU server

Off Apple Silicon, `RUNTIME=auto` picks [llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` instead of oMLX, with GGUF models (`GGUF_MODELS`, `PIN_GGUF_MODELS`, in `~/models/gguf`). Everything else works the same, including local sessions on the server:

```sh
# install llama.cpp built for your GPU (docs/build.md in llama.cpp), Node, Pi and Tailscale; then:
git clone https://github.com/ccomkhj/jocal && cd jocal && ./install.sh
jocal doctor && jocal fetch && jocal share
```

llama-server serves one model at a time: `jocal share --9b` (or `jocal up --9b`) picks which, and a session on another model is refused, naming the one that runs. The GGUF pins start on `main`, and `jocal status` says so. Once a model works for you, put its commit in `PIN_GGUF_MODELS`.

## Config

The first run writes `~/.config/jocal/jocal.conf` (from [`jocal.conf`](jocal.conf)) and `~/.config/jocal/LOCAL.md`. Both are yours after that and never overwritten. The config holds the models, the window (`CTX`), RAM and disk budgets, version pins, and the allowlists:

- `PI_EXTRA_TOOLS`, `CLAUDE_EXTRA_TOOLS`: tools beyond read, edit, write and bash.
- `MCP_SERVERS`, `MCP_REMOTE`: names from `MCP_FILE` (Claude Code's `mcpServers` format). `MCP_SERVERS` takes stdio servers and `localhost` URLs, `MCP_REMOTE` takes `https` URLs anywhere else; a server in the wrong list stops the session before it starts. Write a token in `headers` as `${VAR}` rather than its value, so `--explain` doesn't print it.
- `WEB_SEARCH`: empty (off) or `duckduckgo`, which gives Pi the `web_search` tool. Not wired into Claude Code yet.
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

With `WEB_SEARCH` on, `web_search` fails under it too, and tells the model it could not reach the search engine. So does every `MCP_REMOTE` server, and any stdio server that reaches past this Mac: running a session under it is how to check one.

## Upgrading

`jocal status` warns when oMLX, Pi, Claude Code or a model differs from its pin in the config. Before moving a pin, check in each harness that a session under `netcut.sb` makes 0 outbound attempts, and that the first reply in a fresh session stays under 60 s cold. Then update the pin.

## Known limits

- Small models are small: in our trial, Pi on the 4B finished 4 of 7 coding tasks (Claude Code 5 of 7).
- `jocal claude`: in Claude Code, a single read close to the cap can trigger auto-compaction. The first interactive run still shows Claude Code's onboarding and folder-trust prompts.
- `jocal summarise` does one reduce step, so documents over ~150 pages can overflow it.
- Remote sessions: `netcut.sb` allows loopback only, so it blocks the tailnet too; the check above is for local sessions. The model's own replies can only be as private as the server you run it on: a rented server is someone else's hardware.
- llama-server's multi-model router mode is still experimental, so a Linux server serves one model at a time.
- If the jocal wrapper is killed with `kill -9`, the harness keeps running, and oMLX stops only when the next session ends or on `jocal down`.

## Development

```sh
tests/run                                  # hermetic suite: fake pi, omlx, llama-server, claude, hf and tailscale; no network or model
git config core.hooksPath .githooks        # run shellcheck and the suite before each commit
```

## License

[MIT](LICENSE). Models and oMLX keep their own licenses (Qwen3.5: Apache-2.0).
