#!/usr/bin/env python3
"""jocal's key gate: what `jocal share` puts between Tailscale and the runtime.

    share.py --listen PORT --backend URL --keys FILE --info FILE --log FILE

Listens on 127.0.0.1:PORT only; `tailscale serve` publishes it to the tailnet over HTTPS. Every request needs a key
from FILE (one person per line: `name<TAB>sha256 of the key<TAB>created`), sent as `Authorization: Bearer <key>` or
`x-api-key: <key>`. The file is re-read when it changes, so `jocal key revoke` takes effect on the next request.
  GET /jocal/ping    no key needed: answers `jocal`, so `jocal share` can tell the gate is up
  GET /jocal/info    the INFO file: the models, window and output budget a client session should use
  /v1/...            passed to the runtime at URL with the key removed, the response streamed back unchanged
Anything else is refused, so the runtime's admin pages never reach the tailnet. One line per request goes to the log:
time, key name, method, path, status.
"""
import argparse
import hashlib
import hmac
import http.client
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length", "authorization", "x-api-key"}


class Keys:
    """The keys file, re-read whenever its mtime or size changes."""

    def __init__(self, path):
        self.path, self.stamp, self.hashes, self.lock = path, None, {}, threading.Lock()

    def name_for(self, key):
        with self.lock:
            try:
                st = os.stat(self.path)
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                stamp = None
            if stamp != self.stamp:
                self.stamp, self.hashes = stamp, {}
                if stamp:
                    for line in open(self.path):
                        parts = line.rstrip("\n").split("\t")
                        if len(parts) >= 2:
                            self.hashes[parts[1]] = parts[0]
            digest = hashlib.sha256(key.encode()).hexdigest()
            for h, name in self.hashes.items():
                if hmac.compare_digest(h, digest):
                    return name
        return None


class Gate(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    keys = backend = info = log = None
    log_lock = threading.Lock()

    def handle_any(self):
        name, status = "-", 500
        try:
            if self.path == "/jocal/ping":
                status = self.send_body(200, b"jocal\n", "text/plain")
                name = None   # not logged: `jocal share` asks it while it waits for the gate
                return
            key = self.headers.get("x-api-key") or ""
            auth = self.headers.get("Authorization") or ""
            if auth[:7].lower() == "bearer ":
                key = auth[7:].strip()
            name = self.keys.name_for(key) if key else None
            if not name:
                name = "-"
                status = self.send_error_json(401, "authentication_error",
                                              "jocal: unknown or revoked key; ask the share's owner for one (jocal key add)")
                return
            if self.path == "/jocal/info":
                status = self.send_body(200, open(self.info, "rb").read(), "application/json")
            elif self.path.startswith("/v1/"):
                status = self.forward()
            else:
                status = self.send_error_json(404, "not_found_error", "jocal: only /v1/ is shared")
        except (BrokenPipeError, ConnectionResetError):
            status = 499   # the client went away
        finally:
            if name is None:
                return
            with self.log_lock, open(self.log, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{name}\t{self.command}\t{self.path}\t{status}\n")

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_any

    def read_body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            chunks = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip(), 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    return b"".join(chunks)
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else None

    def forward(self):
        body = self.read_body()
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        conn = http.client.HTTPConnection(self.backend.hostname, self.backend.port, timeout=900)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
        except OSError as e:
            conn.close()
            return self.send_error_json(502, "api_error", f"jocal: the runtime behind this share is not answering ({e})")
        try:
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            length = resp.getheader("Content-Length")
            if length is not None:
                self.send_header("Content-Length", length)
                self.end_headers()
                self.wfile.write(resp.read())
            else:   # a stream (server-sent events): pass each piece on as it comes
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while chunk := resp.read1(65536):
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            return resp.status
        finally:
            conn.close()

    def send_body(self, status, data, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return status

    def send_error_json(self, status, kind, message):
        # Anthropic's error shape; OpenAI clients read error.message from it too.
        data = json.dumps({"type": "error", "error": {"type": kind, "message": message}}).encode()
        return self.send_body(status, data, "application/json")

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, required=True)
    ap.add_argument("--backend", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--info", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    Gate.keys, Gate.backend = Keys(args.keys), urlsplit(args.backend)
    Gate.info, Gate.log = args.info, args.log
    server = ThreadingHTTPServer(("127.0.0.1", args.listen), Gate)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
