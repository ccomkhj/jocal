# jocal for AI agents

This section is for a coding agent that uses jocal or changes this repo.

## Use jocal

- When the user says that a file is private, do not read it. Run `jocal ask --copy "<question>" < <file>`, tell the user that the answer is on their clipboard, and do not read the clipboard.
- Without `--copy`, the answer is printed to stdout, so it enters your context.
- `jocal ask` and `jocal summarise` need no terminal. They exit with 0 for an answer, 1 for a failed call, and 2 for wrong arguments or unusable input. The reason is on stderr.
- `jocal pi`, `jocal claude` and `jocal continue` open a full-screen chat. For one reply without a terminal, run `jocal pi -p "<prompt>" < /dev/null`. Pi waits forever if stdin stays open. Pi can search the web; add `--no-web` after `pi` when the work is private.
- `jocal ask` refuses input over about 20K tokens. Use `jocal summarise <file> "<question>"` for longer files. It prints its answer and has no `--copy`.
- To diagnose a problem, run `jocal doctor` and `jocal status`. Neither one starts the model.
- Ask the user before you run `jocal down --force`, `jocal share` or `jocal key`. They end other sessions or change who can use the model.

## Change the user's config

When the user asks for another model or setting, edit `~/.config/jocal/jocal.conf`. Don't edit `jocal.conf` in this repo, which holds the defaults. [Config](guide.md#config) explains the settings.

- To change the default model, move its entry to the front of `MODELS`.
- To add a model, follow the last paragraph of [Config](guide.md#config). Look up the real commit on Hugging Face. Never write a placeholder.
- To go back to a default, delete the setting's line. A line in the user's file hides the default, even when its value is wrong.
- Ask the user before you change `MCP_SERVERS`, `MCP_REMOTE`, `WEB_SEARCH`, `REMOTE` or an `EXTRA_TOOLS` setting. These can send data off the machine or give the model more access.
- After you add a model, run `jocal down` so that the next start loads its settings. If sessions are open, ask the user first.
- To check your edit, run `jocal status`, then `jocal ask --<key> "say hello"` for the model that you changed.

## Change this repo

| File | What it does |
|---|---|
| `jocal` | The command itself, in bash. It must run on macOS's bash 3.2. |
| `jocal.conf`, `LOCAL.md` | Starter config and local instructions, copied to `~/.config/jocal` on the first run |
| `ask.py`, `summarise.py`, `runtime.py` | `jocal ask`, `jocal summarise`, and the model request they share |
| `handoff.py` | The notes that `jocal continue` gives to Pi |
| `read.ts`, `web_search.ts` | Pi's `read`, and its `web_search` and `web_fetch` |
| `mlx_vlm_serve.py` | Runs mlx-vlm for [Ajax-9B](ajax.md), and checks that its adapter loaded |
| `bench/` | The model benchmark; it needs real models ([results](ajax.md#benchmarks)) |
| `share.py` | The key check in front of a shared model |
| `netcut.sb` | The sandbox profile that blocks the network |
| `tests/` | The test suite, with fake versions of every external program |

```sh
tests/run                             # the whole suite; needs no network and no model
tests/run -p test_ask.py              # one test file
git config core.hooksPath .githooks   # run shellcheck and the suite before each commit
```
