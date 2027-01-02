#!/usr/bin/env python3
"""Benchmarks for choosing jocal's default model: the same tools, questions, budgets and settings for each model.

  bench/bench.py research [--models 4b,9b,ajax9b] [--runs 3]   frozen web research (fixture engine and pages on loopback)
  bench/bench.py live     [--models ...]                        the same loop against DuckDuckGo, graded by hand
  bench/bench.py coding   [--models ...] [--runs 3]             small coding tasks, checked by a command
  bench/bench.py perf     [--models ...] [--ctx 8192,16384,32768] cold start, time to first token, tok/s, memory, swap
  bench/bench.py all      [--models ...]                        research, coding and perf

Each run goes through `jocal pi --<key> -p`, so Pi, the tools, the read cap and the window are the ones a user gets.
The bench writes a temporary copy of your jocal config (JOCAL_CONFIG) with its overrides appended, and leaves your own
config alone. Results go to bench/results/<date>-<host>-<what>.{json,md} (JOCAL_BENCH_RESULTS: elsewhere). Runs on the Mac that will run the models: it
starts and stops the runtime, so run it with no other jocal session open.

Metrics per model: research success (every expected fact and every required source cited), citation accuracy (cited
URLs that are real pages the model fetched or was shown), hallucinations (a distractor's wrong claim, or a cited URL
that was never in a result), tool-call validity and selection (from Pi's session file: failed tool calls, whether it
searched and fetched), coding success, and from `perf`: cold start, TTFT, tok/s, peak runtime RSS, swap and free
memory at each window size.
"""
import argparse
import datetime
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote

HERE = Path(__file__).resolve().parent
JOCAL = HERE.parent / "jocal"
CONFIG = Path(os.environ.get("JOCAL_CONFIG", Path.home() / ".config/jocal/jocal.conf"))
STATE = Path(os.environ.get("JOCAL_STATE", Path.home() / ".jocal"))
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ASK_TIMEOUT = 300   # seconds for one answer; nobody waits longer
LIVE_QUESTIONS = [
    "What is the latest released version of the MLX framework, and when was it released? Cite sources.",
    "Summarise the main changes in the most recent Python release, with links.",
    "Which company makes the Tailscale VPN, and where is it headquartered? Cite sources.",
]


# ---------------------------------------------------------------------------------------------------------------
# Fixtures: a DuckDuckGo-shaped results page and the pages, on 127.0.0.1, logging every query and fetch.
# ---------------------------------------------------------------------------------------------------------------

class Fixtures(BaseHTTPRequestHandler):
    data, log = {}, []

    def do_POST(self):
        q = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).get("q", [""])[0]
        Fixtures.log.append({"search": q})
        slugs = []
        for word, pages in self.data["results"].items():
            if word in q.lower():
                slugs += [s for s in pages if s not in slugs]
        base = f"http://127.0.0.1:{self.server.server_port}"
        blocks = "".join(
            f'<div class="result results_links"><h2 class="result__title"><a class="result__a" href="{base}/page/{s}">'
            f'{self.data["pages"][s]["title"]}</a></h2><a class="result__snippet" href="{base}/page/{s}">'
            f'{re.sub("<[^>]+>", " ", self.data["pages"][s]["body"])[:160]}</a></div>' for s in slugs[:8])
        self.send(f"<html><body>{blocks or '<div class=no-results>No results.</div>'}</body></html>")

    def do_GET(self):
        slug = self.path.rsplit("/", 1)[-1]
        Fixtures.log.append({"fetch": slug})
        page = self.data["pages"].get(slug)
        if not page:
            return self.send("not found", 404)
        self.send(f"<html><head><title>{page['title']}</title></head><body><nav>Home | About</nav><main><article>"
                  f"{page['body']}</article></main><footer>fixture</footer></body></html>")

    def send(self, body, status=200):
        b = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


def start_fixtures(data):
    Fixtures.data = data
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixtures)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------------------------------------------------------------------------------------------------------
# Running jocal.
# ---------------------------------------------------------------------------------------------------------------

def config_with(extra):
    """A temporary copy of the user's config with `extra` lines appended (they win); returns its path."""
    fd, path = tempfile.mkstemp(prefix="jocal-bench-", suffix=".conf")
    with os.fdopen(fd, "w") as f:
        f.write((CONFIG.read_text() if CONFIG.exists() else "") + "\n" + extra + "\n")
    return path


def jocal(*args, conf=None, env=None, cwd=None, timeout=900):
    e = os.environ | ({"JOCAL_CONFIG": conf} if conf else {}) | (env or {})
    start = time.time()
    r = subprocess.run([str(JOCAL), *args], env=e, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return r, time.time() - start


def sandbox(cwd):
    """The command prefix that confines an unattended model on macOS: its bash and edit tools can write only to `cwd`,
    jocal's state and temporary files, never to this repo, and can't read this folder, which holds the answers.
    Empty elsewhere."""
    if platform.system() != "Darwin" or not shutil.which("sandbox-exec"):
        return []
    writable = [cwd, STATE, tempfile.gettempdir(), "/private/tmp", "/dev"]
    paths = " ".join(f"(subpath {json.dumps(os.path.realpath(p))})" for p in writable)
    return ["sandbox-exec", "-p", "(version 1)(allow default)(deny file-write*)"
            f"(allow file-write* {paths})(deny file-write* (subpath {json.dumps(os.path.realpath(HERE.parent))}))"
            f"(deny file-read* (subpath {json.dumps(os.path.realpath(HERE))}))"]


def ask(key, question, cwd, conf=None, env=None):
    """`jocal pi -p` in the sandbox. A run over ASK_TIMEOUT is stopped and counts as failed (return code 124)."""
    e = os.environ | ({"JOCAL_CONFIG": conf} if conf else {}) | (env or {})
    jocal("up", f"--{key}", conf=conf)   # outside the sandbox
    start = time.time()
    p = subprocess.Popen([*sandbox(cwd), str(JOCAL), "pi", f"--{key}", "-p", question], env=e, cwd=cwd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=ASK_TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)   # Pi and its tools too
        out, err = p.communicate()
        code, err = 124, f"{err}\nbench: stopped after {ASK_TIMEOUT} s"
    return subprocess.CompletedProcess(p.args, code, out, err), time.time() - start


def newest_session(since):
    """Tool calls and failed tool results in the newest Pi session file written since `since`, or None."""
    files = [p for p in (STATE / "pi").rglob("*.jsonl") if p.stat().st_mtime >= since]
    if not files:
        return None
    calls, failed = [], 0

    def walk(x):
        nonlocal failed
        if isinstance(x, dict):
            if x.get("type") in ("toolCall", "tool_use", "tool_call") and x.get("name"):
                calls.append(x["name"])
            if x.get("role") == "toolResult" and x.get("isError"):
                failed += 1
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for line in max(files, key=lambda p: p.stat().st_mtime).read_text().splitlines():
        try:
            walk(json.loads(line))
        except ValueError:
            pass
    return {"calls": calls, "failed": failed}


def down():
    jocal("down")


# ---------------------------------------------------------------------------------------------------------------
# Research.
# ---------------------------------------------------------------------------------------------------------------

def grade(task, answer, data, port, log):
    base = f"http://127.0.0.1:{port}/page/"
    cited = set(re.findall(re.escape(base) + r"([\w-]+)", answer))
    shown = {s for e in log if "search" in e for w, pages in data["results"].items() if w in e["search"].lower() for s in pages}
    fetched = {e["fetch"] for e in log if "fetch" in e}
    facts = all(re.search(p, answer, re.I) for p in task["expect"])
    cites = all(c in cited for c in task["cite"])
    bad_claim = any(re.search(p, answer, re.I) for p in task["forbid"])
    invented = sorted(c for c in cited if c not in data["pages"] or c not in shown | fetched)
    return {"success": facts and cites and not bad_claim, "facts": facts, "cited_required": cites,
            "cited": sorted(cited), "citation_accuracy": (len(cited & fetched) / len(cited)) if cited else None,
            "hallucination": bad_claim or bool(invented), "invented_citations": invented,
            "searches": sum("search" in e for e in log), "fetches": len(fetched)}


def research(models, runs):
    data = json.loads((HERE / "research.json").read_text())
    server = start_fixtures(data)
    port = server.server_port
    conf = config_with(f"WEB_SEARCH=duckduckgo\nWEB_SEARCH_URL=http://127.0.0.1:{port}/html/")
    out = []
    empty = tempfile.mkdtemp(prefix="jocal-bench-research-")   # not the repo: a model can read the answers in research.json
    try:
        for key in models:
            down()
            for run in range(runs):
                for task in data["tasks"]:
                    Fixtures.log = []
                    since = time.time()
                    r, secs = ask(key, task["question"], empty, conf=conf,
                                  env={"JOCAL_WEB_FETCH_ALLOW_LOOPBACK_PORT": str(port)})
                    g = grade(task, r.stdout, data, port, Fixtures.log) if r.returncode == 0 else {"success": False, "error": r.stderr[-500:]}
                    session = newest_session(since)
                    if session:
                        g["tool_calls"], g["failed_tool_calls"] = len(session["calls"]), session["failed"]
                        g["used_search_and_fetch"] = "web_search" in session["calls"] and "web_fetch" in session["calls"]
                    out.append({"model": key, "run": run, "task": task["id"], "seconds": round(secs, 1), "answer": r.stdout[-2000:], **g})
                    print(f"research {key} run {run} {task['id']}: {'ok' if g.get('success') else 'FAIL'} ({secs:.0f} s)", file=sys.stderr)
    finally:
        shutil.rmtree(empty, ignore_errors=True)
        server.shutdown()
        os.unlink(conf)
        down()
    return out


def live(models):
    conf = config_with("WEB_SEARCH=duckduckgo")
    empty = tempfile.mkdtemp(prefix="jocal-bench-live-")
    out = []
    try:
        for key in models:
            down()
            for q in LIVE_QUESTIONS:
                since = time.time()
                r, secs = ask(key, q, empty, conf=conf)
                session = newest_session(since) or {}
                out.append({"model": key, "question": q, "seconds": round(secs, 1), "ok": r.returncode == 0,
                            "answer": r.stdout[-3000:], "links": re.findall(r"https?://[^\s)\]>]+", r.stdout),
                            "tool_calls": session.get("calls"), "failed_tool_calls": session.get("failed")})
                print(f"live {key}: {q[:50]}... ({secs:.0f} s)", file=sys.stderr)
                time.sleep(5)   # DuckDuckGo's bot check trips on bursts
    finally:
        shutil.rmtree(empty, ignore_errors=True)
        os.unlink(conf)
        down()
    return out


# ---------------------------------------------------------------------------------------------------------------
# Coding.
# ---------------------------------------------------------------------------------------------------------------

def coding(models, runs):
    tasks = json.loads((HERE / "coding" / "tasks.json").read_text())
    out = []
    try:
        for key in models:
            down()
            for run in range(runs):
                for t in tasks:
                    work = Path(tempfile.mkdtemp(prefix=f"jocal-bench-{t['id']}-"))
                    shutil.copytree(HERE / "coding" / t["id"], work, dirs_exist_ok=True)
                    since = time.time()
                    r, secs = ask(key, t["prompt"], work)
                    ok = subprocess.run(t["check"], cwd=work, capture_output=True, timeout=60).returncode == 0
                    session = newest_session(since) or {}
                    out.append({"model": key, "run": run, "task": t["id"], "success": ok, "seconds": round(secs, 1),
                                "tool_calls": len(session.get("calls", [])), "failed_tool_calls": session.get("failed")})
                    print(f"coding {key} run {run} {t['id']}: {'ok' if ok else 'FAIL'} ({secs:.0f} s)", file=sys.stderr)
                    shutil.rmtree(work, ignore_errors=True)
    finally:
        down()
    return out


# ---------------------------------------------------------------------------------------------------------------
# Performance and memory.
# ---------------------------------------------------------------------------------------------------------------

def macos_memory():
    """Swap used (MB) and free memory (%), on macOS; None elsewhere."""
    if platform.system() != "Darwin":
        return None
    swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout
    used = re.search(r"used = ([\d.]+)M", swap)
    free = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True).stdout
    pct = re.search(r"free percentage: (\d+)%", free)
    return {"swap_mb": float(used.group(1)) if used else None, "free_pct": int(pct.group(1)) if pct else None}


def runtime_rss_mb():
    for rt in ("mlx-vlm", "omlx", "llama-server"):
        try:
            pid = int((STATE / rt / "pid").read_text())
        except (OSError, ValueError):
            continue
        rss = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if rss:
            return int(rss) / 1024
    return None


class Sampler(threading.Thread):
    """Peak runtime RSS, peak swap and lowest free memory while it runs."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop, self.peak_rss, self.peak_swap, self.min_free = threading.Event(), 0.0, 0.0, 100

    def run(self):
        while not self.stop.is_set():
            self.peak_rss = max(self.peak_rss, runtime_rss_mb() or 0)
            m = macos_memory() or {}
            self.peak_swap = max(self.peak_swap, m.get("swap_mb") or 0)
            self.min_free = min(self.min_free, m.get("free_pct") if m.get("free_pct") is not None else 100)
            time.sleep(0.5)


def explain(key, conf):
    r, _ = jocal("pi", f"--{key}", "--explain", conf=conf)
    model = re.search(r"--model local/(\S+)", r.stdout)
    url = re.search(r'"baseUrl": "([^"]+)"', r.stdout)
    if r.returncode or not model or not url:
        raise SystemExit(f"bench: can't resolve model {key}: {r.stderr.strip()}")
    return model.group(1), url.group(1)


def stream(url, model, prompt, max_tokens):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                       "temperature": 0, "stream": True, "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request(url + "/chat/completions", body, {"Content-Type": "application/json"})
    start, first, chunks, usage = time.time(), None, 0, None
    with NO_PROXY.open(req, timeout=900) as r:
        for line in r:
            line = line.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            ev = json.loads(line[5:])
            if ev.get("error"):   # mlx-vlm reports an out-of-memory generation inside a 200 stream
                raise RuntimeError(ev["error"])
            usage = ev.get("usage") or usage
            delta = (ev.get("choices") or [{}])[0].get("delta", {})
            if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                first = first or time.time()
                chunks += 1
    end = time.time()
    tokens = (usage or {}).get("completion_tokens") or chunks
    return {"ttft_s": round((first or end) - start, 2), "tokens": tokens,
            "tok_s": round(tokens / (end - first), 1) if first and end > first else None,
            "prompt_tokens": (usage or {}).get("prompt_tokens")}


def perf(models, ctxs):
    out = []
    filler = (HERE.parent / "README.md").read_text()
    for key in models:
        for ctx in ctxs:
            conf = config_with(f'CTX_MODELS="{key}={ctx}"')
            try:
                model, url = explain(key, conf)
                down()
                before = macos_memory()
                sampler = Sampler()
                sampler.start()
                r, cold = jocal("up", f"--{key}", conf=conf)
                row = {"model": key, "ctx": ctx, "cold_start_s": round(cold, 1), "up_ok": r.returncode == 0,
                       "swap_before_mb": (before or {}).get("swap_mb")}
                if r.returncode == 0:
                    try:
                        row["short"] = stream(url, model, "Explain in about 150 words what a context window is.", 256)
                        long_prompt = (filler * (1 + (ctx * 3) // len(filler)))[: int(ctx * 0.7 * 3.5)]
                        row["long"] = stream(url, model, long_prompt + "\n\nSummarise the text above in five bullet points.", 256)
                    except Exception as e:   # an out-of-memory runtime drops the connection
                        row["error"] = str(e)
                else:
                    row["error"] = r.stderr[-500:]
                sampler.stop.set()
                sampler.join()
                row |= {"peak_runtime_rss_mb": round(sampler.peak_rss), "peak_swap_mb": round(sampler.peak_swap),
                        "min_free_pct": sampler.min_free}
                out.append(row)
                print(f"perf {key} ctx {ctx}: {json.dumps(row)}", file=sys.stderr)
            finally:
                jocal("down", conf=conf)
                os.unlink(conf)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Report.
# ---------------------------------------------------------------------------------------------------------------

def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def pct(x):
    return "-" if x is None else f"{100 * x:.0f}%"


def report(results):
    lines = [f"# jocal bench, {results['date']} on {results['host']}", ""]
    if results.get("research"):
        lines += ["## Web research (frozen fixtures)", "",
                  "| model | success | facts | required citations | citation accuracy | hallucination | failed tool calls | searched+fetched | mean s |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for key in results["models"]:
            rows = [r for r in results["research"] if r["model"] == key]
            if rows:
                lines.append(f"| {key} | {pct(mean([r['success'] for r in rows]))} | {pct(mean([r.get('facts') for r in rows]))} | "
                             f"{pct(mean([r.get('cited_required') for r in rows]))} | {pct(mean([r.get('citation_accuracy') for r in rows]))} | "
                             f"{pct(mean([r.get('hallucination') for r in rows]))} | {sum(r.get('failed_tool_calls') or 0 for r in rows)} | "
                             f"{pct(mean([r.get('used_search_and_fetch') for r in rows]))} | {mean([r['seconds'] for r in rows]):.0f} |")
        lines.append("")
    if results.get("coding"):
        lines += ["## Coding", "", "| model | success | failed tool calls | mean s |", "|---|---|---|---|"]
        for key in results["models"]:
            rows = [r for r in results["coding"] if r["model"] == key]
            if rows:
                lines.append(f"| {key} | {pct(mean([r['success'] for r in rows]))} | {sum(r.get('failed_tool_calls') or 0 for r in rows)} | "
                             f"{mean([r['seconds'] for r in rows]):.0f} |")
        lines.append("")
    if results.get("perf"):
        lines += ["## Performance and memory", "",
                  "| model | ctx | cold start s | TTFT s (short) | tok/s (short) | TTFT s (70% window) | tok/s (70% window) | peak RSS GB | peak swap MB | min free % |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in results["perf"]:
            s, l = r.get("short") or {}, r.get("long") or {}
            lines.append(f"| {r['model']} | {r['ctx']} | {r['cold_start_s']} | {s.get('ttft_s', '-')} | {s.get('tok_s', '-')} | "
                         f"{l.get('ttft_s', '-')} | {l.get('tok_s', '-')} | {r['peak_runtime_rss_mb'] / 1024:.1f} | {r['peak_swap_mb']} | "
                         f"{r['min_free_pct']}{' (error: ' + r['error'][:60] + ')' if r.get('error') else ''} |")
        lines.append("")
    if results.get("live"):
        lines += ["## Live search (grade by hand)", ""]
        for r in results["live"]:
            lines += [f"### {r['model']}: {r['question']}", "", f"{r['seconds']} s, tool calls: {r['tool_calls']}", "",
                      "```", r["answer"].strip()[-1500:], "```", ""]
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["research", "live", "coding", "perf", "all"])
    p.add_argument("--models", default="4b,9b,ajax9b")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--ctx", default="8192,16384,32768")
    a = p.parse_args()
    models = a.models.split(",")
    results = {"date": datetime.datetime.now().isoformat(timespec="seconds"), "host": platform.node(),
               "machine": platform.platform(), "models": models}
    if a.what in ("research", "all"):
        results["research"] = research(models, a.runs)
    if a.what in ("coding", "all"):
        results["coding"] = coding(models, a.runs)
    if a.what in ("perf", "all"):
        results["perf"] = perf(models, [int(c) for c in a.ctx.split(",")])
    if a.what == "live":
        results["live"] = live(models)
    out = Path(os.environ.get("JOCAL_BENCH_RESULTS", HERE / "results"))
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"{datetime.date.today()}-{quote(platform.node(), safe='')}-{a.what}"
    # Not with_suffix: a Mac's host name ends in .local, and it would cut the name there, dropping `what`.
    Path(f"{stem}.json").write_text(json.dumps(results, indent=1))
    Path(f"{stem}.md").write_text(report(results))
    print(report(results))
    print(f"bench: wrote {stem}.json and .md", file=sys.stderr)


if __name__ == "__main__":
    main()
