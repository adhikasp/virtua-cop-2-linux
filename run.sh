#!/usr/bin/env bash
# run.sh — start Virtua Cop 2 on this machine.
#
# Finds MAME, checks the ROM set is there, and launches full-screen with the
# cabinet bindings described in README.md. Extra arguments are passed through
# to MAME, which is handy for -window or a different -video driver.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
roms="${VC2_ROMS:-$here/roms}"

# --- MAME -------------------------------------------------------------------
mame="${VC2_MAME:-}"
if [[ -z "$mame" ]]; then
  mame="$(command -v mame || true)"
fi
# An unpacked Arch package keeps the real binary out of PATH.
if [[ -z "$mame" && -x "$HOME/mame-local/root/usr/lib/mame/mame" ]]; then
  mame="$HOME/mame-local/root/usr/lib/mame/mame"
fi
if [[ -z "$mame" || ! -x "$mame" ]]; then
  cat >&2 <<'EOF'
error: MAME not found.

  Install it (Arch: sudo pacman -S mame) or point at it:
      VC2_MAME=/path/to/mame ./run.sh
EOF
  exit 1
fi

# An unpacked Arch package links libportmidi out of its own usr/lib.
for libdir in "$(dirname "$(dirname "$mame")")" "$(dirname "$(dirname "$mame")")/lib"; do
  if compgen -G "$libdir/libportmidi*" >/dev/null 2>&1; then
    export LD_LIBRARY_PATH="$libdir:${LD_LIBRARY_PATH:-}"
    break
  fi
done

# --- ROM set ----------------------------------------------------------------
missing=()
for f in vcop2.zip segabill.zip; do
  [[ -f "$roms/$f" ]] || missing+=("$f")
done
if (( ${#missing[@]} )); then
  printf 'error: missing %s in %s\n\n' "${missing[*]}" "$roms" >&2
  sed -n '/^## Getting the ROM sets/,/^## /p' "$here/roms/README.md" 2>/dev/null | head -40 >&2 \
    || echo "See roms/README.md." >&2
  exit 1
fi

# --- go ---------------------------------------------------------------------
# MAME opens with "There are known problems with this system: graphics, sound --
# press any key to continue". That is true of the Model 2 driver, and this build
# of MAME has no -skip_warnings option to suppress it (checked: not in its
# option table, so passing the flag is a hard "unknown option" error). It is a
# one-keypress notice, not a hang: any key or a mouse click dismisses it
# (handler_messagebox_anykey in MAME's src/frontend/mame/ui/ui.cpp). Say so,
# because a black window that ignores you looks like a broken launcher.
echo "starting Virtua Cop 2 -- if MAME shows a \"known problems\" notice," >&2
echo "press any key or click once to get into the game." >&2

# -window is *not* passed: the cabinet is a light-gun game meant to fill the
# screen. MAME remembers window state per driver once you change it.
exec "$mame" vcop2 \
  -rompath "$roms" \
  -skip_gameinfo \
  -mouse \
  "$@"
