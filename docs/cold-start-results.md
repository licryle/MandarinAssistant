# Cold Start Results — Mandarin Assistant (Android)

Release build, signed with throwaway keystore, emulator `Medium_Phone_API_37.0`
(Medium Phone, x86_64, API 37), TTFS via `tools/coldstart/measure_ttfs.sh`.
All times ms from process start to first full list display. Baseline branch:
`measure/cold-start-instrumentation` @ `202232f9` (+ unit-fix commit).

## Baseline (branch 0)

| Scenario | run 1 | run 2 | run 3 | mean |
|---|---|---|---|---|
| first_install | 1890 | 2035 | 2170 | **2032** |
| cold_backup_off | 1062 | 1201 | 1044 | **1102** |
| cold_backup_on | 2289 | 1294 | 1545 | **1709** |

Phase breakdown (representative cold_backup_off run, 1044 ms):

| Phase | Offset | Duration |
|---|---|---|
| VIEWMODEL_INIT | +153 | — |
| IS_READY / FULL_INIT_DONE | +155/+157 | init ≈ 0 (provisioned) |
| SEARCH_START | +368 | UI-to-search gap ≈ 210 |
| SEARCH_DONE | +964 | **search ≈ 596** |
| LIST_DISPLAYED | +1044 | compose ≈ 80 |

Observations:

- **Provisioned cold start is dominated by the empty-search query (~600 ms)** —
  full scan of 123,198 rows + temp sort, no supporting index (fix/06 target).
- **first_install adds ~1.2–1.4 s at `IS_READY`**: 196 MB asset DB copy from the
  compressed APK entry (`Defl`) — inflate-bound (fix/01 target).
- **Backup ON adds ~300–600 ms to TTFS** (runs 2–3: 1420 mean vs 1102 off): the
  VACUUM snapshot runs concurrently with the search and steals IO; the backup
  itself takes ~10 s in background (BACKUP_END at +10 s, after TTFS). Run 1 of
  backup-on was an outlier (2289) — first backup ever (SAF tree creation +
  largest contention).
- Search phase when backup on: SEARCH_DONE 1237–1494 vs ~964–1120 off.

## Reboot-controlled re-baseline

Consecutive provisioned runs race on host page cache (no root on this
production-build emulator → cannot drop caches). Provisioned scenarios are
therefore re-measured with `tools/coldstart/reboot_wait.sh` before each batch
(reboot → wait for boot + 15 s settle → run 1, then runs 2–3 with force-stop
only). Baseline APK reinstalled over existing data.

| Scenario (reboot protocol) | run 1 | run 2 | run 3 | mean | runs 2–3 |
|---|---|---|---|---|---|
| cold_backup_off | 1324 | 512 | 1208 | **1015** | 860 |
| cold_backup_on | 2437 | 1010 | 1253 | **1567** | 1132 |

Notes:

- Run 1 after reboot is again the heavy outlier (cold page cache + first
  backup VACUUM after reboot); runs 2–3 are the fair steady-state comparison.
- Steady-state backup-on penalty shrinks to ~+270 ms (1132 vs 860 off) under
  this protocol — much smaller than the uncontrolled 1709-vs-1102 suggested,
  because consecutive uncontrolled runs mixed cache states.
- fix/01 `first_install` was measured with the original protocol (uninstall →
  install → launch, no reboot), same as the baseline first_install rows above.

## Fix branches

### fix/01-no-compress-db-asset (`40cf6a11`)

Change: `packaging { androidResources.noCompress += "db" }` — the 196 MB
`assets/databases/Mandarin_Assistant.db` is stored (`Stored`, verified via
`unzip -v`) instead of deflated. APK 142 → 266 MB.

| Scenario | baseline | fix/01 | delta |
|---|---|---|---|
| first_install (original protocol) | 2032 (1890/2035/2170) | **1582** (1632/1611/1503) | **−450 (−22%)** |
| cold_backup_off (reboot protocol) | 1015 (1324/512/1208) | pending | — |

Phase evidence (first_install, means over 3 runs):

| Phase | baseline | fix/01 | delta |
|---|---|---|---|
| VIEWMODEL_INIT | 191 | 185 | −6 |
| IS_READY offset | 1462 | 1285 | −177 |
| copy phase (IS_READY − VM_INIT) | 1271 | 1099 | **−172** |
| search phase (SEARCH_DONE − SEARCH_START) | 379 | 152 | −227 |
| compose (LIST − SEARCH_DONE) | 87 | 51 | −36 |

The copy win is modest (~172 ms) because the remaining time is bound by
writing 196 MB to /data, not just by inflate. The extra TTFS gain comes from
the search/compose phases — plausibly because the just-written 196 MB DB file
is warmer in page cache, but with n=3 it could be variance; treat −450 ms as
the honest end-to-end figure and ~−170 ms as the firmly attributable part.

cold_backup_off under the reboot protocol: mean 1015 → 755 (1060/504/700),
but the warmest run is identical (512 → 504) and provisioned start never
touches the asset. No regression, within noise. Trade-off to weigh: APK size
142 → 266 MB (+124 MB download for users, slower install).

## Environment drift (discovered during fix/02)

While measuring fix/02 `first_install` (1458 mean) it came out *faster* than
fix/01 (1582) and far faster than the old baseline (2032) — an impossibility
given fix/02 doesn't touch the asset path. Control experiment: baseline APK
rebuilt and `first_install` re-measured back-to-back with the fix batches, in
the same window:

| Batch (same window, back-to-back) | first_install runs | mean | copy phase | search phase |
|---|---|---|---|---|
| baseline control | 1488 / 1471 / 1438 | **1466** | 1030 | 125 |
| fix/01 control (uncompressed DB) | 1406 / 1497 / 1425 | **1443** | 997 | 131 |
| fix/02 (widget non-blocking) | 1467 / 1448 / 1459 | **1458** | — | — |

Findings:

1. **Cross-session comparisons are invalid.** Baseline `first_install` dropped
   2032 → 1466 (−566 ms) purely from environment drift — the host emulator
   process warms up over time (host-side disk-image/JIT caches), and every
   later batch reads faster regardless of the build. The earlier apparent
   fix/01 win (−450) was this drift, not the packaging change.
2. **Under same-window conditions fix/01 is neutral** for `first_install`
   (1443 vs 1466, −23 ms = noise). The copy phase is ~1000 ms either way on a
   warm host: with a warm inflate path, deflated storage costs almost nothing,
   so storing the DB uncompressed buys ~0 ms and costs +124 MB APK.
   → **fix/01 recommended for revert** unless the download-size trade-off is
   explicitly wanted. (On a cold host it measured −450; that state is not
   reproducible on demand here.)
3. Protocol change going forward: every fix batch is preceded (or followed
   immediately) by a baseline batch in the **same window**, with the reboot
   protocol for provisioned scenarios. Baseline numbers are re-anchored per
   comparison, not taken from the historical table.

### fix/02-widget-nonblocking (`c24b57da`)

Change: `preventUnnecessaryAppWidgetUpdates()` dropped the blocking
`getWorkInfosByTag("always_pending_work").get()` pre-check from
`MainActivity.onCreate` (main thread); the trailing `enqueueUniqueWork(…, KEEP)`
is already idempotent, so the end state is identical.

| Scenario (same-window A/B) | baseline control | fix/02 | delta | verdict |
|---|---|---|---|---|
| first_install | 1466 (1488/1471/1438) | 1458 (1467/1448/1459) | −8 | neutral |
| cold_backup_off (reboot) | 838 (1212/450/852) | 795 (1119/482/783) | −43 | neutral |

The blocking call exists on every start but is only a few ms once the
WorkManager DB is open (its one-time init cost lands inside the first
`getInstance()` regardless). Structurally correct fix (real main-thread IPC
removed, zero risk) but **no measurable TTFS gain** on this emulator. Keep as
hygiene; do not count it as a perf win.

### fix/03-defer-disk-backup (`68c51b0f`)

Change: startup kick-off of the disk backup deferred by 5 s
(`handleBackupDisk(runImmediately = false)` from `handleDbOperations`).
Bookmark resolution, stale-bookmark prompts, and the manual re-select path
(backup immediately) are unchanged. Verified: BACKUP_START fires at
launch+5.0 s, BACKUP_END +5.6 s later — backup still runs on every start.

| Scenario (same-window A/B, reboot protocol) | baseline control | fix/03 | delta |
|---|---|---|---|
| cold_backup_on | 2683 (3146/1324/2578) | **781** (1165/419/779) | **−1902 (−71%)** |
| runs 2–3 | 1951 | 599 | −1352 (−69%) |

Phase evidence (runs 2–3 means): search phase 2188→598 (the contended
SEARCH_DONE−SEARCH_START collapses to cold-off levels), and cold_backup_on
TTFS now ≈ cold_backup_off TTFS. This is the largest win so far and the most
mechanically attributable: the VACUUM snapshot was stealing IO from the
initial search query. Backup-off and first-install scenarios are unaffected
(the backup never starts there).

### fix/04-defer-segmenter-preload (`4be50152`)

Change: the Jieba dictionary preload (registered at FullApp priority, runs on
IO at startup) is deferred by 5 s — `delay(5000L)` before `segmenter.preload()`
in the `HSKSegmenter` factory. Evidence it matters: `Loading JiebaSegmenter`
starts at process+~200 ms and takes ~2.2 s, i.e. it overlaps the entire measured
window in the baseline. Only the Reader screen consumes the segmenter, and it
already handles the not-ready state (loading view + "word spacing processing"
snackbar), so the deferral is behavior-safe; `segment()` returns null until
ready. Verified: with the fix, LIST_DISPLAYED at +290 ms and the dictionary
load starts at +5.0 s.

Same-window A/B (first_install alternating runs B/F/B/F/B/F; provisioned
scenarios reboot protocol, baseline batch first so drift biases against the fix):

| Scenario | baseline control | fix/04 | delta |
|---|---|---|---|
| first_install | 1441 (1442/1440/1441) | 1428 (1410/1489/1386) | −13 (neutral) |
| cold_backup_off (runs 2–6) | 575 (510/760/633/458/512) | 479 (475/542/422/473/481) | **−96 (−17%)** |
| cold_backup_on | 1711 (2527/1078/1529) | 1340 (2068/813/1138) | **−371 (−22%)** |

Phase evidence: search phase (SEARCH_DONE−SEARCH_START) cold_off 147→70 ms
(−55%), cold_on runs 2–3 868→528 (−340 ms). The win is largest on cold_backup_on
because there the dictionary load competes with *both* the search and the backup
VACUUM for IO; removing it frees the most. first_install is search-bound on a
different path (~1.4 s scan), so neutral there. fix/04 variance is also much
tighter (sd 40 vs 113 ms on cold_off). **Verdict: keep — real win, zero risk.**
Note: standalone cold_on here still has the backup running at launch (fix/03 is
a separate branch); once both are integrated the two deferrals stack (backup and
segmenter both kick off at +5 s — worth re-checking contention at integration).

### fix/05-lazy-startup-initializers (`6c49dfc4` + crash fix `d0a44d96`)

Change: WorkManager's eager `InitializationProvider` (androidx.startup) is removed
from the manifest; a new `HskWidgetApplication : Application(), Configuration.Provider`
enables WorkManager 2.12 on-demand init (`workManagerConfiguration`), so WM
initializes on first use instead of at process start. The first caller in practice
is MainActivity's IO coroutine (`preventUnnecessaryAppWidgetUpdates`, also moved
off the main thread). `work-runtime-ktx` added to `androidApp`.

Development crash (resolved): the first commit removed the initializer without a
`Configuration.Provider`, so `WorkManager.getInstance()` threw `IllegalStateException`
→ FATAL ~4 s post-launch. Fixed in `d0a44d96`. Verified: idle check shows no FATAL,
TTFS markers fire, and `dumpsys jobscheduler` shows the `DummyWorker` job enqueued
with ~5000-day minimum latency (same end state as baseline).

Scope notes: Firebase (~55 ms) is unsafe to defer (auth/listeners needed at
startup); MLKit, ProcessLifecycleOwner, CameraX, FileKit and ProfileInstaller are
kept; `EmojiCompatInitializer` must NOT be removed. WorkManager was the only
safely deferrable initializer, and its eager init measures only ~11 ms.

Same-window A/B (provisioned scenarios: reboot protocol, baseline batch first;
B1 excluded as post-reboot outlier, F1–F3 kept because no reboot precedes them):

| Scenario | baseline | fix/05 | delta |
|---|---|---|---|
| first_install (fresh install, backup off) | 1475 (1508/1480/1437) | 1430 (1433/1428/1428) | −45 (neutral) |
| cold_backup_off (2 windows, fair runs) | 547 (433/486/450/818) | 549 (684/466/674/370) | neutral (mixed windows) |
| cold_backup_on (2 windows, fair runs) | 1590 (1069/2471/1097/1723) | 747 (816/717/698/839/715/695) | **−843 (−53%)** |

Fairness evidence for cold_on: BACKUP_START fires at ~+175 ms in every cold_on run
for both builds, and the backup file written is byte-identical in size (151 552
bytes) — identical backup work, so the comparison is fair. The TTFS gap sits in
the search phase: baseline search 600–2800 ms vs fix ~300–500 ms.

Mechanism caveat: eager WM init itself is only ~11 ms, yet cold_on improves ~850 ms.
Most plausible explanation: the eager `enqueueUniqueWork` at onCreate writes to
WorkManager's database while the disk backup is doing IO-heavy VACUUM/snapshot work,
stalling the enqueue and delaying the first search; lazy init moves that write to
the first IO call. The win is reproducible across two independent windows (fix
tightly clustered 695–839 ms; baseline never below 1069 ms), so it is systematic
rather than noise — but the exact mechanism is not proven.

**Verdict: keep.** cold_on −53% is the largest reproducible provisioned win so
far; cold_off and first_install are neutral; cost is one small Application class.
---

## fix/06 — empty-search popularity index + fast path (`fix/06-empty-search-index` @ 0ebc6571)

**Approach.** Empirically, adding Room indexes alone does NOT change the compound
`UNION ALL` empty-search plan (still `SCAN` + `USE TEMP B-TREE FOR ORDER BY`), so the
index-only idea was abandoned. The shipped fix has two parts:

1. **Schema (fix/06):** `DATABASE_VERSION` 3→4, `@Index(["popularity"])` on
   `ChineseWord`, `MIGRATION_3_4`, schema `4.json` (identityHash
   `b3a353527675fa6d20eb5dfaeb1b2268`), asset DB patched in place (user_version=4,
   index present, 123 198 rows). The index is **pre-built into the asset**, so the
   device pays no index-build cost (verified on a DB copy: 56.8 ms one-time if built).
2. **Runtime fast path:** `getEmptySearchRows` is now a dispatcher. When
   `!hasAnnotation && atExam == null && !hasAnnotations()` (cheap `SELECT EXISTS`), it
   runs `getEmptySearchRowsByPopularity`:
   `ORDER BY w.popularity DESC LIMIT :pageSize OFFSET …` over
   `index_chinese_word_popularity`, mirroring the `select_right_join` columns with NULL
   literals + `1 AS is_first_seen_null`. Otherwise the original UNION query
   (`getEmptySearchRowsUnion`) runs unchanged.

**On-device plan verification (DB copy):** fast-path query uses
`SCAN w USING INDEX index_chinese_word_popularity`, ~0.2 ms/page vs ~52.6 ms/page for
the UNION query (~250×); pages 0–9 row-identical to the UNION path; top-300 popularity
values all distinct (no boundary ties → paging is stable).

**Backup ON (cold_on) same-window A/B.** Backup enabled via the SAF picker (Documents
folder); `BACKUP_START` fires in every cold_on run for both builds (~+175 ms), backup
file 151 552 bytes → identical backup work, fair comparison.

| run | TTFS (ms) | search (SEARCH_DONE−SEARCH_START) |
|---|---|---|
| B1 (post-reboot outlier) | 2587 | 2145 |
| B2 | 1057 | 641 |
| B3 | 2362 | — |
| F1 (incl. one-time migration 3→4) | 886 | 461 |
| F2 | 689 | 287 |
| F3 | 677 | 266 |
| verify | 745 | 323 |

Baseline search 641–2145 ms collapses to fix 266–461 ms. **No distribution overlap**
(fix max 886 < baseline min 1057). Baseline variance is high because the disk backup's
IO-heavy VACUUM/snapshot work overlaps the search window and contends with the UNION
scan; the fast path sidesteps that contention.

**Backup OFF (cold_off) same-window A/B** (`pm clear` reset, no backup, isolates the
search fast path):

| run | TTFS (ms) | search |
|---|---|---|
| B1 (post-provision outlier) | 1308 | 852 |
| B2 | 562 | 146 |
| B3 | 1149 | 717 |
| F1 (incl. migration) | 521 | 137 |
| F2 | 469 | 56 |
| F3 | 450 | **16** |

Fast path collapses search to **16–56 ms** (vs baseline 146–717 ms). Both scenarios show
no distribution overlap. Migration `MIGRATION_3_4` ran cleanly on the first fix run
(device DB 3→4); **no FATAL crashes, no Room/migration errors** across all runs.

**Verdict: keep.** The empty-search fast path is a real, reproducible win in both
provisioned scenarios (cold_on baseline never below 1057 ms vs fix ≤886 ms; cold_off
search 717→16 ms). Cost is one small DAO dispatcher + `hasAnnotations()` EXISTS check,
plus the popularity index pre-built into the asset (no device build cost) and a
schema bump 3→4 with a no-op-safe migration. fix/06 is built on measure only (no
fix/01–05 code), so this is a clean A/B isolating fix/06. Note fix/06 reaches
~677–886 ms cold_on without fix/05's WorkManager deferral, comparable to fix/05's
~747 ms — the search win compensates for the missing WM win in this build.

## Combined branch (fix/02–06 integrated) — same-window A/B

All fixes except fix/01 (recommended revert: neutral TTFS, +124 MB APK) were
cherry-picked onto measure @ `9e48f707` → `combined/fixes-02-06` @ `a060b4d0`
(8 commits: fix/02×1, fix/03×1, fix/04×2, fix/05×2, fix/06×2). Release build signed
with the throwaway keystore; same protocol and APK pair as the per-fix A/Bs
(baseline first, same window). Run 1 of each series excluded as outlier.

### cold_backup_on (reboot protocol)

| run | TTFS | search (DONE−START) | BACKUP_START |
|---|---|---|---|
| B1 (outlier) | 2789 | 2370 | +166 |
| B2 | 1038 | 610 | +206 |
| B3 | 1600 | 1205 | +171 |
| F1 | 491 | 130 | — |
| F2 | 477 | 32 | — |
| F3 | 713 | 51 | — |

Runs 2–3: **1319 → 595 (−55%)**. Structural change: `BACKUP_START` fires in every
baseline run (+166–206 ms, VACUUM overlapping the search) but **never within the
measured window for the combined build** — fix/03's 5 s deferral moves the backup
past TTFS, eliminating the IO contention behind baseline's 610–2370 ms search.

### cold_backup_off (uninstall reset)

| run | TTFS | search |
|---|---|---|
| B1 (outlier) | 2423 | 323 |
| B2 | 708 | 195 |
| B3 | 1061 | 528 |
| F1 (incl. migration 3→4) | 649 | 196 |
| F2 | 426 | 15 |
| F3 | 425 | 23 |

Runs 2–3: **885 → 426 (−52%)**. Search collapses to 15–23 ms (fix/06 fast path).

Protocol note: this batch initially failed — the cold_on batch left a v4 DB on the
device and `pm clear` did not reliably remove it, so baseline (v3) crashed opening
it ("migration from 4 to 3"), and one run showed a corrupt (`malformed`) DB. Switched
to `adb uninstall` (deterministic package + data-dir removal) + install retry; all 6
runs then completed with no crashes, no migration errors, no malformed DB.

### first_install (alternating B/F, fresh install, no reboot)

Regression check for the fix/02 + fix/04 asset-path changes.

| pair | baseline | combined | delta |
|---|---|---|---|
| 1 | 1857 | 1678 | −179 |
| 2 | 2298 | 1770 | −528 |
| 3 | 1355 | 1437 | +82 |
| mean | **1837** | **1628** | −209 |

first_install is asset-copy bound (SEARCH_START at +1248–1990 ms); copy time varies
with host disk-cache state, so the batch is noisy (baseline spread 1355–2298). The
combined mean is lower but the spread overlaps — **neutral, no regression** from
fix/02/04 (the asset-copy path is untouched; fix/01 was reverted). Search phase stays
small for both (51–231 ms).

### Verdict

The combined branch delivers **−55% cold_on** and **−52% cold_off** in same-window
A/B, with first_install neutral (no regression). No FATAL crashes, no Room/migration
errors across all 15 runs. The three deferrals (fix/03 backup, fix/04 segmenter,
fix/05 WorkManager) stack cleanly with no contention regression at integration, and
fix/06's fast path collapses the provisioned search to ~15–50 ms in both scenarios.
