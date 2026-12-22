# iOS Build Guide — Local (NixOS) vs CI Split

This repository splits the Kotlin Multiplatform / iOS build across two hosts:

| Host | What it does |
|------|--------------|
| **Linux (NixOS, this machine)** | Fast local feedback: unit tests, pure-Kotlin module compilation, klib cross-compilation, and signing/installing an already-built `.app`. **No** iOS app linking (see the ld64.lld note below). |
| **GitHub Actions `macos-latest`** | Builds `crossPlatform.framework` (with `googledrivebackup` exported), the synthetic `KotlinMultiplatformLinkedPackage`, and a complete **unsigned** `hskwidget.app` with Apple's linker. Uploads both artifacts. |

**Scope:** this guide covers debug testing on a physical device only. Release
packaging and App Store upload are a separate project and are not documented
here.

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
:crossPlatform:copyGeneratedDatabase
```

It then uploads two artifacts (both 30-day retention, sha-based names so a
re-run replaces them):

- `crossPlatform-ios-arm64-debug-<sha>` — the framework, the synthetic Swift
  package, and the compiled Compose resources (for Linux consumption).
- `hskwidget-unsigned-debug-<sha>` — a `ditto`-zipped, **unsigned**
  `hskwidget.app` built with `xcodebuild` and Apple's linker.

The app build stages the framework into `iosApp/Frameworks`, sets
`OVERRIDE_KOTLIN_BUILD_IDE_SUPPORTED=YES` (skip the Gradle phase inside Xcode),
`SKIP_CRASHLYTICS_UPLOAD=YES` (the Firebase plist is a placeholder), and
`CODE_SIGNING_ALLOWED=NO` / `CODE_SIGNING_REQUIRED=NO` so no team or
certificate is needed on the runner. It also sets `ENABLE_DEBUG_DYLIB=NO`:
Xcode 16+ otherwise puts Debug code into `hskwidget.debug.dylib` and
`*.debug.dylib` inside extensions, which xcross's signer rejects as
"unknown nested Mach-O code".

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
artifact with `curl` (with retries; `gh run download` can fail with unexpected
EOF on slow links) and installs:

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

## Device tunnel (prerequisite for signing, install and debugging)

Everything device-side — `xcross swift install`, `dvt launch`, `syslog`,
`crash pull` — talks to the iPhone over an iOS 17+ **RemoteXPC tunnel** (RSD),
which is created and served by `pymobiledevice3 remote tunneld` running as
**root** on this host.

### Check the tunnel

The tunneld REST API on `127.0.0.1:49151` lists the live tunnels:

```fish
curl -s http://127.0.0.1:49151/
# → {"00008030-001C2CD0117B402E":[{"tunnel-address":"fd7a:9268:461e::1",
#    "tunnel-port":55170,"interface":"usbmux-…-USB", …}]}
```

If that returns JSON with your UDID, the tunnel is up — `tunnel-address` and
`tunnel-port` are the `--rsd` values the pymobiledevice3 commands below need.

### Start it if it is down

Preferred, from the repo root (needs sudo; automates Developer Disk Image
mount + `start-tunnel` + ensures `tunneld` is running, and leaves the
long-lived tunnel processes running after it exits):

```fish
sudo xcross tunnel
```

Manual fallback — restart the REST daemon in the background:

```fish
sudo python3 -m pymobiledevice3 remote tunneld --protocol tcp &
```

`xcross swift install/run` do **not** need a manual tunnel step: they poll
`http://127.0.0.1:49151/` and, when the tunnel list is empty, ask tunneld to
create one on demand (`GET /start-tunnel?udid=…`). They only fail if tunneld
itself is not running — i.e. the symptom is "waiting for RSD tunnel" forever.

### Warning: do not kill the running tunneld

The working tunnel on this host is backed by root `sudo … pymobiledevice3
remote tunneld --protocol tcp` processes (check with
`ps aux | grep tunneld`). Kill them only after starting a replacement
(`sudo xcross tunnel` or the manual fallback above), and re-check
`curl -s http://127.0.0.1:49151/` before the next install.

## Download, sign and install the unsigned app (device debug)

This is the route that actually launches on a device. The `.app` is compiled on
`macos-latest` with Apple's linker, then signed and installed locally with
xcross. Use this instead of linking the app on Linux. Signing/install needs
the tunnel up (section above).

```fish
# Find the newest run and its id
gh run list --workflow ios-kmp.yml --limit 5

# Download + stage the unsigned app; embed the real Firebase plist
bash scripts/fetch-ios-app.sh <run-id> --udid 00008030-001C2CD0117B402E
# optional: --firebase-plist /path/to/GoogleService-Info.plist
#           --destination <dir>  --repo <owner/name>
```

The script downloads `hskwidget-unsigned-debug-<sha>`, unzips it to
`iosApp/ios-artifacts/app/hskwidget.app`, restores executable bits, and replaces
the CI placeholder `GoogleService-Info.plist` with the real one. It looks for
`iosApp/hskwidget/GoogleService-Info.plist` automatically; that path is
gitignored, so copy it from your macOS checkout or pass `--firebase-plist`.
**The app calls `FirebaseApp.configure()` at launch; without the real plist it
aborts.**

The CI build sets `ENABLE_DEBUG_DYLIB=NO`, so `hskwidget.app` and the
extensions contain single executables (no `*.debug.dylib`). xcross's in-process
signer rejects debug dylibs as "unknown nested Mach-O code"; keep that setting
off for any app artifact you intend to sign with xcross.

Sign and install (the App Store Connect key is at
`~/.config/xcross/appstoreconnect.json`; App Groups need
`group.net.vertex8.hskwidgetassist2`):

```fish
XCROSS_APP_GROUP=group.net.vertex8.hskwidgetassist2 \
  xcross swift install \
  --app iosApp/ios-artifacts/app/hskwidget.app \
  --udid 00008030-001C2CD0117B402E -v
```

Launch and watch (get the live `--rsd` values from the tunneld API first, see
"Device tunnel" above):

```fish
curl -s http://127.0.0.1:49151/   # → tunnel-address / tunnel-port for the UDID

python3 -m pymobiledevice3 developer dvt launch \
  --rsd fd7a:9268:461e::1 55170 \
  net.vertex8.hskwidgetassist --udid 00008030-001C2CD0117B402E

# Verify it is really running — dvt launch can print a DeviceProcessControl
# error even when the app launches fine, so never trust its exit status:
python3 -m pymobiledevice3 developer dvt proclist \
  --rsd fd7a:9268:461e::1 55170 --udid 00008030-001C2CD0117B402E | grep hskwidget

# Live logs:
python3 -m pymobiledevice3 syslog live --udid 00008030-001C2CD0117B402E

# If it dies, pull the crash report
python3 -m pymobiledevice3 crash pull /tmp/opencode/crashes \
  --udid 00008030-001C2CD0117B402E -m 'hskwidget-.*'
```

### Why the app is not linked on Linux

`ld64.lld` 21.1.8 fails on this link with:

```
ld64.lld: error: rebase target address 0x701137a71348 does not fit into chained fixup.
             Re-link with -no_fixup_chains
```

Adding `-no_fixup_chains` makes the link succeed but writes 123 malformed
`__objc_selrefs` entries (host-like addresses such as `0x710a63dfe078`). dyld
then crashes before `main` in `dyld4::PrebuiltObjC` / `strlen` while walking
selector references. Apple's linker on `macos-latest` emits valid chained
fixups, so the cloud-built app avoids the bug entirely. Do not re-add
`-no_fixup_chains` to `project.pbxproj`.

The local xcross commands are still useful for **framework-only** checks and
for inspecting the build, but `xcross swift build` of the app will hit the lld
bug:

```fish
source .direnv/flake-profile-a5d5b61aa8a61b7d9d765e1daf971a9a578f1cfa.rc
export HOME=/home/licryle GRADLE_USER_HOME=/home/licryle/.gradle KONAN_DATA_DIR=/home/licryle/.konan

xcross swift doctor
xcross swift build --configuration debug -v   # link fails on Linux; use CI for the app
```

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
works unchanged. The Crashlytics dSYM phase now honours
`SKIP_CRASHLYTICS_UPLOAD=YES`, which is what the CI app build sets (the
placeholder plist is not a real Firebase project).

## Env compatibility (local ↔ CI)

- `HOME`, `GRADLE_USER_HOME` (`~/.gradle`), `KONAN_DATA_DIR` (`~/.konan`) are
  used as-is locally; CI caches `~/.konan` with `actions/cache` (`~` is
  expanded by `@actions/glob`, verified) and Gradle caches via
  `gradle/actions/setup-gradle`.
- JDK: local dev shell provides Temurin 25 (Gradle) + 21 (toolchain for
  `pinyin4kot`/`hsktextviews` via `jvmToolchain(21)`); CI provisions Temurin
  21 with `actions/setup-java`.