#!/usr/bin/env bash
# Cold-start TTFS measurement for one scenario.
#
# Usage: measure_ttfs.sh [run_label]
#   Requires: adb on PATH, one emulator device attached, instrumented build installed.
#   Env: TTFS_TIMEOUT_S (default 180)
#
# Does: clears logcat, force-stops the app, cold-starts MainActivity, captures
# logcat (epoch timestamps) until LIST_DISPLAYED (or timeout), then prints the
# phase breakdown. TTFS = LIST_DISPLAYED wall time - process start wall time.
set -euo pipefail

PKG="fr.berliat.hskwidget"
ACTIVITY="${PKG}/${PKG}.MainActivity"
TIMEOUT_S="${TTFS_TIMEOUT_S:-180}"
RUN_LABEL="${1:-run}"

SERIAL="$(adb devices | awk '$2 == "device" && $1 ~ /^emulator-/ { print $1; exit }')"
if [[ -z "$SERIAL" ]]; then
    SERIAL="$(adb devices | awk '$2 == "device" { print $1; exit }')"
fi
if [[ -z "$SERIAL" ]]; then
    echo "ERROR: no attached device" >&2
    exit 1
fi

WORKDIR="$(mktemp -d /tmp/opencode/ttfs.XXXXXX)"
trap 'kill ${LOGCAT_PID:-} 2>/dev/null || true' EXIT

adb -s "$SERIAL" logcat -c
adb -s "$SERIAL" shell am force-stop "$PKG"
sleep 1

LOG="$WORKDIR/logcat.log"
adb -s "$SERIAL" logcat -v epoch > "$LOG" 2>/dev/null &
LOGCAT_PID=$!
sleep 1

LAUNCH_TS="$(adb -s "$SERIAL" shell date '+%s.%3N')"
adb -s "$SERIAL" shell am start -W -n "$ACTIVITY" >/dev/null

# Wait for the end marker (or timeout).
DEADLINE=$((SECONDS + TIMEOUT_S))
while (( SECONDS < DEADLINE )); do
    if grep -q "TTFS.*LIST_DISPLAYED" "$LOG"; then break; fi
    sleep 0.25
done
kill "$LOGCAT_PID" 2>/dev/null || true
wait "$LOGCAT_PID" 2>/dev/null || true
sleep 0.5  # let logcat flush

awk -v run="$RUN_LABEL" '
/TTFS/ {
    epoch = $1 + 0
    if (match($0, /ANCHOR activityUptimeMs=([0-9]+)/, a) && match($0, /processStartUptimeMs=([0-9]+)/, p)) {
        anchor_epoch = epoch
        proc_start_epoch = epoch - (a[1] - p[1]) / 1000.0
        process_start_set = 1
    } else if (match($0, /(VIEWMODEL_INIT|IS_READY|FULL_INIT_START|FULL_INIT_DONE|DB_OPS_LAUNCHED|BACKUP_START|BACKUP_END|SEARCH_START|SEARCH_DONE|LIST_DISPLAYED)/, m)) {
        marker = m[1]
        if (marker == "LIST_DISPLAYED" && ttfs == "") {
            ttfs = (epoch - proc_start_epoch) * 1000.0
        }
        if (!(marker in first)) {
            first[marker] = (epoch - proc_start_epoch) * 1000.0
            order[++n] = marker
        }
        extra = substr($0, RSTART + RLENGTH)
        sub(/^[ )]*Kermit\(/, "", extra)
        sub(/[)]+$/, "", extra)
        details[marker] = extra
    }
}
END {
    if (!process_start_set) { print "PARSE_ERROR: no ANCHOR marker found"; exit 2 }
    if (ttfs == "") { print "PARSE_ERROR: LIST_DISPLAYED not reached within timeout"; exit 2 }
    printf "run=%s  TTFS=%.0f ms\n", run, ttfs
    for (i = 1; i <= n; i++) {
        k = order[i]
        printf "  %-16s %+8.0f ms  %s\n", k, first[k], details[k]
    }
}
' "$LOG"

echo "raw log: $LOG"