#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat >&2 <<'USAGE'
Usage: scripts/fetch-ios-app.sh <workflow-run-id> [options]

Downloads the unsigned hskwidget.app built by .github/workflows/ios-kmp.yml
on a macOS runner (Apple's linker, valid chained fixups) and stages it under:

  iosApp/ios-artifacts/app/hskwidget.app

The app is unsigned. Sign and install it locally with xcross, for example:

  XCROSS_APP_GROUP=group.net.vertex8.hskwidgetassist2 \
    xcross swift install --app iosApp/ios-artifacts/app/hskwidget.app \
    --udid <device-udid> -v

Firebase: the CI build embeds a placeholder GoogleService-Info.plist so the
build can run without secrets. The app calls FirebaseApp.configure() at
launch, so before signing you must put the real plist into the bundle. Pass it
with --firebase-plist, or place it at iosApp/hskwidget/GoogleService-Info.plist
and it is picked up automatically. The script replaces the placeholder in the
downloaded .app; it never modifies the source tree.

Options:
  --destination <dir>        Base directory (defaults to <repo>/iosApp)
  --repo <owner/name>        GitHub repository (defaults to the 'origin' remote)
  --firebase-plist <path>    Real GoogleService-Info.plist to embed
  --udid <device-udid>       Only used to print the exact install command
  -h, --help                 Show this help

Find the workflow run id with:
  gh run list --workflow ios-kmp.yml --repo <owner/name>
USAGE
}

if [[ $# -lt 1 ]]; then
  usage
  exit 2
fi

run_id="$1"
shift

destination=""
repo=""
firebase_plist=""
udid="<device-udid>"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --destination)
      [[ $# -ge 2 ]] || { echo "Error: --destination requires a value" >&2; exit 2; }
      destination="$2"
      shift 2
      ;;
    --repo)
      [[ $# -ge 2 ]] || { echo "Error: --repo requires a value" >&2; exit 2; }
      repo="$2"
      shift 2
      ;;
    --firebase-plist)
      [[ $# -ge 2 ]] || { echo "Error: --firebase-plist requires a value" >&2; exit 2; }
      firebase_plist="$2"
      shift 2
      ;;
    --udid)
      [[ $# -ge 2 ]] || { echo "Error: --udid requires a value" >&2; exit 2; }
      udid="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown argument: $1" >&2
      usage
      exit 2
      ;;
  esac
done

if ! command -v gh >/dev/null 2>&1; then
  echo "Error: GitHub CLI (gh) is required but was not found on PATH." >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "Error: curl is required but was not found on PATH." >&2
  exit 1
fi

if ! command -v unzip >/dev/null 2>&1; then
  echo "Error: unzip is required but was not found on PATH." >&2
  exit 1
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Derive the repository slug from the 'origin' remote unless overridden.
if [[ -z "$repo" ]]; then
  remote_url="$(git -C "$repo_root" remote get-url origin 2>/dev/null || true)"
  case "$remote_url" in
    *github.com[:/]*)
      repo="${remote_url#*github.com[:/]}"
      ;;
  esac
  repo="$(echo "$repo" | sed -E 's#^/##; s#\.git$##')"
  if [[ ! "$repo" =~ ^[^/]+/[^/]+$ ]]; then
    echo "Error: could not derive the repository slug from 'origin' ($remote_url)." >&2
    echo "       Pass it explicitly with --repo <owner/name>." >&2
    exit 1
  fi
fi

ios_dir="${destination:-$repo_root/iosApp}"
artifact_dir="$ios_dir/ios-artifacts/app"

mkdir -p "$artifact_dir"

echo "Resolving unsigned iOS app artifact for workflow run $run_id from $repo ..."
artifact_line="$(gh api "repos/$repo/actions/runs/$run_id/artifacts?per_page=100" \
  --jq '.artifacts[] | select(.name | startswith("hskwidget-unsigned-debug-")) | select(.expired | not) | "\(.id) \(.name)"' \
  | head -n 1 || true)"

if [[ -z "$artifact_line" ]]; then
  echo "Error: no unexpired hskwidget-unsigned-debug-* artifact found for run $run_id." >&2
  echo "       Make sure the ios-kmp.yml run reached the 'Upload unsigned iOS app artifact' step." >&2
  exit 1
fi

artifact_id="${artifact_line%% *}"
artifact_name="${artifact_line#* }"
echo "Downloading artifact $artifact_name (id $artifact_id) ..."

# Download the artifact zip directly with retries. `gh run download` can fail
# with "unexpected EOF" on slow/flaky connections; curl retries cleanly.
token="${GH_TOKEN:-${GITHUB_TOKEN:-$(gh auth token)}}"
zip_path="$(mktemp "${TMPDIR:-/tmp}/ios-app-artifact.XXXXXX.zip")"
trap 'rm -f "$zip_path"' EXIT

curl -fL --retry 8 --retry-all-errors --retry-delay 3 --connect-timeout 20 \
  -H "Authorization: Bearer $token" \
  -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/$repo/actions/artifacts/$artifact_id/zip" \
  -o "$zip_path"

rm -rf "$artifact_dir"
mkdir -p "$artifact_dir"
unzip -q "$zip_path" -d "$artifact_dir"

# actions/upload-artifact wraps the uploaded file in its own zip, and the
# workflow uploads hskwidget-unsigned-debug.app.zip (a ditto archive, used to
# preserve symlinks and executable bits across macOS -> Linux). Unwrap it.
nested_zip="$(find "$artifact_dir" -maxdepth 2 -type f -name '*.app.zip' -print -quit)"
if [[ -n "$nested_zip" ]]; then
  unzip -q "$nested_zip" -d "$artifact_dir"
  rm -f "$nested_zip"
fi

app_path="$(find "$artifact_dir" -type d -name 'hskwidget.app' -print -quit)"
if [[ -z "$app_path" ]]; then
  echo "Error: downloaded artifact does not contain hskwidget.app" >&2
  exit 1
fi

# Normalize the path (unzip may create a nested directory).
app_path="$(cd "$app_path/.." && pwd)/$(basename "$app_path")"

# unzip usually restores modes, but make sure the executable bits survived the
# macOS -> Linux round-trip; signing and installation fail on non-executables.
chmod +x "$app_path/hskwidget" 2>/dev/null || true
find "$app_path" -type f \( -name '*.appex' -o -path '*/Frameworks/*.framework/*' \) \
  -not -name '*.plist' -not -name '*.h' -not -name '*.modulemap' \
  -exec chmod +x {} + 2>/dev/null || true
find "$app_path" -maxdepth 2 -type f -path '*/PlugIns/*.appex/*' -exec chmod +x {} + 2>/dev/null || true

# Embed the real Firebase configuration, replacing the CI placeholder.
if [[ -z "$firebase_plist" && -f "$repo_root/iosApp/hskwidget/GoogleService-Info.plist" ]]; then
  firebase_plist="$repo_root/iosApp/hskwidget/GoogleService-Info.plist"
fi

if [[ -n "$firebase_plist" ]]; then
  if [[ ! -f "$firebase_plist" ]]; then
    echo "Error: Firebase plist not found: $firebase_plist" >&2
    exit 1
  fi
  cp "$firebase_plist" "$app_path/GoogleService-Info.plist"
  echo "Embedded Firebase configuration from $firebase_plist"
else
  echo "WARNING: no real GoogleService-Info.plist was provided." >&2
  echo "         The bundle still has the CI placeholder and FirebaseApp.configure()" >&2
  echo "         will abort at launch. Re-run with --firebase-plist <path> or put the" >&2
  echo "         real file at iosApp/hskwidget/GoogleService-Info.plist." >&2
fi

echo "Unsigned iOS app installed:"
echo "  $app_path"
echo
echo "Sign, install and launch (xcross on Linux):"
echo "  XCROSS_APP_GROUP=group.net.vertex8.hskwidgetassist2 \\"
echo "    xcross swift install --app \"$app_path\" --udid $udid -v"
