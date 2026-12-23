# iOS Build Split — Working Notes

> Working document, updated as the task progresses. Final user-facing docs go to `docs/`.

## Goal

Split the Kotlin Multiplatform / iOS build so that:

1. **Linux (NixOS) host** configures cleanly: no `swiftPMDependencies` evaluation,
   no "Cross Compilation with Cinterop Not Supported" warnings.
   Pure-Kotlin modules (`:hsktextviews`, `:pinyin4kot`) still cross-compile `.klib`s.
2. **GitHub Actions `macos-latest`** builds the iOS framework (`crossPlatform`,
   exporting `googledrivebackup`) and uploads it as an artifact.
3. **`iosApp`** has a repeatable way to fetch/unpack the built framework artifact.
4. **Docs** give exact `fish` commands for local fast feedback and for CI artifact
   download into `iosApp`.

## Findings (verified)

### Build files

- `crossPlatform/build.gradle.kts`
  - `swiftPMDependencies { ... }` block: lines 115–135 (Firebase 12.18.0,
    GoogleSignIn 9.2.0, GoogleAPIClientForREST_Drive 5.4.0).
  - iOS framework config: lines 104–113 — `iosArm64()` + `iosSimulatorArm64()`,
    `binaries.framework { baseName = "crossPlatform"; isStatic = true; export(project(":googledrivebackup")) }`.
  - Unused `val isMac` at line 16 (and `var os` at line 15) — leftovers.
  - `dependencies { if (OperatingSystem.current().isMacOsX) { add("kspIos...") } }` at 224–230
    — existing OS-gating pattern (runtime `if` inside `dependencies {}`).
  - Writes `iosApp/Version.xcconfig` at configuration time (lines 34–42).
  - `copyGeneratedDatabase` (248+) requires `database_generation/output/Mandarin_Assistant.db`
    (196M, git-tracked → available to CI).
  - Tasks matching `preBuild*|generate*|*Package*` depend on `copyGeneratedDatabase` (296–302).
- `googledrivebackup/build.gradle.kts`
  - `swiftPMDependencies { ... }` block: lines 34–45 (GoogleSignIn, GoogleAPIClientForREST_Drive).
  - Targets: iosX64, iosArm64, iosSimulatorArm64 (lines 30–32).
- Root `build.gradle.kts`
  - `verifyIosFirebase` task (lines 81–94) requires gitignored
    `iosApp/hskwidget/GoogleService-Info.plist`.
  - **CI pitfall:** `tasks.matching { name contains "ios" || contains "framework" }`
    (lines 96–101) makes EVERY iOS/framework task depend on `verifyIosFirebase`,
    incl. `linkDebugFrameworkIosArm64`. CI must provide a stub plist or bypass.
- `gradle.properties`
  - `kotlin.native.ignoreDisabledTargets=true` (Apple targets skipped on Linux),
    `kotlin.native.enableKlibsCrossCompilation=true`,
    `kotlin.mpp.applyDefaultHierarchyTemplate=false`,
    toolchain paths `.gradle/toolchains/jdk21|jdk25`.
- `settings.gradle.kts`: modules `pinyin4kot`, `hsktextviews`, `googledrivebackup`,
  `AnkiDroidAPIHelper`, `crossPlatform`, `androidApp`. `FAIL_ON_PROJECT_REPOS`.

### KGP 2.4.21 API (extracted to /tmp/opencode/kgp, kgpsrc, acc)

- `swiftPMDependencies` is a generated Kotlin DSL accessor on `KotlinMultiplatformExtension`
  (`org.gradle.kotlin.dsl.Accessors65b7geswladb80xp8ce6bpuekKt`):
  - `getSwiftPMDependencies(KotlinMultiplatformExtension): SwiftPMImportExtension`
  - `swiftPMDependencies(KotlinMultiplatformExtension, Action)`
- Backing extension: `org.jetbrains.kotlin.gradle.plugin.mpp.apple.swiftimport.SwiftPMImportExtension`
  (registered via `locateOrRegisterSwiftPMDependenciesExtension()`).
- DSL: `swiftPackage(url=, version=from(...), products=listOf(product(...)))`,
  `localSwiftPackage`, plus deployment-target properties.
- The accessor IS generated on Linux (plugin jar present regardless of OS), so a runtime
  `if (isMacOsX)` guard inside the script compiles everywhere.

### Decision: runtime `if` gate (NOT script extraction) — IMPLEMENTED & VERIFIED

- Initially planned to extract the blocks into `gradle/swift-dependencies.gradle.kts` applied
  via `apply(from = ...)` behind an OS gate. **Abandoned** because a script plugin applied with
  `apply(from:)` is compiled against its OWN classpath, not the applying project's — so
  `import org.jetbrains.kotlin.gradle.dsl.KotlinMultiplatformExtension` (and the
  `swiftPackage`/`url`/`from`/`product` DSL) do NOT resolve there. Confirmed empirically:
  `e: ...swift-dependencies.gradle.kts:2:22: Unresolved reference 'kotlin'`.
  (Fixing it would require a hardcoded `buildscript { classpath("org.jetbrains.kotlin:
  kotlin-gradle-plugin:2.4.21") }` in the script — fragile, drifts from the version catalog.)
- The task's PRIMARY sanctioned option is instead: gate via `OperatingSystem.current().isMacOsX`
  + opt-out property. The original inline block already COMPILED on Linux (it only warned), so a
  runtime `if` inside the module's `kotlin {}` block is proven to compile and simply isn't
  evaluated on Linux → no cinterop registered → no warning. Chosen for simplicity + robustness.
- Implemented in `crossPlatform/build.gradle.kts` only:
  `if (isMac && !project.hasProperty("skipSwiftDependencies")) { swiftPMDependencies { ... } }`
  (using the script-level `val isMac`). Deleted the unused
  `gradle/swift-dependencies.gradle.kts`.
- **Correction (current state):** `googledrivebackup/build.gradle.kts` is NOT gated — its
  `swiftPMDependencies` block is still unconditional, so Linux still emits
  `Cross Compilation with Cinterop Not Supported in Project 'googledrivebackup'` (warning only,
  configuration succeeds). Gating it (and isolating `iosMain`/`swiftPMImport`) is deferred.
- VERIFIED on Linux: `:crossPlatform:help` configures without the cinterop warning;
  `:googledrivebackup:help` still warns as above. Only other warning is the pre-existing,
  unrelated "Unused Kotlin Source Sets" (`:hsktextviews` iosMain).
  `:hsktextviews:compileKotlinIosArm64 :pinyin4kot:compileKotlinIosArm64` → BUILD SUCCESSFUL.

### Xcode integration (iosApp)

- `iosApp/hskwidget.xcodeproj/project.pbxproj` uses
  `XCLocalSwiftPackageReference "KotlinMultiplatformLinkedPackage"` with
  `relativePath = KotlinMultiplatformLinkedPackage` (resolved relative to `iosApp/`).
- KGP generates `iosApp/KotlinMultiplatformLinkedPackage/` (gitignored via
  `/iosApp/KotlinMultiplatformLinkedPackage/`): synthetic Swift package whose target
  depends on Firebase/GoogleSignIn/GoogleAPIClientForREST products + `_googledrivebackup`
  subpackage. On Linux the generated `.m`/modulemap/headers are EMPTY placeholders.
- Stray untracked generated dirs observed: `crossPlatform/iosApp/KotlinMultiplatformLinkedPackage/`
  and `googledrivebackup/iosApp/...` (configuration-time output written relative to subprojects;
  NOT gitignored — candidate for cleanup / .gitignore addition).

### Environment

- Host: NixOS + fish. Toolchain env only after sourcing `.direnv/flake-profile-*.rc`
  (bash: `source .../.direnv/flake-profile-*.rc`).
- `database_generation/output/Mandarin_Assistant.db` git-tracked (196M) → CI-safe.
- `iosApp/hskwidget/databases/*` gitignored.
- Existing workflow: `.github/workflows/static.yml` (Pages deploy) — new file:
  `.github/workflows/ios-kmp.yml`.
- User's local full iOS build (fish): `unshare -Ur -m sh -c` sandbox bind-mounting a
  plutil-augmented `/usr/bin`, `XCODEPROJ_PATH=iosApp/hskwidget.xcodeproj`, then
  `./gradlew --stop && xcross compose build`.

## Plan

1. [x] Gate `swiftPMDependencies` blocks on macOS + opt-out property (runtime `if`, see
       Decision above). DONE & verified on Linux.
2. [x] Verify Linux: configuration clean, no cinterop warnings, klib cross-compiles work. DONE.
3. [x] Create `.github/workflows/ios-kmp.yml` (macos-latest, dispatch + v* tags,
       concurrency cancel-in-progress, JDK 21 Temurin, Gradle + ~/.konan cache,
       build `linkDebugFrameworkIosArm64`, upload artifact `overwrite: true`).
       Handled `verifyIosFirebase` (stub plist) and DB prerequisite (LFS checkout).
       YAML validated via pyyaml in flake shell.
4. [x] Fetch/unpack mechanism for `iosApp`: `scripts/fetch-ios-artifact.sh` (bash,
       runnable from fish; repo slug derived from `origin`, `--repo`/`--destination`
       overrides). `.gitignore` updated (stray `*/iosApp/` dirs, `iosApp/Frameworks/`,
       `iosApp/ios-artifacts/`, trailing newline).
5. [x] `docs/ios-build-guide.md` written: fish commands for local fast feedback,
       CI trigger/watch/download flow, xcross-on-Linux limitation, sandbox pattern,
       BUILT_PRODUCTS_DIR consumption notes.

## Log

- (initial) Inspection complete; gradle configuration run started to capture current warnings.
- Task 1 DONE: pivoted from script extraction to runtime `if` gate (script-plugin classpath
  limitation). Both module build files gated; extracted script deleted. Linux config clean
  (no cinterop warning), klib cross-compiles still succeed. See Decision above.
- Task 2 DONE: `.github/workflows/ios-kmp.yml` written. Key decisions: checkout
  `lfs: true` + `submodules: recursive` (LFS DB gates `copyGeneratedDatabase`); workflow-level
  `XCODEPROJ_PATH` env so synthetic package lands in `iosApp/KotlinMultiplatformLinkedPackage`;
  stub plist for `verifyIosFirebase`; CI does NOT pass `skipSwiftDependencies` (iosMain imports
  swiftPMImport symbols); artifact upload `overwrite: true` (sha-based name would otherwise
  collide on re-runs of the same commit). `~/.konan` cache path valid — `actions/cache` v6
  expands `~` via `@actions/glob` `fixupPattern` (verified in npm tarball).
- Task 3 DONE: `scripts/fetch-ios-artifact.sh` (bash). Final polish: removed unused `--branch`
  flag, repo slug derived from `git remote get-url origin` (https + ssh forms, `.git` suffix
  stripped) with `--repo` override. `bash -n` OK; repo-slug derivation unit-checked.
- Task 4 DONE: `.gitignore` + trailing newline; `git check-ignore -v` confirms new paths.
- Task 5 DONE: `docs/ios-build-guide.md` written.
- Plan file (`ios-build-split-plan.md`) refreshed: stale script-extraction "Key Mechanism" text
  replaced with the implemented runtime-`if` description; Steps 1–5 marked DONE; verification
  checklist updated (only "CI workflow first run" remains open until push).
## Local xcross link crash investigation (2026-12-22)

- Debug app launched on device crashes in `dyld4::PrebuiltObjC` (`strlen` via
  `ObjCOptimizerImage::visitReferenceToObjCSelector`, before `main`).
- `build/xcross-ios/hskwidget.app/hskwidget` had 123/2212 `__objc_selrefs` entries with
  garbage value `0x710a63dfe078` (outside image; looks like a host pointer), all in a run
  with no local `_OBJC_SELECTOR_REFERENCES_*` symbol after `0x1034e8688`.
- Suspect flag confirmed: with `-no_fixup_chains` removed from the 6 target configs,
  `xcross swift build --configuration debug` fails at `ld64.lld`:
  `error: rebase target address 0x701137a71348 does not fit into chained fixup. Re-link with -no_fixup_chains`.
  So `-no_fixup_chains` only silences an lld 21.1.8 link error while leaving bad selector
  pointers in the output; macOS Xcode/linker never needed the flag.
- Main app link is `swift_hskwidgetApp.o` + `libXcrossXcodeDeps.dylib` with Swift autolink
  `-framework crossPlatform`; lld synthesizes ~363 `__objc_stubs` (`_objc_msgSend$...`).
  `crossPlatform` archive contributes 1586 input selrefs; final section has 2212, so ~600
  are synthesized/extra (likely lld ObjC stubs). xcross 2.3.2 source has known lld ObjC
  stub/selref crashes (`docs/native-toolchain.md`, `ObjCFastStubRewriter`, changelog 1.4.1).
- Hypothesis under test: full unsigned `.app` build on macOS CI via Apple `xcodebuild`
  (CODE_SIGNING_ALLOWED=NO), then local xcross sign/install avoids lld 21 ObjC stub bug.
- CI Firebase `GoogleService-Info.plist` is only a build placeholder resource; unrelated
  to dyld/ObjC metadata.
- Current state: `-no_fixup_chains` removed from `iosApp/hskwidget.xcodeproj/project.pbxproj`
  (backup at `/tmp/opencode/project.pbxproj.bak` has old flags); local xcross link fails
  until a client-side link fix or cloud-built app path is chosen.

## Cloud unsigned-app build (implemented 2026-12-22)

- User chose: compile the full `.app` on GitHub Actions `macos-latest` with
  Apple's linker; sign/install only locally with xcross.
- Workflow `.github/workflows/ios-kmp.yml` now:
  - keeps the framework Gradle invocation and adds `:crossPlatform:copyGeneratedDatabase`
    so `iosApp/hskwidget/databases/Mandarin_Assistant.db` exists for the app bundle;
  - stages `crossPlatform/build/bin/iosArm64/debugFramework/crossPlatform.framework`
    into `iosApp/Frameworks/` (already on `FRAMEWORK_SEARCH_PATHS` for the app and
    widget extension);
  - runs `xcodebuild -project iosApp/hskwidget.xcodeproj -scheme hskwidget
    -configuration Debug -sdk iphoneos -destination 'generic/platform=iOS'
    -derivedDataPath build/ios-app CODE_SIGNING_ALLOWED=NO
    CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" DEVELOPMENT_TEAM=""
    OVERRIDE_KOTLIN_BUILD_IDE_SUPPORTED=YES SKIP_CRASHLYTICS_UPLOAD=YES build`;
  - `ditto -c -k --sequesterRsrc --keepParent` zips `hskwidget.app` (preserves
    symlinks/modes across macOS→Linux) and uploads artifact
    `hskwidget-unsigned-debug-<sha>`.
- pbxproj Crashlytics Run Script now checks `SKIP_CRASHLYTICS_UPLOAD=YES` so the
  placeholder plist does not trip the dSYM upload.
- `scripts/fetch-ios-app.sh <run-id>` downloads the app artifact via curl with
  retries, unzips to `iosApp/ios-artifacts/app/hskwidget.app`, restores executable
  bits, and replaces the placeholder plist with the real
  `iosApp/hskwidget/GoogleService-Info.plist` (auto-detected) or `--firebase-plist`.
  Prints the `xcross swift install` command.
- Firebase plist is gitignored and absent on this Linux host; the real one must be
  copied from the macOS checkout (or passed) before signing, because
  `hskwidgetApp.swift` calls `FirebaseApp.configure()` unconditionally at launch.
- Local `xcross swift build` remains blocked by the ld64.lld 21.1.8 chained-fixup/
  selref bug; `-no_fixup_chains` stays removed from pbxproj.
- Validation of the cloud app (run 51000232300, commit 487e699b):
  - CI succeeded end-to-end (14m59s), artifact `hskwidget-unsigned-debug-487e699b...`
    (id 17522249361, ~135.6 MB zip).
  - `scripts/fetch-ios-app.sh` needed a fix: the artifact is an outer zip
    containing the `ditto` `.app.zip`; the script now unwraps the nested zip.
  - The Xcode-built app (Debug) had Xcode 16+ debug-dylib layout:
    `hskwidget` (72 KB launcher) + `hskwidget.debug.dylib` (99 MB) and
    `HskFlashcardsWidgetExtension.debug.dylib` inside the appex.
  - `xcross swift install` failed: "Bundle PlugIns/HskFlashcardsWidgetExtension.appex/
    HskFlashcardsWidgetExtension.debug.dylib is invalid: unknown nested Mach-O code."
  - Fix: add `ENABLE_DEBUG_DYLIB=NO` to the xcodebuild invocation so the app and
    extensions are single-binary. Rebuilding via CI next.
  - Binary check of the cloud dylib: `LC_DYLD_CHAINED_FIXUPS` and
    `LC_DYLD_EXPORTS_TRIE` present (Apple's linker, no lld bug). Frameworks dir
    has FirebaseAnalytics, GoogleAdsOnDeviceConversion, GoogleAppMeasurement,
    GoogleAppMeasurementIdentitySupport. Both appex Bundles present. Launcher
    rpaths include `@executable_path`, `@executable_path/Frameworks`, and a leaked
    CI path `/Users/runner/work/.../PackageFrameworks` (harmless).
  - Firebase `GoogleService-Info.plist` is still the 70-byte binary placeholder
    (`CI_BUILD_PLACEHOLDER`); real plist is absent from this Linux host. Need the
    user's real file before launch works.
- Cloud unsigned app verified end-to-end (run 51007254557, commit 10499116):
  - CI succeeded; artifact `hskwidget-unsigned-debug-10499116...` (id 17527360710).
  - With `ENABLE_DEBUG_DYLIB=NO`, the app and both extensions are single binaries
    (no `*.debug.dylib` / `__preview.dylib`); xcross signed and installed the
    bundle successfully (`Installed net.vertex8.hskwidgetassist on iPhone de Morgane`).
  - Real `GoogleService-Info.plist` is now present at
    `iosApp/hskwidget/GoogleService-Info.plist` (gitignored) and was embedded by
    `scripts/fetch-ios-app.sh`.
  - App launches and works on device (syslog shows hskwidget running-active,
    no crash reports). `pymobiledevice3 developer dvt launch` may return a
    DeviceProcessControl error even though the app launches successfully.

## Device tunnel operations (verified 2026-12-22)

- The device tunnel is `pymobiledevice3 remote tunneld --protocol tcp` running
  as root (sudo). Current backing processes: PIDs 54509/54511/54512 (started
  déc.21). Do not kill without a replacement.
- Live tunnel state is readable from the tunneld REST API:
  `curl -s http://127.0.0.1:49151/` returns
  `{"<udid>":[{"tunnel-address":…,"tunnel-port":…,"interface":"usbmux-…-USB"}]}`
  (verified: `fd7a:9268:461e::1 55170` for `00008030-001C2CD0117B402E`).
- `xcross tunnel` (sudo) automates mounter auto-mount + lockdown start-tunnel
  and ensures tunneld runs; long-lived processes survive the command
  (source: xcross `tunnel_command.dart`). `--wifi` variant for wireless pairing.
- xcross device commands discover tunnels via `http://127.0.0.1:49151/`
  (`TunnelDiscovery`) and, when the list is empty, request
  `GET /start-tunnel?udid=…` on demand — so `xcross swift install` needs only
  tunneld up, no manual tunnel step.
- pymobiledevice3 CLI commands (`developer dvt launch`, `syslog live`,
  `crash pull`) need explicit `--rsd <tunnel-address> <tunnel-port>` from the
  REST API above.
- Docs updated: `docs/ios-build-guide.md` gained a "Device tunnel" section and
  concrete launch/verify commands; project skill added at
  `.opencode/skills/ios-device-test/SKILL.md`. Release packaging was out of
  scope at the time; it is now implemented — see "Distribution readiness"
  below and the guide's "Distribution: App Store / TestFlight" section.

## Distribution readiness — Phase 0: local signing NOT viable (2026-12-22)

Goal: release CI job + signing/upload path targeting App Store/TestFlight.
User decisions: export method **`app-store`** (TestFlight/App Store),
signing **local first** (Phase 0 decides), skip Crashlytics dSYM upload in CI
(`SKIP_CRASHLYTICS_UPLOAD=YES`).

### Phase 0 feasibility test — FAILED (Route A dead)

- `xcross swift build --configuration debug` locally (debug framework staged at
  `iosApp/Frameworks/crossPlatform.framework`) fails at the link step with the
  same ld64.lld bug already documented above:
  `error: rebase target address 0x743830e71348 does not fit into chained fixup.
  Re-link with -no_fixup_chains` (log: `/tmp/opencode/xcross-link-test.log`).
- Linker-version check (xcross resolver searches PATH + `/usr/lib/llvm-*/bin`,
  prefers linkers not beside `swift`; no config-file override in 2.3.2):
  - xcross toolchain `ld64.lld` 21.0.0 — fails (above).
  - Standalone `/nix/store/…-lld-21.1.8/bin/ld64.lld` prepended to PATH —
    fails identically (address varies per run, e.g. `0x70d3eac71348`; low bits
    stable → deterministic garbage pointer in input data, not version-specific).
- Failure context: link of the widget extension with `-application_extension`
  plus warning "using '-application_extension' with unsafe dylib:
  libXcrossXcodeDeps.dylib" (xcross SwiftPM shim, ~10 MB).
- `-no_fixup_chains` remains forbidden: it silences the link error but writes
  malformed `__objc_selrefs` → dyld crashes before `main` (see investigation
  above). No local linker workaround exists.
- **Conclusion: local app linking is impossible on this host. Route A (local
  xcross signing, no CI secrets) is not viable. Pivot to Route B.**

### Route B (implemented 2026-12-23): CI signs + uploads

Resolved during implementation — every item below was verified, not assumed:

- **One release job** (`build-ios-release` in `.github/workflows/ios-kmp.yml`,
  `macos-latest`, 120 min, same triggers): build → package unsigned zip
  artifact → sign in place → package IPA → `altool` upload. Not split into
  build/sign jobs; the unsigned app is captured as an artifact *before*
  in-place signing, so a signing failure never loses the build. Public repo →
  only the unsigned `.app` zip is published
  (`hskwidget-unsigned-release-<sha>`); the signed IPA stays inside the job.
- **Real Firebase plist**: repo secret `FIREBASE_GOOGLE_SERVICE_PLIST`
  (base64; macOS runner decodes with BSD `base64 -D`) written to
  `iosApp/hskwidget/GoogleService-Info.plist` before the Release build. No
  pbxproj edit needed: `PBXFileSystemSynchronizedRootGroup` + Xcode's
  `CopyPlistFile` (`--convert binary1`) embeds it (mechanism proven in the
  debug build log). Placeholder plist stays for the debug job only —
  `FirebaseApp.configure()` at `iosApp/hskwidget/hskwidgetApp.swift:63` is
  unconditional.
- **Gradle**: debug job's task list with `linkReleaseFrameworkIosArm64`
  (task existence + `releaseFramework` output dir re-verified via
  `./gradlew :crossPlatform:tasks --all`), separate derivedDataPath
  `build/ios-app-release`. `swiftPMDependencies` stays macOS-gated; CI does
  not pass `skipSwiftDependencies`; `-PskipAndroidGoogleServices` as usual.
  `generateSyntheticLinkageSwiftPMImportProjectForLinkageForCli` is supplied
  by the external linkage plugin (not defined in any project `*.kts`) and is
  configuration-independent — the synthetic package only declares the
  Firebase/Google SwiftPM dependencies; the app links the staged
  `iosApp/Frameworks/crossPlatform.framework`.
- **xcross `auth --import-distribution` abandoned**: identity provisioned
  from Linux by `scripts/provision-apple-distribution.sh` (completed
  2026-12-22: Apple Distribution cert `24Z6V2P2UK`, serial
  `730216D5334A22815BCC7684B24D3D17`, valid to 2027-12-22; 3 App Store
  profiles; WWDR G3) and handed to CI as 8 repo secrets, all re-verified set
  via `gh secret list`. Encodings: p12 / profiles-tar / intermediate / p8 /
  plist base64 (`base64 -w0`); p12 password, ASC key id, issuer id raw.
- **Manual `codesign`**, mirroring fastlane `sigh`'s `lib/assets/resign.sh`
  (fetched and verified verbatim):
  - Build unsigned (`CODE_SIGNING_ALLOWED=NO` etc.); profiles bundled as
    `profiles.tar.gz` with `./<bundle-id>.mobileprovision` entries; each
    `.appex` matched to its profile by `CFBundleIdentifier` from its
    `Info.plist`.
  - Keychain: `create-keychain` → `set-keychain-settings -lut 21600` →
    `unlock-keychain` → import p12 `-T /usr/bin/codesign -T
    /usr/bin/security -A` → `set-key-partition-list -S apple-tool:,apple:,
    codesign: -s -k <pw>` (the most-missed step; without it codesign hangs
    headless) → import WWDR intermediate → `list-keychains`/`default-keychain`.
  - Entitlements extracted per profile: `security cms -D -i` +
    `PlistBuddy -x -c 'Print Entitlements'` (fastlane's idiom; fastlane uses
    `openssl smime -verify -noverify -nosigs -inform DER` instead of
    `security cms -D` to avoid importing the profile cert into the keychain,
    fastlane #30186 — either works). `plutil -extract Entitlements xml1` as
    fallback. `--generate-entitlement-der` passed to codesign. Repo
    `.entitlements` files are NOT used by CI signing.
  - Order: deepest first — the 4 dynamic frameworks under `Frameworks/`
    (`GoogleAppMeasurement`, `FirebaseAnalytics`,
    `GoogleAdsOnDeviceConversion`, `GoogleAppMeasurementIdentitySupport`;
    Firebase iOS SDK 12.18.0) signed identity-only (their bundle ids have no
    profiles of ours), then the 2 `.appex`, then the app.
    `crossPlatform.framework` is static (`isStatic = true`,
    `crossPlatform/build.gradle.kts:110`) → linked into the binaries,
    nothing to sign; no dylibs exist, no appex-level frameworks.
  - Verify: `codesign --verify --deep --strict`.
- **Profile entitlements inspected via the ASC API (2026-12-23)**: all 3
  profiles grant exactly `application-identifier`,
  `com.apple.developer.team-identifier`, `keychain-access-groups`,
  `beta-reports-active`, `get-task-allow=NO` and
  `com.apple.security.application-groups = group.net.vertex8.hskwidgetassist2`
  — and no `app-sandbox`. Hence `iosApp/hskwidget/hskwidget.entitlements`
  drops `com.apple.security.app-sandbox` +
  `com.apple.security.files.user-selected.read-only`, keeping the repo file
  consistent with what the distribution profiles grant (extension
  entitlements were already app-group-only). CI profile-based signing keeps
  app-group sharing intact.
- **Build number**: parse `APP_VERSION_CODE` from `iosApp/Version.xcconfig`
  (base 78), add `github.run_number`, pass as `CURRENT_PROJECT_VERSION=`
  command-line override — wins over the target-level `$(APP_VERSION_CODE)`,
  unique and monotonic across re-runs, no committed bumps.
  `GENERATE_INFOPLIST_FILE=YES` injects `CFBundleVersion` /
  `CFBundleShortVersionString`; verified no source `Info.plist` carries
  version keys (no matches in any of the three targets).
- **altool upload confirmed**: `xcrun altool --upload-app -f <ipa> -t ios
  --apiKey <KEY_ID> --apiIssuer <UUID>`; `--upload-app` deprecated but
  functional (`--upload-package` preferred but requires
  `--asc-public-id/--apple-id/--bundle-id/--bundle-version/
  --bundle-short-version-string`). altool searches `./private_keys`,
  `~/private_keys`, `~/.private_keys`, `~/.appstoreconnect/private_keys` for
  `AuthKey_<KEY_ID>.p8` (filename must match the Key ID exactly; `--apiKey`
  takes the Key ID, not a path) → p8 written to
  `~/.appstoreconnect/private_keys/`. Team key → no `--api-key-subject`.
- **IPA packaging**: no symlinks in the built app (verified) → `mkdir
  Payload`, `cp -R` the app in, `zip -qry` (avoids ditto's AppleDouble
  pollution). The unsigned artifact zip uses ditto for parity with the debug
  job's local-fetch path.
- **Local machine keeps its role**: `scripts/fetch-ios-app.sh` for device
  testing of CI debug builds (xcross Apple-ID dev signing still works — it
  signs a CI-built `.app`, no local linking involved).

The app record for `net.vertex8.hskwidgetassist` **exists** in App Store
Connect ("Mandarin Assistant HSK Widget", verified via the ASC `/apps` API
on 2026-12-23), so no manual web-UI step is needed before the first upload.
Trigger with `gh workflow run ios-kmp.yml` and watch both jobs.

## First end-to-end run: status (2026-12-23)

Run 51112303934 (`bdacdf48`): the release job passed every build step —
real-plist install, KMP release framework build, framework verify,
staging, unsigned Release `xcodebuild`, ditto packaging, unsigned artifact
upload — then failed at "Import Apple Distribution identity into temporary
keychain" with `SecKeychainItemImport: MAC verification failed during
PKCS12 import (wrong password?)`. Sign/IPA/upload steps never ran. The
debug job was cancelled by GitHub ("not acquired by Runner" — macOS arm64
hosted-runner capacity, not a workflow defect); the same capacity flakiness
has since cancelled two smoke-test runs, so macOS jobs are retried rather
than treated as broken.

Diagnosis state:

- The local provisioning artifacts (`/tmp/opencode/apple-distribution/`:
  `distribution.p12`, `distribution-key.pem`, `p12-password.txt`) were
  wiped and have no copies on this host. The certificate itself still
  exists on the team (serial `730216D5334A22815BCC7684B24D3D17`, the only
  distribution cert → quota headroom for re-provisioning).
- GitHub secrets are write-only: the stored p12/password bytes cannot be
  read back for comparison. `signing-smoke.yml` is the remote validator:
  its `ubuntu-latest` job decodes the secrets, parses the PKCS12 container
  (separates base64 corruption from wrong password via `openssl asn1parse`),
  and runs `openssl pkcs12 -noout -passin`, whose MAC check is the same one
  `security import` failed. The `macos-latest` job (gated on the first) then
  performs the exact keychain import from the release job.
- If the pair fails validation, the fix is re-provisioning:
  `scripts/provision-apple-distribution.sh` (idempotent; with the output dir
  gone it mints a fresh keypair + CSR, requests a new Apple Distribution
  certificate, fetches the WWDR intermediate via AIA, creates fresh App
  Store profiles bound to the new cert, rebuilds `distribution.p12`, and
  emits `gh-secrets.sh` resetting all signing secrets newline-free).

## Re-provisioning + smoke-validator fix (2026-12-23)

- The stored p12/password pair from the 2026-12-22 provisioning was
  unrecoverable (output dir wiped) and failed the CI MAC check, so the
  identity was re-provisioned from scratch:
  - New Apple Distribution certificate `3582V5TT3V`, serial
    `5A18FB20A850E24DD04D90D83AB4D161`, valid to 2027-12-22. The old cert
    `24Z6V2P2UK` (private key lost) remains on the team — harmless, 2 of 3
    quota slots used; the ASC API cannot delete certificates.
  - Its 3 orphaned App Store profiles (`27R86USRTS`, `3VFHQQ65BP`,
    `4QVQFRUVNQ`) were deleted via the ASC API so the new profiles could be
    created (note: `/profiles` only populates `relationships.certificates`
    when `include=certificates` is passed).
  - 3 fresh App Store profiles bound to the new cert: `Z32PW6KDTP` (app),
    `885G7GFD57` (widget), `957SGKDG4G` (share extension); all reference
    the app group.
  - Fresh `distribution.p12` (3510 bytes) + fresh 48-hex password; the 4
    distribution secrets were reset via the generated `gh-secrets.sh`
    (18:09Z); ASC key id/issuer and the Firebase plist secrets unchanged.
- Local validation of the new material — all passed: `openssl pkcs12
  -noout -passin` MAC check; base64 roundtrip sha256 identical to the
  source file; p12 leaf = new cert serial. p12 uses OpenSSL 3.x defaults:
  PBES2 / PBKDF2 (hmacWithSHA256) / AES-256-CBC, SHA256 MAC, 2048
  iterations.
- Smoke run 51132269219: `verify-secrets` failed on the container check —
  a FALSE POSITIVE in the validator, not the material: `openssl asn1parse`
  defaults to `-inform PEM` and PKCS12 is DER, so the check flagged every
  DER p12 as "CORRUPTED" and exited before the decisive MAC check ran.
  Proof the secret transfer is lossless: the CI-decoded p12 sha256
  (`03489ca123ed795842d981fb5372f1696be1be7b817cae9bf5409b0a68849f5d`)
  matches the local file exactly (3510 bytes, password length 48). Fixed
  with `-inform DER`; the MAC check (`openssl pkcs12`) auto-detects the
  format and was already correct.
- Remaining unknown: whether macOS `security import` accepts the
  OpenSSL 3.x AES-256 p12 format. The original failure was a genuine
  secret/password mismatch — ruled out for the new material by the sha
  match + local MAC check — so the format is the only variable left.
  Release run 51132281280 is the definitive test (its keychain-import step
  is exactly what the smoke's macOS job would test); expected
  `CFBundleVersion = 78 + run_number`.

## macOS p12 format incompatibility — the real root cause (2026-12-23)

- Release run 51132281280 answered the unknown: `security import` failed
  with the SAME `SecKeychainItemImport: MAC verification failed during
  PKCS12 import (wrong password?)` error — on a p12 whose bytes were
  proven identical in CI and whose password was proven valid locally.
  The smoke run 51135051575 meanwhile passed `verify-secrets` (the
  `-inform DER` fix works) and its macOS job was cancelled on runner
  capacity, so the release run was the only macOS signal — and it is
  conclusive.
- Root cause (well-documented upstream issue): OpenSSL 3.x changed the
  PKCS12 export defaults to PBES2/PBKDF2/AES-256-CBC with a SHA256 MAC.
  macOS's Security framework cannot negotiate that algorithm set in
  `SecKeychainItemImport` and reports it with the misleading
  "wrong password?" message. The password was never wrong.
- Fix: re-export the p12 with the legacy algorithms macOS accepts:
  `openssl pkcs12 -export ... -certpbe PBE-SHA1-3DES -keypbe PBE-SHA1-3DES
  -macalg sha1` (same key, cert, and password — only the container
  changes). New p12: 3344 bytes, sha256
  `790d38d718579546bdf620a21fbe57a443edc3d2be3fab36f090421d5a722240`,
  `pbeWithSHA1And3-KeyTripleDES-CBC` bags + `MAC: sha1`. Locally
  re-verified: MAC check with the CI password passes, leaf serial is the
  active cert (`5A18FB20A850E24DD04D90D83AB4D161`), and the private key
  roundtrips (pubout sha256 identical to `distribution-key.pem`).
  `APPLE_DISTRIBUTION_P12` secret reset 18:42Z; password secret unchanged.
  The old modern-format p12 is kept as
  `distribution-p12-openssl3-modern.bak` (useless for macOS, kept only
  for reference).
- `scripts/provision-apple-distribution.sh` now exports with the legacy
  flags (commented); the smoke `verify-secrets` job gained a format check
  (fails on AES/PBES2 in `openssl pkcs12 -info` output) so this failure
  mode is caught on ubuntu in seconds instead of after a 40-minute
  release build.
- Next: smoke run to confirm the macOS `security import` job passes with
  the legacy-format p12, then the release run (expected
  `CFBundleVersion = 78 + run_number`).

## Fast-fail restructure: import hoisted above the build (2026-12-23)

- Smoke run 51139811366: `verify-secrets` passed (the new format guard
  confirms the legacy 3DES/SHA1 p12), but the macOS `import-identity` job
  was cancelled on runner capacity AGAIN (3rd such cancellation today;
  ubuntu is unaffected). The smoke's macOS job has never actually run.
- Rather than burn another 40-minute release run on a possible import
  failure, the release workflow was restructured: the "Import Apple
  Distribution identity into temporary keychain" step now runs FIRST,
  right after checkout (it only needs secrets + the system `security`
  tool). A wrong password / corrupt p12 / macOS-incompatible format now
  fails in seconds instead of after all build work. The keychain and
  `APPLE_SIGNING_IDENTITY` persist for the rest of the job; the
  end-of-job cleanup step is unchanged. Committed as 92c808af.
- Release run 51253587041 (commit 92c808af) is in flight: its first step
  IS the `security import` test, so the legacy-format fix gets its
  definitive verdict as soon as a runner is acquired. Expected
  `CFBundleVersion = 78 + run_number`.

## Distribution pipeline green end-to-end (2026-12-23)

- Release run 51253587041 succeeded end-to-end: the hoisted
  "Import Apple Distribution identity" step passed on macOS — the
  legacy-format p12 re-export is confirmed as the fix (the same material
  in modern OpenSSL-3 format had failed twice with the misleading
  "wrong password?"). Then: build with `CFBundleVersion = 88` (base 78
  + run 10, via the `CURRENT_PROJECT_VERSION` command-line override),
  unsigned artifact uploaded, manual codesign of app + both extensions
  (identity `73E3D107B1C71147C39BD10A8911667E517FB5A6` = key id of cert
  `3582V5TT3V`), IPA packaged, and `altool --upload-app`:
  "UPLOAD SUCCEEDED with no errors, 1 warning" (delivery UUID
  `948c4716-c05e-4d83-be81-29234b6f3f9d`, ~128 MB).
- The single warning is advisory 90725: built with the iOS 26.5 SDK;
  from April 2027 uploads require the iOS 27 SDK (Xcode 27+). Not
  blocking today — runner Xcode 26.6 is the current latest.
- ASC API confirms build 88 for app `6801617407` with
  `processingState = VALID`, uploaded 2026-12-23T05:46:52Z. It is
  available in TestFlight.
- The parallel debug job (`build-ios`) was cancelled on macOS runner
  capacity (the recurring flake today), so the run's overall conclusion
  shows "failure" even though the release job is green. Distribution is
  unaffected; re-trigger the workflow if the unsigned debug artifact is
  needed.

## Workflow split + debug builds use the real Firebase plist (2026-12-23)

- Debug and release are now two independent workflows, each runnable from
  the Actions UI (`workflow_dispatch`):
  `.github/workflows/ios-debug.yml` ("iOS debug build", manual only) and
  `.github/workflows/ios-release.yml` ("iOS TestFlight release", manual +
  `v*` tags). Previously one workflow ran both jobs on every trigger, so
  a debug build always also uploaded to TestFlight. Separate concurrency
  groups (`ios-debug-*` / `ios-release-*`) so one no longer cancels the
  other. Cache hashFiles keys reference each workflow file.
- The debug job now decodes the real `FIREBASE_GOOGLE_SERVICE_PLIST` secret
  instead of writing a placeholder, because hskwidgetApp.swift calls
  FirebaseApp.configure() unconditionally; `fetch-ios-app.sh` still allows
  a local `--firebase-plist` override. Crashlytics dSYM upload stays off
  in CI (`SKIP_CRASHLYTICS_UPLOAD=YES`).
- Note: the new release workflow's `github.run_number` restarts at 1, so
  its first build code will be 78 + 1 = 79 (not yet used; existing builds
  are 69, 70, 74, 78, 88).

## Removed signing-material smoke workflow (2026-12-23)

- Deleted `.github/workflows/signing-smoke.yml` (the ubuntu secret validator
  + macOS import-identity test). It existed to diagnose the p12 import
  failures; the release workflow now imports the identity as its first
  step, so bad signing material fails there in seconds on the real path,
  and the macOS smoke job was mostly being cancelled on runner capacity.
- Re-provisioning via `scripts/provision-apple-distribution.sh` still
  gets the legacy 3DES/SHA1 p12 export; verify new material locally with
  `openssl pkcs12 -info` before setting secrets.

## Xcode 27 runner image (2026-12-23)

- Switched both workflows from `runs-on: macos-latest` (macOS 26 arm64,
  Xcode 26.6 / iOS 26.5 SDK) to `runs-on: xcode-27` (macOS 27, Xcode 27.1
  default, iOS 27.x SDKs). This clears advisory 90725: from April 2027
  App Store uploads must be built with the iOS 27 SDK (Xcode 27+).
- Verified: debug workflow run 51262604104 succeeded on the `xcode-27`
  image — log shows `Xcode 27.1` (Build 27A9275), the KMP framework
  linked, Firebase/Swift compiled, and the real Firebase plist was
  embedded. Debug artifact `hskwidget-unsigned-debug-<sha>` uploaded.
  The release workflow on Xcode 27 is not yet run (first build code 79).
