#!/usr/bin/env python3
"""`jocal ask`: one question to the local model, with whatever is piped in, and the answer on stdout.

    ask.py <question> --url URL --model ID --max-out N --cap-tokens N [--copy --where TEXT]

With --copy the answer goes to the clipboard and stdout says only that it did. Made for `! jocal ask --copy` in a
Claude Code session, where everything printed reaches the cloud model: no message here quotes the input, the answer
or the runtime's own error text. Input that is empty, not text or over the cap exits 2, a failed call 1.
"""

import argparse
import os
import stat
import subprocess
import sys

import runtime

CHARS_PER_TOKEN = 4
SYSTEM = ("Answer the user's question directly. Output only the answer, with no preamble. When there is an <input>, "
          "use only what is in it, keep names and numbers exactly as written, and say so if it doesn't hold the answer.")


def fail(why, status):
    print(f"jocal: {why}", file=sys.stderr)
    sys.exit(status)


def piped_input(cap_tokens):
    """The text piped or redirected into stdin, or None when there is none. A terminal, /dev/null or a socket (what
    a program that runs jocal may leave there, never closed) is no input; an empty pipe or file is a mistake."""
    try:
        mode = os.fstat(0).st_mode
    except OSError:   # stdin is closed
        return None
    if not (stat.S_ISFIFO(mode) or stat.S_ISREG(mode)):
        return None
    limit = cap_tokens * CHARS_PER_TOKEN
    data = sys.stdin.buffer.read(limit * 4 + 1)   # UTF-8 has at most 4 bytes a character: more is over the cap
    if len(data) <= limit * 4:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            fail("the input is not UTF-8 text; jocal summarise reads PDFs", 2)
        if not text.strip():
            fail("the input is empty; the command or file before jocal ask gave nothing", 2)
        if len(text) <= limit:
            return text
    fail(f"the input is over ~{cap_tokens} tokens, too big for this window; "
         'save it to a file and run: jocal summarise <file> "<question>"', 2)


def copy(text):
    """Puts text on the clipboard. pbcopy reads its input in the locale's encoding, which may be unset."""
    done = subprocess.run(["pbcopy"], input=text.encode(), env=os.environ | {"LC_ALL": "en_US.UTF-8"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if done.returncode:
        fail("pbcopy failed; the answer was not copied", 1)


def main():
    ap = argparse.ArgumentParser(prog="jocal ask")
    ap.add_argument("question")
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-out", type=int, required=True)
    ap.add_argument("--cap-tokens", type=int, required=True)
    ap.add_argument("--copy", action="store_true")
    ap.add_argument("--where", default="")
    args = ap.parse_args()

    text = piped_input(args.cap_tokens)
    prompt = args.question if text is None else f"<input>\n{text}\n</input>\n\n{args.question}"
    try:
        answer, cut = runtime.message(args.url, args.model, prompt, args.max_out, system=SYSTEM)
    except runtime.Refused as e:
        fail(f"the runtime refused the request ({e.code}); if the input is long, try less of it", 1)
    except runtime.Unreachable as e:
        fail(f"can't reach the runtime at {args.url} ({e})", 1)
    if not answer:
        fail("the model gave an empty answer", 1)
    if cut:
        print(f"jocal: warning: the answer was cut off at MAX_OUT={args.max_out} tokens", file=sys.stderr)
    if args.copy:
        copy(answer)
        print(f"jocal: answer copied ({args.where})")
    else:
        print(answer)


if __name__ == "__main__":
    main()
