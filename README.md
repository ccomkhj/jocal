# jocal

**Run a coding agent on a local LLM, on your own Mac, with one command.** jocal starts the model, opens the [Pi coding agent](https://www.npmjs.com/package/@earendil-works/pi-coding-agent) on it, and stops the model when you leave.

Use it next to a cloud agent such as Claude Code. Keep the cloud agent for hard coding work, and use jocal for data that you don't want to send to a cloud model. Your plain `pi` and `claude` commands keep working as before.

The default model is Qwen3.5-4B, served by [oMLX](https://github.com/jundot/omlx). It is a small model. It answers short questions about text well, but it finished only 4 of 7 coding tasks in our trial.

**Status: alpha (v0.1).** Tested on a 16 GB M4 Mac with oMLX 0.7.0, Pi 1.3.0 and Claude Code 2.1.302.

## Pick a command

| You want to | Run |
|---|---|
| Ask one question about some text | `jocal ask "which orders are late?" < orders.csv` |
| Ask, but keep the answer off the screen | `jocal ask --copy "which orders are late?" < orders.csv` |
| Ask about a long document or a PDF | `jocal summarise contract.pdf "when does it end?"` |
| Work on files with a local agent | `jocal pi` |
| Continue a Claude Code task on the local model | `jocal continue` |

## Install

You need a Mac with Apple Silicon and at least 16 GB of RAM, plus [uv](https://docs.astral.sh/uv/) and Node. A Linux GPU server also works: see [Run the model on another machine](docs/sharing.md#on-a-linux-gpu-server).

1. Get jocal and link it into `~/.local/bin`:

   ```sh
   git clone https://github.com/ccomkhj/jocal && cd jocal
   ./install.sh
   ```

2. List what is missing. Each `missing:` line has the command that installs that piece. Run those commands, then run `jocal doctor` again.

   ```sh
   jocal doctor
   ```

3. Download the model (about 3 GB):

   ```sh
   jocal fetch
   ```

4. Check that it answers:

   ```sh
   jocal ask "say hello"
   ```

## Use it with Claude Code

### Ask about data that Claude shouldn't see

At the Claude Code prompt, `!` runs a shell command. Claude sees the command and everything it prints. `--copy` puts the answer on your clipboard instead of printing it:

```
! jocal ask --copy "which customers are overdue?" < customers.csv
```

Claude sees only that line and `jocal: answer copied (4b on this Mac)`. Error messages never quote the input or the answer.

- Keep names and numbers out of the question, because Claude sees the question.
- If you paste the answer into the chat, Claude sees it. Universal Clipboard and clipboard managers may pick it up too.

### Continue a task on the local model

Open a second terminal in the folder where you started `claude`, then run:

```sh
jocal continue
```

Pi opens with short notes from your newest Claude Code session in that folder: what you asked, the files that Claude's own tools read or changed, and the last turns. Files changed through shell commands are not listed. jocal cuts the notes (about 2K tokens at most) from the transcript in `~/.claude`, without using a model.

jocal sends nothing back to Claude. Claude can still read any file that the local session changes.

## What stays private

By default, jocal sends your prompts only to the model on your Mac. In Pi, that model can search the web: its search words and the addresses of the pages it opens leave the Mac. `--no-web` turns that off. `jocal ask` and `jocal summarise` never search.

- **No cloud setup is loaded.** Sessions don't use your saved cloud logins, and get no global instructions, no skills, and no MCP servers. Your project's own `AGENTS.md` or `CLAUDE.md` still loads.
- **The banner says where prompts go.** It reads `prompts stay on this Mac`, and names each exception: web search, an MCP server, or a remote machine.
- **The network is not blocked.** The agent has a `bash` tool, and a command it runs can reach the internet. To block that, run the session inside the `netcut.sb` sandbox, which allows only connections within your Mac:

  ```sh
  sandbox-exec -f netcut.sb jocal pi
  ```

- **Sessions leave files behind.** Pi's transcripts, `summarise` notes and the prompt cache stay in `~/.jocal`. jocal does not delete the transcripts or the notes.

To see every setting, flag and generated file of a session without starting it, run `jocal pi --explain`.

## For AI agents

This section is for a coding agent that uses jocal or changes this repo.

### Use jocal

- When the user says that a file is private, do not read it. Run `jocal ask --copy "<question>" < <file>`, tell the user that the answer is on their clipboard, and do not read the clipboard.
- Without `--copy`, the answer is printed to stdout, so it enters your context.
- `jocal ask` and `jocal summarise` need no terminal. They exit with 0 for an answer, 1 for a failed call, and 2 for wrong arguments or unusable input. The reason is on stderr.
- `jocal pi`, `jocal claude` and `jocal continue` open a full-screen chat. For one reply without a terminal, run `jocal pi -p "<prompt>" < /dev/null`. Pi waits forever if stdin stays open.
- `jocal ask` refuses input over about 20K tokens. Use `jocal summarise <file> "<question>"` for longer files. It prints its answer and has no `--copy`.
- To diagnose a problem, run `jocal doctor` and `jocal status`. Neither one starts the model.
- Ask the user before you run `jocal down --force`, `jocal share` or `jocal key`. They end other sessions or change who can use the model.

### Change this repo

| File | What it does |
|---|---|
| `jocal` | The command itself, in bash. It must run on macOS's bash 3.2. |
| `jocal.conf`, `LOCAL.md` | Starter config and local instructions, copied to `~/.config/jocal` on the first run |
| `ask.py`, `summarise.py`, `runtime.py` | `jocal ask`, `jocal summarise`, and the model request they share |
| `handoff.py` | The notes that `jocal continue` gives to Pi |
| `read.ts`, `web_search.ts` | Pi's `read` and `web_search` tools |
| `share.py` | The key check in front of a shared model |
| `netcut.sb` | The sandbox profile that blocks the network |
| `tests/` | The test suite, with fake versions of every external program |

```sh
tests/run                             # the whole suite; needs no network and no model
tests/run -p test_ask.py              # one test file
git config core.hooksPath .githooks   # run shellcheck and the suite before each commit
```

## Commands

```
jocal pi [--9b] [pi args]              Pi on the local model
jocal claude [--9b] [claude args]      Claude Code on the local model (experimental)
jocal continue [--9b] [pi args]        Pi, with notes from your last Claude Code session in this folder
jocal ask [--copy] "<question>"        one answer, about whatever you pipe in
jocal summarise <file> "<question>"    one answer about a long document or PDF

jocal doctor                           what is installed and what is missing
jocal fetch [--9b]                     download a model
jocal status                           what is running, disk use, and version changes
jocal up | down [--force]              keep the model running | stop it

jocal share | unshare                  share this machine's model on your tailnet | stop sharing
jocal key add | rotate <person>        create | replace a person's key, and print their invite
jocal key list | revoke <person>       list who has a key | remove a person's key
jocal connect | disconnect <name>      add another machine's model | forget it
```

- **Model.** `--9b` picks the larger model for one run. Download it first with `jocal fetch --9b`.
- **Machine.** `pi`, `claude`, `continue`, `ask` and `summarise` take `--remote <name>` to use another machine's model, or `--local` to override a default remote.
- **Order.** Put jocal's own flags first. `pi`, `claude` and `continue` pass everything after them to the agent.

## How it behaves

- **The model starts and stops by itself.** It starts with the first session and stops after the last one. To skip the startup wait between questions, run `jocal up` first and `jocal down` when you finish.
- **Large files are refused, not cut.** Pi's `read` tool returns a whole file up to about 20K tokens. For a larger file, it names the `jocal summarise` command to run.
- **Long instruction files slow the first reply.** Each 1K tokens adds 3 to 5 seconds. jocal warns you when your project's files are over about 1K tokens.
- **Your local instructions** are in `~/.config/jocal/LOCAL.md`. Only Pi loads them.
- **Web search is on in Pi.** Queries go to DuckDuckGo. `jocal pi --no-web` turns it off for one session, `WEB_SEARCH=""` in the config for good. Use `--no-web` for anything confidential: the model decides what to search for.
- **The model thinks before it answers.** Answers take longer. `THINK_MODELS` in the config lists the models that think; run `jocal down` after you change it. `jocal summarise` never thinks.
- **MCP servers are off.** Name the ones you want in the [config](#config). To add a remote one for one session, run `MCP_REMOTE=linear jocal pi`. To sign in to a server, use `/mcp` inside the session.

Measured on a 16 GB M4 with the 4B model and a 32K window: first replies took 4 to 6 seconds in Pi, output ran at about 28 tokens per second, and memory peaked at 6.3 GB.

## Use a model on another machine

A stronger Mac or a Linux GPU server can run the model while you work on your laptop. The two connect over [Tailscale](https://tailscale.com), and each person gets their own key. See [Run the model on another machine](docs/sharing.md).

## Config

The first run writes `~/.config/jocal/jocal.conf` (from [`jocal.conf`](jocal.conf)) and `~/.config/jocal/LOCAL.md`. Both are yours after that and never overwritten. The config holds the models, the window (`CTX`), RAM and disk budgets, version pins, and the allowlists:

- `PI_EXTRA_TOOLS`, `CLAUDE_EXTRA_TOOLS`: tools beyond read, edit, write and bash.
- `MCP_SERVERS`, `MCP_REMOTE`: names from `MCP_FILE` (Claude Code's `mcpServers` format). `MCP_SERVERS` takes stdio servers and `localhost` URLs, `MCP_REMOTE` takes `https` URLs anywhere else; a server in the wrong list stops the session before it starts. Write a token in `headers` as `${VAR}` rather than its value, so `--explain` doesn't print it.
- `WEB_SEARCH`: `duckduckgo` (the default) or empty (off). It gives Pi `web_search` and `web_fetch`. Not wired into Claude Code yet.
- `THINK_MODELS`: the models that think first. `CTX_MODELS`, `MAX_OUT_MODELS`: a window or answer budget for one model (`9b=16384`), over `CTX` and `MAX_OUT`.
- `RUNTIME`: `auto`, `omlx` or `llama-server`; `SLOTS`: llama-server's concurrent sessions.
- `SHARE_PORT`, `SHARE_HTTPS_PORT`: where `jocal share` listens and publishes. `REMOTE`: the default remote for sessions.
- `PI_BIN`, `OMLX_BIN`, `CLAUDE_BIN`, `HF_BIN`, `LLAMA_SERVER_BIN`, `TAILSCALE_BIN`: binaries not on your PATH.

To use another model, add `<key>=<folder name>` to `MODELS` (the key needs a digit, like `14b`) and `<key>=<hf repo>@<commit>` to `PIN_MODELS`, then `jocal fetch --14b` and `jocal pi --14b`.

## Check that nothing leaves your Mac

`netcut.sb` allows only connections within your Mac. A local session works fully under it:

```sh
sandbox-exec -f netcut.sb jocal pi -p "list the files here"    # works
sandbox-exec -f netcut.sb curl -sI https://example.com         # fails: the network is blocked
```

Web search and every `MCP_REMOTE` server fail under it. So does a local MCP server that needs the internet, so this is also how to check one.

## Upgrading

`jocal status` warns when oMLX, Pi, Claude Code or a model differs from its pin in the config. Before moving a pin, check in each harness that a session under `netcut.sb` makes 0 outbound attempts, and that the first reply in a fresh session stays under 60 s cold. Then update the pin.

## Known limits

- The 4B model finished 4 of 7 coding tasks in Pi and 5 of 7 in Claude Code.
- In `jocal claude`, reading one file close to the size limit can make Claude Code compact the conversation. The first run still shows Claude Code's setup and folder-trust prompts.
- `jocal summarise` can fail on documents over about 150 pages, because all its notes must fit in one final request.
- If you stop jocal with `kill -9`, the agent keeps running. The model then stops when the next session ends, or when you run `jocal down`.

Sharing has [its own limits](docs/sharing.md#limits).

## License

[MIT](LICENSE). Models and oMLX keep their own licenses (Qwen3.5: Apache-2.0). The name is short for "Jo's local".
