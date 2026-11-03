#!/usr/bin/env bash
# selftest.sh — verify this machine can render the InfiBooth mockups exactly.
#
#   ./tools/selftest.sh
#
# Checks, in order:
#   1. Chrome binary present and returning a version
#   2. all 10 vendored TTFs are real TrueType + licenses/fonts.css exist
#   3. render.sh renders tools/probe.html at both product sizes
#   4. query-string pass-through survives (--stage probe-query)
#   5. PNG pixel dimensions re-read independently are exactly
#      2048x1400 (1024x700 @2x) and 2560x1600 (1280x800 @2x)
#
# Exits 0 only if every check passes. bash 3.2 compatible.

set -u

TOOLS_DIR=$(cd "$(dirname "$0")" && pwd -P)
DESIGN_DIR=$(cd "$TOOLS_DIR/.." && pwd -P)
FONT_DIR="$DESIGN_DIR/assets/fonts"
OUT_DIR="$TOOLS_DIR/probe-out"

PASS=0
FAIL=0
ok()   { printf '  OK    %s\n' "$*"; PASS=$((PASS + 1)); }
bad()  { printf '  FAIL  %s\n' "$*" >&2; FAIL=$((FAIL + 1)); }
head_() { printf '\n%s\n' "$*"; }

png_dims() { # PNG path -> WxH or empty
  local w h
  w=$(sips -g pixelWidth "$1" 2>/dev/null | awk '/pixelWidth/ {print $2; exit}')
  h=$(sips -g pixelHeight "$1" 2>/dev/null | awk '/pixelHeight/ {print $2; exit}')
  if [ -n "${w:-}" ] && [ -n "${h:-}" ]; then
    printf '%sx%s' "$w" "$h"
    return 0
  fi
  # fallback: file(1) prints "PNG image data, 2048 x 1400, 8-bit/color RGBA"
  sed -n 's/.*PNG image data, \([0-9][0-9]*\) x \([0-9][0-9]*\).*/\1x\2/p' \
    "$1" 2>/dev/null | head -n 1
}

head_ "1. Chrome"
CHROME=${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}
if [ -x "$CHROME" ]; then
  VER=$("$CHROME" --version 2>/dev/null | head -n 1 | sed 's/[[:space:]]*$//')
  ok "chrome executable: $CHROME"
  ok "chrome version: ${VER:-unknown}"
else
  bad "chrome not found or not executable: $CHROME"
fi
if [ -x "$TOOLS_DIR/render.sh" ]; then
  ok "render.sh is executable"
else
  bad "render.sh is missing or not executable"
fi

head_ "2. Fonts"
FONTS="BarlowCondensed-Regular.ttf BarlowCondensed-Medium.ttf \
BarlowCondensed-SemiBold.ttf BarlowCondensed-Bold.ttf \
Barlow-Regular.ttf Barlow-Medium.ttf Barlow-SemiBold.ttf \
IBMPlexMono-Regular.ttf IBMPlexMono-Medium.ttf IBMPlexMono-SemiBold.ttf"
FONT_COUNT=0
for f in $FONTS; do
  path="$FONT_DIR/$f"
  if [ ! -f "$path" ]; then
    bad "missing font: $f"
  elif file -b "$path" | grep -q "TrueType Font data"; then
    FONT_COUNT=$((FONT_COUNT + 1))
  else
    bad "not TrueType: $f ($(file -b "$path"))"
  fi
done
[ "$FONT_COUNT" -eq 10 ] && ok "10/10 TTFs are TrueType Font data"
for extra in fonts.css FONTS.md licenses/Barlow-OFL.txt licenses/IBMPlexMono-OFL.txt; do
  if [ -f "$FONT_DIR/$extra" ]; then
    ok "present: assets/fonts/$extra"
  else
    bad "missing: assets/fonts/$extra"
  fi
done

head_ "3. Render probe (both sizes + query pass-through)"
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"
if "$TOOLS_DIR/render.sh" "$TOOLS_DIR/probe.html" --out "$OUT_DIR"; then
  ok "probe.html rendered at both default sizes"
else
  bad "probe.html render failed (see Chrome log above)"
fi
if "$TOOLS_DIR/render.sh" "tools/probe.html?page=capture&state=ready" \
  --stage probe-query --out "$OUT_DIR"; then
  ok "probe.html?query rendered through --stage probe-query"
else
  bad "query pass-through render failed"
fi

head_ "4. Independent dimension checks"
check_dims() { # file expected
  local got
  if [ ! -f "$1" ]; then
    bad "$(basename "$1"): missing"
    return
  fi
  got=$(png_dims "$1")
  if [ "$got" = "$2" ]; then
    ok "$(basename "$1"): $got"
  else
    bad "$(basename "$1"): got '${got:-none}', want $2"
  fi
}
check_dims "$OUT_DIR/probe-1024.png"       2048x1400
check_dims "$OUT_DIR/probe-1280.png"       2560x1600
check_dims "$OUT_DIR/probe-query-1024.png" 2048x1400
check_dims "$OUT_DIR/probe-query-1280.png" 2560x1600
if [ -f "$OUT_DIR/probe-1024.png" ] && [ -f "$OUT_DIR/probe-1280.png" ]; then
  # flag the classic failure mode: a 1024 shot that is not exactly 2x its CSS size
  W=$(png_dims "$OUT_DIR/probe-1024.png" | cut -dx -f1)
  [ "${W:-}" = "2048" ] && ok "device-pixel ratio is 2x (not 1x)" \
                        || bad "1024 shot width is ${W:-unknown}, expected 2048"
fi

printf '\n'
if [ "$FAIL" -eq 0 ]; then
  printf 'SELFTEST PASS — %d checks, chrome %s, probe 2048x1400 + 2560x1600, 10 fonts\n' \
    "$PASS" "${VER:-?}"
  exit 0
fi
printf 'SELFTEST FAIL — %d passed, %d failed\n' "$PASS" "$FAIL" >&2
exit 1
