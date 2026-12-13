#!/usr/bin/env bash
# Reboot the emulator and wait until it is fully booted + settled.
# Used before provisioned-cold-start batches so page-cache state is
# comparable across branches (no root on production builds -> cannot drop caches).
set -euo pipefail

adb reboot
adb wait-for-device
for _ in $(seq 1 150); do
    boot="$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
    [ "$boot" = "1" ] && break
    sleep 2
done
# Extra settle time so background system services calm down.
sleep 15
echo "BOOT_READY"