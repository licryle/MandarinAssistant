---
name: iOS Device Test
description: Use when testing or debugging the iOS app on a physical device ("iPhone de Morgane") — "test it on the phone", "install on device", "does it launch", "pull the crash log". Triggers the CI build, downloads the unsigned app, sets up the RSD tunnel, signs/installs with xcross, and streams logs/crashes. Release packaging is out of scope (separate project).
---

# iOS device test & debug

The app is **never linked on Linux** (ld64.lld 21 chained-fixup bug — see
`docs/ios-build-guide.md`). The `.app` is built unsigned on GitHub Actions
`xcode-27` (macOS 27, Xcode 27), downloaded here, signed and installed with xcross.

Facts: device "iPhone de Morgane", UDID `00008030-001C2CD0117B402E`, iOS
17.5.1, USB. Bundle `net.vertex8.hskwidgetassist`. App Group
`group.net.vertex8.hskwidgetassist2`. Full guide: `docs/ios-build-guide.md`.

## Workflow (from the repo root)

1. **Dev shell** (direnv usually loads it on `cd`):

   ```sh
   nix develop
   ```

2. **Trigger the CI build** (macOS runner, queue ~10-15 min, build ~15 min):

   ```sh
   gh workflow run ios-debug.yml
   gh run watch
   ```

   If a run is cancelled while queued with no steps executed, just re-dispatch.
   Debug the failure with `gh run view <run-id> --log` if the build itself fails.

3. **Download + stage the unsigned app** (CI embeds the real Firebase plist
   from the `FIREBASE_GOOGLE_SERVICE_PLIST` secret; a local
   `iosApp/hskwidget/GoogleService-Info.plist` overrides it — the app calls
   `FirebaseApp.configure()` at launch and **aborts without a real plist**):

   ```sh
   bash scripts/fetch-ios-app.sh <run-id> --udid 00008030-001C2CD0117B402E
   ```

   → `iosApp/ios-artifacts/app/hskwidget.app`

4. **Check the tunnel** (required for signing/install and all device
   commands). The tunneld REST API lists live tunnels:

   ```sh
   curl -s http://127.0.0.1:49151/
   # → {"<udid>":[{"tunnel-address":"fd7a:...","tunnel-port":<port>,...}]}
   ```

   If it is down, restart it (needs sudo; leaves long-lived tunnel processes
   running): `sudo xcross tunnel`. **Never kill the existing root
   `pymobiledevice3 remote tunneld` processes without a replacement** — check
   with `ps aux | grep tunneld`. `xcross swift install` polls the REST API and
   requests a tunnel on demand, so it only fails if tunneld itself is down.

5. **Sign and install:**

   ```sh
   XCROSS_APP_GROUP=group.net.vertex8.hskwidgetassist2 \
     xcross swift install --app iosApp/ios-artifacts/app/hskwidget.app \
     --udid 00008030-001C2CD0117B402E -v
   ```

   Success looks like `Signed` → `Installation succeed` → `Installed
   net.vertex8.hskwidgetassist on iPhone de Morgane`.

6. **Launch and verify — never trust `dvt launch`'s exit status.** It can
   print a DeviceProcessControl error ("Request to launch … failed") even
   though the app launches fine. Use `<addr> <port>` from step 4:

   ```sh
   python3 -m pymobiledevice3 developer dvt launch \
     --rsd <addr> <port> net.vertex8.hskwidgetassist \
     --udid 00008030-001C2CD0117B402E

   # Ground truth:
   python3 -m pymobiledevice3 developer dvt proclist \
     --rsd <addr> <port> --udid 00008030-001C2CD0117B402E | grep hskwidget
   python3 -m pymobiledevice3 syslog live --udid 00008030-001C2CD0117B402E
   ```

   A working launch shows `hskwidget` running-active in syslog with a pid.

7. **Crash reports:**

   ```sh
   python3 -m pymobiledevice3 crash pull /tmp/opencode/crashes \
     --udid 00008030-001C2CD0117B402E -m 'hskwidget-.*'
   ```

## Hard rules

- Do **not** add `-no_fixup_chains` to `iosApp/hskwidget.xcodeproj/project.pbxproj`
  (produces 123 malformed `__objc_selrefs`; dyld crashes before `main`).
- CI app builds must keep `ENABLE_DEBUG_DYLIB=NO` — xcross's signer rejects
  Xcode 16 `*.debug.dylib` as "unknown nested Mach-O code".
- Framework-only checks (no device): `bash scripts/fetch-ios-artifact.sh
  <run-id>` stages `iosApp/Frameworks/crossPlatform.framework` + resources.
- Release signing/upload is a separate project — do not improvise archive or
  App Store steps here.