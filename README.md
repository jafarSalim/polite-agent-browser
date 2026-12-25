<div align="center">

# polite-agent-browser

**A lightweight web reader for AI agents that behaves like a well-mannered visitor, not a scraper.**<br>
robots.txt first · one request at a time per site · plain HTTP before Chrome · no stealth, ever

<img src="assets/wire.gif" width="900" alt="What a server sees from a naive fetcher and from this reader, replayed from a recorded run">

![python](https://img.shields.io/badge/python-3.10%2B-0f8b8d?style=flat-square)
![deps](https://img.shields.io/badge/dependencies-standard%20library-f2a541?style=flat-square)
![mcp](https://img.shields.io/badge/MCP-read__url-6b3fa0?style=flat-square)
![tests](https://img.shields.io/badge/tests-9%20passing-e4572e?style=flat-square)
![licence](https://img.shields.io/badge/licence-MIT-1c2640?style=flat-square)

</div>

---

Agents read the web a lot, and many of the tools they use for it were built for scraping. Those
tools reach for a full browser on every page, hide what they are, ignore robots.txt and hammer a
site as fast as it answers. For the agent this is slow and heavy. For the site it looks exactly like
abuse, and the response (blocks, challenges, rate limits) makes the web worse for everyone,
including the next agent.

This reader does the opposite, in under 500 lines of standard-library Python:

1. **Asks first.** It fetches robots.txt once per site and obeys it for its own user agent,
   following RFC 9309. That includes a `Crawl-delay` with decimals, which Python's own
   `robotparser` silently drops. A robots.txt that cannot be fetched (5xx or a network error) means
   *do not fetch*. A missing one (404) means everything is allowed.
2. **Waits its turn.** It sends at most one request per site per interval: 1 s by default, or the
   Crawl-delay if that is longer. A `429` or `503` with `Retry-After` is waited out and retried at
   most twice. After that, the site keeps the slower pace for the rest of the session instead of
   being probed again.
3. **Takes the cheap road.** It tries plain HTTP first, with an honest user agent, compression and
   conditional requests, so a page read twice costs a `304`.
4. **Calls Chrome only when the page is empty without it.** Signs of that are an empty app root,
   a `<noscript>` asking for JavaScript, or a pile of scripts around almost no text. Then the page
   is rendered once in headless Chrome, with the same honest user agent and the same rate limit.
5. **Never sneaks past a challenge.** A Cloudflare "Just a moment…", a CAPTCHA or Fastly's
   "Client Challenge" (which arrives with status **200**) ends the read with an explanation. There
   is no fake browser user agent, no fingerprint spoofing, no challenge solving and no retry from
   somewhere else.

<p align="center"><img src="assets/route.svg" width="900" alt="Animated route of one URL through robots.txt, pacing, HTTP, the JavaScript check and Chrome"></p>

## Results

### Plain HTTP is enough for most pages

<p align="center"><img src="figures/read-modes.png" width="980" alt="Text recovered, time per page and total time for HTTP only, always Chrome and auto"></p>

The local test site has 35 pages whose text is known, so recovery can be scored word for word.
Each page was read three ways: plain HTTP only, always through headless Chrome, and in auto mode,
where Chrome is used only when the JavaScript check fires. Pacing was switched off here, so the
times measure reading, not waiting.

| | HTTP only | always Chrome | auto (default) |
|---|---:|---:|---:|
| article words recovered, pages that need no JS (20) | 99.8% | 99.8% | 99.8% |
| article words recovered, JS-only pages (15) | **4.4%** | 100% | 100% |
| median time per page | 1.8 ms | 578 ms | 3.4 ms |
| total for 35 pages | 0.07 s | 20.2 s | 9.4 s |
| pages sent to Chrome | 0 | 35 | 15 |
| browser memory (summed RSS of Chrome's processes, peak) | none | 1,168 MB | 1,166 MB |

* **The JavaScript check made no mistakes on this site.** It sent all 15 JS-only pages to Chrome
  and none of the 20 others: 15 correct, 0 unnecessary, 0 missed.
* **Auto mode reads everything that Chrome reads, in less than half the time.** The 20 pages that
  never needed a browser cost a few milliseconds each (median 2.4 ms) instead of about 0.6 s.
* **HTTP alone gets almost nothing from JS-only pages.** A single-page app with an empty root
  yields 0% of its text. That is why the Chrome fallback exists.

Chrome's per-page cost is mostly start-up: a fresh headless browser for every rendered page, which
keeps each read isolated. On a site where every page is a JavaScript app, auto mode costs the same
as always using Chrome. It helps only in proportion to how much of the web you read is plain HTML.

### A real site: pypi.org

<p align="center"><img src="figures/pypi.png" width="900" alt="Seconds and words for 20 real pypi.org project pages"></p>

The reader read 20 project pages on pypi.org, whose robots.txt allows `/project/`. All 20 were
read over plain HTTP; none needed Chrome. Each took **0.70–1.23 s** and returned **1,962–25,593
words** of text. In total it made **21 requests** (robots.txt plus 20 pages), never closer together
than **1.00 s**.

These URLs were not fetched:

* `/search/`, `/simple/` and `/pypi/*/json` are disallowed by pypi.org's robots.txt. All three were
  refused without sending a request.
* `www.npmjs.com/package/react` answered this user agent with a bot challenge (HTTP 403). The reader
  stopped there.

On the first run, pypi.org served one page (`/project/fastapi/`) as a 3 kB Fastly "Client
Challenge" with status 200. The reader at the time did not recognise a challenge that came with a
success status, and returned the challenge page's 37 words as if they were content. Detection now
looks for challenge markers on small pages whatever the status (there is a test for this). The run
above is the re-run with that fix.

### What the server sees

<p align="center"><img src="figures/gaps.png" width="900" alt="Cumulative distribution of gaps between requests"></p>

The same 16 URLs were sent to the local test site twice: once by a naive fetcher (`urllib` in a
loop) and once by this reader. Of the 16, 4 are disallowed by robots.txt and 6 sit behind a limit
of one request per second.

| | naive fetcher | this reader |
|---|---:|---:|
| requests sent | 16 | 13 (robots.txt + 12 pages) |
| disallowed pages fetched | **4** | **0** (refused before sending) |
| `429 Too Many Requests` received | **5** (pages lost) | **1** (waited out; the pace then held) |
| pages read | 11, including the 4 it should not have | 12 |
| shortest gap between requests | 0.4 ms | 496 ms |
| time taken | 21 ms | 9.2 s |
| user agent | `Python-urllib/3.13` | `polite-agent-browser/1.0.0 (+repo URL)` |

Politeness costs time, and that is the trade. An agent that needs 12 pages from one site waits about
nine seconds for them. In exchange, the site sees a visitor it can identify, which kept to its
rules, and which it has no reason to block.

## Use it

```bash
pip install -e .      # or just copy pab/ — standard library only; Chrome is optional
python3 -m pab read https://pypi.org/project/requests/
python3 -m pab read URL1 URL2 --interval 2 --json
python3 -m pab read https://example.org --chrome never      # never start a browser
```

As an MCP tool for any MCP client, for example Claude Code:

```bash
claude mcp add polite-browser -- python3 -m pab mcp
```

It exposes one tool, `read_url(url, max_chars)`. The tool returns the readable text with
`# title`, the route the read took (`http`, `chrome` or `cache`), and either the HTTP status or the
reason it refused.

From Python:

```python
from pab.core import Browser
b = Browser(interval=1.0, chrome="auto")
p = b.fetch("https://pypi.org/project/numpy/")
p.ok, p.via, p.status, p.title, p.text[:500], p.links[:10], p.js_reasons, p.refused
```

## Reproduce

```bash
python3 -m pytest -q tests                    # 9 tests against a local test site
python3 experiments/run_bench.py local        # HTTP vs Chrome vs auto on 35 pages with known text
python3 experiments/run_bench.py polite       # naive vs polite on the same URLs
python3 experiments/run_bench.py pypi         # 20 real pages, 1 request per second
python3 experiments/make_figures.py && python3 demo/anim_wire.py
```

The local test site ([`experiments/testsite.py`](experiments/testsite.py)) serves five kinds of page
with known text, so recovery can be measured word for word. It has static articles, articles
wrapped in hydration JavaScript, short pages, single-page apps with an empty root, and pages whose
content is injected by script behind a `<noscript>`. It also has a disallowed section, a
rate-limited section and two kinds of challenge page.

## Limits

* **Pacing covers the page, not everything Chrome loads for it.** When a page is rendered, Chrome
  also loads that page's own scripts and styles, as any visitor's browser would. Those subresource
  requests are not paced individually.
* **The JavaScript check is a heuristic.** It looks at the structure of the HTML. A page that ships
  a little server-rendered text and fills the rest in with script can pass as complete.
* **Politeness is per process.** Two copies of the reader running at once do not share their pace
  for a site.

---

<div align="center"><sub>MIT · Eng. Jaafar Salim</sub></div>
