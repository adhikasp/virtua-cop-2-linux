# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow"]
# ///
"""Run a playtest plan against Virtua Cop 2 and report what the run proved.

    uv run playtest/run.py plans/stage1.json

Two halves, on purpose:

  * drive.lua (Lua, inside MAME) owns the inputs. It replays the plan's
    frame-stamped taps against the emulated cabinet's own input fields and
    dumps a frame every `frame_every` frames. It knows nothing about what the
    pictures mean.
  * this file, after the run, reads the dumped PNGs and decides what happened.

Splitting them keeps the claims honest: the picture reader cannot nudge the
game, and the driver cannot claim anything about the result.

Requires: MAME with Lua scripting (0.289 tested), tesseract for OCR, and a
vcop2.zip + segabill.zip romset. See README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent / "virtua-cop-2-decomp"


def find_mame() -> Path:
    """MAME binary, from VC2_MAME, PATH, or the local unpacked copy."""
    for cand in (os.environ.get("VC2_MAME"), shutil.which("mame")):
        if cand and Path(cand).exists():
            return Path(cand)
    local = Path.home() / "mame-local/root/usr/lib/mame/mame"
    if local.exists():
        return local
    sys.exit("mame not found: set VC2_MAME=/path/to/mame")


def find_roms() -> Path:
    """Directory holding vcop2.zip and segabill.zip."""
    roms = Path(os.environ.get("VC2_ROMS", str(REPO / "roms")))
    missing = [n for n in ("vcop2.zip", "segabill.zip") if not (roms / n).exists()]
    if missing:
        sys.exit(
            f"missing {', '.join(missing)} in {roms}\n"
            "put your own MAME vcop2 set (and the segabill BIOS it needs) there, "
            "or point VC2_ROMS at them. See roms/README.md."
        )
    return roms


def ocr(png: Path) -> str:
    """Text in a frame, or '' when tesseract is unavailable."""
    try:
        out = subprocess.run(
            ["tesseract", str(png), "-"],
            capture_output=True, timeout=60, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.decode("utf-8", "replace").upper()


def squash(text: str) -> str:
    """OCR-tolerant form: uppercase, single-spaced, no punctuation."""
    return re.sub(r"[^A-Z0-9 ]+", " ", text.replace("\n", " ")).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "out")
    ap.add_argument("--keep", action="store_true", help="keep every dumped frame")
    args = ap.parse_args()

    plan = json.loads(args.plan.read_text())
    out = args.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "frames").mkdir(parents=True)

    mame = find_mame()
    roms = find_roms()

    env = dict(os.environ)
    env["VC2_PLAN"] = str(args.plan.resolve())
    env["VC2_OUT"] = str(out)
    # An unpacked Arch package links libportmidi out of its own usr/lib.
    for libdir in (mame.parent.parent, mame.parent.parent / "lib"):
        if libdir.is_dir() and any(libdir.glob("libportmidi*")):
            env["LD_LIBRARY_PATH"] = f"{libdir}:{env.get('LD_LIBRARY_PATH', '')}"
            break

    cmd = [
        str(mame), "vcop2",
        "-rompath", str(roms),
        "-video", "none",          # no window: the framebuffer is what matters
        "-sound", "none",
        "-skip_gameinfo",
        "-snapshot_directory", str(out / "frames"),
        "-seconds_to_run", str(plan.get("stop_at", 2000) // 50 + 20),
        "-autoboot_script", str(ROOT / "harness/drive.lua"),
    ]
    print("running:", " ".join(cmd[:4]), "...")
    run = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    (out / "console.log").write_text(run.stdout + run.stderr)

    meta_path = out / "run.json"
    if not meta_path.exists():
        print("the run produced no run.json — MAME did not finish the plan")
        print((run.stdout + run.stderr)[-2000:])
        return 1
    meta = json.loads(meta_path.read_text())
    print(f"ran {meta['frames']} frames, dumped {meta['dumps']} of them")

    frames = sorted((out / "frames").rglob("*.png"))
    if not frames:
        print("no frames were dumped")
        return 1

    # MAME numbers its snapshots itself, in the order they were taken, so the
    # n-th file is the n-th dump and the frame number is recoverable.
    every = plan.get("frame_every", 10)
    tagged = [(int(p.stem) * 0 + (i + 1) * every, p) for i, p in enumerate(frames)]
    if tagged and frames[0].stem.isdigit():
        tagged = [(int(p.stem) * every, p) for p in frames]

    checks = []

    def saw(pattern: re.Pattern[str], label: str, evidence_name: str) -> int | None:
        """First frame whose OCR matches, or None."""
        for frame, png in tagged:
            if pattern.search(squash(ocr(png))):
                checks.append((True, label, frame, png.name))
                keep_evidence(png, evidence_name)
                return frame
        checks.append((False, label, None, ""))
        return None

    evidence: dict[str, Path] = {}

    def keep_evidence(png: Path, name: str) -> None:
        """Copy a frame that proved something, so the claim has a picture."""
        dest = out / "evidence" / f"{name}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(png, dest)
        evidence[name] = dest

    def blue_pixels(png: Path) -> int:
        """Solid blue pixels, as in the stage-select difficulty labels.

        Used only to tell the stage-select screen from the FILE n title card;
        it is not evidence of anything on its own.
        """
        from PIL import Image

        im = Image.open(png).convert("RGB")
        w, h = im.size
        px = im.load()
        count = 0
        for y in range(h):
            for x in range(w):
                r, g, b = px[x, y]
                if b > 140 and r < 90 and g < 110:
                    count += 1
        return count

    def gun_drum(png: Path) -> int:
        """Gold pixels in the revolver drum, bottom-left of the HUD.

        The drum shows one gold bullet per round left, so counting that colour
        is a direct read of the game's own counter: a full drum is ~350 gold
        pixels, an empty one 0. The crop is deliberately tight and low, so the
        title cards and the stage banner above it cannot contribute.
        """
        try:
            from PIL import Image
        except ImportError:
            sys.exit(
                "Pillow is needed to read the drum: run this with `uv run "
                "playtest/run.py ...`, which installs it from the header."
            )
        im = Image.open(png).convert("RGB")
        w, h = im.size
        px = im.load()
        count = 0
        for y in range(int(h * 0.88), h):
            for x in range(0, int(w * 0.15)):
                r, g, b = px[x, y]
                if r > 170 and g > 140 and b < 140:
                    count += 1
        return count

    print("\nreading frames back:")
    credited = saw(re.compile(r"CREDIT\s*[1-9]"),
                   "a coin put a credit on the machine", "credit")
    selected = saw(re.compile(r"STAGE\s+SELECT"),
                   "reached the STAGE SELECT screen", "stage-select")

    # "Chose a stage" must be the FILE n title card, not the stage-select
    # screen -- that screen has FILE 1/FILE2/FILE3 column labels, so a loose
    # match on "FILE n" passes before a stage is picked at all. The card is
    # distinguished by a full stop after the number and by no STAGE SELECT.
    # "Chose a stage" has to be the FILE n title card, and OCR alone cannot
    # separate it from the stage-select screen: that screen's column labels are
    # styled text tesseract mostly cannot read, so "FILE 1" appears on both.
    # The labels are solid blue, though, and the title card has none -- so the
    # card is found by "FILE n" in the text AND no blue left on screen.
    file1 = None
    for frame, png in tagged:
        if selected is not None and frame <= selected:
            continue
        if not re.search(r"\bFILE\s*[1-3]", squash(ocr(png))):
            continue
        if blue_pixels(png) > 200:
            continue
        file1 = frame
        checks.append((True, "chose a stage (FILE n title card)", frame, png.name))
        keep_evidence(png, "file-n")
        break
    if file1 is None:
        checks.append((False, "chose a stage (FILE n title card)", None, ""))

    # Firing: the drum must fill (so the run really got into gameplay), then
    # lose most of its gold after the trigger is pulled. "Most" rather than
    # "all" because the drum refills on a reload and the last frame caught may
    # be mid-refill.
    if file1 is not None:
        by_frame = {f: p for f, p in tagged}
        counts = [(f, gun_drum(p)) for f, p in tagged if f >= file1]
        full_frame, full = max(counts, key=lambda c: c[1], default=(0, 0))
        after = [(f, c) for f, c in counts if f > full_frame]
        drained = min(after, key=lambda c: c[1], default=None)
        fired = full >= 100 and drained is not None and drained[1] <= full * 0.35
        if fired:
            checks.append((True, "shots fired: the revolver drum drained", full_frame, ""))
            if full_frame in by_frame:
                keep_evidence(by_frame[full_frame], "drum-full")
            if drained[0] in by_frame:
                keep_evidence(by_frame[drained[0]], "drum-drained")
        else:
            checks.append((False, "shots fired: the revolver drum drained", None, ""))
    else:
        checks.append((False, "shots fired: the revolver drum drained", None, ""))

    for ok, label, frame, name in checks:
        mark = "PASS" if ok else "FAIL"
        where = f" at frame {frame} ({name})" if frame is not None else ""
        print(f"  [{mark}] {label}{where}")

    passed = sum(1 for ok, *_ in checks if ok)
    print(f"\n{passed}/{len(checks)} checks passed")
    if evidence:
        print("evidence frames kept in " + str(out / "evidence"))
        for name, path in sorted(evidence.items()):
            print(f"  {name}: {path.name}")

    if not args.keep:
        for p in frames:
            p.unlink(missing_ok=True)
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
