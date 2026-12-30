#!/usr/bin/env python3
"""Numbers for one run: report.py OUT"""
import json
import statistics as st
import sys
from pathlib import Path

from hits import hits

rows = [json.loads(l) for l in open(Path(sys.argv[1]) / "log.jsonl")]
by = lambda k: [r for r in rows if r["kind"] == k]
fr, ans, shots, gone = by("frame"), by("answer"), by("shot"), by("gone")
secs = fr[-1]["t"] - fr[0]["t"]
print(f"{len(fr)} frames seen, game frames {fr[0]['frame']}-{fr[-1]['frame']} in {secs:.1f} s = "
      f"{(fr[-1]['frame'] - fr[0]['frame']) / secs:.1f} fps; vision+logic {st.median(r['ms'] for r in fr)} ms median")
ok = sorted(r["ms"] for r in ans if r["status"] == 200)
if ok:
    print(f"{len(ok)} answers, {len(ans) - len(ok)} failed; ms p50 {ok[len(ok) // 2]} p95 {ok[int(len(ok) * .95)]} max {ok[-1]}")
    print("errors:", {(r["status"], (r["error"] or "")[:90]) for r in ans if r["status"] != 200} or "none")
kills = by("kill")
print(f"{len(shots)} shots, {len(kills)} confirmed kills, {len(by('reload'))} reloads")
if kills and shots[0].get("colour"):
    g = sorted(k["after"] / 57.5 for k in kills)
    print(f"green ring to killing shot: median {g[len(g) // 2]:.2f} s, worst {g[-1]:.2f} s")
    print("ring colour when shot:", {c: sum(x["colour"] == c for x in shots) for c in ("green", "yellow", "orange", "red")})
first = [s for s in shots if s.get("colour") in ("green", "yellow", "orange", "red")]
if first:
    print(f"gunmen: {len(first)} shots for {len(kills)} kills = {len(kills) / len(first):.0%}; picked by",
          {b: sum(s.get("by") == b for s in shots) for b in {s.get("by") for s in shots}})
lost = hits(fr)
conts = [r["frame"] for r in by("continue")]
bar = [r["frame"] for r in fr if r.get("boss") is not None]


def hearts(until):
    """Hearts lost up to a frame: four for every coin, plus what is missing on screen."""
    now = [r["lives"] for r in fr if until - 120 < r["frame"] <= until and r["lives"]]
    return 4 * sum(f <= until for f in conts) + 4 - (max(set(now), key=now.count) if now else 0)


print("hearts seen going, at", [f for f, *_ in lost])
print(f"{len(conts)} continues, at", conts)
if bar:
    print(f"boss: fight from {bar[0]} to {bar[-1]}, bar at the end {[r['boss'] for r in fr if r['frame'] == bar[-1]][0]:.2f};",
          "BEATEN" if fr[-1]["frame"] > bar[-1] + 1500 else "not beaten",
          f"; hearts lost before him {hearts(bar[0] + 60)}, continues {sum(f < bar[0] for f in conts)}")
