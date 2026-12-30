# Virtua Cop 2 — playable on Linux

Virtua Cop 2 (Sega Model 2A-CRX, 1995) running on a Linux desktop, plus the rig
that plays it without a human at the keyboard.

This is the **playable layer** for
[`virtua-cop-2-decomp`](https://github.com/adhikasp/virtua-cop-2-decomp). That
project takes the game apart: it turns the i960 program ROMs into an
instruction-level source listing and proves the listing reassembles to the
original bytes. A listing is not a program, though, so it cannot be played.

This repo covers the gap between "we understand the code" and "I can pick up a
light gun and shoot":

- **`run.sh`** — launch the game full-screen, mouse aiming, cabinet bindings.
- **`harness/` + `playtest/`** — play the game unattended: scripted input,
  frames dumped to disk, assertions on what those frames actually show.
- **[`agent/`](agent/README.md)** — a bot that plays the game live, with a small
  decision model picking which target to shoot first.

The playtest half exists because "it runs" is easy to claim and hard to check.
Every claim below comes from a run you can repeat with one command.

![Stage select](docs/img/stage-select.png)

## What "playable" means here

The two repos are easy to confuse, so to be plain:

| | |
|---|---|
| The game is run by | **MAME 0.289**, using its Model 2 driver |
| This repo contributes | the launch setup, the input bindings, the playtest harness |
| The decomp repo contributes | the ROM set it needs, the hardware notes |
| Not a from-scratch reimplementation | no, and it does not pretend to be one |

A native recompile of this game does exist ([`snicolast/nicovc2`](https://github.com/snicolast/nicovc2),
Windows + Vulkan). It is a different and much larger undertaking; this repo is
the Linux-playable route that works today.

## Play it

You need your own ROM set — none of it is in this repo.

```bash
# 1. your own MAME sets, in roms/
#    vcop2.zip    (the game)
#    segabill.zip (the BIOS this game needs)
./run.sh
```

Details, including where each file comes from and how to verify it:
[roms/README.md](roms/README.md).

`run.sh` finds MAME for you (`mame` on `PATH`, or `$VC2_MAME`), and starts the
game with:

> **First thing you will see is not the game.** MAME opens with *"There are
> known problems with this system: imperfectly emulated features: graphics,
> sound — press any key to continue"*. That notice is accurate about the Model 2
> driver, and it waits for you: press any key or click once and the attract
> screen starts. It is not a hang. (MAME has a `skip_warnings` option in its
> source, but the Arch build used here does not expose it — passing the flag is
> a hard `unknown option` error — so `run.sh` prints a reminder instead of
> pretending the screen is not there.)

Then:

| input | binding |
|---|---|
| Aim | mouse |
| Fire | left mouse button |
| Reload | right mouse button, or shoot off-screen |
| Start | `1` |
| Insert coin | `5` |
| Quit | `Esc` |

Aim needs one note: the game is a light-gun cabinet, so the gun position is
absolute, not relative. MAME maps it to the mouse pointer, which means the
pointer *is* your crosshair — leave the window un-maximised if you want a
comfortable sensitivity.

### Headless / windowless

For a machine with no display, or for CI:

```bash
MAME=... mame vcop2 -video none -sound none -seconds_to_run 30
```

That still emulates at 100% and still renders every frame into the framebuffer
(`-video none` skips only the *window*); it is exactly how the playtest runs.

## The playtest rig

The point of this half is that the port can be verified by an agent with no
human and no display. It runs in two cleanly separated halves:

```
playtest/run.py  ──> harness/drive.lua  ──> MAME ──> PNGs ──> playtest/run.py
   (decides)          (presses buttons)            (frames)     (asserts)
```

**`harness/drive.lua`** is the hands. It reads a plan — frame-stamped inputs —
and replays it against the emulated cabinet's own input fields, then dumps a
frame every N frames. It knows nothing about what the pictures mean, so it
cannot flatter itself.

**`playtest/run.py`** is the eyes. It starts MAME, waits, then reads the dumped
frames back and decides what happened. It cannot influence the game.

Run it:

```bash
uv run playtest/run.py plans/stage1.json
```

```
running: mame vcop2 -rompath .../roms ...
ran 2600 frames, dumped 522 of them

reading frames back:
  [PASS] a coin put a credit on the machine at frame 705
  [PASS] reached the STAGE SELECT screen at frame 715
  [PASS] chose a stage (FILE n title card) at frame 1515
  [PASS] shots fired: the revolver drum drained at frame 1775

4/4 checks passed
```

`uv run` matters: the frame reader needs Pillow, and the script declares it in
its PEP 723 header. With a bare `python3` it exits with a message rather than
silently reporting a bogus drum count — that exact bug made the firing check
meaningless for a while.

### What the checks are actually reading

| check | how it is decided |
|---|---|
| credit | OCR finds `CREDIT 1` where it previously read `CREDIT 0` |
| stage select | OCR finds `STAGE SELECT` |
| stage chosen | OCR finds `FILE 1` **and** no blue label pixels are left on screen |
| shots fired | gold pixels in the revolver drum fall from ~325 to 0 |

The stage check is the one place text alone was not enough. The stage-select
screen draws its difficulty columns as solid blue text that tesseract mostly
cannot read, so a plain "does the OCR say `FILE 1`" test matched the stage-select
screen's zoom-in animation and kept a screenshot of it as evidence. Requiring
`FILE 1` with zero blue-label pixels on the frame picks the real title card
(3,428 blue pixels on stage select, 0 on the card).

The drum is the HUD's own ammo counter — one gold bullet per round. Counting
that colour reads the game's counter directly, which is why it is trustworthy
while OCR of a transient `RELOAD` banner was not.

### Writing your own plan

```json
{
  "name": "my-run",
  "stop_at": 2600,
  "frame_every": 5,
  "steps": [
    {"kind": "aim",    "at": 5,    "x": 400, "y": 210},
    {"kind": "toggle", "at": 40,   "input": "coin1", "count": 4,  "frames": 10, "off": 10},
    {"kind": "toggle", "at": 300,  "input": "start1", "count": 60, "frames": 8, "off": 8}
  ]
}
```

| step | meaning |
|---|---|
| `aim` | move the light gun to an absolute cabinet coordinate |
| `toggle` | alternate an input, `frames` down and `off` up, `count` times |
| `tap` | one press and release |
| `pulse` | `count` taps, one every `every` frames |
| `shot` | take a screenshot at this frame |

**Why `toggle` and not `tap`.** This cost the most time, so it is worth stating:
the cabinet ignores a held button *and* ignores a single tap. Its screens only
advance on a resumed edge, so the input has to be offered repeatedly. A plan
that holds START for two seconds does nothing; one that alternates it 8 frames
down / 8 frames up walks from the attract loop into the game.

## Requirements

- MAME with Lua scripting (tested on 0.289)
- `vcop2.zip` + `segabill.zip` (yours)
- Python 3.10+ and `uv`, for the playtest half
- `tesseract`, for the OCR checks
- Pillow, installed automatically by `uv run`

On Arch, MAME is packaged as `mame`. If you unpack the package rather than
install it, `libportmidi` lives in the package too and `playtest/run.py` adds it
to `LD_LIBRARY_PATH` for you.

## Screenshots

| | |
|---|---|
| ![Stage select](docs/img/stage-select.png) | ![FILE 1](docs/img/file-1.png) |
| stage select, after the scripted coin and START taps | FILE 1 intro, reached unattended |
| ![Drum full](docs/img/gameplay-drum-full.png) | ![Drum empty](docs/img/gameplay-drum-empty.png) |
| live gameplay, revolver drum full | the same run after the scripted shots |

![The real window](docs/img/window-on-tv.png)

The last one is the game in a real MAME window on the TV, not a headless dump.

## Licence

My code is MIT (see [LICENSE](LICENSE)). MAME is GPL-2.0-or-later and is not
redistributed here. The game is SEGA's; nothing of it is in this repo, and you
supply your own ROM set.

Virtua Cop 2 is a trademark of SEGA. This is an unofficial project, not
affiliated with or endorsed by SEGA.
