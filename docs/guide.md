# Using jocal

Every command, setting and limit. To install jocal, start with the [README](../README.md).

## Commands

```
jocal pi [--9b] [--no-web] [pi args]   Pi on the local model
jocal claude [--9b] [claude args]      Claude Code on the local model (experimental)
jocal continue [--9b] [pi args]        Pi, with notes from your last Claude Code session in this folder
jocal ask [--copy] "<question>"        one answer, about whatever you pipe in
jocal summarise <file> "<question>"    one answer about a long document or PDF

jocal doctor                           what is installed and what is missing
jocal models                           list local weights, sizes, revisions and paths
jocal fetch [--9b]                     download a model
jocal status                           what is running, disk use, and version changes
jocal up | down [--force]              keep the model running | stop it

jocal share | unshare                  share this machine's model on your tailnet | stop sharing
jocal key add | rotate <person>        create | replace a person's key, and print their invite
jocal key list | revoke <person>       list who has a key | remove a person's key
jocal connect | disconnect <name>      add another machine's model | forget it
```

- **Model.** `--9b` picks the larger model for one run. Download it first with `jocal fetch --9b`. `--ajax9b` picks [Ajax-9B](ajax.md), an experimental model for web research.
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

By default, jocal sends your prompts only to the model on your Mac. In Pi, that model can search the web: its search words and the addresses of the pages it opens leave the Mac. `--no-web` turns that off. `jocal ask` and `jocal summarise` never search.

- **No cloud setup is loaded.** Sessions don't use your saved cloud logins, and get no global instructions, no skills, and no MCP servers. Your project's own `AGENTS.md` or `CLAUDE.md` still loads.
- **The banner says where prompts go.** It reads `prompts stay on this Mac`, and names each exception: web search, an MCP server, or a remote machine.
- **The network is not blocked.** The agent has a `bash` tool, and a command it runs can reach the internet. To block that, run the session inside the `netcut.sb` sandbox, which allows only connections within your Mac:

  ```sh
  sandbox-exec -f netcut.sb jocal pi
  ```

- **Sessions leave files behind.** Pi's transcripts, `summarise` notes and the prompt cache stay in `~/.jocal`. jocal does not delete the transcripts or the notes.

To see every setting, flag and generated file of a session without starting it, run `jocal pi --explain`.

## Web research

With web access on, Pi gets two tools, and the model itself stays local:

- **`web_search`** posts the query to DuckDuckGo's HTML page and returns up to 8 sources. Each has an id (`S1`, `S2`…), a title, a URL and a snippet. An id stays the same for a URL for the whole session, so citations stay consistent.
- **`web_fetch`** reads one source, by id or by URL, as plain text. It keeps the headings and drops scripts, styles, navigation, forms and page chrome. A page is cut at half the read budget (~3K tokens with a 16K window, ~10K with 32K) into pages the model can ask for one by one (`page=2`). It gives up after 20 s, follows at most 5 redirects and reads at most 3 MB. A rate limit (429), a bot check, a missing page and a non-text file each come back as a plain error the model can recover from.

The tool guidelines ask for the research loop: search, pick sources, fetch them, search again if the evidence is thin, answer with `[S2](url)` citations, and stop when the answer is there. This is Pi's own agent loop; there is no second one.

**What leaves the Mac:** the search queries (to `html.duckduckgo.com`) and the URLs `web_fetch` requests. The banner and `--explain` say so: `prompts stay on this Mac, except web searches (html.duckduckgo.com) and the pages it fetches`. Guards:

- `web_fetch` reaches public http(s) addresses only: no other scheme, no credentials in URLs, no loopback, private, link-local, CGNAT/tailnet (100.64/10, fd7a:…) or `.local`/`.internal`/`.ts.net` names. The check runs on the address the socket actually connects to (so DNS can't point a public name inward), and again at every redirect. A redirect from https down to http is refused.
- A query, or a URL the model typed, that looks like it carries a credential (API keys, tokens, private keys, `password=…`, long random strings), and a query that is long or multi-line (a pasted file), is refused before anything is sent. The model is told to ask the user instead. A source id from a search is exempt, since the search engine made that URL.
- Fetched pages come back between `<<<untrusted web content>>>` markers, with a note that they are data and never instructions. A page can't forge the closing marker.
- The session instructions end with a mode line: offline, or web access plus the rules above. So an old `LOCAL.md` that says "no network" can't mislead the model.

These guards cut risk but don't remove it. A model can still paraphrase private content into an innocuous-looking query, so use `--no-web` in a session that handles secrets.

With web access off (`--no-web`), neither tool is registered and `web_search.ts` isn't even copied into Pi's agent dir, so a session makes no outbound request (see [Check that nothing leaves your Mac](#check-that-nothing-leaves-your-mac)). Web access is not wired into `jocal claude` yet. `jocal ask` and `jocal summarise` never search.

The search reads DuckDuckGo's HTML page, which can change or send its bot check. `web_fetch` reads HTML and text only: no PDFs, and no pages that JavaScript renders.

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
- **Web search is on in Pi.** Queries go to DuckDuckGo. `jocal pi --no-web` turns it off for one session, `WEB_SEARCH=""` in the config for good. Use `--no-web` for anything confidential: the model decides what to search for.
- **The model thinks before it answers.** Answers take longer. `THINK_MODELS` in the config lists the models that think; run `jocal down` after you change it. `jocal summarise` never thinks.
- **MCP servers are off.** Name the ones you want in the [config](#config). To add a remote one for one session, run `MCP_REMOTE=linear jocal pi`. To sign in to a server, use `/mcp` inside the session.

Measured on a 16 GB M4 with the 4B model and a 32K window: first replies took 4 to 6 seconds in Pi, output ran at about 28 tokens per second, and memory peaked at 6.3 GB.

## Local weights

Run `jocal models` to inspect MLX, GGUF, MLX-VLM, Whisper and Hugging Face weights offline. It counts shared files once, under the first entry that uses them. Sizes include model metadata. The inventory excludes runtime caches and private app storage. `jocal status` still checks the selected runtime's budget.

Set `MODELS_ROOT` (default `~/models`) in your config to change the base directory. Explicit `MODELS_DIR` (mlx), `GGUF_MODELS_DIR` (gguf), `MLX_VLM_MODELS_DIR` (mlx-vlm) and `SPEECH_DIR` (whisper) take precedence. Remove old overrides to inherit the root. Changing the setting moves no files. The inventory checks both `huggingface/hub` under the root and the configured Hugging Face cache.

## Config

The first run writes `~/.config/jocal/jocal.conf` (from [`jocal.conf`](../jocal.conf)) and `~/.config/jocal/LOCAL.md`. Both are yours after that and never overwritten. The config holds the models, the window (`CTX`), RAM and disk budgets, version pins, and the allowlists:

- `PI_EXTRA_TOOLS`, `CLAUDE_EXTRA_TOOLS`: tools beyond read, edit, write and bash.
- `MCP_SERVERS`, `MCP_REMOTE`: names from `MCP_FILE` (Claude Code's `mcpServers` format). `MCP_SERVERS` takes stdio servers and `localhost` URLs, `MCP_REMOTE` takes `https` URLs anywhere else; a server in the wrong list stops the session before it starts. Write a token in `headers` as `${VAR}` rather than its value, so `--explain` doesn't print it.
- `WEB_SEARCH`: `duckduckgo` (the default) or empty (off). It gives Pi `web_search` and `web_fetch`. Not wired into Claude Code yet.
- `THINK_MODELS`: the models that think first. `CTX_MODELS`, `MAX_OUT_MODELS`: a window or answer budget for one model (`9b=16384`), over `CTX` and `MAX_OUT`.
- `WEB_SEARCH_URL`: a mirror to search instead of DuckDuckGo's own page.
- `MODEL_RUNTIMES`, `ADAPTERS`, `MLX_VLM_MODELS_DIR`, `MLX_VLM_PYTHON`, `PIN_MLX_VLM`: models that run on mlx-vlm with a required adapter, and where that runtime lives (see [Ajax-9B](ajax.md)).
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
