#!/system/bin/sh
MODDIR=${0%/*}
# One supervisor per installed module. PID start time prevents PID reuse mistakes.
LOCK=/dev/enable_pixel_5g_supervisor.lock
start_time() { sed 's/.*) //' "/proc/$1/stat" 2>/dev/null | awk '{print $20}'; }
if ! mkdir "$LOCK" 2>/dev/null; then
    owner=$(cat "$LOCK/pid" 2>/dev/null)
    recorded=$(cat "$LOCK/start" 2>/dev/null)
    case "$owner" in ''|*[!0-9]*) exit 0;; esac
    [ -n "$recorded" ] && [ "$recorded" = "$(start_time "$owner")" ] && exit 0
    [ -z "$recorded" ] && kill -0 "$owner" 2>/dev/null && exit 0
    rm -f "$LOCK/pid" "$LOCK/start"; rmdir "$LOCK" 2>/dev/null
    mkdir "$LOCK" 2>/dev/null || exit 0
fi
printf '%s\n' "$$" > "$LOCK/pid"
start_time "$$" > "$LOCK/start"
export PIXELIMS_SUPERVISOR_PID=$$
export PIXELIMS_SUPERVISOR_START=$(start_time "$$")
reason=supervisor_stopped
health() {
    if ! sh "$MODDIR/health.sh" "$1" "$2" > /dev/null 2> "$MODDIR/health.error"; then
        KSU_MODULE=EnablePixel5G /data/adb/ksud module config set --temp override.description '⚠️ 自检未完成 · 请查看 health.error' 2>/dev/null
    fi
}
cleanup() {
    health stopped "$reason"
    rm -f "$LOCK/pid" "$LOCK/start"; rmdir "$LOCK" 2>/dev/null
}
trap cleanup EXIT
trap 'exit 0' HUP INT TERM
health waiting boot_in_progress
# Verify compatibility.sh before sourcing the platform gate (avoid circular trust).
expected=$(awk -v key="compatibility.sh" '
    {
        if (in_block) {
            if ($0 ~ /^[[:space:]]*\}[[:space:]]*,?[[:space:]]*$/) exit 1
            if ($0 ~ /^[[:space:]]*"sha256"[[:space:]]*:[[:space:]]*"[0-9a-f]+"[[:space:]]*,?[[:space:]]*$/) {
                val = $0; sub(/^[[:space:]]*"sha256"[[:space:]]*:[[:space:]]*"/, "", val); sub(/"[[:space:]]*,?[[:space:]]*$/, "", val)
                if (length(val) != 64) exit 1
                print val; found = 1; exit 0
            }
        } else if ($0 ~ /^[[:space:]]*"/) {
            line = $0; sub(/^[[:space:]]*"/, "", line); q = index(line, "\"")
            if (q > 0 && substr(line, 1, q - 1) == key && substr(line, q + 1) ~ /^[[:space:]]*:[[:space:]]*\{[[:space:]]*$/) in_block = 1
        }
    }
    END { if (!found) exit 1 }
' "$MODDIR/manifest.json" 2>/dev/null)
actual=$(sha256sum "$MODDIR/compatibility.sh" 2>/dev/null | awk '{print $1}')
case "$expected" in ''|*[!0-9a-f]*) expected="";; esac
if [ "${#expected}" -ne 64 ] || [ "$expected" != "$actual" ]; then reason=module_integrity_failed; exit 1; fi
. "$MODDIR/compatibility.sh"
pixel_framework_eligible || { reason=unsupported_platform; exit 0; }
waited=0
while [ "$(getprop sys.boot_completed)" != 1 ]; do
    [ "$waited" -ge 180 ] && { reason=boot_wait_timeout; exit 1; }
    sleep 2; waited=$((waited+2))
done
delay=10
unready_retries=0
stable_streak=0
while [ ! -f "$MODDIR/disable" ] && [ ! -f "$MODDIR/remove" ]; do
    if [ "$(service check carrier_config 2>/dev/null)" = 'Service carrier_config: found' ]; then
        # The helper validates the exact target SIM, readiness, idle state and all managed values.
        # No-op readback avoids repeated overrides and config-change loops.
        if timeout 45 sh "$MODDIR/control.sh" maintain > "$MODDIR/status.json.new" 2> "$MODDIR/service.error"; then
            target_count=$(sed -n 's/.*"targetCount"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\)[[:space:]]*[,}].*/\1/p' "$MODDIR/status.json.new")
            case "$target_count" in
                ''|*[!0-9]*)
                    rm -f "$MODDIR/status.json.new"
                    health failed framework_check_failed
                    [ "$stable_streak" -gt 0 ] && delay=10
                    stable_streak=0
                    delay=$((delay*2)); [ "$delay" -gt 120 ] && delay=120
                    ;;
                *)
                    if mv "$MODDIR/status.json.new" "$MODDIR/status.json"; then
                        if [ "$target_count" -eq 0 ]; then
                            health checked no_ready_target_subscription
                            stable_streak=0
                            if [ "$unready_retries" -lt 12 ]; then
                                unready_retries=$((unready_retries+1))
                                delay=10
                            else
                                delay=120
                            fi
                        else
                            health checked framework_readback_completed
                            unready_retries=0
                            stable_streak=$((stable_streak+1))
                            # 稳态只读复核阶梯退避：120s -> 300s -> 900s -> 1800s，显著降低待机功耗。
                            case "$stable_streak" in
                                1) delay=120;;
                                2) delay=300;;
                                3) delay=900;;
                                *) delay=1800;;
                            esac
                        fi
                    else
                        health failed status_record_write_failed
                        stable_streak=0
                        delay=20
                    fi
                    ;;
            esac
        else
            rm -f "$MODDIR/status.json.new"
            health failed framework_check_failed
            [ "$stable_streak" -gt 0 ] && delay=10
            stable_streak=0
            delay=$((delay*2)); [ "$delay" -gt 120 ] && delay=120
        fi
    else
        health waiting carrier_service_unavailable
        stable_streak=0
        delay=10
    fi
    sleep "$delay"
done
reason=module_disabled_or_removed
