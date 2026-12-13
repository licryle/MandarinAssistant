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

## Fix branches

(To be filled as each branch is measured.)