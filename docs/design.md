# Why it is built this way

Three decisions took the most time, and each of them was made after watching a
simpler version fail. Written down so they are not undone by accident.

## 1. The playtest is split in two, and the halves cannot see each other

`harness/drive.lua` presses buttons. `playtest/run.py` reads pictures. Neither
does the other's job.

The alternative — one script that drives the game and then asserts — is quicker
to write and worth nothing. An assertion written by the same code that produced
the state can always be made to pass. Here the Lua side cannot assert, and the
Python side cannot nudge the game; the only thing connecting them is a PNG.

## 2. Inputs are edges, not levels

The single most expensive discovery. This cabinet does not advance on a held
button, and it does not advance on one tap either:

| approach | result |
|---|---|
| hold START for 2 seconds | nothing; the credit sits at the attract screen |
| one 8-frame tap | nothing |
| alternate 8 down / 8 up, repeatedly | attract → STAGE SELECT → FILE 1 → gameplay |

So `toggle` is a first-class step kind, and the default plan uses it. Any plan
written with `tap` for START will look broken.

The same applies to the trigger: `toggle` with 5 frames down and 20 up gives
clean single shots, which is what the drum check measures.

## 3. Assert on the game's own state, not on the screen's looks

The first firing check counted gold pixels anywhere in the bottom-left corner.
It passed — on a title card, at a frame where the drum had not filled yet. It
was measuring the wrong thing and would have kept passing if firing broke
completely.

What replaced it:

- the crop is tight and low (bottom 12%, left 15%), so banners and title cards
  are outside it;
- the check requires the drum to *fill* first (~325 gold pixels), so the run has
  demonstrably reached gameplay;
- only then does it require the count to fall to under a third of full.

This is the general rule here: a check must be able to fail for the reason it
claims to test. The drum is the HUD's ammo counter, so counting it reads the
game's state rather than guessing at a picture.

## What was rejected

**A native recompile.** `snicolast/nicovc2` does this — original code rebuilt as
C++ with a Vulkan renderer — but it is Windows-only and a far larger job than
"make it playable on this machine today". MAME already runs this game at 100%
speed here, so the useful work was the launch setup and the testing rig, not an
emulator of our own.

**Reading game state out of RAM.** MAME's Lua can read the emulated i960's
address space, and that would be a stronger signal than pixels. It also needs
reverse-engineered addresses for "credits" and "ammo", which the decomp repo
does not yet name. The HUD is doing that job for now, honestly labelled.
