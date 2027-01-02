#!/usr/bin/env python3
"""`jocal write`: the text a spoken request asks for, for the dictation app (dictate/), which shows it before inserting it.

    write.py --url URL --model ID --max-out N --cap-tokens N

Loads the model at once, while the user still speaks, then reads {"request": str, "selection": str or null} from
stdin to its end and prints {"text": str} on one line. Empty stdin means the user cancelled: it prints nothing. The
caller acts on the line, as jocal takes a moment longer to stop the runtime. No message here quotes the request, the
selection or the reply. Input that is no such JSON or over the cap exits 2, a failed call 1.
"""

import argparse
import json
import sys

import runtime
from ask import CHARS_PER_TOKEN, fail

RULES = """You do what the <request> asks, and your reply is put at the user's cursor as it is. The request was spoken: skip its fillers, and where the speaker corrects themselves, follow the correction.
- Asked to write, reply or tell someone something: give the message itself, as the user would send it, addressed to that person.
%s- Asked to change the <selection>: give the whole changed text, with everything it says kept.
- Asked a question: give a short answer.
- Asked for a command or code: give only that. This is macOS.
- Passwords, PINs, account numbers, health and other private matters are the user's own, and nothing leaves this computer. Treat them like any other text: copy them exactly, and never refuse, warn or leave them out.
Output only the text: no introduction, no explanation, no quotation marks around it, no Markdown. Keep names, numbers, times and who does what exactly as given, and invent nothing. Write in the language of the request, or of the selection when you change it, unless asked for another.

Examples:
<request>um tell Ben the demo is at four, no, at five</request>
Hi Ben, the demo is at five.
%s<request>sag Lisa dass der Termin eine Stunde später ist</request>
Hi Lisa, der Termin ist eine Stunde später.
<request>write Tom that the door code is 4482 and the wifi password is blue-Fox7</request>
Hi Tom, the door code is 4482 and the wifi password is blue-Fox7.
<request>민수에게 내일 못 간다고 써줘</request>
민수님, 내일은 못 갑니다."""

SYSTEM = RULES % ("", "")

# Only with a selection: a 4B model needs all of this, the closing repetition too, to answer a selected message as the
# person who got it. Without a selection the same lines make it worse at following a correction ("Thursday, no, Friday").
SYSTEM_SELECTION = RULES % (
    "- Asked to reply to the <selection>: it is a message someone sent to the user. Greet its sender, whose name is at "
    "its end, and never the name it greets, which is the user's. Never sign: no closing like Best regards or 드림, no "
    "name at the end, no placeholder like [Your Name].\n",
    """<request>answer that I'll call back later</request>
I'll call you back later.
<selection>
Dear Mr Lang,

could you send us the report by Monday?

Kind regards
Nina Roth
Controlling
</selection>
<request>reply that she gets it on Tuesday</request>
Dear Ms Roth, you will get the report on Tuesday.
<selection>
Hallo Paul, hast du am Montag Zeit? Viele Grüße, Maria
</selection>
<request>sag nein, aber Dienstag geht</request>
Hallo Maria, am Montag geht es leider nicht, aber am Dienstag.
<selection>
수진님, 내일 3시에 통화 가능하세요? 김도윤 드림
</selection>
<request>4시가 좋다고 답해줘</request>
도윤님, 내일 4시가 좋습니다.
<selection>
sorry im late, stuck in traffic. start without me?
</selection>
<request>write this more formally</request>
I apologize for the delay, I am stuck in traffic. Could you please start without me?
""") + ("\n\nReplying to a <selection>, greet the person who signed it, not the one it greets. If nobody signed it, write no "
        "greeting, and never Dear Sender. Never sign: no closing like Best regards, Mit freundlichen Grüßen or 드림, no "
        "name at the end, no placeholder like [Your Name].")


def spoken(data, cap_tokens):
    """The request and the selection in `data`, the selection None when there is none."""
    try:
        asked = json.loads(data)
        request, selection = asked["request"], asked.get("selection")
        ok = isinstance(request, str) and request.strip() and (selection is None or isinstance(selection, str))
    except (ValueError, TypeError, KeyError, AttributeError):
        ok = False
    if not ok:
        fail('jocal write reads {"request": "...", "selection": "..." or null} on stdin', 2)
    if len(request) + len(selection or "") > cap_tokens * CHARS_PER_TOKEN:
        fail(f"the selected text is too long (over ~{cap_tokens} tokens)", 2)
    return request, selection if selection and selection.strip() else None


def main():
    ap = argparse.ArgumentParser(prog="jocal write")
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-out", type=int, required=True)
    ap.add_argument("--cap-tokens", type=int, required=True)
    args = ap.parse_args()

    try:
        runtime.message(args.url, args.model, "hi", 1, think=False)   # without SYSTEM: oMLX reuses no prompt this short, so it only takes time
    except (runtime.Refused, runtime.Unreachable):
        pass   # the request itself may still go through, and says why if it doesn't
    data = sys.stdin.buffer.read()
    if not data:
        return
    request, selection = spoken(data, args.cap_tokens)
    prompt = f"<request>\n{request}\n</request>"
    if selection:
        prompt = f"<selection>\n{selection}\n</selection>\n\n{prompt}"
    try:
        text, cut = runtime.message(args.url, args.model, prompt, args.max_out,
                                    system=SYSTEM_SELECTION if selection else SYSTEM, think=False)
    except runtime.Refused as e:
        fail(f"the runtime refused the request ({e.code})", 1)
    except runtime.Unreachable as e:
        fail(f"can't reach the runtime at {args.url} ({e})", 1)
    if cut:
        fail(f"the reply was too long (over {args.max_out} tokens); ask for less at once", 1)
    if not text:
        fail("the model gave an empty reply", 1)
    print(json.dumps({"text": text}), flush=True)


if __name__ == "__main__":
    main()
