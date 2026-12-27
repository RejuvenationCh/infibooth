#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_NAME="InfiBooth"
APP_BUNDLE="$SCRIPT_DIR/dist/${APP_NAME}.app"
ICON_SRC="$ROOT_DIR/assets/icons/InfiBooth.icns"

BUNDLE_GPHOTO2=1
for arg in "$@"; do
  case "$arg" in
    --no-bundle-gphoto2)
      BUNDLE_GPHOTO2=0
      ;;
    -h|--help)
      echo "Usage: bash macos-swift/build_swift_app.sh [--no-bundle-gphoto2]"
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "[INFO] Building native Swift release binary..."
cd "$SCRIPT_DIR"
swift build -c release --arch arm64

BIN_PATH="$(swift build -c release --arch arm64 --show-bin-path)/${APP_NAME}"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "[ERROR] Built binary not found at $BIN_PATH" >&2
  exit 1
fi

rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"
if [[ -f "$ICON_SRC" ]]; then
  cp "$ICON_SRC" "$APP_BUNDLE/Contents/Resources/InfiBooth.icns"
fi

if [[ "$BUNDLE_GPHOTO2" -eq 1 ]]; then
  if ! command -v gphoto2 >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
      echo "[INFO] gphoto2 not found. Installing via Homebrew..."
      HOMEBREW_ASK=0 HOMEBREW_NO_AUTO_UPDATE=1 NONINTERACTIVE=1 brew install gphoto2
    else
      echo "[ERROR] gphoto2 and Homebrew were not found. Run 'bash setup.sh' or install Homebrew + gphoto2, or pass --no-bundle-gphoto2." >&2
      exit 1
    fi
  fi

  GPHOTO2_BIN="$(command -v gphoto2)"
  GPHOTO_DST="$APP_BUNDLE/Contents/Resources/gphoto2"
  BREW_PREFIX=""
  if command -v brew >/dev/null 2>&1; then
    BREW_PREFIX="$(brew --prefix 2>/dev/null || true)"
  fi

  echo "[INFO] Bundling relocatable gphoto2 runtime from $GPHOTO2_BIN..."
  /usr/bin/python3 - "$GPHOTO2_BIN" "$GPHOTO_DST" "$BREW_PREFIX" <<'PY'
import glob
import os
import shutil
import stat
import subprocess
import sys

gphoto2_bin = os.path.realpath(sys.argv[1])
dst_root = sys.argv[2]
brew_prefix = sys.argv[3]

bin_dir = os.path.join(dst_root, "bin")
lib_dir = os.path.join(dst_root, "lib")
camlibs_dir = os.path.join(dst_root, "camlibs")
iolibs_dir = os.path.join(dst_root, "iolibs")
for d in (bin_dir, lib_dir, camlibs_dir, iolibs_dir):
    os.makedirs(d, exist_ok=True)


def run_cmd(args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def parse_otool_deps(macho_path):
    out = run_cmd(["otool", "-L", macho_path])
    lines = out.splitlines()[1:]
    deps = []
    # Skip the library's own LC_ID_DYLIB line when inspecting a dylib/so.
    own_id = None
    try:
        id_out = run_cmd(["otool", "-D", macho_path]).splitlines()
        if len(id_out) >= 2:
            own_id = id_out[1].strip()
    except subprocess.CalledProcessError:
        pass
    for idx, line in enumerate(lines):
        dep = line.strip().split(" (")[0]
        if idx == 0 and own_id and dep == own_id:
            continue
        deps.append(dep)
    return deps


def parse_rpaths(macho_path):
    out = run_cmd(["otool", "-l", macho_path])
    rpaths = []
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if "cmd LC_RPATH" in line:
            for j in range(i + 1, min(i + 6, len(lines))):
                s = lines[j].strip()
                if s.startswith("path "):
                    rpaths.append(s[len("path "):].split(" (")[0])
                    break
    return rpaths


def is_system_dep(dep):
    return dep.startswith("/usr/lib/") or dep.startswith("/System/Library/")


def resolve_dep_path(dep, src_file):
    src_dir = os.path.dirname(os.path.realpath(src_file))
    if dep.startswith("@loader_path/"):
        cand = os.path.normpath(os.path.join(src_dir, dep[len("@loader_path/"):]))
        if os.path.exists(cand):
            return cand
    if dep.startswith("@executable_path/"):
        cand = os.path.normpath(os.path.join(os.path.dirname(gphoto2_bin), dep[len("@executable_path/"):]))
        if os.path.exists(cand):
            return cand
    if dep.startswith("@rpath/"):
        rel = dep[len("@rpath/"):]
        for rp in parse_rpaths(src_file):
            expanded = rp.replace("@loader_path", src_dir).replace("@executable_path", os.path.dirname(gphoto2_bin))
            cand = os.path.normpath(os.path.join(expanded, rel))
            if os.path.exists(cand):
                return cand
        search_dirs = [src_dir]
        if brew_prefix:
            search_dirs.append(os.path.join(brew_prefix, "lib"))
            search_dirs.extend(glob.glob(os.path.join(brew_prefix, "opt", "*", "lib")))
        for sd in search_dirs:
            cand = os.path.join(sd, rel)
            if os.path.exists(cand):
                return cand
        raise RuntimeError(f"Could not resolve {dep} referenced by {src_file}")
    if os.path.exists(dep):
        return dep
    raise RuntimeError(f"Dependency path does not exist: {dep} (referenced by {src_file})")


def find_libgphoto2_plugin_dirs():
    lib_roots = []
    if brew_prefix:
        opt_lib = os.path.join(brew_prefix, "opt", "libgphoto2", "lib")
        if os.path.isdir(opt_lib):
            lib_roots.append(opt_lib)
    for dep in parse_otool_deps(gphoto2_bin):
        if "libgphoto2." in os.path.basename(dep) and os.path.exists(dep):
            lib_roots.append(os.path.dirname(os.path.realpath(dep)))

    cam_dir = None
    io_dir = None
    for root in lib_roots:
        for cand in sorted(glob.glob(os.path.join(root, "libgphoto2", "*")), reverse=True):
            if os.path.isfile(os.path.join(cand, "ptp2.so")):
                cam_dir = cand
                break
        for cand in sorted(glob.glob(os.path.join(root, "libgphoto2_port", "*")), reverse=True):
            if os.path.isfile(os.path.join(cand, "usb1.so")):
                io_dir = cand
                break
        if cam_dir and io_dir:
            break
    if not cam_dir or not io_dir:
        raise RuntimeError(f"Could not locate libgphoto2 camlibs/iolibs under {lib_roots}")
    return cam_dir, io_dir


def copy_writable(src, dst):
    shutil.copy2(os.path.realpath(src), dst)
    mode = os.stat(dst).st_mode
    os.chmod(dst, mode | stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)


src_camlibs, src_iolibs = find_libgphoto2_plugin_dirs()

# Copy executable and all camera / port driver plugins.
bundled_bin = os.path.join(bin_dir, "gphoto2")
copy_writable(gphoto2_bin, bundled_bin)

plugin_pairs = []
for src_so in sorted(glob.glob(os.path.join(src_camlibs, "*.so"))):
    dst_so = os.path.join(camlibs_dir, os.path.basename(src_so))
    copy_writable(src_so, dst_so)
    plugin_pairs.append((src_so, dst_so))

for src_so in sorted(glob.glob(os.path.join(src_iolibs, "*.so"))):
    dst_so = os.path.join(iolibs_dir, os.path.basename(src_so))
    copy_writable(src_so, dst_so)
    plugin_pairs.append((src_so, dst_so))

# Discover and copy every non-system transitive dylib dependency.
bundled_dylibs = {}  # basename -> (src_realpath, dst_path)
queue = [(gphoto2_bin, bundled_bin)] + list(plugin_pairs)
processed_sources = set()

while queue:
    src_file, _ = queue.pop(0)
    src_real = os.path.realpath(src_file)
    if src_real in processed_sources:
        continue
    processed_sources.add(src_real)
    for dep in parse_otool_deps(src_real):
        if is_system_dep(dep):
            continue
        dep_name = os.path.basename(dep)
        resolved = os.path.realpath(resolve_dep_path(dep, src_real))
        if dep_name not in bundled_dylibs:
            dst_dylib = os.path.join(lib_dir, dep_name)
            copy_writable(resolved, dst_dylib)
            bundled_dylibs[dep_name] = (resolved, dst_dylib)
            queue.append((resolved, dst_dylib))


def rewrite_macho(dst_path, self_id, dep_prefix):
    args = ["install_name_tool"]
    if self_id:
        args.extend(["-id", self_id])
    changed = bool(self_id)
    for dep in parse_otool_deps(dst_path):
        if is_system_dep(dep):
            continue
        dep_name = os.path.basename(dep)
        if dep_name not in bundled_dylibs:
            raise RuntimeError(f"Unbundled dependency {dep} in {dst_path}")
        target = f"{dep_prefix}/{dep_name}"
        if dep != target:
            args.extend(["-change", dep, target])
            changed = True
    if changed:
        args.append(dst_path)
        res = subprocess.run(args, capture_output=True, text=True)
        if res.returncode != 0:
            sys.stderr.write(res.stderr)
            raise RuntimeError(f"install_name_tool failed for {dst_path}")


rewrite_macho(bundled_bin, None, "@executable_path/../lib")
for name, (_, dst_dylib) in sorted(bundled_dylibs.items()):
    rewrite_macho(dst_dylib, f"@loader_path/{name}", "@loader_path")
for _, dst_so in plugin_pairs:
    rewrite_macho(dst_so, f"@loader_path/{os.path.basename(dst_so)}", "@loader_path/../lib")

# Verify zero external / Homebrew / @rpath references remain across all bundled Mach-O files.
all_files = [bundled_bin] + [p for _, p in bundled_dylibs.values()] + [p for _, p in plugin_pairs]
leaks = []
for f in all_files:
    for dep in parse_otool_deps(f):
        if is_system_dep(dep):
            continue
        if dep.startswith("@executable_path/../lib/"):
            rel = dep[len("@executable_path/../lib/"):]
            if not os.path.isfile(os.path.join(lib_dir, rel)):
                leaks.append((f, dep, "missing bundled target"))
        elif dep.startswith("@loader_path/../lib/"):
            rel = dep[len("@loader_path/../lib/"):]
            if not os.path.isfile(os.path.join(lib_dir, rel)):
                leaks.append((f, dep, "missing bundled target"))
        elif dep.startswith("@loader_path/"):
            rel = dep[len("@loader_path/"):]
            if not os.path.isfile(os.path.join(os.path.dirname(f), rel)):
                leaks.append((f, dep, "missing sibling target"))
        else:
            leaks.append((f, dep, "non-relocatable external path"))

if leaks:
    for f, dep, reason in leaks:
        print(f"[ERROR] Relocation leak in {f}: {dep} ({reason})", file=sys.stderr)
    sys.exit(1)

print(
    f"[INFO] Bundled gphoto2: 1 binary, {len(bundled_dylibs)} dylibs, "
    f"{len(glob.glob(os.path.join(camlibs_dir, '*.so')))} camlibs, "
    f"{len(glob.glob(os.path.join(iolibs_dir, '*.so')))} iolibs (0 external leaks)."
)
PY

  # Ad-hoc sign every modified Mach-O file before signing the outer .app bundle.
  sign_quiet() {
    local err
    if ! err="$(codesign "$@" 2>&1)"; then
      printf '%s\n' "$err" >&2
      return 1
    fi
  }
  while IFS= read -r -d '' macho; do
    sign_quiet --force --sign - "$macho"
  done < <(find "$GPHOTO_DST/lib" "$GPHOTO_DST/camlibs" "$GPHOTO_DST/iolibs" -type f \( -name '*.dylib' -o -name '*.so' \) -print0)
  sign_quiet --force --sign - "$GPHOTO_DST/bin/gphoto2"
fi

APP_VERSION="$(sed -n 's/.*appVersion[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$SCRIPT_DIR/Sources/InfiBoothCore/AppPaths.swift" | head -n 1)"
if [[ -z "$APP_VERSION" ]]; then
  echo "[ERROR] Could not read AppPaths.appVersion from Sources/InfiBoothCore/AppPaths.swift" >&2
  exit 1
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>InfiBooth</string>
  <key>CFBundleDisplayName</key><string>InfiBooth</string>
  <key>CFBundleExecutable</key><string>InfiBooth</string>
  <key>CFBundleIdentifier</key><string>local.photobooth.app</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>${APP_VERSION}</string>
  <key>CFBundleVersion</key><string>${APP_VERSION}</string>
  <key>CFBundleIconFile</key><string>InfiBooth.icns</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSCameraUsageDescription</key><string>InfiBooth uses the camera for live preview and photo capture.</string>
</dict>
</plist>
PLIST

if [[ -f "$SCRIPT_DIR/.oauth.env" ]]; then
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.oauth.env"
  if [[ -n "${INFIBOOTH_GOOGLE_CLIENT_ID:-}" ]]; then
    /usr/libexec/PlistBuddy -c "Add :InfiBoothGoogleClientID string ${INFIBOOTH_GOOGLE_CLIENT_ID}" "$APP_BUNDLE/Contents/Info.plist"
    if [[ -n "${INFIBOOTH_GOOGLE_CLIENT_SECRET:-}" ]]; then
      /usr/libexec/PlistBuddy -c "Add :InfiBoothGoogleClientSecret string ${INFIBOOTH_GOOGLE_CLIENT_SECRET}" "$APP_BUNDLE/Contents/Info.plist"
    fi
    echo "[INFO] Bundling Google OAuth client from .oauth.env"
  fi
fi

plutil -lint "$APP_BUNDLE/Contents/Info.plist" >/dev/null

if ! SIGN_ERR="$(codesign --force --deep --sign - "$APP_BUNDLE" 2>&1)"; then
  printf '%s\n' "$SIGN_ERR" >&2
  exit 1
fi
codesign --verify --deep --strict "$APP_BUNDLE"

if [[ "$BUNDLE_GPHOTO2" -eq 1 ]]; then
  GPHOTO_DST="$APP_BUNDLE/Contents/Resources/gphoto2"
  echo "[INFO] Smoke-testing bundled gphoto2 runtime..."
  GPHOTO_VER_OUT="$(CAMLIBS="$GPHOTO_DST/camlibs" IOLIBS="$GPHOTO_DST/iolibs" "$GPHOTO_DST/bin/gphoto2" --version)"
  echo "[INFO] Bundled runtime: ${GPHOTO_VER_OUT%%$'\n'*}"
  CAMERAS_OUT="$(CAMLIBS="$GPHOTO_DST/camlibs" IOLIBS="$GPHOTO_DST/iolibs" "$GPHOTO_DST/bin/gphoto2" --quiet --list-cameras)"
  if ! grep -qi "Sony" <<< "$CAMERAS_OUT"; then
    echo "[ERROR] Bundled gphoto2 failed to load camera drivers from $GPHOTO_DST/camlibs" >&2
    exit 1
  fi
  CAMLIBS="$GPHOTO_DST/camlibs" IOLIBS="$GPHOTO_DST/iolibs" "$GPHOTO_DST/bin/gphoto2" --quiet --auto-detect >/dev/null
  echo "[INFO] Bundled gphoto2 smoke test passed (camlibs + iolibs loaded cleanly)."
fi

echo "[INFO] Built native Swift app: $APP_BUNDLE ($(du -sh "$APP_BUNDLE" | awk '{print $1}'))"
