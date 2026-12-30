#!/usr/bin/env python3
"""Why did we lose each life? hits.py OUT

For every lost heart: which rings were up just before, how long, what the model said, what we fired.
"""
import json
import sys
from pathlib import Path

FPS = 57.5
rows = [json.loads(l) for l in open(Path(sys.argv[1]) / "log.jsonl")]
frames = [r for r in rows if r["kind"] == "frame"]
answers = [r for r in rows if r["kind"] == "answer" and r["probs"]]
shots = [r for r in rows if r["kind"] == "shot"]
reloads = [r["frame"] for r in rows if r["kind"] == "reload"]
conts = [r["frame"] for r in rows if r["kind"] == "continue"]


def hits(frames=frames):
    """Frames at which a heart went, as (frame, lives before, lives after). The hearts pulse, and a red or dark
    background can hide them for a moment, so a reading counts only after 20 equal ones."""
    good, run, out = None, [], []
    start = None
    for r in frames:
        if r["flash"]:
            start = start or r["frame"]
            continue
        run = (run + [r["lives"]])[-20:]
        if len(run) == 20 and len(set(run)) == 1:
            # A black screen also reads as "none left", so the last heart is told by the "continue" that follows it.
            if good is not None and run[0] == good - 1 and run[0] > 0:
                out.append((start or r["frame"], good, run[0]))
            good, start = run[0], None
    return out


if __name__ == "__main__":
    for at, before, after in hits():
        up = {}
        for r in frames:
            if at - 170 <= r["frame"] <= at:
                for i, x, y, rad, col in r["rings"]:
                    t = up.setdefault(i, {"first": r["frame"], "col": []})
                    t.update(last=r["frame"], x=x, y=y, r=rad)
                    if t["col"][-1:] != [col]:
                        t["col"].append(col)
        near = {i: t for i, t in up.items() if t["last"] >= at - 12}
        print(f"\nframe {at}: {before} -> {after} lives; reloads just before: {[f for f in reloads if at - 60 < f <= at]}")
        if not near:
            print("  no ring in the last 0.2 s; earlier:", {i: (t["first"] - at, t["last"] - at, t["col"]) for i, t in up.items()})
        for i, t in near.items():
            said = [(a["frame"] - at, round(a["probs"].get(f"t{i}", 0), 2)) for a in answers if f"t{i}" in a["probs"] and a["frame"] <= at]
            fired = [(s["frame"] - at, s["x"], s["y"]) for s in shots if s["id"] == i and s["frame"] <= at]
            print(f"  ring {i} up {(at - t['first']) / FPS:.2f} s, {'>'.join(t['col'])}, last at {t['x']},{t['y']} r{t['r']}")
            print(f"     model said shoot (frame, p): {said[-6:]}\n     shots: {fired[-6:]}")
    print("\ncontinues at", conts)
