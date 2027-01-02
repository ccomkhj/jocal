"""One request to the runtime's /v1/messages, for the commands that talk to it without a harness (ask, write, summarise).
Stdlib only. A remote's key comes from JOCAL_API_KEY in the environment."""

import http.client
import json
import os
import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # loopback or a tailnet name: never via a proxy

# For a call that must not think, whatever THINK_MODELS says: thinking can spend a small budget whole, and oMLX returns
# it cut off as if it were the answer. The first is the API's switch, the second the chat template's; runtimes differ.
NO_THINKING = {"thinking": {"type": "disabled"}, "chat_template_kwargs": {"enable_thinking": False}}


class Refused(Exception):
    """The runtime answered with an error. `body` may quote the prompt back."""

    def __init__(self, code, body):
        super().__init__(code)
        self.code, self.body = code, body


class Unreachable(Exception):
    """No answer: refused, reset, timed out or broken off."""


def message(url, model, prompt, max_tokens, system=None, think=True):
    """The model's reply to one user prompt, and whether it was cut off at max_tokens. Allows the call 900 s.
    `think=False` keeps a thinking model from thinking; otherwise the runtime's setting holds."""
    body = {"model": model, "max_tokens": max_tokens, "temperature": 0.3,
            "messages": [{"role": "user", "content": prompt}]}
    if system:
        body["system"] = system
    if not think:
        body |= NO_THINKING
    req = urllib.request.Request(url + "/v1/messages", json.dumps(body).encode(), {
        "Content-Type": "application/json", "x-api-key": os.environ.get("JOCAL_API_KEY") or "local",
        "anthropic-version": "2023-06-01"})
    try:
        with OPENER.open(req, timeout=900) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        raise Refused(e.code, e.read().decode(errors="replace")) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise Unreachable(getattr(e, "reason", e)) from None
    text = "".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text").strip()
    return text, reply.get("stop_reason") == "max_tokens"
