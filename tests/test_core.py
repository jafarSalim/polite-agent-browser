import json
import time

from pab.core import UA, Browser, crawl_delay, needs_js, readable
from pab.mcp import handle


def test_readable_keeps_headings_lists_and_drops_chrome():
    title, text, links = readable("<html><head><title>T</title><script>x=1</script></head><body><nav>menu</nav>"
                                  "<h2>Head</h2><p>Para <a href='/a'>link</a></p><ul><li>one</li></ul><footer>f</footer></body></html>", "http://h/")
    assert title == "T" and "## Head" in text and "- one" in text
    assert "menu" not in text and "x=1" not in text and "f" not in text.split()
    assert links == [("link", "http://h/a")]


def test_needs_js():
    assert needs_js('<div id="root"></div><script src=a></script><script src=b></script>', "")
    assert needs_js("<noscript>Please enable JavaScript</noscript><script></script>", "Loading")
    assert not needs_js("<p>" + "word " * 400 + "</p>" + "<script></script>" * 9, "word " * 400)


def test_crawl_delay_parsing():
    assert crawl_delay(["User-agent: *", "Crawl-delay: 0.5"]) == 0.5
    assert crawl_delay(["User-agent: googlebot", "Crawl-delay: 9", "", "User-agent: *", "Disallow:"]) is None


def test_robots_rate_limit_and_honest_agent(site):
    base, log = site
    b = Browser(interval=0.1, chrome="never")
    assert not b.fetch(base + "/private/1").ok
    t0 = time.time()
    for i in range(3):
        assert b.fetch(base + f"/static/{i}").ok
    assert time.time() - t0 >= 1.0                     # Crawl-delay 0.5 s beats the 0.1 s interval
    assert not any(r["path"].startswith("/private/") for r in log)
    assert all(r["ua"] == UA for r in log)


def test_retry_after_is_respected(site):
    base, log = site
    b = Browser(interval=0.0, chrome="never")
    b.fetch(base + "/burst/1")
    p = b.fetch(base + "/burst/2")
    assert p.ok and p.status == 200
    hits = [r["t"] for r in log if r["path"] == "/burst/2"]
    assert len(hits) == 2 and hits[1] - hits[0] >= 0.95
    assert b.fetch(base + "/burst/3").ok                          # the learned 1 s pace: no second 429
    assert sum(r["path"] == "/burst/3" for r in log) == 1


def test_conditional_request_returns_cache(site):
    base, _ = site
    b = Browser(interval=0.0, chrome="never")
    first, second = b.fetch(base + "/static/3"), b.fetch(base + "/static/3")
    assert first.via == "http" and second.via == "cache" and second.text == first.text


def test_spa_detected_and_left_alone_without_chrome(site):
    base, _ = site
    p = Browser(interval=0.0, chrome="never").fetch(base + "/spa/1")
    assert p.js_reasons and p.via == "http" and len(p.text.split()) < 5


def test_mcp_tool_roundtrip(site):
    base, _ = site
    b = Browser(interval=0.0, chrome="never")
    assert handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, b)["result"]["tools"][0]["name"] == "read_url"
    out = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "read_url", "arguments": {"url": base + "/static/2"}}}, b)
    assert not out["result"]["isError"] and "module" in out["result"]["content"][0]["text"]
    out = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read_url", "arguments": {"url": base + "/private/2"}}}, b)
    assert out["result"]["isError"] and "robots.txt" in out["result"]["content"][0]["text"]
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, b) is None
    json.dumps(out)


def test_bot_challenge_is_refused_not_evaded(site):
    base, log = site
    p = Browser(interval=0.0, chrome="auto").fetch(base + "/challenge")
    assert not p.ok and p.via == "refused" and "challenge" in p.refused
    assert sum(r["path"] == "/challenge" for r in log) == 1      # asked once, no retries, no Chrome
    p = Browser(interval=0.0, chrome="auto").fetch(base + "/challenge200")
    assert not p.ok and p.via == "refused" and p.status == 200        # a 200 interstitial is still a challenge
    assert sum(r["path"] == "/challenge200" for r in log) == 1
