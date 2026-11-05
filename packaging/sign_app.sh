#!/bin/bash
#
# Sign the built InfiBooth.app honestly and record the result.
#
# Usage: bash packaging/sign_app.sh [--notarize]
#
# Behaviour:
#  * Uses a real "Developer ID Application" identity when one is configured via
#    PHOTOBOOTH_CODESIGN_IDENTITY or auto-detected, with hardened runtime and a
#    secure timestamp; verifies the signature afterwards.
#  * Otherwise re-signs ad-hoc ("-") for local integrity only and states clearly
#    that Developer ID signing/notarization is pending.
#  * --notarize only runs when a Developer ID signature was made AND
#    PHOTOBOOTH_NOTARY_PROFILE names a configured notarytool profile; then it
#    submits, waits, staples and verifies.
#  * Never disables Gatekeeper, never strips quarantine attributes, never uses
#    sudo and never pretends that an ad-hoc signature is distribution-ready.
#
# Writes dist/InfiBooth-<version>-arm64-signing.txt with the observed status.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PYTHON="${PHOTOBOOTH_PYTHON:-$ROOT/.venv/bin/python}"
APP="$ROOT/dist/InfiBooth.app"
DO_NOTARIZE=false
if [ "${1:-}" = '--notarize' ]; then
    DO_NOTARIZE=true
fi

cd "$ROOT"

if [ ! -d "$APP" ]; then
    echo "ERROR: $APP is missing. Run: bash packaging/build_app.sh" >&2
    exit 1
fi

VERSION="$("$PYTHON" -c 'from libs.version import APP_VERSION; print(APP_VERSION)')"
STATUS_FILE="$ROOT/dist/InfiBooth-${VERSION}-arm64-signing.txt"
IDENTITIES="$(security find-identity -v -p codesigning 2>/dev/null || true)"
DEVELOPER_ID="$(
    printf '%s\n' "$IDENTITIES" \
        | sed -n 's/.*"\(Developer ID Application: [^"]*\)".*/\1/p' \
        | head -1
)"
CONFIGURED_IDENTITY="${PHOTOBOOTH_CODESIGN_IDENTITY:-}"
IDENTITY="$CONFIGURED_IDENTITY"
SIGNING_KIND='ad-hoc'
if [ -n "$IDENTITY" ]; then
    SIGNING_KIND='developer-id (configured)'
elif [ -n "$DEVELOPER_ID" ]; then
    IDENTITY="$DEVELOPER_ID"
    SIGNING_KIND='developer-id (detected)'
fi

echo "[INFO] codesigning identities found:"
printf '%s\n' "$IDENTITIES" | sed 's/^/  /'
echo "[INFO] Selected signing mode: $SIGNING_KIND${IDENTITY:+ ($IDENTITY)}"

if [ "$SIGNING_KIND" = 'ad-hoc' ]; then
    echo "[INFO] No Developer ID Application identity is configured; signing ad-hoc for local integrity only."
    echo "[INFO] Developer ID signing and notarization are PENDING (external credentials required)."
    codesign --force --deep --sign - "$APP"
else
    echo "[INFO] Signing with Developer ID identity: $IDENTITY"
    codesign --force --deep --options runtime --timestamp --sign "$IDENTITY" "$APP"
fi

echo "[INFO] Verifying signature..."
if ! codesign --verify --deep --strict --verbose=2 "$APP" 2>"$ROOT/dist/.codesign-verify.log"; then
    echo "ERROR: codesign verification failed:" >&2
    cat "$ROOT/dist/.codesign-verify.log" >&2
    exit 1
fi
rm -f "$ROOT/dist/.codesign-verify.log"

CODESIGN_INFO="$(codesign -dv --verbose=2 "$APP" 2>&1 || true)"
AUTHORITY="$(printf '%s\n' "$CODESIGN_INFO" | sed -n 's/^Authority=//p' | head -1)"
TEAM_ID="$(printf '%s\n' "$CODESIGN_INFO" | sed -n 's/^TeamIdentifier=//p' | head -1)"
CODESIGN_VERIFY='pass'

# Gatekeeper assessment: informational only. It is expected to reject an
# unnotarized/self-signed app; that is not treated as a distribution success.
set +e
SPCTL_OUTPUT="$(spctl --assess --type execute --verbose=4 "$APP" 2>&1)"
SPCTL_STATUS=$?
set -e
if [ "$SPCTL_STATUS" -eq 0 ]; then
    GATEKEEPER='accepted (notarized/allowlisted per this Mac)'
else
    GATEKEEPER="rejected (expected until Developer ID + notarization): $(printf '%s' "$SPCTL_OUTPUT" | tr '\n' ' ' | cut -c1-200)"
fi

NOTARY_STATUS='pending (no Developer ID/notarization credentials configured)'
if [ "$DO_NOTARIZE" = true ]; then
    if [ "$SIGNING_KIND" = 'ad-hoc' ]; then
        echo "ERROR: --notarize requires a Developer ID signature; notarization was NOT attempted." >&2
        NOTARY_STATUS='failed-requested-but-no-developer-id'
        exit 1
    fi
    if [ -z "${PHOTOBOOTH_NOTARY_PROFILE:-}" ]; then
        echo "ERROR: --notarize requires PHOTOBOOTH_NOTARY_PROFILE (notarytool keychain profile)." >&2
        NOTARY_STATUS='failed-requested-but-no-notary-profile'
        exit 1
    fi
    ZIP="$ROOT/dist/InfiBooth-${VERSION}-arm64-notarize.zip"
    rm -f "$ZIP"
    echo "[INFO] Submitting for notarization with profile: $PHOTOBOOTH_NOTARY_PROFILE"
    ditto -c -k --keepParent "$APP" "$ZIP"
    xcrun notarytool submit "$ZIP" --keychain-profile "$PHOTOBOOTH_NOTARY_PROFILE" --wait
    xcrun stapler staple "$APP"
    xcrun stapler validate "$APP"
    rm -f "$ZIP"
    NOTARY_STATUS='notarized and stapled (verified by stapler validate)'
    set +e
    SPCTL_OUTPUT="$(spctl --assess --type execute --verbose=4 "$APP" 2>&1)"
    SPCTL_STATUS=$?
    set -e
    if [ "$SPCTL_STATUS" -eq 0 ]; then
        GATEKEEPER='accepted'
    else
        GATEKEEPER="rejected: $(printf '%s' "$SPCTL_OUTPUT" | tr '\n' ' ' | cut -c1-200)"
    fi
fi

{
    echo 'InfiBooth signing status'
    echo "version: $VERSION"
    echo "app: $APP"
    echo "signing_mode: $SIGNING_KIND"
    echo "identity: ${IDENTITY:-none (ad-hoc)}"
    echo "authority: ${AUTHORITY:-none}"
    echo "team_id: ${TEAM_ID:-none}"
    echo "codesign_verify: $CODESIGN_VERIFY"
    echo "gatekeeper_assessment: $GATEKEEPER"
    echo "notarization: $NOTARY_STATUS"
    echo "developer_id_available: $([ -n "$DEVELOPER_ID" ] && echo yes || echo no)"
    echo "notary_profile_configured: $([ -n "${PHOTOBOOTH_NOTARY_PROFILE:-}" ] && echo yes || echo no)"
    echo "# spctl output is informational; ad-hoc/unsigned local builds are not"
    echo "# distribution-ready and Gatekeeper was NOT modified or bypassed."
} > "$STATUS_FILE"

echo "[INFO] Signature verified ($SIGNING_KIND)."
echo "[INFO] Gatekeeper: $GATEKEEPER"
echo "[INFO] Notarization: $NOTARY_STATUS"
echo "[INFO] Status written to: $STATUS_FILE"
