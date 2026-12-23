#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat >&2 <<'USAGE'
Usage: scripts/fetch-ios-artifact.sh <workflow-run-id> [options]

Downloads the crossPlatform iOS ARM64 framework artifact built by
.github/workflows/ios-debug.yml and installs it under iosApp/:

  iosApp/Frameworks/crossPlatform.framework        (framework binary)
  iosApp/KotlinMultiplatformLinkedPackage/         (synthetic Swift package)
  iosApp/compose-resources/                        (compiled Compose resources)

The compose resources directory is copied verbatim into the .app bundle by
xcross (`swift.resources` in xcross_project.yaml). Artifacts produced before
the resources were added to the workflow fall back to the local Gradle output
if it exists.

Options:
  --destination <dir>   Base directory (defaults to <repo>/iosApp)
  --repo <owner/name>   GitHub repository (defaults to the 'origin' remote)
  -h, --help            Show this help

The script is intentionally bash-based so it can be invoked from fish:
  bash scripts/fetch-ios-artifact.sh <run-id>

Find the workflow run id with:
  gh run list --workflow ios-debug.yml --repo <owner/name>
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
# Handles both https://github.com/owner/repo.git and git@github.com:owner/repo.git
if [[ -z "$repo" ]]; then
  remote_url="$(git -C "$repo_root" remote get-url origin 2>/dev/null || true)"
  case "$remote_url" in
    *github.com[:/]*)
      repo="${remote_url#*github.com[:/]}"
      ;;
  esac
  # Normalize to owner/name and strip a trailing .git
  repo="$(echo "$repo" | sed -E 's#^/##; s#\.git$##')"
  if [[ ! "$repo" =~ ^[^/]+/[^/]+$ ]]; then
    echo "Error: could not derive the repository slug from 'origin' ($remote_url)." >&2
    echo "       Pass it explicitly with --repo <owner/name>." >&2
    exit 1
  fi
fi

ios_dir="${destination:-$repo_root/iosApp}"
artifact_dir="$ios_dir/ios-artifacts"
framework_dir="$ios_dir/Frameworks"
package_dir="$ios_dir/KotlinMultiplatformLinkedPackage"

mkdir -p "$artifact_dir" "$framework_dir"

echo "Resolving iOS KMP artifact for workflow run $run_id from $repo ..."
artifact_line="$(gh api "repos/$repo/actions/runs/$run_id/artifacts?per_page=100" \
  --jq '.artifacts[] | select(.name | startswith("crossPlatform-ios-arm64-debug-")) | select(.expired | not) | "\(.id) \(.name)"' \
  | head -n 1 || true)"

if [[ -z "$artifact_line" ]]; then
  echo "Error: no unexpired crossPlatform-ios-arm64-debug-* artifact found for run $run_id." >&2
  exit 1
fi

artifact_id="${artifact_line%% *}"
artifact_name="${artifact_line#* }"
echo "Downloading artifact $artifact_name (id $artifact_id) ..."

# Download the artifact zip directly with retries. `gh run download` can fail
# with "unexpected EOF" on slow/flaky connections; curl retries cleanly.
token="${GH_TOKEN:-${GITHUB_TOKEN:-$(gh auth token)}}"
zip_path="$(mktemp "${TMPDIR:-/tmp}/ios-kmp-artifact.XXXXXX.zip")"
trap 'rm -f "$zip_path"' EXIT

curl -fL --retry 8 --retry-all-errors --retry-delay 3 --connect-timeout 20 \
  -H "Authorization: Bearer $token" \
  -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/$repo/actions/artifacts/$artifact_id/zip" \
  -o "$zip_path"

rm -rf "$artifact_dir"
mkdir -p "$artifact_dir"
unzip -q "$zip_path" -d "$artifact_dir"

framework_path="$(find "$artifact_dir" -type d -name 'crossPlatform.framework' -print -quit)"
package_path="$(find "$artifact_dir" -type d -name 'KotlinMultiplatformLinkedPackage' -print -quit)"

if [[ -z "$framework_path" ]]; then
  echo "Error: downloaded artifact does not contain crossPlatform.framework" >&2
  exit 1
fi

if [[ -z "$package_path" ]]; then
  echo "Error: downloaded artifact does not contain KotlinMultiplatformLinkedPackage" >&2
  exit 1
fi

rm -rf "$framework_dir/crossPlatform.framework"
rm -rf "$package_dir"

cp -R "$framework_path" "$framework_dir/crossPlatform.framework"
cp -R "$package_path" "$package_dir"

# Compose resources are staged into the app bundle verbatim by xcross as
# compose-resources/composeResources/<package> (what the Xcode copy script
# phase used to do on macOS).
compose_dir="$ios_dir/compose-resources/composeResources"
rm -rf "$ios_dir/compose-resources"
mkdir -p "$compose_dir"

install_resource_package() {
  local package="$1"
  local local_fallback="$2"
  local found

  found="$(find "$artifact_dir" -type d -name "$package" -print -quit)"
  if [[ -z "$found" ]]; then
    if [[ -d "$local_fallback" ]]; then
      echo "Warning: artifact has no $package resources; using local Gradle output:" >&2
      echo "  $local_fallback" >&2
      found="$local_fallback"
    else
      echo "Error: artifact does not contain $package resources." >&2
      echo "       Re-run the ios-debug.yml workflow or run:" >&2
      echo "       ./gradlew -PskipAndroidGoogleServices :crossPlatform:assembleIosArm64MainResources :hsktextviews:assembleIosArm64MainResources" >&2
      exit 1
    fi
  fi

  cp -R "$found" "$compose_dir/$package"
}

install_resource_package "fr.berliat.hskwidget" \
  "$repo_root/crossPlatform/build/generated/compose/resourceGenerator/assembledResources/iosArm64Main/composeResources/fr.berliat.hskwidget"
install_resource_package "fr.berliat.hsktextviews" \
  "$repo_root/hsktextviews/build/generated/compose/resourceGenerator/assembledResources/iosArm64Main/composeResources/fr.berliat.hsktextviews"

echo "iOS framework installed:"
echo "  $framework_dir/crossPlatform.framework"
echo "Swift package installed:"
echo "  $package_dir"
echo "Compose resources installed:"
echo "  $ios_dir/compose-resources/composeResources/fr.berliat.hskwidget"
echo "  $ios_dir/compose-resources/composeResources/fr.berliat.hsktextviews"
echo
echo "Next (xcross on Linux, from the repo root):"
echo "  xcross swift build --configuration debug"
echo
echo "Notes for consuming the artifact:"
echo "  - FRAMEWORK_SEARCH_PATHS on the hskwidget and"
echo "    HskFlashcardsWidgetExtension targets includes \$(SRCROOT)/Frameworks,"
echo "    so xcross resolves and links the static crossPlatform framework."
echo "  - On macOS/Xcode, set OVERRIDE_KOTLIN_BUILD_IDE_SUPPORTED=YES to skip"
echo "    the Gradle phase (the framework is found via FRAMEWORK_SEARCH_PATHS"
echo "    or BUILT_PRODUCTS_DIR)."
echo "  - KotlinMultiplatformLinkedPackage is where the pbxproj's"
echo "    XCLocalSwiftPackageReference expects it (relative to iosApp/)."