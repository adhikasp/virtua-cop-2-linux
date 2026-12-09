#!/usr/bin/env bash
# doctor.sh — check this machine can play and playtest Virtua Cop 2, and say
# exactly what is missing if it cannot. Exit status 0 means everything is ready.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
roms="${VC2_ROMS:-$here/roms}"
fails=0

ok()   { printf '  [ OK ] %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; fails=$((fails + 1)); }
note() { printf '         %s\n' "$1"; }

echo "MAME"
mame="${VC2_MAME:-}"
[[ -z "$mame" ]] && mame="$(command -v mame || true)"
[[ -z "$mame" && -x "$HOME/mame-local/root/usr/lib/mame/mame" ]] && \
  mame="$HOME/mame-local/root/usr/lib/mame/mame"
if [[ -n "$mame" && -x "$mame" ]]; then
  ok "found $mame"
else
  bad "MAME not found (install mame, or set VC2_MAME)"
fi

echo "ROM sets ($roms)"
for f in vcop2.zip segabill.zip; do
  if [[ -f "$roms/$f" ]]; then
    ok "$f ($(stat -c%s "$roms/$f") bytes)"
  else
    bad "$f missing"
  fi
done

if [[ -n "${mame:-}" && -x "${mame:-}" && -f "$roms/vcop2.zip" && -f "$roms/segabill.zip" ]]; then
  for libdir in "$(dirname "$(dirname "$mame")")" "$(dirname "$(dirname "$mame")")/lib"; do
    if compgen -G "$libdir/libportmidi*" >/dev/null 2>&1; then
      export LD_LIBRARY_PATH="$libdir:${LD_LIBRARY_PATH:-}"
      break
    fi
  done
  if "$mame" -rompath "$roms" -verifyroms vcop2 2>&1 | grep -q 'romset vcop2 is good'; then
    ok "romset vcop2 is good"
  else
    bad "romset vcop2 failed MAME's own verification (\"$mame -rompath $roms -verifyroms vcop2\")"
  fi
fi

echo "Playtest tools"
if command -v uv >/dev/null; then ok "uv"; else bad "uv (needed to run playtest/run.py)"; fi
if command -v tesseract >/dev/null; then ok "tesseract (OCR)"; else bad "tesseract (OCR checks)"; fi

echo
if (( fails == 0 )); then
  echo "Ready. Play with ./run.sh, or playtest with:"
  echo "  uv run playtest/run.py plans/stage1.json"
  exit 0
fi
echo "$fails problem(s). See README.md and roms/README.md."
exit 1
