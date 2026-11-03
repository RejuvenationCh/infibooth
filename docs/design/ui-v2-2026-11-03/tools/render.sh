#!/usr/bin/env bash
#
# render.sh — deterministic 2x screenshots of the static HTML mockups.
#
# Renders one page at both target sizes by default:
#   1024x700 -> <out>/<base>-1024.png  (2048x1400 px)
#   1280x800 -> <out>/<base>-1280.png  (2560x1600 px)
#
# Usage:
#   tools/render.sh <page.html[?query]> [options]
#   tools/render.sh screens-src/app.html --stage capture-ready --query "page=capture&state=ready"
#   tools/render.sh "screens-src/app.html?page=capture&state=ready" --stage capture-ready
#   tools/render.sh --url "file:///abs/app.html?page=editor" --stage frame-editor
#   tools/render.sh screens-src/app.html --size 1024x700
#
# <page.html[?query]> may be a path relative to the CWD, a bare name resolved
# under <design>/screens-src/ (with or without .html), an absolute path, or a
# file:// URL. A ?query string on it is passed through to the page untouched.
# The renderer appends &w=<width>&h=<height> so pages can adapt if they want.
#
# Options:
#   --out DIR        Output directory (default: <design>/screens)
#   --base NAME      Output basename (default: input filename without .html)
#   --stage NAME     Alias for --base; screens/<stage>-1024.png / -1280.png
#   --query Q        Page query string; overrides any ?query on the page spec.
#                    A leading "?" is optional.
#   --url URL        file:// URL to render (instead of a path positional)
#   --size WxH       Render only this size; repeatable. Replaces the defaults.
#   --width N        One custom width (requires --height).
#   --height N       One custom height (requires --width).
#   --scale N        Device scale factor (default: 2)
#   --budget MS      Extra settle time after fonts/images load (default: 300)
#   --keep-profile   Keep the throwaway Chrome profile + logs (debugging)
#   -h, --help       Show this help
#
# Environment:
#   CHROME_BIN       Chrome binary (default: /Applications/Google Chrome.app/...)
#   RENDER_TIMEOUT   Watchdog timeout per screenshot, seconds (default: 30)
#   NODE_BIN         Node.js binary used by tools/shot.mjs (default: node)
#   RENDER_VERBOSE   If set to 1, print the exact URL rendered for each size
#
# Exit codes: 0 success, 1 render/validation failure, 2 usage error.
#
# Notes:
#   - Pages open as file:// URLs with --allow-file-access-from-files, so local
#     @font-face / <img> references work.
#   - Screenshots go through tools/shot.mjs (Chrome DevTools Protocol), which
#     sets the layout viewport exactly. Chrome's --window-size alone lays out
#     87 px shorter than the screenshot surface on macOS, clipping the footer.
#   - A run succeeds only when the PNG exists and its dimensions are exactly
#     width*scale x height*scale.
#   - Every run uses its own temp Chrome profile, so concurrent runs are safe.
#
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
DESIGN_DIR=$(cd "$SCRIPT_DIR/.." && pwd -P)

DEFAULT_CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_BIN="${CHROME_BIN:-$DEFAULT_CHROME}"
SCALE=2
BUDGET=300
RENDER_TIMEOUT="${RENDER_TIMEOUT:-30}"
NODE_BIN="${NODE_BIN:-node}"
SHOT_JS="$SCRIPT_DIR/shot.mjs"
OUT_DIR="$DESIGN_DIR/screens"
BASE=""
PAGE_ARG=""
PAGE_URL_ARG=""
QUERY_OVERRIDE=""
QUERY_OVERRIDE_SET=0
PEND_W=""
PEND_H=""
KEEP_PROFILE=0
POSITIONAL_ONLY=0
SIZES=()

usage() {
  cat <<'EOF'
render.sh — deterministic 2x screenshots of the static HTML mockups.

Renders one page at both target sizes by default:
  1024x700 -> <out>/<base>-1024.png  (2048x1400 px)
  1280x800 -> <out>/<base>-1280.png  (2560x1600 px)

Usage:
  tools/render.sh <page.html[?query]> [basename] [options]
  tools/render.sh screens-src/app.html capture-ready --query "page=capture&state=ready"
  tools/render.sh "screens-src/app.html?page=editor" frame-editor
  tools/render.sh --url "file:///abs/app.html?page=editor" --stage frame-editor

  <page.html[?query]> may be a path relative to the CWD, a bare name resolved
  under <design>/screens-src/ (with or without .html), an absolute path, or a
  file:// URL. A ?query string on it is passed through untouched.

Options:
  --out DIR        Output directory (default: <design>/screens)
  --base NAME      Output basename (default: input filename without .html)
  --stage NAME     Alias for --base; screens/<stage>-1024.png / -1280.png
  --query Q        Page query string; overrides any ?query on the page spec
  --url URL        file:// URL to render (instead of a path positional)
  --size WxH       Render only this size; repeatable. Replaces the defaults.
  --width N        One custom width (requires --height)
  --height N       One custom height (requires --width)
  --scale N        Device scale factor (default: 2)
  --budget MS      Chrome --virtual-time-budget (default: 2000)
  --keep-profile   Keep the throwaway Chrome profile + logs (debugging)
  -h, --help       Show this help

Environment:
  CHROME_BIN       Chrome binary (default: /Applications/Google Chrome.app/...)
  RENDER_TIMEOUT   Watchdog timeout per screenshot, seconds (default: 30)
  RENDER_VERBOSE   If set to 1, print the exact URL rendered for each size
EOF
}

die() {
  printf 'render.sh: error: %s\n' "$*" >&2
  exit 1
}

usage_die() {
  printf 'render.sh: error: %s\n\n' "$*" >&2
  usage >&2
  exit 2
}

add_size() {
  local s=$1 w h
  if [[ ! $s =~ ^([0-9]+)x([0-9]+)$ ]]; then
    usage_die "bad --size '$s' (expected WxH, e.g. 1024x700)"
  fi
  w=${BASH_REMATCH[1]}
  h=${BASH_REMATCH[2]}
  if [[ $w -le 0 || $h -le 0 ]]; then
    usage_die "bad --size '$s' (dimensions must be positive)"
  fi
  SIZES+=("${w}x${h}")
}

add_page_arg() {
  if [[ -z $PAGE_ARG ]]; then
    PAGE_ARG=$1
    return
  fi
  # Second positional is an optional output basename (task form:
  #   render.sh "app.html?page=editor" frame-editor).
  if [[ -z $BASE ]]; then
    BASE=$1
    return
  fi
  usage_die "unexpected extra argument '$1' (page and output basename are already set)"
}

# ---------------------------------------------------------------- arguments
while [[ $# -gt 0 ]]; do
  if [[ $POSITIONAL_ONLY -eq 1 ]]; then
    add_page_arg "$1"
    shift
    continue
  fi
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --out)
      [[ $# -ge 2 ]] || usage_die "--out requires a directory"
      OUT_DIR=$2
      shift 2
      ;;
    --out=*)
      OUT_DIR=${1#*=}
      shift
      ;;
    --base|--stage)
      [[ $# -ge 2 ]] || usage_die "--stage requires a name"
      BASE=$2
      shift 2
      ;;
    --base=*|--stage=*)
      BASE=${1#*=}
      shift
      ;;
    --query)
      [[ $# -ge 2 ]] || usage_die "--query requires a query string"
      QUERY_OVERRIDE=$2
      QUERY_OVERRIDE_SET=1
      shift 2
      ;;
    --query=*)
      QUERY_OVERRIDE=${1#*=}
      QUERY_OVERRIDE_SET=1
      shift
      ;;
    --url)
      [[ $# -ge 2 ]] || usage_die "--url requires a file:// URL"
      PAGE_URL_ARG=$2
      shift 2
      ;;
    --url=*)
      PAGE_URL_ARG=${1#*=}
      shift
      ;;
    --size)
      [[ $# -ge 2 ]] || usage_die "--size requires WxH"
      add_size "$2"
      shift 2
      ;;
    --size=*)
      add_size "${1#*=}"
      shift
      ;;
    --width)
      [[ $# -ge 2 ]] || usage_die "--width requires a number"
      PEND_W=$2
      shift 2
      ;;
    --width=*)
      PEND_W=${1#*=}
      shift
      ;;
    --height)
      [[ $# -ge 2 ]] || usage_die "--height requires a number"
      PEND_H=$2
      shift 2
      ;;
    --height=*)
      PEND_H=${1#*=}
      shift
      ;;
    --scale)
      [[ $# -ge 2 ]] || usage_die "--scale requires a number"
      SCALE=$2
      shift 2
      ;;
    --scale=*)
      SCALE=${1#*=}
      shift
      ;;
    --budget)
      [[ $# -ge 2 ]] || usage_die "--budget requires milliseconds"
      BUDGET=$2
      shift 2
      ;;
    --budget=*)
      BUDGET=${1#*=}
      shift
      ;;
    --keep-profile)
      KEEP_PROFILE=1
      shift
      ;;
    --)
      POSITIONAL_ONLY=1
      shift
      ;;
    -*)
      usage_die "unknown option '$1'"
      ;;
    *)
      add_page_arg "$1"
      shift
      ;;
  esac
done

if [[ -n $PAGE_URL_ARG ]]; then
  [[ -z $PAGE_ARG ]] || usage_die "use either a page argument or --url, not both"
  PAGE_SPEC=$PAGE_URL_ARG
else
  [[ -n $PAGE_ARG ]] || usage_die "missing HTML page argument (or --url)"
  PAGE_SPEC=$PAGE_ARG
fi

if [[ -n $PEND_W || -n $PEND_H ]]; then
  [[ -n $PEND_W && -n $PEND_H ]] || usage_die "--width and --height must be used together"
  add_size "${PEND_W}x${PEND_H}"
fi

if [[ ${#SIZES[@]} -eq 0 ]]; then
  SIZES=(1024x700 1280x800)
fi

[[ $SCALE =~ ^[0-9]+$ && $SCALE -gt 0 ]] || usage_die "--scale must be a positive integer"
[[ $BUDGET =~ ^[0-9]+$ ]] || usage_die "--budget must be an integer (milliseconds)"
[[ $RENDER_TIMEOUT =~ ^[0-9]+$ && $RENDER_TIMEOUT -gt 0 ]] || die "RENDER_TIMEOUT must be a positive integer"

# -------------------------------------------------------------- page lookup
resolve_path() {
  local p=$1 f dir
  if [[ -f $p ]]; then
    f=$p
  elif [[ -f "$DESIGN_DIR/screens-src/$p" ]]; then
    f="$DESIGN_DIR/screens-src/$p"
  elif [[ -f "$DESIGN_DIR/screens-src/$p.html" ]]; then
    f="$DESIGN_DIR/screens-src/$p.html"
  elif [[ -f "$DESIGN_DIR/$p" ]]; then
    f="$DESIGN_DIR/$p"
  else
    die "page not found: $p (looked in CWD, $DESIGN_DIR/screens-src/, $DESIGN_DIR/)"
  fi
  dir=$(cd "$(dirname "$f")" && pwd -P)
  printf '%s/%s\n' "$dir" "$(basename "$f")"
}

urlencode_path() {
  local p=$1
  p=${p//%/%25}
  p=${p// /%20}
  p=${p//#/%23}
  p=${p//\?/%3F}
  printf '%s' "$p"
}

urldecode_path() {
  local p=$1
  p=${p//%20/ }
  p=${p//%23/#}
  p=${p//%3F/?}
  p=${p//%25/%}
  printf '%s' "$p"
}

# Split "<path-or-url>[?query]" into PAGE_PATH + PAGE_QUERY. Never feeds the
# query to the filesystem resolver.
PAGE_PATH=""
PAGE_QUERY=""
resolve_spec() {
  local spec=$1 base_url path query dir
  case "$spec" in
    http://*|https://*)
      usage_die "only file:// URLs are supported (got $spec)"
      ;;
    file://*)
      case "$spec" in
        *\?*) query=${spec#*\?}; base_url=${spec%%\?*} ;;
        *) query=""; base_url=$spec ;;
      esac
      path=$(urldecode_path "${base_url#file://}")
      [[ -e $path ]] || die "page not found: $path (from --url)"
      [[ -f $path ]] || die "not a regular file: $path (from --url)"
      dir=$(cd "$(dirname "$path")" && pwd -P)
      PAGE_PATH="$dir/$(basename "$path")"
      ;;
    *)
      case "$spec" in
        *\?*) path=${spec%%\?*}; query=${spec#*\?} ;;
        *) path=$spec; query="" ;;
      esac
      [[ -n $path ]] || die "empty page path in '$spec'"
      PAGE_PATH=$(resolve_path "$path")
      ;;
  esac

  if [[ $QUERY_OVERRIDE_SET -eq 1 ]]; then
    query=$QUERY_OVERRIDE
  fi
  query=${query#\?}
  case "$query" in
    *\#*) PAGE_QUERY=${query%%\#*}; PAGE_QUERY_FRAGMENT="#${query#*\#}" ;;
    *) PAGE_QUERY=$query; PAGE_QUERY_FRAGMENT="" ;;
  esac
}

PAGE_QUERY_FRAGMENT=""
resolve_spec "$PAGE_SPEC"
PAGE_QUERY=${PAGE_QUERY#\?}
[[ -f $PAGE_PATH ]] || die "page not found: $PAGE_PATH"
PAGE_URL="file://$(urlencode_path "$PAGE_PATH")"

if [[ -z $BASE ]]; then
  BASE=$(basename "$PAGE_PATH")
  BASE=${BASE%.html}
  BASE=${BASE%.htm}
fi
[[ -n $BASE ]] || die "empty output basename"

[[ -x $CHROME_BIN ]] || die "Chrome not found or not executable: $CHROME_BIN (set CHROME_BIN)"
command -v "$NODE_BIN" >/dev/null 2>&1 || die "Node.js not found: $NODE_BIN (set NODE_BIN)"
[[ -f $SHOT_JS ]] || die "screenshot helper missing: $SHOT_JS"

mkdir -p "$OUT_DIR" || die "cannot create output directory: $OUT_DIR"
OUT_DIR=$(cd "$OUT_DIR" && pwd -P)

# Two sizes with the same width would silently overwrite each other.
seen_widths=""
for size in "${SIZES[@]}"; do
  w=${size%x*}
  case " $seen_widths " in
    *" $w "*) usage_die "two rendered sizes share width ${w}px; output names would collide (${BASE}-${w}.png)" ;;
  esac
  seen_widths="$seen_widths $w"
done

# ------------------------------------------------------------------- helpers
build_url() {
  local w=$1 h=$2 q=$PAGE_QUERY
  q=${q#\?}
  if [[ -n $q ]]; then
    printf '%s?%s&w=%s&h=%s%s' "$PAGE_URL" "$q" "$w" "$h" "$PAGE_QUERY_FRAGMENT"
  else
    printf '%s?w=%s&h=%s%s' "$PAGE_URL" "$w" "$h" "$PAGE_QUERY_FRAGMENT"
  fi
}

png_dims() {
  local f=$1 out
  [[ -s $f ]] || return 0
  if command -v sips >/dev/null 2>&1; then
    out=$(sips -g pixelWidth -g pixelHeight "$f" 2>/dev/null \
      | awk -F': ' '/pixelWidth:/{w=$2} /pixelHeight:/{h=$2} END{if (w != "" && h != "") printf "%sx%s", w, h}')
    if [[ -n $out ]]; then
      printf '%s\n' "$out"
      return 0
    fi
  fi
  # Fallback: parse `file` output ("PNG image data, 2048 x 1400, ...").
  file -b "$f" 2>/dev/null | sed -n 's/^PNG image data, \([0-9][0-9]*\) x \([0-9][0-9]*\).*/\1x\2/p'
}

run_shot() {
  local w=$1 h=$2 out=$3 log=$4
  local url cpid wpid rc=0 timeout_marker="$log.timeout"
  local exp_w=$((w * SCALE))
  local exp_h=$((h * SCALE))
  url=$(build_url "$w" "$h")
  LAST_URL=$url
  rm -f "$timeout_marker" "$out"

  "$NODE_BIN" "$SHOT_JS" "$url" "$w" "$h" "$SCALE" "$out" "$BUDGET" >"$log" 2>&1 &
  cpid=$!

  (
    sleep "$RENDER_TIMEOUT"
    if kill -0 "$cpid" 2>/dev/null; then
      : >"$timeout_marker"
      kill -TERM "$cpid" 2>/dev/null || true
      sleep 2
      kill -KILL "$cpid" 2>/dev/null || true
    fi
  ) &
  wpid=$!

  wait "$cpid" || rc=$?
  kill "$wpid" 2>/dev/null || true
  wait "$wpid" 2>/dev/null || true

  if [[ -f $timeout_marker ]]; then
    printf 'render.sh: screenshot timed out after %ss\n' "$RENDER_TIMEOUT" >"$log"
    return 124
  fi
  if [[ $rc -eq 0 && ! -s $out ]]; then
    printf 'render.sh: helper exited 0 but wrote no screenshot\n' >>"$log"
    return 1
  fi
  return "$rc"
}

print_log_tail() {
  local log=$1 lines=30
  [[ -s $log ]] || return 0
  printf '  --- chrome log (last %s lines) ---\n' "$lines" >&2
  tail -n "$lines" "$log" | sed 's/^/  /' >&2
  printf '  ---------------------------------\n' >&2
}

# ------------------------------------------------------------- temp profile
TMP_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/infibooth-render.XXXXXX")
PROFILE_DIR="$TMP_ROOT/chrome-profile"

cleanup() {
  if [[ $KEEP_PROFILE -eq 1 ]]; then
    printf 'render.sh: kept temp files: %s\n' "$TMP_ROOT" >&2
  else
    rm -rf "$TMP_ROOT" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- rendering
printf 'render.sh: %s\n' "$PAGE_PATH"
if [[ -n $PAGE_QUERY ]]; then
  printf '           query: %s\n' "$PAGE_QUERY"
else
  printf '           query: (none)\n'
fi
printf '           scale %sx, settle %sms, output %s\n' "$SCALE" "$BUDGET" "$OUT_DIR"

failures=0
rendered=0
for size in "${SIZES[@]}"; do
  w=${size%x*}
  h=${size#*x}
  exp_w=$((w * SCALE))
  exp_h=$((h * SCALE))
  out="$OUT_DIR/${BASE}-${w}.png"
  log="$TMP_ROOT/chrome-${w}x${h}.log"

  printf '  -> %s (%sx%s @ %sx, expect %sx%s)\n' "$out" "$w" "$h" "$SCALE" "$exp_w" "$exp_h"
  if [[ ${RENDER_VERBOSE:-0} == 1 ]]; then
    printf '     url: %s\n' "$(build_url "$w" "$h")"
  fi

  # Never let a stale file from an earlier run pass validation.
  rm -f "$out"

  rc=0
  run_shot "$w" "$h" "$out" "$log" || rc=$?

  actual=$(png_dims "$out")

  if [[ $actual == "${exp_w}x${exp_h}" ]]; then
    if [[ $rc -ne 0 ]]; then
      printf '  WARN chrome exited %s but the screenshot is valid (stderr noise?)\n' "$rc" >&2
    fi
    printf '  OK   %s  %s\n' "$actual" "$out"
    rendered=$((rendered + 1))
  else
    failures=$((failures + 1))
    printf '  url: %s\n' "$LAST_URL" >&2
    if [[ -z $actual ]]; then
      printf '  FAIL no readable PNG produced (chrome exit %s)\n' "$rc" >&2
    else
      printf '  FAIL wrong size: got %s, expected %sx%s (chrome exit %s)\n' "$actual" "$exp_w" "$exp_h" "$rc" >&2
    fi
    print_log_tail "$log"
  fi
done

printf 'render.sh: %s/%s screenshots OK\n' "$rendered" "${#SIZES[@]}"
if [[ $failures -ne 0 ]]; then
  printf 'render.sh: FAILED (%s of %s sizes)\n' "$failures" "${#SIZES[@]}" >&2
  exit 1
fi
exit 0
