"""Figures for the README, from results/local.json, polite.json and pypi.json."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES, FIG = ROOT / "results", ROOT / "figures"
FIG.mkdir(exist_ok=True)
PAPER, INK, SOFT, RULE = "#f6f1e7", "#1c2640", "#737786", "#e3d9c6"
TEAL, TOMATO, MUSTARD, PLUM = "#0f8b8d", "#e4572e", "#f2a541", "#6b3fa0"
MODE = {"never": ("HTTP only", TEAL), "always": ("always Chrome", TOMATO), "auto": ("auto (this reader)", PLUM)}
KINDS = ["static", "hybrid", "short", "spa", "nojs"]
KLAB = {"static": "static article", "hybrid": "article + hydration JS", "short": "short page", "spa": "SPA (empty root)",
        "nojs": "JS-injected + <noscript>"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "text.color": INK, "axes.labelcolor": INK,
                     "xtick.color": SOFT, "ytick.color": SOFT, "axes.edgecolor": RULE})


def style(fig, axes):
    fig.patch.set_facecolor(PAPER)
    for a in np.atleast_1d(axes).ravel():
        a.set_facecolor(PAPER)
        a.grid(True, color=RULE, lw=0.8)
        a.set_axisbelow(True)
        for s in ("top", "right"):
            a.spines[s].set_visible(False)


def head(fig, t, sub):
    fig.text(0.012, 0.99, t, fontsize=16, weight="bold", va="top")
    fig.text(0.012, 0.925, sub, fontsize=11, color=SOFT, va="top")


def save(fig, name):
    fig.savefig(FIG / f"{name}.png", dpi=150, facecolor=PAPER, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)


def f_modes():
    L = json.loads((RES / "local.json").read_text())
    pages = L["pages"]
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(16, 5), gridspec_kw={"width_ratios": [1.25, 1.25, 0.8]})
    style(fig, (a1, a2, a3))
    y = np.arange(len(KINDS))
    for j, m in enumerate(MODE):
        lab, col = MODE[m]
        rec = [100 * np.mean([p["recall"] for p in pages if p["mode"] == m and p["kind"] == k]) for k in KINDS]
        a1.barh(y + (j - 1) * 0.26, rec, height=0.24, color=col, label=lab)
        rng = np.random.default_rng(j)
        for i, k in enumerate(KINDS):
            s = [p["seconds"] * 1000 for p in pages if p["mode"] == m and p["kind"] == k]
            a2.scatter(s, i + (j - 1) * 0.26 + rng.uniform(-0.07, 0.07, len(s)), s=26, color=col, alpha=0.85, lw=0)
    a1.set_yticks(y, [KLAB[k] for k in KINDS]); a1.invert_yaxis(); a1.set_xlim(0, 105)
    a1.set_xlabel("article words recovered (%)")
    a1.legend(frameon=False, fontsize=9.5, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3)
    a2.set_xscale("log"); a2.set_yticks(y, ["" for _ in KINDS]); a2.invert_yaxis()
    a2.set_xlabel("time per page (ms, log scale)")
    S = L["summary"]
    tot = [S[m]["seconds_total"] for m in MODE]
    mem = [S[m]["peak_mb_max"] for m in MODE]
    a3.bar(range(3), tot, color=[MODE[m][1] for m in MODE], width=0.6)
    for i, (t, mb) in enumerate(zip(tot, mem)):
        a3.text(i, t, f"{t:.1f} s\n" + (f"{mb:.0f} MB browser" if mb else "no browser"), ha="center", va="bottom", fontsize=9.5)
    a3.set_xticks(range(3), ["HTTP\nonly", "always\nChrome", "auto"])
    a3.set_ylabel(f"total time for {S['auto']['pages']} pages (s)")
    a3.set_ylim(0, max(tot) * 1.3)
    head(fig, "Plain HTTP first, Chrome only when the page is empty without it",
         f"Local test site, {S['auto']['pages']} pages with known text. Auto sent {S['auto']['chrome_pages']} pages to Chrome "
         f"(detector: {L['detector']['tp']} right, {L['detector']['fp']} unnecessary, {L['detector']['fn']} missed).")
    fig.subplots_adjust(top=0.76, wspace=0.12)
    save(fig, "read-modes")


def f_pypi():
    P = json.loads((RES / "pypi.json").read_text())
    rows = [r for r in P["rows"] if "/project/" in r["url"]]
    rows.sort(key=lambda r: r["seconds"])
    fig, ax = plt.subplots(figsize=(12, 6.4))
    style(fig, ax)
    names = [r["url"].rstrip("/").split("/")[-1] for r in rows]
    s = [r["seconds"] for r in rows]
    for i, r in enumerate(rows):
        ax.plot([0, r["seconds"]], [i, i], color=RULE, lw=2.2)
    sc = ax.scatter(s, range(len(rows)), c=[np.log10(max(r["words"], 1)) for r in rows], cmap="viridis", s=90, zorder=3,
                    edgecolor=INK, lw=0.6)
    for i, r in enumerate(rows):
        ax.text(r["seconds"] + 0.03, i, f"{r['words']:,} words · {r['bytes'] / 1e6:.2f} MB", va="center", fontsize=8.8, color=SOFT)
    ax.set_yticks(range(len(rows)), names)
    ax.set_xlim(0, max(s) * 1.45)
    ax.set_xlabel("seconds per page (one request per second to pypi.org)")
    cb = fig.colorbar(sc, ax=ax, pad=0.01)
    cb.set_label("log10 words of text")
    other = [r for r in P["rows"] if "/project/" not in r["url"]]
    note = "  ·  ".join(f"{r['url'].split('//')[1][:34]}: {'refused by robots.txt' if 'robots' in (r.get('refused') or '') else 'bot challenge, stopped'}"
                        for r in other)
    head(fig, f"20 real pages on pypi.org, all plain HTTP, {P['pypi_requests']} requests in total",
         f"Smallest gap between two requests to the host: {P['min_gap_s']:.2f} s. Not fetched: " + str(len(other)) + " URLs (below).")
    fig.text(0.012, 0.01, note, fontsize=8.6, color=TOMATO)
    fig.subplots_adjust(top=0.85, bottom=0.12)
    save(fig, "pypi")


def f_gaps():
    D = json.loads((RES / "polite.json").read_text())
    P = json.loads((RES / "pypi.json").read_text())
    fig, ax = plt.subplots(figsize=(11, 4.6))
    style(fig, ax)

    def ecdf(ts, col, lab):
        g = np.sort(np.diff(np.sort(ts)))
        g = np.maximum(g, 1e-4)
        ax.step(g, np.arange(1, len(g) + 1) / len(g) * 100, where="post", color=col, lw=2.8, label=lab)

    ecdf([t for t, p in D["naive"]["timeline"]], TOMATO, f"naive fetcher, local site ({D['naive']['requests']} requests)")
    ecdf([t for t, p in D["polite"]["timeline"]], PLUM, f"this reader, local site (Crawl-delay 0.5 s, {D['polite']['requests']} requests)")
    ecdf([r["t"] for r in P["log"] if r["host"] == "pypi.org"], TEAL, f"this reader, pypi.org (interval 1 s, {P['pypi_requests']} requests)")
    for x, lab, yy in ((0.5, "Crawl-delay 0.5 s", 30), (1.0, "1 s", 15)):
        ax.axvline(x, color=SOFT, lw=1, ls=":")
        ax.text(x * 0.93, yy, lab, color=SOFT, fontsize=9, ha="right")
    ax.set_xscale("log"); ax.set_xlim(1e-4, 3)
    ax.set_xlabel("gap between two consecutive requests to the same host (s, log scale)")
    ax.set_ylabel("share of gaps at or below (%)")
    ax.legend(frameon=False, fontsize=9.5, loc="center left", bbox_to_anchor=(0.3, 0.55))
    head(fig, "How a server experiences the two", "Cumulative distribution of the gaps between requests (server log, 1 ms resolution; "
         "gaps under 0.1 ms drawn at 0.1 ms). The naive fetcher's are about a thousand times shorter.")
    fig.subplots_adjust(top=0.8)
    save(fig, "gaps")


if __name__ == "__main__":
    if (RES / "local.json").exists():
        f_modes()
    f_pypi(); f_gaps()
