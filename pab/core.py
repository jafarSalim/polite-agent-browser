"""A web reader for agents that behaves like a well-mannered person, not a scraper.

Order of operations for every URL:

1. **robots.txt** for the host is fetched once (cached) and obeyed for this reader's user agent,
   including ``Crawl-delay``. Unreachable robots.txt (5xx, network error) means "do not fetch",
   as RFC 9309 asks; a missing one (404) means everything is allowed.
2. **Rate limit**: at most one request per host per ``interval`` seconds (default 1 s, or the
   Crawl-delay if longer). A ``429`` or ``503`` with ``Retry-After`` is waited out and retried at most
   twice; nothing is retried faster than the server asked, and the host keeps that slower pace for
   the rest of the session instead of probing the limit again.
3. **Plain HTTP first**, with an honest user agent, compression, and conditional requests
   (ETag / Last-Modified) so a page read twice costs a 304.
4. **Chrome only when needed**: if the HTML is a JavaScript shell (an empty app root, a "please
   enable JavaScript" notice, almost no text behind a pile of scripts), the page is rendered once in
   headless Chrome with the same honest user agent, and the rendered DOM is read instead.
5. **No stealth, ever**: a bot challenge (Cloudflare "Just a moment...", a CAPTCHA) ends the read
   with an explanation. There is no fingerprint spoofing, no fake browser user agent, no challenge
   solving, and no retrying from somewhere else.
"""
from __future__ import annotations

import gzip
import html
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from . import __version__

PRODUCT = "polite-agent-browser"
HOME = "https://github.com/jafarSalim/polite-agent-browser"
UA = f"{PRODUCT}/{__version__} (+{HOME})"

CHALLENGE = re.compile(r"just a moment\.\.\.|cf-chl|cf_chl_|attention required|captcha|verify you are (a )?human|"
                       r"checking your browser|ddos-guard|perimeterx|px-captcha|access denied by bot|"
                       r"<title>\s*client challenge|/_fs-ch-|verifying you are human", re.I)
SPA_ROOT = re.compile(r"<div[^>]+id=[\"'](root|app|__next|__nuxt|svelte|main-app)[\"'][^>]*>\s*</div>", re.I)
NOSCRIPT_JS = re.compile(r"<noscript[^>]*>[^<]*(enable|turn on|requires?)[^<]{0,40}javascript", re.I)


# ------------------------------------------------------------------ HTML to readable text
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "nav", "footer", "header", "aside", "form", "button", "iframe"}
    BLOCK = {"p", "div", "section", "article", "main", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table", "ul", "ol", "dd", "dt"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.out, self.skip, self.title, self.links = base, [], 0, "", []
        self._in_title, self._href, self._pre = False, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if self.skip:
            return
        if tag in ("h1", "h2", "h3", "h4"):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "pre":
            self._pre += 1
            self.out.append("\n```\n")
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag == "a" and a.get("href"):
            self._href = urllib.parse.urljoin(self.base, a["href"])

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if self.skip:
            return
        if tag == "pre" and self._pre:
            self._pre -= 1
            self.out.append("\n```\n")
        elif tag == "a" and self._href:
            self._href = None
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.skip:
            return
        if self._href and data.strip():
            self.links.append((data.strip(), self._href))
        self.out.append(data if self._pre else re.sub(r"\s+", " ", data))

    def text(self):
        t = "".join(self.out)
        t = re.sub(r"[ \t]+\n", "\n", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        return t.strip()


def readable(html_text: str, base: str = "") -> tuple[str, str, list]:
    p = _Text(base)
    try:
        p.feed(html_text)
    except Exception:
        pass
    return p.title.strip(), p.text(), p.links


def needs_js(html_text: str, text: str) -> list[str]:
    """Reasons to think this page only shows its content after JavaScript runs (empty = no)."""
    reasons = []
    scripts = len(re.findall(r"<script\b", html_text, re.I))
    words = len(re.findall(r"\w+", text))
    if SPA_ROOT.search(html_text) and words < 150:
        reasons.append("empty app root (" + SPA_ROOT.search(html_text).group(1) + ")")
    if NOSCRIPT_JS.search(html_text) and words < 300:
        reasons.append("noscript asks for JavaScript")
    if scripts >= 2 and words < 40:
        reasons.append(f"{scripts} scripts but only {words} words of text")
    if scripts >= 6 and len(text) < 0.01 * len(html_text):
        reasons.append("text is under 1% of the HTML")
    return reasons


# ------------------------------------------------------------------ politeness
class HostLimiter:
    def __init__(self, interval: float):
        self.interval = interval
        self.next_ok: dict[str, float] = {}
        self.lock = threading.Lock()

    def wait(self, host: str, interval: float | None = None) -> float:
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_ok.get(host, 0.0))
            self.next_ok[host] = t + (interval or self.interval)
        dt = t - now
        if dt > 0:
            time.sleep(dt)
        return dt

    def push_back(self, host: str, seconds: float):
        with self.lock:
            self.next_ok[host] = max(self.next_ok.get(host, 0.0), time.monotonic() + seconds)


@dataclass
class Page:
    url: str
    ok: bool
    via: str = ""                         # http | chrome | cache | refused
    status: int = 0
    final_url: str = ""
    title: str = ""
    text: str = ""
    links: list = field(default_factory=list)
    bytes: int = 0
    seconds: float = 0.0
    waited: float = 0.0
    js_reasons: list = field(default_factory=list)
    refused: str = ""
    requests: int = 0


class Browser:
    def __init__(self, interval: float = 1.0, chrome: str = "auto", timeout: float = 20.0, user_agent: str = UA,
                 chrome_path: str | None = None, max_bytes: int = 5_000_000, log=None):
        self.interval, self.chrome_mode, self.timeout, self.ua = interval, chrome, timeout, user_agent
        self.chrome = chrome_path or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.limiter = HostLimiter(interval)
        self.learned: dict[str, float] = {}       # per host: the spacing a 429/503 Retry-After taught us
        self.robots: dict[str, urllib.robotparser.RobotFileParser | str] = {}
        self.cache: dict[str, dict] = {}
        self.max_bytes = max_bytes
        self.log = log or []                  # every request made, for audits and tests

    # -------------------------------------------------------------- low level
    def _get(self, url: str, conditional: bool = True) -> tuple[int, dict, bytes, str]:
        host = urllib.parse.urlsplit(url).netloc
        for attempt in range(3):
            self.limiter.wait(host, self._delay(host))
            hdr = {"User-Agent": self.ua, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
                   "Accept-Encoding": "gzip, deflate", "Accept-Language": "en"}
            c = self.cache.get(url) if conditional else None
            if c:
                if c.get("etag"):
                    hdr["If-None-Match"] = c["etag"]
                if c.get("modified"):
                    hdr["If-Modified-Since"] = c["modified"]
            req = urllib.request.Request(url, headers=hdr)
            t0 = time.time()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    status, headers, body, final = r.status, dict(r.headers), r.read(self.max_bytes), r.geturl()
            except urllib.error.HTTPError as e:
                status, headers, body, final = e.code, dict(e.headers or {}), e.read(self.max_bytes) if e.fp else b"", url
            self.log.append({"t": t0, "url": url, "status": status, "host": host})
            enc = headers.get("Content-Encoding", headers.get("content-encoding", "")).lower()
            if enc == "gzip":
                body = gzip.decompress(body)
            elif enc == "deflate":
                body = zlib.decompress(body)
            if status in (429, 503) and CHALLENGE.search(body[:20000].decode("utf-8", "replace")):
                return status, headers, body, final       # a challenge is not a rate limit: never retry it
            if status in (429, 503) and attempt < 2:
                wait = _retry_after(headers.get("Retry-After") or headers.get("retry-after"), default=2 ** (attempt + 1) * self.interval)
                if wait > 120:                    # the server asked for more patience than an agent has
                    return status, headers, body, final
                self.limiter.push_back(host, wait)
                self.learned[host] = min(max(self.learned.get(host, 0.0), 1.1 * wait), 60.0)   # keep a slightly slower pace afterwards
                continue
            return status, headers, body, final
        return status, headers, body, final

    def _robots(self, url: str):
        parts = urllib.parse.urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                status, _, body, _ = self._get(host + "/robots.txt", conditional=False)
            except Exception:
                status, body = 599, b""
            if status >= 500:
                self.robots[host] = "unreachable"
            elif status >= 400:
                rp.parse([])                       # no robots.txt: everything allowed
                self.robots[host] = rp
            else:
                lines = body.decode("utf-8", "replace").splitlines()
                rp.parse(lines)
                rp.pab_delay = crawl_delay(lines)       # robotparser ignores fractional delays like 0.5
                self.robots[host] = rp
        return self.robots[host]

    def _delay(self, netloc: str) -> float:
        base = max(self.interval, self.learned.get(netloc, 0.0))
        for k, rp in self.robots.items():
            if k.endswith("//" + netloc) and not isinstance(rp, str):
                d = getattr(rp, "pab_delay", None) or rp.crawl_delay(PRODUCT) or rp.crawl_delay("*")
                if d:
                    return max(base, float(d))
        return base

    def allowed(self, url: str) -> tuple[bool, str]:
        rp = self._robots(url)
        if rp == "unreachable":
            return False, "robots.txt could not be fetched (server error), so the site is treated as closed (RFC 9309)"
        if not rp.can_fetch(PRODUCT, url):
            return False, "disallowed by robots.txt for this user agent"
        return True, ""

    # -------------------------------------------------------------- reading
    def fetch(self, url: str) -> Page:
        t0 = time.time()
        n0 = len(self.log)
        ok, why = self.allowed(url)
        if not ok:
            return Page(url, False, "refused", refused=why, seconds=time.time() - t0, requests=len(self.log) - n0)
        status, headers, body, final = self._get(url)
        if status == 304 and url in self.cache:
            c = self.cache[url]
            return Page(url, True, "cache", 304, final, c["title"], c["text"], c["links"], len(body), time.time() - t0,
                        requests=len(self.log) - n0)
        raw = body.decode(_charset(headers) or "utf-8", "replace")
        # a challenge can come with any status, even 200 (Fastly's "Client Challenge" does); a small page
        # carrying the markers is treated as one, a large article that merely mentions "captcha" is not
        hit = CHALLENGE.search(raw[:20000])
        if (hit and (status in (403, 429, 503) or len(body) < 30_000)) or (status == 403 and "challenge" in raw.lower()):
            return Page(url, False, "refused", status, final, bytes=len(body), seconds=time.time() - t0, requests=len(self.log) - n0,
                        refused="the site answered with a bot challenge; this reader does not solve, evade or retry challenges")
        if status >= 400:
            return Page(url, False, "http", status, final, bytes=len(body), seconds=time.time() - t0, requests=len(self.log) - n0,
                        refused=f"HTTP {status}")
        ctype = headers.get("Content-Type", headers.get("content-type", ""))
        if "html" not in ctype and not raw.lstrip().startswith("<"):
            return Page(url, True, "http", status, final, "", raw[:200_000], [], len(body), time.time() - t0, requests=len(self.log) - n0)
        title, text, links = readable(raw, final)
        reasons = needs_js(raw, text)
        page = Page(url, True, "http", status, final, title, text, links, len(body), time.time() - t0, js_reasons=reasons,
                    requests=len(self.log) - n0)
        if (reasons and self.chrome_mode == "auto") or self.chrome_mode == "always":
            rendered = self.render(final)
            if rendered is not None:
                t2, x2, l2 = readable(rendered, final)
                page = Page(url, True, "chrome", status, final, t2 or title, x2, l2, len(body) + len(rendered.encode()),
                            time.time() - t0, js_reasons=reasons, requests=len(self.log) - n0 + 1)
        self.cache[url] = {"etag": headers.get("ETag") or headers.get("etag"), "modified": headers.get("Last-Modified") or headers.get("last-modified"),
                           "title": page.title, "text": page.text, "links": page.links}
        return page

    def render(self, url: str) -> str | None:
        """Headless Chrome, honest user agent, no stealth flags; the DOM after scripts have run."""
        if not self.chrome:
            return None
        host = urllib.parse.urlsplit(url).netloc
        self.limiter.wait(host, self._delay(host))
        self.log.append({"t": time.time(), "url": url, "status": "chrome", "host": host})
        cmd = [self.chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--no-sandbox", f"--user-agent={self.ua} HeadlessChrome",
               "--virtual-time-budget=5000", "--dump-dom", url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout + 10)
            return r.stdout if r.returncode == 0 and r.stdout.strip() else None
        except subprocess.TimeoutExpired:
            return None


def crawl_delay(lines) -> float | None:
    """Crawl-delay for this reader: its own user-agent group wins over '*'; decimals allowed."""
    agents, delays, in_rules = [], {}, False
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(v.lower())
        else:
            in_rules = True
            if k == "crawl-delay":
                try:
                    for a in agents:
                        delays[a] = float(v)
                except ValueError:
                    pass
    for a, d in delays.items():
        if a != "*" and a in PRODUCT.lower():
            return d
    return delays.get("*")


def _charset(headers):
    m = re.search(r"charset=([\w-]+)", headers.get("Content-Type", headers.get("content-type", "")) or "")
    return m.group(1) if m else None


def _retry_after(v, default):
    if not v:
        return default
    try:
        return max(0.0, float(v))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
        except Exception:
            return default


def unescape(s: str) -> str:
    return html.unescape(s)
