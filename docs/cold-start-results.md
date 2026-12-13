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