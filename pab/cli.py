"""pab read URL [--chrome auto|never|always] [--interval 1.0] [--json]   ·   pab mcp   (stdio MCP server)"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .core import Browser


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("read")
    r.add_argument("url", nargs="+")
    r.add_argument("--chrome", default="auto", choices=["auto", "never", "always"])
    r.add_argument("--interval", type=float, default=1.0, help="seconds between requests to the same host")
    r.add_argument("--json", action="store_true")
    sub.add_parser("mcp", help="serve read_url over MCP (stdio)")
    a = ap.parse_args(argv)
    if a.cmd == "mcp":
        from .mcp import serve
        return serve()
    b = Browser(a.interval, a.chrome)
    code = 0
    for u in a.url:
        p = b.fetch(u)
        if a.json:
            print(json.dumps({k: v for k, v in asdict(p).items() if k != "links"} | {"links": p.links[:50]}))
        else:
            head = f"# {p.title}\n" if p.title else ""
            meta = f"<!-- {p.via} · HTTP {p.status} · {p.bytes:,} bytes · {p.seconds:.2f}s" + (f" · js: {', '.join(p.js_reasons)}" if p.js_reasons else "") + " -->"
            print(meta + "\n" + (head + p.text if p.ok else f"REFUSED: {p.refused}") + "\n")
        code |= 0 if p.ok else 1
    return code


if __name__ == "__main__":
    sys.exit(main())
