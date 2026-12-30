#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow", "numpy", "scipy"]
# ///
"""Play Virtua Cop 2 live: MAME -> vision.py -> Decisions API -> light gun.

The game runs at normal speed and never waits. Requests overlap, the newest
answer counts, and the shot goes to where the chosen target is *now*.

  play.py OUT [--brain model|urgent|random] [--stop FRAME] [--continues N]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import decide
import vision

ROOT = Path(__file__).resolve().parent.parent
LIB = Path(os.environ.get("VC2_LIB", Path.home() / "Games/mame-local/root/usr/lib"))
MAME = Path(os.environ.get("VC2_MAME", LIB / "mame/mame"))
# The ring is centred on the whole man, and men crouch behind cover, so the first shot goes high.
# After a miss, aim here next, in ring radii from the centre.
SWEEP = ((0, -0.3), (0, 0), (-0.22, -0.37), (0.22, -0.37), (-0.3, 0), (0.3, 0), (0, 0.3))
SAFE = (28, 466, 22, 350)   # left, right, top, bottom: a shot outside this counts as off-screen, so it reloads
NO_RING = {"grenade": "grenade in the air", "close": "man with an axe right in front of us", "thrown": "heavy object the boss threw at us",
           "boss": "the boss himself, up on the gallery"}
PATIENCE = 40         # game frames to wait for an answer before the most urgent target is shot without one
SETTLE = 16           # game frames a ring needs to slide onto its man; shots before that mostly miss
ASK_EVERY = 0.15      # seconds between overlapping requests
IN_FLIGHT = 4
LEAD = 6              # game frames from seeing a target to the shot landing
SHOT_GAP = 14         # game frames between two shots at the same target


def gun(x: float, y: float) -> tuple[int, int]:
    return round(137 + x / 496 * 493), round(36 + y / 384 * 389)


class Tracks:
    """Gives every ring a number that stays with it from frame to frame."""

    def __init__(self):
        self.live: dict[int, dict] = {}
        self.next = 1

    def update(self, rings, frame, others=()):
        free = {k: t for k, t in self.live.items() if t["colour"] not in NO_RING}
        for g in rings:
            best = min(free, key=lambda k: np.hypot(free[k]["x"] - g.x, free[k]["y"] - g.y), default=None)
            # A blue or green ring is still sliding into place, so it may jump further between frames.
            reach = 90 if best is not None and free[best]["colour"] in ("blue", "green") else 45
            t = None
            if best is not None and np.hypot(free[best]["x"] - g.x, free[best]["y"] - g.y) < reach:
                t = free.pop(best)
                if t["down"] and g.colour != "blue":
                    del self.live[best]      # the next gunman, standing where the last one fell
                    t = None
            if t is None:
                t = self.live[self.next] = {"id": self.next, "born": frame, "shot": -999, "shots": 0, "down": False,
                                                 "vx": 0.0, "vy": 0.0}
                self.next += 1
            if t["shots"] and g.colour == "blue":
                t["down"] = True             # the game turns the ring blue on a hit
            if "seen" in t:
                n = max(frame - t["seen"], 1)
                for v, new, old in (("vx", g.x, t["x"]), ("vy", g.y, t["y"])):
                    t[v] = 0.5 * t[v] + 0.5 * max(-20, min(20, (new - old) / n))    # quick: the camera swings
            t.update(x=g.x, y=g.y, r=g.r, colour=g.colour, seen=frame)
        for x, y, r, kind in others:
            t = min((t for t in self.live.values() if t["colour"] in NO_RING and t["seen"] != frame
                     and (t["colour"] == "close") == (kind == "close")),
                    key=lambda t: np.hypot(t["x"] - x, t["y"] - y), default=None)
            if t is None or np.hypot(t["x"] - x, t["y"] - y) > 60:
                t = self.live[self.next] = {"id": self.next, "born": frame, "shot": -999, "shots": 0, "down": False,
                                            "vx": 0.0, "vy": 0.0}
                self.next += 1
            else:
                n = max(frame - t["seen"], 1)
                for v, new, old in (("vx", x, t["x"]), ("vy", y, t["y"])):
                    t[v] = 0.6 * t[v] + 0.4 * max(-8, min(8, (new - old) / n))
            t["slow"] = 0.9 * t.get("slow", r) + 0.1 * r
            t.update(x=x, y=y, r=r, colour=kind, seen=frame)
        gone = [t for t in self.live.values() if frame - t["seen"] > 6]
        for t in gone:
            del self.live[t["id"]]
        return gone


def picture(img: Image.Image, tracks) -> bytes:
    # Half size: a smaller upload. The answer takes about 0.5 s at any size.
    img = img.resize((img.width // 2, img.height // 2))
    d = ImageDraw.Draw(img)
    for t in tracks:
        x = min(max((t["x"] + t["r"] * 0.7) / 2, 2), img.width - 20)
        y = min(max((t["y"] - t["r"] * 0.7) / 2, 2), img.height - 18)
        d.rectangle((x - 2, y - 2, x + 18, y + 15), fill="black", outline="white")
        d.text((x + 3, y), str(t["id"]), fill="white", font_size=13)
    b = io.BytesIO()
    img.save(b, "JPEG", quality=80)
    return b.getvalue()


def aim(t) -> tuple[float, float] | None:
    """Where to shoot at target t, or None while the only place to hit it is off the edge."""
    dx, dy = SWEEP[t["shots"] % len(SWEEP)] if t["colour"] not in NO_RING else (0, 0)
    x, y = t["x"] + dx * t["r"] + LEAD * t["vx"], t["y"] + dy * t["r"] + LEAD * t["vy"]
    sx, sy = min(max(x, SAFE[0]), SAFE[1]), min(max(y, SAFE[2]), SAFE[3])
    return (sx, sy) if np.hypot(sx - x, sy - y) <= 0.35 * t["r"] else None


def urgency(t) -> tuple[int, float]:
    """Sorts targets without the model: whatever is flying at us, then ring colour, then size."""
    if t["colour"] == "thrown" and t["r"] >= 28 and t["r"] > 1.15 * t["slow"]:
        return 9, t["r"]                      # it grows, so it is coming at us
    if t["colour"] == "close":
        return 8, t["r"]                      # he strikes within a second
    return ("thrown", "boss", "blue", "green", "yellow", "orange", "red", "grenade").index(t["colour"]), t["r"]


def ghost(t) -> bool:
    """Smoke or debris: hangs still, does not grow, and three shots did nothing. Or a close man who is falling by now."""
    if t["colour"] == "close":
        return t["shots"] >= 3
    return (t["colour"] in ("boss", "thrown") and t["shots"] >= 3 and np.hypot(t["vx"], t["vy"]) < 0.3
            and t["r"] <= 1.15 * t["slow"])


def question(tracks, frame, scene, tags=True) -> tuple[str, dict]:
    what = {t["id"]: NO_RING.get(t["colour"], f"{t['colour']} ring") for t in tracks}
    lines = [f"target {t['id']}: {what[t['id']]}, at x={t['x']:.0f} y={t['y']:.0f}, "
             f"radius {t['r']:.0f}{', growing fast' if urgency(t)[0] == 9 else ''}, visible for {(frame - t['born']) / 57.5:.1f} s" for t in tracks]
    boss = any(t["colour"] in ("boss", "thrown") for t in tracks)
    text = ("Virtua Cop 2, a light-gun shooter. We are the police. Every gunman about to shoot us has a "
            "coloured ring: blue = being locked on right now, green = just appeared, yellow = aiming, orange or red = about to fire. "
            "A grenade in the air has no ring and hits us within a second. So does a man with an axe right in front of us. "
            + ("The end boss has no ring either. He throws heavy objects; one that grows fast is about to hit us, "
               "so shoot it first, and shoot the boss whenever nothing is close. " if boss else "")
            + ("Numbered black tags mark the rings. People without a ring are civilians or partners.\n" if tags else
               "The screen is 496 wide and 384 high; every ring is listed below.\n") +
            f"Lives left: {scene.lives}.\n" + "\n".join(lines))
    crit = {f"t{t['id']}": f"Shoot target {t['id']} ({what[t['id']]})" for t in tracks}
    if tags:        # only a picture can show a civilian, so with text alone "hold" would just cost time
        crit["hold"] = "Do not fire: a civilian stands in front of every target, or no target is a gunman"
    return text, {"target": {"type": "choice", "criteria": crit,
                             "instructions": "Which target should be shot first to avoid being hit?"}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--brain", choices=("model", "urgent", "random"), default="model")
    ap.add_argument("--see", choices=("text", "picture"), default="text", help="what the model gets")
    ap.add_argument("--model", default=decide.FLASH)
    ap.add_argument("--stop", type=int, default=5000)
    ap.add_argument("--continues", type=int, default=0, help="after game over, insert a coin and play on, N times")
    ap.add_argument("--every", type=int, default=2, help="send every Nth game frame")
    ap.add_argument("--replay", nargs=2, metavar=("RUN", "FRAME"), help="repeat an old run's inputs up to FRAME, then play")
    a = ap.parse_args()
    out = a.out.resolve()
    (out / "frames").mkdir(parents=True, exist_ok=True)
    (out / "mame").mkdir(exist_ok=True)
    ipc = Path(tempfile.mkdtemp(prefix="vc2-", dir="/dev/shm"))
    env = dict(os.environ, VC2_IPC=str(ipc), VC2_EVERY=str(a.every), VC2_STOP_AT=str(a.stop), LD_LIBRARY_PATH=str(LIB))
    if a.replay:
        env.update(VC2_REPLAY=str(Path(a.replay[0]).resolve() / "input.log"), VC2_REPLAY_TO=a.replay[1])
    env.pop("OPENROUTER_API_KEY", None)
    game = subprocess.Popen(
        [MAME, "vcop2", "-rompath", ROOT / "roms", "-video", "none", "-sound", "none", "-skip_gameinfo",
         "-nvram_directory", out / "mame/nv", "-cfg_directory", out / "mame/cfg",
         "-autoboot_script", ROOT / "agent/bridge.lua"],
        cwd=out / "mame", env=env, stdout=open(out / "mame.log", "w"), stderr=subprocess.STDOUT)
    pool, disk = ThreadPoolExecutor(IN_FLIGHT), ThreadPoolExecutor(1)
    log = open(out / "log.jsonl", "w")
    tracks, grenades, close, boss, pending = Tracks(), vision.Grenades(), vision.Close(), vision.Boss(), []
    probs, probs_t, backoff = {}, 0.0, 0.0     # newest answer, and when its question was asked
    seq = busy = acted = 0
    drums: list[int] = []
    ammo, reload_at, last_ask, seen_frame = 6, -999, 0.0, None
    known: set[int] = set()
    continues = 0

    def write(kind, **kw):
        log.write(json.dumps({"kind": kind, "t": round(time.monotonic(), 4), "frame": frame, **kw}) + "\n")

    def command(x, y, shots, reload):
        nonlocal seq, busy
        seq += 1
        (ipc / "cmd.tmp").write_text(f"{seq} {x} {y} {shots} {reload}")
        os.replace(ipc / "cmd.tmp", ipc / "cmd")
        busy = frame + 7 * (shots + reload) + 2

    def job(asked, at_frame, text, jpeg, q):
        return asked, at_frame, decide.ask(a.model, text, jpeg, q)

    try:
        while game.poll() is None:
            try:
                head, _, px = (ipc / "frame").read_bytes().partition(b"\n")
            except FileNotFoundError:
                time.sleep(0.01)
                continue
            frame, w, h, speed = int(head.split()[0]), *map(int, head.split()[1:3]), float(head.split()[3])
            if frame == seen_frame:
                time.sleep(0.001)
                continue
            seen_frame = frame
            t0 = time.monotonic()
            img = Image.frombuffer("RGB", (w, h), px, "raw", "BGRX")
            scene = vision.read(np.asarray(img))
            others, health = [], boss.health(np.asarray(img))
            if scene.drum and not scene.flash:
                others = (grenades if health is None else boss).update(np.asarray(img), frame) if health != 0 else []
                if health is None:
                    others = others + close.update(np.asarray(img), frame, scene.rings)
            disk.submit(img.save, out / f"frames/{frame:06d}.jpg", quality=92)
            gone = [] if scene.flash else tracks.update(scene.rings, frame, others)
            for t in gone:
                write("gone", id=t["id"], shots=t["shots"], age=t["seen"] - t["born"])
            if scene.drum:                # trust the drum on screen over our own count
                drums = (drums + [scene.ammo])[-3:]
                if frame - acted > 16 and len(set(drums)) == 1:
                    ammo = scene.ammo
            live = [t for t in tracks.live.values() if t["seen"] == frame and not t["down"] and not ghost(t)]
            for t in tracks.live.values():
                if t["down"] and not t.get("told"):
                    t["told"] = True
                    write("kill", id=t["id"], shots=t["shots"], after=t["shot"] - t.get("green", t["born"]))
                if t["colour"] != "blue":
                    t.setdefault("green", frame)
            ready = [t for t in live if frame - t["shot"] >= SHOT_GAP and aim(t) and
                     (t["colour"] in NO_RING or t["colour"] != "blue" and frame - t["born"] >= SETTLE)]
            now = time.monotonic()

            for f in [f for f in pending if f.done()]:
                pending.remove(f)
                asked, at_frame, r = f.result()
                ans = (r.get("answers") or {}).get("target", {})
                write("answer", asked_frame=at_frame, ms=round(r["ms"]), status=r["status"],
                      error=r.get("error"), choice=ans.get("choice"), probs=ans.get("probabilities"))
                if r["status"] == 429:
                    backoff = now + 2
                if ans.get("type") == "choice" and asked > probs_t:
                    probs, probs_t = ans["probabilities"], asked
            choice = a.see == "picture" or len(live) > 1      # one ring and no picture: nothing to decide
            if a.brain == "model" and live and choice and scene.drum and len(pending) < IN_FLIGHT and now > backoff:
                new = {t["id"] for t in live} - known
                if new or now - last_ask > ASK_EVERY:
                    known |= new
                    last_ask = now
                    see = a.see == "picture"
                    text, q = question(live, frame, scene, see)
                    pending.append(pool.submit(job, now, frame, text, picture(img, live) if see else None, q))

            target, by = None, a.brain
            urgent = max(ready, key=urgency, default=None)
            if a.brain == "model" and not choice:
                target, by = urgent, "only"
            elif a.brain == "model":
                ranked = [t for t in ready if probs.get(f"t{t['id']}", 0) > probs.get("hold", 0)]
                target = max(ranked, key=lambda t: probs[f"t{t['id']}"], default=None)
                if urgent and not any(f"t{t['id']}" in probs for t in ready) and frame - urgent["born"] > PATIENCE:
                    target, by = urgent, "no answer"
            elif a.brain == "urgent":
                target = urgent
            elif ready:
                target = {"id": 0, "x": random.uniform(28, 466), "y": random.uniform(60, 300), "r": 20, "vx": 0, "vy": 0,
                          "colour": "none", "shot": -999, "shots": 0}

            if frame >= busy and continues < a.continues and vision.asks_continue(np.asarray(img)):
                continues += 1
                command(400, 210, 0, 2)
                busy = frame + 80
                write("continue", n=continues)
            elif frame >= busy and scene.drum and not scene.flash:
                if ammo == 0 or (ammo < 6 and not live and frame - reload_at > 40):
                    command(0, 0, 0, 1)
                    acted = frame
                    ammo, reload_at = 6, frame
                    write("reload", drum=scene.ammo)
                elif target:
                    ax, ay = aim(target)
                    command(*gun(ax, ay), 1, 0)
                    acted = frame
                    target["shot"], target["shots"], ammo = frame, target["shots"] + 1, ammo - 1
                    write("shot", id=target["id"], by=by, x=round(ax), y=round(ay), drum=scene.ammo,
                          colour=target.get("colour"),
                          since_green=frame - target.get("green", frame), since_seen=frame - target.get("born", frame))
            write("frame", speed=speed, lives=scene.lives, boss=health, flash=scene.flash, drum=scene.ammo,
                  ammo=ammo, ms=round((time.monotonic() - t0) * 1e3, 1), target=target and target["id"],
                  rings=[[t["id"], round(t["x"]), round(t["y"]), round(t["r"]), t["colour"]] for t in live])
    finally:
        if game.poll() is None:
            game.terminate()
        game.wait()
        pool.shutdown(cancel_futures=True)
        disk.shutdown()
        log.close()
        shutil.copy(ipc / "log", out / "input.log") if (ipc / "log").exists() else None
        shutil.rmtree(ipc)


if __name__ == "__main__":
    main()
