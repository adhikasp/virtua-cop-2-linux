# The agent: a decision model plays Virtua Cop 2, live

The game runs at normal speed in MAME and never waits for the model.

```
MAME ──frame──> vision.py ──targets, rounds, lives──> decide.py ──> OpenRouter Decisions API (free model)
  ^                                                                     │ "shoot 37: 86%, hold fire: 14%"
  └──────────── aim, trigger, reload <──────────── play.py <────────────┘
```

| file | job |
|---|---|
| `bridge.lua` | runs inside MAME: hands out every 2nd frame through `/dev/shm`, moves the gun, starts the game |
| `vision.py` | finds the coloured target rings, and the threats that have none: grenades, men with an axe or knife, the boss and what he throws; counts rounds and hearts (`hub.npy`, `boss.npy`, `continue.npy` are patches of the screen it looks for) |
| `decide.py` | one call to the Decisions API; refuses a model that is not `:free` and stops if a call costs anything |
| `play.py` | the loop: numbers the targets, asks, shoots where the chosen target is *now*, reloads |
| `report.py` | numbers for one run |
| `hits.py` | when each heart was lost |
| `clip.py` | draws what the agent saw and chose on a recorded run: a picture or a real-speed clip |

**Code** detects, aims, pulls the trigger and reloads. **The model** only answers "which target first?",
and is asked only when two or more are up; a single target is shot without asking.
Requests overlap (up to 4 at once, a new one every 0.15 s) and the newest answer counts.

## Run it

Needs `roms/vcop2.zip` and `roms/segabill.zip`, `uv`, and `OPENROUTER_API_KEY` for the model player. MAME is found
through `VC2_MAME`, its libraries through `VC2_LIB`. No window, no sound.

```bash
uv run agent/play.py out/run1 --stop 7900                  # text to the model (default)
uv run agent/play.py out/run2 --stop 7900 --see picture    # screenshot to the model
uv run agent/play.py out/run3 --stop 7900 --brain urgent   # no model: always the reddest ring
uv run agent/play.py out/run4 --stop 36000 --continues 12  # a whole episode, about 10 minutes
uv run agent/play.py out/run5 --stop 30000 --replay out/run4 27000   # repeat run4 up to a frame, then play
uv run agent/report.py out/run1
uv run agent/clip.py out/run1 4896 5180 clip.mp4
```

## Results, 2026-12-30, `perplexity/pplx-decider-flash-v1.3:free`

A whole episode: File 1, its boss, and the start of File 2 (to frame 36,000, about 10 minutes). One run per row. A credit
gives 4 hearts; after game over the player inserts a coin and plays on.

| code | player | hearts lost before the boss | continues before the boss | boss |
|---|---|---|---|---|
| first version | model | 17 | 4 | not beaten, 12 continues used up |
| first version | no model | 12 | 3 | not beaten, 12 continues used up |
| boss, aim and timing fixes | model | 11 | 2 | beaten, 1 continue in the fight |
| | no model | 10 | 2 | beaten |
| + faster aim | model | 9 | 2 | beaten |
| | no model | 7 | 1 | beaten |
| + grenades | model | 7 | 1 | beaten |
| | no model | 6 | 1 | beaten |
| + axe and knife men | model | **3** | **0** | beaten |
| | no model | **4** | **1** | beaten |

The last model run never needed a continue. The game's own result screen for File 1: score 134,589, 231 gangsters, 0
civilians, accuracy 55%. It sent 253 questions (typical answer 228 ms, slowest 311 ms, one refused by the rate limit),
and the game averaged 56 fps. "No model" is `--brain urgent`: always the most urgent target.

**What decides the score is seeing and aiming, not choosing.** The model picked the target for 47 of that run's 469
shots; for 419 there was only one target up. Both players gained the same way from each fix.

Of those 47 picks, 44 were in the boss fight. Outside it, two or more targets were up at 97 separate moments, and one
picture from each showed no second real threat: the same ring counted twice, a pickup label, the stripes on a lorry.

An earlier test gave the model a screenshot in place of text: 515 ms per answer against 222 ms, and no better play.

## Known limits

- Men who swing or ride across the screen: the shot lands where they were. This costs most of the hearts still lost, in
  the scenes around frames 14,800 and 17,250-17,600.
- About one shot in five at a ring kills nobody, often at the screen edge.
- `vision.Close` knows the axe and knife men by their navy or purple clothes. It was tuned on File 1 only.
- One run per row, so a difference of a heart or two between the players means nothing.
