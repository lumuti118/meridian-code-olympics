"""A local web page on the standard library alone.

Same parser, same refusals: the page is a window, not a second implementation
that could drift from the tested one.  Inputs are escaped, query length is
bounded, and nothing is fetched from the network.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .parser import MeridianError, Options, parse

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>MERIDIAN</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:16px/1.5 system-ui;margin:3rem auto;max-width:44rem;padding:0 1rem}
input{width:100%;padding:.7rem;font-size:1.05rem;box-sizing:border-box}
pre{background:#111;color:#eee;padding:1rem;overflow:auto;border-radius:.5rem}
.bad{color:#b00020}.ok{color:#0a6b2d}small{color:#555}</style>
<h1>MERIDIAN</h1><p>A deadline parser that proves the instant, or refuses to guess.</p>
<form><input name="q" value="{q}" autofocus
 placeholder="21 Dec 2026 18:00 UTC  ·  01/02/2026 09:00 UTC  ·  8 Mar 2026 02:30 America/New_York">
</form>{body}
<small>Try an ambiguous slash date, CST, a daylight-saving gap, or a date with no time.
Refusals are the feature.</small></html>"""


def answer(q: str) -> dict:
    now = datetime.now(timezone.utc)
    try:
        return parse(q, Options(now=now)).as_dict(now)
    except MeridianError as e:
        return {**e.as_dict(), "input": q}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib spelling
        if len(self.path) > 4096:
            return self._send(414, "text/plain", "query too long")
        url = urlparse(self.path)
        q = (parse_qs(url.query).get("q") or [""])[0]
        if url.path == "/api":
            return self._send(200 if q else 400, "application/json",
                              json.dumps(answer(q) if q else {"ok": False, "error": "EMPTY"}))
        body = ""
        if q:
            r = answer(q)
            cls = "ok" if r["ok"] else "bad"
            head = r.get("utc", f"{r['error']}: {r['message']}")
            body = (f'<h2 class="{cls}">{"PROVED" if r["ok"] else "REFUSED"}</h2>'
                    f"<p>{html.escape(str(head))}</p>"
                    f"<pre>{html.escape(json.dumps(r, indent=2, ensure_ascii=False))}</pre>")
        self._send(200, "text/html; charset=utf-8",
                   PAGE.format(q=html.escape(q, quote=True), body=body))

    def _send(self, code, ctype, text):
        data = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def serve(port: int) -> int:
    if not 1 <= port <= 65535:
        print("port must be 1-65535")
        return 64
    print(f"MERIDIAN on http://127.0.0.1:{port}  (Ctrl-C to stop)")
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
