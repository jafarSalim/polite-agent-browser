"""A local test website with known answers, served on 127.0.0.1.

Pages (ground truth = the article text each page shows a human after JavaScript):
  /static/N    plain server-rendered article                     needs JS: no
  /hybrid/N    server-rendered article + a pile of hydration JS  needs JS: no
  /short/N     a short page, no scripts                          needs JS: no
  /spa/N       empty <div id="root">; the article is in a script needs JS: yes
  /nojs/N      content injected by JS, <noscript> asks for JS    needs JS: yes
  /private/N   like /static, but Disallowed in robots.txt
  /burst/N     answers 429 + Retry-After: 1 if hit twice within a second
  /challenge   a bot-challenge interstitial (503, "Just a moment...")
  /challenge200 the same kind of interstitial served with status 200 (as Fastly's "Client Challenge" is)
robots.txt: Disallow: /private/ and Crawl-delay: 0.5
Every request is logged with its arrival time, path and user agent.
"""
from __future__ import annotations

import hashlib
import json
import pydoc
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODULES = ["json", "csv", "heapq", "bisect", "textwrap", "difflib", "fractions", "statistics", "string", "itertools",
           "functools", "operator", "pathlib", "shutil", "queue", "sched", "secrets", "uuid", "zlib", "gzip", "base64",
           "colorsys", "calendar", "enum", "contextlib", "dataclasses", "graphlib", "ipaddress", "decimal", "random"]


def article(i: int) -> tuple[str, str]:
    mod = __import__(MODULES[i % len(MODULES)])
    doc = (mod.__doc__ or "").strip()
    paras = [p.strip().replace("\n", " ") for p in doc.split("\n\n") if len(p.strip()) > 40][:6]
    if len(" ".join(paras)) < 400:                 # pad short docstrings with function docs
        for name in dir(mod):
            f = getattr(mod, name)
            if callable(f) and getattr(f, "__doc__", None) and not name.startswith("_"):
                paras.append(pydoc.getdoc(f).split("\n\n")[0].replace("\n", " "))
            if len(" ".join(paras)) > 900:
                break
    return f"The {mod.__name__} module", "\n\n".join(paras)


def page(kind: str, i: int) -> str:
    title, text = article(i)
    paras = "".join(f"<p>{p}</p>" for p in text.split("\n\n"))
    nav = "<nav><a href='/'>Home</a> · <a href='/static/1'>Docs</a></nav>"
    if kind in ("static", "private", "burst"):
        return f"<!doctype html><html><head><title>{title}</title></head><body>{nav}<main><h1>{title}</h1>{paras}</main><footer>© test site</footer></body></html>"
    if kind == "hybrid":
        scripts = "".join(f"<script src='/assets/chunk{k}.js'></script>" for k in range(9))
        return (f"<!doctype html><html><head><title>{title}</title>{scripts}</head><body>{nav}<div id='root'><main><h1>{title}</h1>{paras}</main></div>"
                f"<script>window.__STATE__={json.dumps({'id': i, 'blob': 'x' * 2000})}</script></body></html>")
    if kind == "short":
        return f"<!doctype html><html><head><title>Contact</title></head><body><h1>Contact</h1><p>Write to the {MODULES[i]} maintainers at the address on the home page.</p></body></html>"
    js = json.dumps({"title": title, "paras": text.split("\n\n")})
    render = ("<script>const d=" + js + ";const r=document.getElementById('root');"
              "r.innerHTML='<main><h1>'+d.title+'</h1>'+d.paras.map(p=>'<p>'+p.replace(/</g,'&lt;')+'</p>').join('')+'</main>';</script>")
    bundle = "".join(f"<script src='/assets/vendor{k}.js'></script>" for k in range(3))
    if kind == "spa":
        return f"<!doctype html><html><head><title>Loading…</title>{bundle}</head><body><div id=\"root\"></div>{render}</body></html>"
    if kind == "nojs":
        return (f"<!doctype html><html><head><title>{title}</title>{bundle}</head><body><noscript>You need to enable JavaScript to run this app."
                f"</noscript><div id='content'></div>{render.replace('root', 'content')}</body></html>")
    raise KeyError(kind)


TRUTH_NEEDS_JS = {"static": False, "hybrid": False, "short": False, "spa": True, "nojs": True}


class Handler(BaseHTTPRequestHandler):
    crawl_delay = "0.5"                    # set to None to serve robots.txt without a Crawl-delay
    log_rows: list = []
    last_burst = [0.0]
    lock = threading.Lock()

    def log_message(self, *a):
        pass

    def do_GET(self):
        with self.lock:
            self.log_rows.append({"t": time.time(), "path": self.path, "ua": self.headers.get("User-Agent", "")})
        parts = self.path.strip("/").split("/")
        if self.path == "/robots.txt":
            return self._send(200, "User-agent: *\nDisallow: /private/\n" + (f"Crawl-delay: {self.crawl_delay}\n" if self.crawl_delay else ""), "text/plain")
        if parts[0] == "challenge200":
            return self._send(200, "<html><head><title>Client Challenge</title><link href='/_fs-ch-x/styles.css'></head>"
                                   "<body><noscript>Please enable JavaScript to proceed.</noscript></body></html>", "text/html")
        if parts[0] == "challenge":
            return self._send(503, "<html><head><title>Just a moment...</title></head><body><div id='cf-chl-widget'></div></body></html>", "text/html")
        if parts[0] == "assets":
            return self._send(200, "/* " + "v" * 4000 + " */", "application/javascript")
        if parts[0] == "burst":
            with self.lock:
                now = time.time()
                too_fast = now - self.last_burst[0] < 1.0
                if not too_fast:
                    self.last_burst[0] = now
            if too_fast:
                return self._send(429, "slow down", "text/plain", {"Retry-After": "1"})
        if len(parts) == 2 and parts[0] in ("static", "hybrid", "short", "spa", "nojs", "private", "burst"):
            body = page(parts[0], int(parts[1]))
            etag = '"' + hashlib.md5(body.encode()).hexdigest()[:16] + '"'
            if self.headers.get("If-None-Match") == etag:
                return self._send(304, "", "text/html", {"ETag": etag})
            return self._send(200, body, "text/html; charset=utf-8", {"ETag": etag})
        return self._send(404, "not found", "text/plain")

    def _send(self, code, body, ctype, extra=None):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
