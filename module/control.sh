#!/system/bin/sh
# Public module-only entry point. No companion package or LSPosed dependency.
MODDIR=${0%/*}
ACTION=${1:-status}
case "$ACTION" in status) EXTRA=--status;; maintain|apply) EXTRA=;; *) echo '[ERROR] Expected status|maintain|apply' >&2; exit 1;; esac
LOCK="/dev/enable_pixel_5g_control.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
    owner=$(cat "$LOCK/pid" 2>/dev/null)
    [ -z "$owner" ] && exit 75
    if [ -n "$owner" ] && kill -0 "$owner" 2>/dev/null; then echo '[BUSY] Control already running' >&2; exit 75; fi
    rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null
    mkdir "$LOCK" 2>/dev/null || exit 75
fi
printf '%s\n' "$$" > "$LOCK/pid"
RUNDIR="/dev/enable_pixel_5g_helper_$$"
cleanup() { rm -f "$RUNDIR/override.dex" "$RUNDIR/policy.json" "$RUNDIR/status.json" "$RUNDIR/boot-mount.json"; rmdir "$RUNDIR" 2>/dev/null; rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
# 先校验 compatibility.sh 再 source，避免循环信任。
_compat_expected=$(awk -v key="compatibility.sh" '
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
_compat_actual=$(sha256sum "$MODDIR/compatibility.sh" 2>/dev/null | awk '{print $1}')
case "$_compat_expected" in ''|*[!0-9a-f]*) _compat_expected="";; esac
if [ "${#_compat_expected}" -ne 64 ] || [ "$_compat_expected" != "$_compat_actual" ]; then
    echo "[ERROR] Integrity failure: compatibility.sh" >&2
    exit 1
fi
. "$MODDIR/compatibility.sh"
for node in override.dex policy.json full-files.tsv; do
    expected=$(pixel_manifest_sha256 "$node" "$MODDIR/manifest.json")
    actual=$(sha256sum "$MODDIR/$node" 2>/dev/null | awk '{print $1}')
    if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then echo "[ERROR] Integrity failure: $node" >&2; exit 1; fi
done
mkdir "$RUNDIR" && chmod 0755 "$RUNDIR" || exit 1
for node in override.dex policy.json; do
    cp "$MODDIR/$node" "$RUNDIR/$node" && chmod 0444 "$RUNDIR/$node" && chcon u:object_r:system_file:s0 "$RUNDIR/$node" || exit 1
done
# A snapshot for the system-UID helper; missing/stale observations remain unknown.
if [ -f "$MODDIR/boot-mount.json" ]; then
    cp "$MODDIR/boot-mount.json" "$RUNDIR/boot-mount.json" || exit 1
else
    printf '{}\n' > "$RUNDIR/boot-mount.json" || exit 1
fi
chmod 0444 "$RUNDIR/boot-mount.json" && chcon u:object_r:system_file:s0 "$RUNDIR/boot-mount.json" || exit 1
manifest_sha=$(sha256sum "$MODDIR/manifest.json" 2>/dev/null | awk '{print $1}')
case "$manifest_sha" in ''|*[!0-9a-f]*) exit 1;; esac
[ "${#manifest_sha}" -eq 64 ] || exit 1
GUARD_EXTRA=""
if [ "$ACTION" != status ]; then
    GUARD_DIR=/dev/enable_pixel_5g_write_guard
    [ ! -L "$GUARD_DIR" ] || { echo '[ERROR] Invalid write guard directory' >&2; exit 1; }
    mkdir -p "$GUARD_DIR" && chown 1000:1000 "$GUARD_DIR" && chmod 0700 "$GUARD_DIR" &&
        chcon u:object_r:system_file:s0 "$GUARD_DIR" || exit 1
    GUARD_EXTRA="--write-guard $GUARD_DIR/state.bin"
fi
# Manage communication parameters only; never select a video profile.
su 1000 -c "CLASSPATH=$RUNDIR/override.dex app_process /system/bin ApplyCarrierOverride --policy $RUNDIR/policy.json --boot-status $RUNDIR/boot-mount.json --manifest-sha256 $manifest_sha $GUARD_EXTRA $EXTRA" > "$RUNDIR/status.json"
result=$?
cat "$RUNDIR/status.json"
exit "$result"
