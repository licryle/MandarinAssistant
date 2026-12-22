# iOS Build Guide — Local (NixOS) vs CI Split

This repository splits the Kotlin Multiplatform / iOS build across two hosts:

| Host | What it does |
|------|--------------|
| **Linux (NixOS, this machine)** | Fast local feedback: unit tests, pure-Kotlin module compilation, klib cross-compilation. **No** iOS framework linking. |
| **GitHub Actions `macos-latest`** | Builds `crossPlatform.framework` (with `googledrivebackup` exported) and the synthetic `KotlinMultiplatformLinkedPackage`, uploads them as an artifact. |

## Why the split

`crossPlatform` and `googledrivebackup` declare SwiftPM dependencies
(`swiftPMDependencies { ... }`: Firebase, GoogleSignIn,
GoogleAPIClientForREST_Drive). Those register a `swiftPMImport` cinterop that
**cannot cross-compile from Linux** ("Cross Compilation with Cinterop Not
Supported"), and the SwiftPM packages themselves need macOS tooling.

`crossPlatform` gates the block at configuration time:

```kotlin
if (isMac && !project.hasProperty("skipSwiftDependencies")) {
    swiftPMDependencies { ... }
}
```

- On Linux the `crossPlatform` block is never evaluated → no cinterop, no warning.
- On macOS CI the block **is** evaluated (the workflow deliberately does *not*
  pass `-PskipSwiftDependencies`, because `iosMain` sources import
  `swiftPMImport` symbols such as `FIRAnalytics`, `GIDGoogleUser`).
- Locally you can force-skip even on macOS with `-PskipSwiftDependencies`.
- `googledrivebackup` is **not** gated yet; on Linux it still prints
  `Cross Compilation with Cinterop Not Supported in Project 'googledrivebackup'`
  (warning only — configuration succeeds). Gating/isolation is deferred.

**Consequence:** a full local `xcross compose build` of `crossPlatform` /
`googledrivebackup` is **not possible on Linux** — their `iosMain` code
references `swiftPMImport` symbols that only exist when the SwiftPM cinterop
is configured (macOS only). Empirically confirmed: `Unresolved reference
'swiftPMImport'` / `GIDGoogleUser`.

## Local fast feedback (fish)

Enter the dev shell (flake provides JDK, Android SDK, Kotlin/Native, xcross):

```fish
cd ~/Projects/MandarinAssistant
nix develop
```

(`.envrc` uses `use flake`; if your fish session has the direnv hook, the
environment loads automatically on `cd`. The shell hook creates the
`.gradle/toolchains/jdk21|jdk25` symlinks referenced by
`org.gradle.java.installations.paths` in `gradle.properties` — those paths are
local-only; CI ignores missing entries and provisions JDK 21 via
`actions/setup-java` + foojay.)

Inside the dev shell:

```fish
# Unit tests (JVM)
./gradlew :crossPlatform:testDebugUnitTest

# Pure-Kotlin iOS klibs cross-compile fine on Linux
./gradlew :hsktextviews:compileKotlinIosArm64 :pinyin4kot:compileKotlinIosArm64

# Sanity: configuration is clean (no cinterop warnings)
./gradlew :crossPlatform:help :googledrivebackup:help
```

Notes:

- `kotlin.native.ignoreDisabledTargets=true` means Apple targets are skipped
  for `crossPlatform`/`googledrivebackup` on Linux; only the pure-Kotlin
  modules above produce `.klib`s.
- The generated database `database_generation/output/Mandarin_Assistant.db`
  is LFS-tracked; `copyGeneratedDatabase` runs for any task matching
  `preBuild*`/`generate*`/`*Package*`, so keep it present (it is, via
  `git lfs pull`).

### Optional: user-namespace sandbox for xcross

For the parts of the Xcode flow that work on Linux, the established pattern is
a `unshare -Ur -m` user-namespace sandbox that bind-mounts a `plutil`-augmented
`/usr/bin`, sets `XCODEPROJ_PATH=iosApp/hskwidget.xcodeproj`, then runs
`./gradlew --stop && xcross compose build` (see `ios-build-split-notes.md`,
*Environment*). This cannot substitute for the macOS CI build of
`crossPlatform` (see limitation above).

## CI: build the iOS framework

Workflow: `.github/workflows/ios-kmp.yml` — `macos-latest`, triggered by
`workflow_dispatch` and `v*` tags, `concurrency` with `cancel-in-progress`.
It checks out with `lfs: true` + submodules, stubs the Firebase plist (the
`verifyIosFirebase` gate requires it), sets `XCODEPROJ_PATH` so the synthetic
Swift package is generated into `iosApp/KotlinMultiplatformLinkedPackage`,
then runs:

```
:crossPlatform:compileKotlinIosArm64
:crossPlatform:generateSyntheticLinkageSwiftPMImportProjectForLinkageForCli
:crossPlatform:linkDebugFrameworkIosArm64
:crossPlatform:assembleIosArm64MainResources
:hsktextviews:assembleIosArm64MainResources
```

and uploads `crossPlatform-ios-arm64-debug-<sha>` (framework + package +
compiled Compose resources for `fr.berliat.hskwidget` and
`fr.berliat.hsktextviews`, 30-day retention).

Trigger and watch from the CLI:

```fish
# Dispatch on the current branch
gh workflow run ios-kmp.yml

# Or push a v* tag to build automatically
# git tag v0.x.y ; git push origin v0.x.y

gh run list --workflow ios-kmp.yml
gh run watch            # follows the newest run
gh run view <run-id> --log
```

## Download the artifact into iosApp

```fish
bash scripts/fetch-ios-artifact.sh <run-id>
# optional: --destination <dir>, --repo <owner/name>
```

The script (bash, so it runs from fish without conversion) downloads the
artifact with `gh run download` and installs:

- `iosApp/Frameworks/crossPlatform.framework` — the built framework
  (`googledrivebackup` is exported inside it; there is no separate framework
  binary for that module).
- `iosApp/KotlinMultiplatformLinkedPackage/` — the synthetic Swift package the
  pbxproj's `XCLocalSwiftPackageReference` resolves (relative to `iosApp/`).
- `iosApp/compose-resources/composeResources/fr.berliat.hskwidget/` and
  `.../fr.berliat.hsktextviews/` — compiled Compose resources copied verbatim
  into the `.app` bundle by xcross (`swift.resources` in
  `xcross_project.yaml`). Artifacts from older runs without resources fall back
  to the local Gradle output when present.

All three locations are gitignored.

### Building the app on Linux with xcross

`iosApp/hskwidget.xcodeproj` has `FRAMEWORK_SEARCH_PATHS =
$(SRCROOT)/Frameworks` on the `hskwidget` and
`HskFlashcardsWidgetExtension` targets, so xcross finds the static
`crossPlatform.framework` staged by the fetch script. SwiftPM dependencies
(Firebase, GoogleSignIn, GoogleAPIClientForREST_Drive) are resolved from
`KotlinMultiplatformLinkedPackage` and built/embedded by xcross; custom
pbxproj Run Script phases are skipped (Compose resources are supplied through
`xcross_project.yaml` instead).

From the repo root:

```fish
source .direnv/flake-profile-a5d5b61aa8a61b7d9d765e1daf971a9a578f1cfa.rc
export HOME=/home/licryle GRADLE_USER_HOME=/home/licryle/.gradle KONAN_DATA_DIR=/home/licryle/.konan

# Preflight: project, scheme, toolchain, SDK
xcross swift doctor

# Debug build (produces the .app without signing)
xcross swift build --configuration debug -v
```

Signing (App Store Connect API key already stored at
`~/.config/xcross/appstoreconnect.json`; development install needs a device):

```fish
xcross auth

# App Store IPA (release only)
xcross swift build --configuration release --ipa --export-method app-store

# Or sign for a connected device
xcross swift build --configuration debug --sign --udid <UDID>
```

Notes:

- App Groups entitlements require the portal's App Group ID
  (`group.net.vertex8.hskwidgetassist2`); with an App Store Connect key set
  `XCROSS_APP_GROUP` (development team signing) or pass the appropriate
  entitlement config. Crashlytics dSYM upload script phase is skipped.
- The static `crossPlatform` archive links via the Clang module map; transitive
  dynamic SPM frameworks (Firebase, GoogleSignIn) are built and embedded
  automatically by xcross.
- `xcross swift build` does not run Kotlin/Native compilers, so it avoids the
  Linux-unsupported `swiftPMImport` cinterop. It consumes the CI-built
  framework instead.

### Consuming the prebuilt framework in Xcode

Xcode normally rebuilds the framework through the KMP Gradle phase in the
pbxproj (`./gradlew :crossPlatform:embedAndSignAppleFrameworkForXcode`) and
finds the result via `BUILT_PRODUCTS_DIR`. To use the CI-built framework
instead:

1. Place `crossPlatform.framework` into the app's `BUILT_PRODUCTS_DIR`
   (the script stages it at `iosApp/Frameworks/`, which is on
   `FRAMEWORK_SEARCH_PATHS`).
2. Set `OVERRIDE_KOTLIN_BUILD_IDE_SUPPORTED=YES` in the build settings so the
   pbxproj Gradle phase is skipped.

On a real macOS checkout you do **not** need any of this — the normal
Xcode/SwiftPM linkage (Firebase, GoogleSignIn, GoogleAPIClientForREST_Drive)
works unchanged.

## Env compatibility (local ↔ CI)

- `HOME`, `GRADLE_USER_HOME` (`~/.gradle`), `KONAN_DATA_DIR` (`~/.konan`) are
  used as-is locally; CI caches `~/.konan` with `actions/cache` (`~` is
  expanded by `@actions/glob`, verified) and Gradle caches via
  `gradle/actions/setup-gradle`.
- JDK: local dev shell provides Temurin 25 (Gradle) + 21 (toolchain for
  `pinyin4kot`/`hsktextviews` via `jvmToolchain(21)`); CI provisions Temurin
  21 with `actions/setup-java`.