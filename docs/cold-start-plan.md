# Cold Start Investigation Plan — Mandarin Assistant (Android)

Date: 2026-12-14 · Branch base: `v5-multi-lingual` @ `7dd23a09` · Version code 77, release build.

## Objective

Measure and reduce cold-start **TTFS** (Time To Full Start): time from process
start until the word list is fully displayed on the opening/dictionary screen.

## Ground rules (agreed with owner)

- **No user-facing behavior changes** except load time. Every candidate fix must
  keep all features working identically; only *when* things happen may move.
- Measurement tooling is logs-only (no behavior change at all).
- Release builds only, signed locally with a throwaway keystore (never committed).
- Emulator: `Medium_Phone_API_37.0` AVD, x86_64, cold process start per run
  (`am force-stop` between runs; `pm clear`/uninstall for first-install scenarios).
- 3 runs per scenario; report TTFS after each branch test.
- One fix per `fix/*` branch off the measurement branch; branches kept locally,
  **never pushed**. Easiest code change first.
- Post-update (versionCode <74 → 77) scenario: dropped (owner decision).

## TTFS measurement design

Kermit logs (tag `TTFS`) go to logcat. Markers:

| Marker | Where | Meaning |
|---|---|---|
| `ANCHOR activityUptimeMs=… processStartUptimeMs=…` | `MainActivity.onCreate` | t0 source: process-start wall time = anchor wall time − (activityUptime − processStartUptime) |
| `VIEWMODEL_INIT` | `AppViewModel.init` | VM init started |
| `IS_READY` | `AppViewModel.readyUp` | PartialApp services ready (UI unblocked) |
| `FULL_INIT_START` / `FULL_INIT_DONE` | `finishInitialization` | FullApp init window |
| `DB_OPS_LAUNCHED` | after `handleDbOperations` | backup + cleanup kicked off (async) |
| `BACKUP_START` / `BACKUP_END` | `DatabaseBackupDisk.backUp` | VACUUM snapshot window |
| `SEARCH_START queryLen=…` | `DictionarySearchViewModel.performSearch` | first dictionary search began |
| `SEARCH_DONE results=…` | search completion | first page fetched |
| `LIST_DISPLAYED results=…` | `DictionarySearchScreen` first composition of non-empty list | **TTFS end** |

`tools/coldstart/measure_ttfs.sh` parses `adb logcat -v epoch`, computes
TTFS = `LIST_DISPLAYED` − process start, plus the phase breakdown above.

## Scenarios

1. **first_install** — uninstall → install → launch. Includes 196 MB asset DB
   provisioning (copy from APK). ×3 (each run reinstalls).
2. **cold_backup_off** — provisioned install, force-stop → launch. ×3.
3. **cold_backup_on** — same, but disk backup enabled (Config → Backup disk →
   toggle + SAF folder pick, done once via UI automation). ×3.

## Root-cause candidates → fix branches (easiest → hardest)

| # | Branch | Change | Hypothesis | Risk to behavior |
|---|--------|--------|------------|-------------------|
| 0 | `measure/cold-start-instrumentation` | logs only | baseline | none |
| 1 | `fix/01-no-compress-db-asset` | `androidResources.noCompress += "db"` in `androidApp/build.gradle.kts` (build-config only) | Compressed asset forces inflate during `copyDatabaseAssetFile`; uncompressed → plain read. Helps first_install + post-update copies, install time too. | none |
| 2 | `fix/02-widget-nonblocking` | Drop blocking `getWorkInfosByTag(...).get()` in `preventUnnecessaryAppWidgetUpdates`; keep `enqueueUniqueWork(KEEP)` (already idempotent) | Removes a synchronous WorkManager disk query from `MainActivity.onCreate` (main thread) | none (same end state) |
| 3 | `fix/03-defer-disk-backup` | Trigger `handleBackupDisk` after first list display (defer via a post-first-frame hook) instead of at `finishInitialization` | Boot-time backup does clone + 2× `VACUUM INTO` on a 196 MB DB, stealing CPU/IO from the search & first composition | backup still runs every launch, just after UI ready; success snackbar slightly later |
| 4 | `fix/04-defer-segmenter-preload` | Make `HSKSegmenter` factory lazy/deferred (preload already async; check factory cost) | Jieba ~20 MB dictionary work competing with startup | segmenter available slightly later if used before ready (verify no FullApp consumer needs it pre-display) |
| 5 | `fix/05-lazy-startup-initializers` | Remove/defer eager `androidx.startup` providers (EmojiCompat, WorkManagerInit, Firebase etc.) from startup path | Provider init runs before any Activity; each adds tens of ms | features initialize on first use instead of at process start — same behavior |
| 6 | `fix/06-empty-search-index` | Add index supporting the empty-search `ORDER BY … LIMIT` (requires regenerating the asset DB via `database_generation`) | Empty query scans 123k rows + temp B-tree sort on launch | none if index is purely additive; but asset regeneration is the hard part |

Order rationale: #1 is one build-config line; #2 removes one blocking call;
#3 moves one trigger; #4–#5 touch initialization structure; #6 requires
regenerating a 196 MB git-LFS asset.

## Reporting protocol

After each branch: run the applicable scenarios (3×), record TTFS mean/min/max
and phase breakdown vs baseline, commit the branch, keep it. Final summary
tables all branches.

## Known environment notes

- Toolchain via `nix develop` (JDK 25 gradle, SDK 37, emulator, maestro, adb).
- Release APK is unsigned in-repo → sign with throwaway keystore (`apksigner`),
  keystore in `/tmp/opencode`, never committed.
- `sqlite3` binary: `/nix/store/i1kknqwyq354kmvacmmafk17b272b5s8-sqlite-3.54.0-bin/bin/sqlite3`.