"""Measurements behind the README.

  local    35 pages on a local test site with known answers: HTTP-only vs always-Chrome vs auto
           (text recovered, time, bytes, peak memory), and the JavaScript detector's accuracy.
  polite   the same site crawled by a naive fetcher and by this reader: robots.txt violations,
           request spacing, 429s provoked.
  pypi     20 real project pages on pypi.org (whose robots.txt allows them), 3 URLs its robots.txt
           disallows, and one site that answers with a bot challenge.

    python3 experiments/run_bench.py local|polite|pypi|all
"""
from __future__ import annotations

import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
os.environ.setdefault("no_proxy", "127.0.0.1,localhost")
os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")

import testsite  # noqa: E402
from pab.core import Browser, readable  # noqa: E402

RES = ROOT / "results"
KINDS = ["static", "hybrid", "short", "spa", "nojs"]
N = {"static": 8, "hybrid": 7, "short": 5, "spa": 8, "nojs": 7}


def words(t):
    return re.findall(r"[a-z]{3,}", t.lower())


def recall(truth, got):
    tw, gw = words(truth), set(words(got))
    return sum(w in gw for w in tw) / max(len(tw), 1)


class PeakChildren(threading.Thread):
    """Peak RSS of this process's children (Chrome and its helpers) while a page is read."""
    def __init__(self):
        super().__init__(daemon=True)
        self.peak, self.stop = 0.0, threading.Event()

    def run(self):
        me = psutil.Process()
        while not self.stop.is_set():
            s = 0
            for c in me.children(recursive=True):
                try:
                    s += c.memory_info().rss
                except psutil.Error:
                    pass
            self.peak = max(self.peak, s / 2 ** 20)
            time.sleep(0.02)


def local():
    testsite.Handler.crawl_delay = None          # measure reading, not waiting (pacing is measured in polite())
    srv, base = testsite.start()
    out = {"pages": [], "summary": {}}
    for mode in ("never", "always", "auto"):
        b = Browser(interval=0.0, chrome=mode)
        for kind in KINDS:
            for i in range(N[kind]):
                title, truth = testsite.article(i)
                if kind == "short":
                    truth = f"Contact Write to the {testsite.MODULES[i]} maintainers at the address on the home page."
                mon = PeakChildren(); mon.start()
                t0 = time.perf_counter()
                p = b.fetch(f"{base}/{kind}/{i}")
                dt = time.perf_counter() - t0
                mon.stop.set(); mon.join()
                b.cache.clear()                  # every mode reads every page fresh
                out["pages"].append({"mode": mode, "kind": kind, "i": i, "via": p.via, "recall": recall(truth, p.text),
                                     "seconds": dt, "bytes": p.bytes, "peak_mb": mon.peak, "js": p.js_reasons,
                                     "needs_js": testsite.TRUTH_NEEDS_JS[kind]})
        rows = [r for r in out["pages"] if r["mode"] == mode]
        out["summary"][mode] = {"recall": statistics.mean(r["recall"] for r in rows),
                                "recall_js_pages": statistics.mean(r["recall"] for r in rows if r["needs_js"]),
                                "seconds_total": sum(r["seconds"] for r in rows), "seconds_median": statistics.median(r["seconds"] for r in rows),
                                "bytes_total": sum(r["bytes"] for r in rows), "peak_mb_max": max(r["peak_mb"] for r in rows),
                                "chrome_pages": sum(r["via"] == "chrome" for r in rows), "pages": len(rows)}
        print(mode, json.dumps(out["summary"][mode]), flush=True)
    auto = [r for r in out["pages"] if r["mode"] == "auto"]
    tp = sum(r["via"] == "chrome" and r["needs_js"] for r in auto)
    fp = sum(r["via"] == "chrome" and not r["needs_js"] for r in auto)
    fn = sum(r["via"] != "chrome" and r["needs_js"] for r in auto)
    out["detector"] = {"tp": tp, "fp": fp, "fn": fn, "tn": len(auto) - tp - fp - fn}
    print(out["detector"])
    srv.shutdown()
    testsite.Handler.crawl_delay = "0.5"
    (RES / "local.json").write_text(json.dumps(out, indent=1))


def polite():
    urls = [f"/static/{i}" for i in range(6)] + [f"/private/{i}" for i in range(4)] + [f"/burst/{i}" for i in range(6)]
    out = {}
    for who in ("naive", "polite"):
        testsite.Handler.log_rows.clear()
        testsite.Handler.last_burst[0] = 0.0
        srv, base = testsite.start()
        t0 = time.time()
        statuses, answered_429 = [], 0
        if who == "naive":
            for u in urls:
                try:
                    with urllib.request.urlopen(base + u, timeout=10) as r:
                        statuses.append(r.status)
                except urllib.error.HTTPError as e:
                    statuses.append(e.code)
        else:
            b = Browser(interval=0.25)
            for u in urls:
                p = b.fetch(base + u)
                statuses.append(p.status if p.via != "refused" else "refused")
            answered_429 = sum(r["status"] == 429 for r in b.log)
        log = [r for r in testsite.Handler.log_rows if r["path"] != "/robots.txt"]
        ts = [r["t"] for r in log]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        out[who] = {"requests": len(log), "disallowed_hits": sum(r["path"].startswith("/private/") for r in log),
                    "got_429": sum(1 for s in statuses if s == 429),
                "server_said_429": answered_429 if who == "polite" else sum(1 for s in statuses if s == 429),
                "pages_read": sum(1 for s in statuses if s == 200), "min_gap_s": min(gaps) if gaps else None,
                    "median_gap_s": statistics.median(gaps) if gaps else None, "seconds": time.time() - t0,
                    "read_robots": any(r["path"] == "/robots.txt" for r in testsite.Handler.log_rows),
                    "user_agent": log[0]["ua"] if log else "", "urls": urls, "statuses": statuses,
                    "wire": [[round(r["t"] - t0, 3), r["url"].split(base)[-1] if base in r["url"] else r["url"], r["status"]] for r in b.log]
                    if who == "polite" else None, "timeline": [[round(r["t"] - t0, 3), r["path"]] for r in testsite.Handler.log_rows]}
        print(who, {k: v for k, v in out[who].items() if k != "timeline"}, flush=True)
        srv.shutdown()
    (RES / "polite.json").write_text(json.dumps(out, indent=1))


PYPI = ["requests", "numpy", "pandas", "flask", "django", "pytest", "scipy", "matplotlib", "httpx", "fastapi",
        "pydantic", "click", "rich", "torch", "black", "sqlalchemy", "boto3", "pillow", "jinja2", "attrs"]


def pypi():
    b = Browser(interval=1.0)
    rows = []
    for name in PYPI:
        p = b.fetch(f"https://pypi.org/project/{name}/")
        rows.append({"url": p.url, "ok": p.ok, "via": p.via, "status": p.status, "seconds": p.seconds,
                     "bytes": p.bytes, "words": len(p.text.split()), "title": p.title, "js": p.js_reasons, "refused": p.refused})
        print(name, p.via, p.status, f"{p.seconds:.2f}s", p.bytes, len(p.text.split()), flush=True)
    for u in ["https://pypi.org/search/?q=agent", "https://pypi.org/simple/requests/", "https://pypi.org/pypi/requests/json"]:
        p = b.fetch(u)
        rows.append({"url": u, "ok": p.ok, "via": p.via, "status": p.status, "refused": p.refused, "seconds": p.seconds, "requests": p.requests})
        print(u, p.via, p.refused, flush=True)
    p = b.fetch("https://www.npmjs.com/package/react")
    rows.append({"url": p.url, "ok": p.ok, "via": p.via, "status": p.status, "refused": p.refused, "seconds": p.seconds})
    print("npm", p.via, p.status, p.refused, flush=True)
    stamps = [r["t"] for r in b.log if r["host"] == "pypi.org"]
    gaps = [y - x for x, y in zip(stamps, stamps[1:])]
    (RES / "pypi.json").write_text(json.dumps({"rows": rows, "pypi_requests": len(stamps), "min_gap_s": min(gaps), "log": b.log}, indent=1))


if __name__ == "__main__":
    RES.mkdir(exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    for name, fn in (("local", local), ("polite", polite), ("pypi", pypi)):
        if what in (name, "all"):
            fn()
