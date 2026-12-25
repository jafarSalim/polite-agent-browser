"""assets/wire.gif: what a server sees from a naive fetcher and from this reader, replayed from
results/polite.json (python3 experiments/run_bench.py polite). Times, paths and statuses are the
recorded ones."""
from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path

import cairocffi as cairo

ROOT = Path(__file__).resolve().parents[1]
W, H = 1000, 560
PAPER, INK, SOFT, RULE = (0.965, 0.945, 0.906), (0.11, 0.15, 0.25), (0.45, 0.47, 0.53), (0.86, 0.82, 0.75)
TEAL, TOMATO, MUSTARD, PLUM = (0.06, 0.545, 0.553), (0.894, 0.341, 0.18), (0.949, 0.647, 0.255), (0.45, 0.25, 0.55)


def txt(cr, x, y, s, size, color, bold=False, align="left"):
    cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    xb, _, w, *_ = cr.text_extents(s)
    cr.set_source_rgb(*color)
    cr.move_to(x - {"left": 0, "center": w / 2 + xb, "right": w + xb}[align], y)
    cr.show_text(s)


def stamp(cr, x, y, color, kind):
    cr.new_path()
    cr.set_source_rgb(*color)
    if kind == "x":
        cr.set_line_width(3)
        cr.move_to(x - 7, y - 7); cr.line_to(x + 7, y + 7); cr.move_to(x + 7, y - 7); cr.line_to(x - 7, y + 7); cr.stroke()
    else:
        cr.rectangle(x - 9, y - 6, 18, 12); cr.fill()
        cr.set_source_rgb(*PAPER); cr.set_line_width(1.4)
        cr.move_to(x - 9, y - 6); cr.line_to(x, y + 1); cr.line_to(x + 9, y - 6); cr.stroke()


def main():
    d = json.loads((ROOT / "results" / "polite.json").read_text())
    naive = list(zip(d["naive"]["urls"], d["naive"]["statuses"]))
    wire = d["polite"]["wire"]
    tmax = 12.0
    x0, x1 = 170, 960
    sx = lambda t: x0 + t / tmax * (x1 - x0)
    frames, hold = 260, 90
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    tmp = Path(tempfile.mkdtemp())
    for f in range(frames + hold):
        now = min(f / frames, 1) * tmax
        cr = cairo.Context(surf)
        cr.set_source_rgb(*PAPER); cr.paint()
        txt(cr, 30, 44, "what the server sees", 25, INK, True)
        txt(cr, 30, 70, "the same 16 URLs on a local test site (4 disallowed by robots.txt, 6 behind a 1-request-per-second limit)", 12.5, SOFT)
        cr.set_source_rgb(*RULE); cr.set_line_width(1)
        for s in range(0, 13):
            cr.move_to(sx(s), 100); cr.line_to(sx(s), 470); cr.stroke()
            txt(cr, sx(s), 488, f"{s}s", 11, SOFT, align="center")
        cr.set_source_rgb(*PLUM); cr.set_line_width(2); cr.move_to(sx(now), 96); cr.line_to(sx(now), 474); cr.stroke()
        # naive lane: everything within 21 ms, drawn as a pile at t = 0
        y = 170
        txt(cr, 30, y - 6, "naive fetcher", 15, INK, True)
        txt(cr, 30, y + 14, "urllib, no robots.txt", 11, SOFT)
        shown = naive if now > 0.05 else naive[: int(len(naive) * now / 0.05)]
        cr.new_path(); cr.set_source_rgb(*PAPER); cr.rectangle(x0 + 2, y - 44, 196, 70); cr.fill()
        cr.set_source_rgb(*PLUM); cr.set_line_width(1.2); cr.set_dash([4, 3]); cr.rectangle(x0 + 2, y - 44, 196, 70); cr.stroke(); cr.set_dash([])
        txt(cr, x0 + 6, y + 40, f"the first {d['naive']['seconds'] * 1000:.0f} ms, zoomed in", 10.5, PLUM)
        for i, (u, st) in enumerate(shown):
            xx, yy = x0 + 14 + (i % 8) * 22, y - 22 + (i // 8) * 22
            if u.startswith("/private/"):
                stamp(cr, xx, yy, TOMATO, "x")
            else:
                stamp(cr, xx, yy, TEAL if st == 200 else TOMATO, "env")
        if now > 0.05:
            txt(cr, x0 + 215, y - 14, f"{len(naive)} requests in {d['naive']['seconds'] * 1000:.0f} ms, back to back", 13, INK, True)
            txt(cr, x0 + 215, y + 4, f"{d['naive']['disallowed_hits']} disallowed pages fetched · {d['naive']['server_said_429']} × 429 Too Many Requests", 12, TOMATO)
        # polite lane
        y = 340
        txt(cr, 30, y - 6, "this reader", 15, INK, True)
        txt(cr, 30, y + 14, "robots.txt first, paced", 11, SOFT)
        cr.set_source_rgb(*RULE); cr.set_line_width(3); cr.move_to(x0, y); cr.line_to(x1, y); cr.stroke()
        for (t, u, st) in wire:
            if t > now:
                break
            col = MUSTARD if u == "/robots.txt" else (TEAL if st == 200 else TOMATO)
            stamp(cr, sx(t), y - (26 if u.startswith("/burst/") else 0) * 0, col, "env")
            if u == "/robots.txt":
                txt(cr, sx(t) + 4, y + 26, "robots.txt", 10.5, MUSTARD, True)
            if st == 429:
                txt(cr, sx(t), y - 16, "429 · Retry-After 1 s", 10.5, TOMATO, True, "center")
                txt(cr, sx(t), y + 26, "waits, then keeps a 1.1 s pace", 10.5, TOMATO, align="center")
        if now > 2.9:
            for i in range(4):
                stamp(cr, x0 + 14 + i * 22, y + 70, SOFT, "x")
            txt(cr, x0 + 110, y + 75, "4 disallowed pages: never requested", 12, SOFT)
        if f >= frames:
            p = d["polite"]
            txt(cr, 30, 532, f"this reader: {p['requests']} requests · {p['pages_read']} pages read · 0 disallowed · "
                             f"{p['server_said_429']} × 429, then never again · {p['seconds']:.1f} s", 13.5, TEAL, True)
        surf.write_to_png(str(tmp / f"{f:04d}.png"))
    out = ROOT / "assets" / "wire.gif"
    out.parent.mkdir(exist_ok=True)
    pal = tmp / "pal.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "25", "-i", str(tmp / "%04d.png"), "-vf", "palettegen=max_colors=64", str(pal)], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "25", "-i", str(tmp / "%04d.png"), "-i", str(pal),
                    "-lavfi", "paletteuse=dither=none", str(out)], check=True)
    print(out, round(out.stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
