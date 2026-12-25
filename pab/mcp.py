"""A minimal Model Context Protocol server over stdio with one tool, ``read_url``.

Register it with any MCP client, for example in Claude Code:
    claude mcp add polite-browser -- python3 -m pab mcp
"""
from __future__ import annotations

import json
import sys

from . import __version__
from .core import Browser

TOOL = {"name": "read_url",
        "description": "Read a web page politely: obeys robots.txt and rate limits, tries plain HTTP first and renders with "
                       "headless Chrome only when the page needs JavaScript. Returns the readable text, or why it refused.",
        "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer", "default": 20000}},
                        "required": ["url"]}}


def handle(msg: dict, browser: Browser):
    m, i = msg.get("method"), msg.get("id")
    if m == "initialize":
        return {"jsonrpc": "2.0", "id": i, "result": {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                                                      "capabilities": {"tools": {}},
                                                      "serverInfo": {"name": "polite-agent-browser", "version": __version__}}}
    if m == "tools/list":
        return {"jsonrpc": "2.0", "id": i, "result": {"tools": [TOOL]}}
    if m == "tools/call":
        args = msg.get("params", {}).get("arguments", {})
        p = browser.fetch(args["url"])
        n = int(args.get("max_chars", 20000))
        body = (f"# {p.title}\n\n" if p.title else "") + p.text[:n] if p.ok else f"Refused: {p.refused}"
        meta = f"\n\n[{p.via}, HTTP {p.status}, {p.seconds:.2f}s]"
        return {"jsonrpc": "2.0", "id": i, "result": {"content": [{"type": "text", "text": body + meta}], "isError": not p.ok}}
    if i is None:                       # notifications need no answer
        return None
    return {"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": f"unknown method {m}"}}


def serve(stdin=sys.stdin, stdout=sys.stdout):
    browser = Browser()
    for line in stdin:
        if not line.strip():
            continue
        out = handle(json.loads(line), browser)
        if out is not None:
            stdout.write(json.dumps(out) + "\n")
            stdout.flush()
    return 0
