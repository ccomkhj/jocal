# Using jocal

Every command, setting and limit. To install jocal, start with the [README](../README.md).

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

By default, jocal sends your prompts only to the model on your Mac.

- **No cloud setup is loaded.** Sessions don't use your saved cloud logins, and get no global instructions, no skills, and no MCP servers. Your project's own `AGENTS.md` or `CLAUDE.md` still loads.
- **The banner says where prompts go.** It normally reads `prompts stay on this Mac`. It names each exception that you turn on: web search, an MCP server, or a remote machine.
- **The network is not blocked.** The agent has a `bash` tool, and a command it runs can reach the internet. To block that, run the session inside the `netcut.sb` sandbox, which allows only connections within your Mac:

  ```sh
  sandbox-exec -f netcut.sb jocal pi
  ```

- **Sessions leave files behind.** Pi's transcripts, `summarise` notes and the prompt cache stay in `~/.jocal`. jocal does not delete the transcripts or the notes.

To see every setting, flag and generated file of a session without starting it, run `jocal pi --explain`.

## Check that nothing leaves your Mac

`netcut.sb` allows only connections within your Mac. A local session works fully under it:

```sh
sandbox-exec -f netcut.sb jocal pi -p "list the files here"    # works
sandbox-exec -f netcut.sb curl -sI https://example.com         # fails: the network is blocked
```

Web search and every `MCP_REMOTE` server fail under it. So does a local MCP server that needs the internet, so this is also how to check one.

## How it behaves

jocal is tested on a 16 GB M4 Mac with oMLX 0.7.0, Pi 1.3.0 and Claude Code 2.1.302. The model is served by [oMLX](https://github.com/jundot/omlx).

- **The model starts and stops by itself.** It starts with the first session and stops after the last one. To skip the startup wait between questions, run `jocal up` first and `jocal down` when you finish.
- **Large files are refused, not cut.** Pi's `read` tool returns a whole file up to about 20K tokens. For a larger file, it names the `jocal summarise` command to run.
- **Long instruction files slow the first reply.** Each 1K tokens adds 3 to 5 seconds. jocal warns you when your project's files are over about 1K tokens.
- **Your local instructions** are in `~/.config/jocal/LOCAL.md`. Only Pi loads them.
- **Web search is off.** To turn it on for one session, run `WEB_SEARCH=duckduckgo jocal pi`. Your queries then go to DuckDuckGo.
- **MCP servers are off.** Name the ones you want in the [config](#config). To add a remote one for one session, run `MCP_REMOTE=linear jocal pi`. To sign in to a server, use `/mcp` inside the session.

Measured on a 16 GB M4 with the 4B model and a 32K window: first replies took 4 to 6 seconds in Pi, output ran at about 28 tokens per second, and memory peaked at 6.3 GB.

## Config

The first run writes `~/.config/jocal/jocal.conf` (from [`jocal.conf`](../jocal.conf)) and `~/.config/jocal/LOCAL.md`. Both are yours after that and never overwritten. The config holds the models, the window (`CTX`), RAM and disk budgets, version pins, and the allowlists:

- `PI_EXTRA_TOOLS`, `CLAUDE_EXTRA_TOOLS`: tools beyond read, edit, write and bash.
- `MCP_SERVERS`, `MCP_REMOTE`: names from `MCP_FILE` (Claude Code's `mcpServers` format). `MCP_SERVERS` takes stdio servers and `localhost` URLs, `MCP_REMOTE` takes `https` URLs anywhere else; a server in the wrong list stops the session before it starts. Write a token in `headers` as `${VAR}` rather than its value, so `--explain` doesn't print it.
- `WEB_SEARCH`: empty (off) or `duckduckgo`, which gives Pi the `web_search` tool. Not wired into Claude Code yet.
- `RUNTIME`: `auto`, `omlx` or `llama-server`; `SLOTS`: llama-server's concurrent sessions.
- `SHARE_PORT`, `SHARE_HTTPS_PORT`: where `jocal share` listens and publishes. `REMOTE`: the default remote for sessions.
- `PI_BIN`, `OMLX_BIN`, `CLAUDE_BIN`, `HF_BIN`, `LLAMA_SERVER_BIN`, `TAILSCALE_BIN`: binaries not on your PATH.

To use another model, add `<key>=<folder name>` to `MODELS` (the key needs a digit, like `14b`) and `<key>=<hf repo>@<commit>` to `PIN_MODELS`, then `jocal fetch --14b` and `jocal pi --14b`.

## Upgrading

`jocal status` warns when oMLX, Pi, Claude Code or a model differs from its pin in the config. Before moving a pin, check in each harness that a session under `netcut.sb` makes 0 outbound attempts, and that the first reply in a fresh session stays under 60 s cold. Then update the pin.

## Known limits

- The 4B model finished 4 of 7 coding tasks in Pi and 5 of 7 in Claude Code.
- In `jocal claude`, reading one file close to the size limit can make Claude Code compact the conversation. The first run still shows Claude Code's setup and folder-trust prompts.
- `jocal summarise` can fail on documents over about 150 pages, because all its notes must fit in one final request.
- If you stop jocal with `kill -9`, the agent keeps running. The model then stops when the next session ends, or when you run `jocal down`.

Sharing has [its own limits](sharing.md#limits).
