# Your ROM sets go here

Nothing from the game is in this repository. Both files below are yours to
supply; `run.sh` and the playtest refuse to start without them.

```
roms/vcop2.zip       the game   (MAME set "vcop2", Sega Model 2A-CRX)
roms/segabill.zip    the BIOS   (MAME set "segabill", the Model 2 CRX billboard)
```

## Getting the ROM sets

They are MAME sets, so any MAME ROM source works. Two that were used while
building this:

- `vcop2.zip` — <https://archive.org/download/sm2_20261111/vcop2.zip>
  (14,778,166 bytes, 30 files)
- `segabill.zip` — <https://archive.org/download/segabill_202101/bios%20(new)/segabill.zip>
  (3,117 bytes, just `epr-18022.ic2`)

If you already built
[`virtua-cop-2-decomp`](https://github.com/adhikasp/virtua-cop-2-decomp) and
put your set in its `roms/`, you already have the first one — point at it
instead of copying:

```bash
VC2_ROMS=~/virtua-cop-2-decomp/roms ./run.sh
```

## Why segabill is needed

`vcop2` will not pass `-verifyroms` without it: the driver declares the billboard
BIOS as a parent device, and only `epr-18022.ic2` is in it. MAME names the
missing file if you skip this —

```
vcop2 : epr-18022.ic2 (65536 bytes) - NOT FOUND (segabill)
romset vcop2 is bad
```

— which is exactly how it was found here.

## Check them

```bash
mame -rompath roms -verifyroms vcop2
# romset vcop2 is good
# 1 romsets found, 1 were OK.
```

The build identifies chips by CRC/SHA-1 rather than filename, so a set whose
internal names differ still works.
