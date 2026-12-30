#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Draw what the agent saw and chose on top of a recorded run.

  clip.py OUT FIRST LAST clip.mp4     real-speed clip of game frames FIRST..LAST (needs ffmpeg)
  clip.py OUT FRAME FRAME shot.png    one picture
"""

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

K, W, H, PANEL = 2, 992, 768, 236
INK = {"blue": "#58b8ff", "green": "#35f03a", "yellow": "#ffe92e", "orange": "#ff9a2e", "red": "#ff4040",
       "grenade": "#ff5cf0", "thrown": "#ff5cf0", "close": "#ff5cf0", "boss": "#ffffff"}

NO_RING = ("grenade", "thrown", "close", "boss")


def load(out: Path, frame: int) -> Image.Image:
    return Image.open(out / f"frames/{frame:06d}.jpg").convert("RGB").resize((W, H), Image.LANCZOS)


def draw(out: Path, d: dict, before: dict, ans, shots, kills: int, speed: float) -> Image.Image:
    im = Image.new("RGB", (W, H + PANEL), "#101216")
    game = load(out, d["frame"])
    if d["flash"]:              # the game fills the screen with white on a shot: soften it, it strobes in a clip
        game = Image.blend(load(out, before["frame"]), game, 0.25)
        d = dict(d, lives=before["lives"], ammo=before["ammo"])
    im.paste(game)
    g = ImageDraw.Draw(im)
    for i, x, y, r, colour in d["rings"]:
        on = i == d["target"]
        tx, ty = min(max(x * K, 40), W - 40), min(max(y * K, 30), H - 30)
        g.rectangle((tx - 26, ty - 17, tx + 26, ty + 17), fill="black", outline=INK[colour], width=4 if on else 2)
        g.text((tx, ty), str(i), fill=INK[colour], font_size=26, anchor="mm")
    for s in shots:
        x, y = s["x"] * K, s["y"] * K
        g.ellipse((x - 26, y - 26, x + 26, y + 26), outline="white", width=5)
        g.line((x - 40, y, x + 40, y), fill="white", width=3)
        g.line((x, y - 40, x, y + 40), fill="white", width=3)
    y0 = H + 12
    g.text((16, y0), "CODE READS THE SCREEN", fill="#8b93a1", font_size=18)
    rows = [f"target {i}: {c if c in NO_RING else c + ' ring'} at x={x} y={y}" for i, x, y, r, c in d["rings"]][:3] or ["no target on screen"]
    for n, (row, col) in enumerate(zip(rows, [INK[r[4]] for r in d["rings"]] or ["#8b93a1"])):
        g.text((16, y0 + 30 + n * 28), row, fill=col, font_size=21)
    g.text((16, y0 + 124), f"lives {d['lives']}   rounds {d['ammo']}   kills {kills}", fill="white", font_size=24)
    g.text((16, y0 + 164), f"game speed {speed:.0f} fps, never paused   frame {d['frame']}", fill="#8b93a1", font_size=18)
    x0 = 520
    g.text((x0, y0), "MODEL CHOOSES", fill="#8b93a1", font_size=18)
    if ans and d["rings"]:
        g.text((W - 16, y0), f"answered in {ans['ms']} ms", fill="white", font_size=18, anchor="ra")
        for n, (k, p) in enumerate(sorted(ans["probs"].items(), key=lambda kv: -kv[1])[:4]):
            y = y0 + 32 + n * 36
            name = "hold fire" if k == "hold" else f"shoot {k[1:]}"
            g.text((x0, y), name, fill="white", font_size=22)
            g.rectangle((x0 + 120, y + 2, x0 + 380, y + 24), fill="#262a33")
            g.rectangle((x0 + 120, y + 2, x0 + 120 + 260 * p, y + 24), fill="#ff9a2e" if k == "hold" else "#35c0f0")
            g.text((W - 16, y), f"{p * 100:.0f}%", fill="white", font_size=22, anchor="ra")
    else:
        g.text((x0, y0 + 32), "waiting for the answer" if len(d["rings"]) > 1 else
               "only one target: code fires, model not asked" if d["rings"] else "nothing to ask", fill="#8b93a1", font_size=22)
    return im


def main() -> None:
    out, first, last, dest = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    log = [json.loads(l) for l in open(out / "log.jsonl")]
    shown, ans, shots, kills, before = [], None, [], 0, None
    for d in log:
        if d["kind"] == "answer" and d["probs"]:
            ans = d
        elif d["kind"] == "shot":
            shots.append(d)
        elif d["kind"] == "kill":
            kills += 1
        elif d["kind"] == "frame" and not d["flash"]:
            before = d
        if d["kind"] == "frame" and first <= d["frame"] <= last:
            ids = {f"t{r[0]}" for r in d["rings"]}
            fits = ans if ans and ids & set(ans["probs"]) else None     # an old answer is not about these rings
            shown.append((d, before or d, fits, [s for s in shots if 0 <= d["frame"] - s["frame"] <= 10], kills))
    span = shown[-1][0]["t"] - shown[0][0]["t"]
    rate = (len(shown) - 1) / span if span else 1                      # the speed it really ran at
    speed = (shown[-1][0]["frame"] - shown[0][0]["frame"]) / span if span else shown[0][0]["speed"] * 0.575
    if dest.endswith(".png"):
        draw(out, *shown[0], speed).save(dest)
        return
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H + PANEL}", "-r", f"{rate:.3f}", "-i", "-", "-c:v", "libx264", "-crf", "21",
                           "-pix_fmt", "yuv420p", "-movflags", "+faststart", dest], stdin=subprocess.PIPE)
    for s in shown:
        ff.stdin.write(draw(out, *s, speed).tobytes())
    ff.stdin.close()
    if ff.wait():
        sys.exit("ffmpeg failed")
    print(f"{dest}: {len(shown)} frames, {span:.2f} s, game at {speed:.1f} fps")


if __name__ == "__main__":
    main()
