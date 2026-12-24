#!/system/bin/sh
# 维护者 iCassius。设备属性只作为数据读取，绝不作为 shell 代码执行。
# 若调用方未预设 MODDIR，则基于当前脚本路径安全回退（始终优先使用调用方传入值）。
if [ -z "${MODDIR:-}" ]; then
    case "$0" in
        */*) MODDIR=${0%/*};;
        *) MODDIR=$(pwd);;
    esac
    [ -n "$MODDIR" ] || MODDIR=.
fi

PIXEL_EXPECTED_BASEBAND=g5400i-260604-260807-B-16035863
PIXEL_VENDOR_CFG_STOCK=081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b
PIXEL_VENDOR_CFG_PAYLOAD=e947d6631b7ba889f94606020ea8b53837662579ce155d2c5433e48f6d54227e
PIXEL_VENDOR_OPEN_STOCK=3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f
PIXEL_VENDOR_OPEN_PAYLOAD=53c90c629f1591255afb39a13868f8dce3cc1536f3bdd502110acd56fe802898
PIXEL_EARLY_PROBE_TIMEOUT=${PIXEL_EARLY_PROBE_TIMEOUT:-10}

# 精确解析 manifest.json 中指定条目的 sha256（拒绝空值、非法长度与非小写十六进制）。
# 仅匹配精确 JSON 键与同一对象块内的 sha256 字段，避免子串或正则通配误匹配。
pixel_manifest_sha256() {
    _pm_key=$1
    _pm_file=${2:-$MODDIR/manifest.json}
    [ -n "$_pm_key" ] && [ -f "$_pm_file" ] && [ -r "$_pm_file" ] || return 1
    _pm_val=$(awk -v key="$_pm_key" '
        {
            if (in_block) {
                if ($0 ~ /^[[:space:]]*\}[[:space:]]*,?[[:space:]]*$/) {
                    exit 1
                }
                if ($0 ~ /^[[:space:]]*"sha256"[[:space:]]*:[[:space:]]*"[0-9a-f]+"[[:space:]]*,?[[:space:]]*$/) {
                    val = $0
                    sub(/^[[:space:]]*"sha256"[[:space:]]*:[[:space:]]*"/, "", val)
                    sub(/"[[:space:]]*,?[[:space:]]*$/, "", val)
                    if (length(val) != 64) exit 1
                    print val
                    found = 1
                    exit 0
                }
            } else if ($0 ~ /^[[:space:]]*"/) {
                line = $0
                sub(/^[[:space:]]*"/, "", line)
                q = index(line, "\"")
                if (q > 0) {
                    k = substr(line, 1, q - 1)
                    rest = substr(line, q + 1)
                    if (k == key && rest ~ /^[[:space:]]*:[[:space:]]*\{[[:space:]]*$/) {
                        in_block = 1
                    }
                }
            }
        }
        END { if (!found) exit 1 }
    ' "$_pm_file" 2>/dev/null) || return 1
    [ "${#_pm_val}" -eq 64 ] || return 1
    case "$_pm_val" in *[!0-9a-f]*) return 1;; esac
    printf '%s\n' "$_pm_val"
}

# 安装范围仍包含现行 Pixel 9/10 型号白名单；它不授予 vendor 文件资格。
pixel_framework_eligible() {
    [ "$(getprop ro.product.manufacturer)" = Google ] || return 1
    [ "$(getprop ro.product.brand)" = google ] || return 1
    case "$(getprop ro.product.model)" in
        'Pixel 9'|'Pixel 9 Pro'|'Pixel 9 Pro XL'|'Pixel 9 Pro Fold'|'Pixel 9a'|\
        'Pixel 10'|'Pixel 10 Pro'|'Pixel 10 Pro XL'|'Pixel 10 Pro Fold'|'Pixel 10a') ;;
        *) return 1;;
    esac
    sdk=$(getprop ro.build.version.sdk)
    case "$sdk" in ''|*[!0-9]*) return 1;; esac
    [ "$sdk" -ge 31 ]
}

pixel_modem_matches() {
    PIXEL_COMPAT_REASON=modem_read_failed
    pixel_baseband=$(getprop gsm.version.baseband) || return 1
    PIXEL_BASEBAND=$pixel_baseband
    PIXEL_COMPAT_REASON=modem_unavailable
    [ -n "$pixel_baseband" ] || return 1
    PIXEL_COMPAT_REASON=modem_unverified
    printf '%s\n' "$pixel_baseband" | awk -F',' -v expected="$PIXEL_EXPECTED_BASEBAND" '
        {
            if (NR != 1 || NF == 0) exit 1
            for (i=1;i<=NF;i++) {
                gsub(/^[[:space:]]+|[[:space:]]+$/, "", $i)
                if ($i == "" || $i != expected) exit 1
            }
            seen=1
        }
        END {if (!seen) exit 1}' || return 1
    PIXEL_COMPAT_REASON=verified
}

pixel_vendor_identity() {
    [ "$(getprop ro.product.device)" = mustang ] || { PIXEL_COMPAT_REASON=vendor_device_unverified; return 1; }
    pixel_modem_matches
}

pixel_mount_identity() {
    PIXEL_MODEM_EVIDENCE=none
    PIXEL_COMPAT_REASON=unsupported_platform
    pixel_framework_eligible || return 1
    PIXEL_COMPAT_REASON=vendor_device_unverified
    [ "$(getprop ro.product.device)" = mustang ] || return 1

    # 已启动的 modem consumer 或不同 mount namespace 都禁止热挂载。
    for pixel_consumer in cpboot-daemon zygote; do
        pixel_consumer_state=$(getprop "init.svc.$pixel_consumer") || { PIXEL_COMPAT_REASON=early_property_unreadable; return 1; }
        case "$pixel_consumer_state" in ''|stopped) ;; *) PIXEL_COMPAT_REASON=early_window_closed; return 1;; esac
    done
    pixel_boot_completed=$(getprop sys.boot_completed) || { PIXEL_COMPAT_REASON=early_property_unreadable; return 1; }
    [ "$pixel_boot_completed" != 1 ] || { PIXEL_COMPAT_REASON=early_window_closed; return 1; }
    pixel_namespace=$(readlink /proc/self/ns/mnt) || { PIXEL_COMPAT_REASON=early_namespace_unverified; return 1; }
    pixel_init_namespace=$(readlink /proc/1/ns/mnt) || { PIXEL_COMPAT_REASON=early_namespace_unverified; return 1; }
    [ -n "$pixel_namespace" ] && [ "$pixel_namespace" = "$pixel_init_namespace" ] || { PIXEL_COMPAT_REASON=early_namespace_unverified; return 1; }

    if pixel_modem_matches; then
        PIXEL_MODEM_EVIDENCE=runtime_property
        return 0
    fi
    # 非空冲突、属性读取失败或解析异常一律拒绝；仅空基带进入完整分区画像检查。
    [ "$PIXEL_COMPAT_REASON" = modem_unavailable ] || return 1
    PIXEL_EARLY_PROBE_ELAPSED=""
    _probe_timeout=${PIXEL_EARLY_PROBE_TIMEOUT:-10}
    case "$_probe_timeout" in ''|*[!0-9]*) _probe_timeout=10;; esac
    [ "$_probe_timeout" -gt 0 ] || _probe_timeout=10
    if [ ! -f "$MODDIR/early-modem.sh" ] || [ ! -r "$MODDIR/early-modem.sh" ]; then
        PIXEL_COMPAT_REASON=early_probe_unavailable
        return 1
    fi
    _probe_start=$(awk '{print $1}' /proc/uptime 2>/dev/null)
    PIXEL_COMPAT_REASON=early_probe_failed
    early_result=$(timeout "$_probe_timeout" sh "$MODDIR/early-modem.sh" probe 2>/dev/null)
    early_rc=$?
    _probe_end=$(awk '{print $1}' /proc/uptime 2>/dev/null)
    case "$_probe_start:$_probe_end" in
        [0-9]*:[0-9]*)
            PIXEL_EARLY_PROBE_ELAPSED=$(awk -v s="$_probe_start" -v e="$_probe_end" 'BEGIN{printf "%.3f", e-s}' 2>/dev/null);;
    esac
    if [ "$early_rc" -eq 0 ] && [ "$early_result" = verified_active_modem_partition ]; then
        PIXEL_MODEM_EVIDENCE=verified_active_modem_partition
        PIXEL_COMPAT_REASON=verified
        return 0
    fi
    if [ "$early_rc" -eq 124 ]; then
        PIXEL_COMPAT_REASON=early_probe_timeout
        return 1
    fi
    case "$early_result" in early_[a-z_]*) PIXEL_COMPAT_REASON=$early_result;; esac
    return 1
}

# vendor-only-mustang 仅接受两个固定目标及每个目标已登记的 stock/payload 摘要。
pixel_files_compatible() {
    requested_group=$1
    PIXEL_COMPAT_TARGET=""; PIXEL_COMPAT_HASH=""
    PIXEL_COMPAT_REASON=file_table_unavailable
    [ -s "$MODDIR/full-files.tsv" ] || return 1
    [ "$requested_group" = vendor ] || { PIXEL_COMPAT_REASON=unsupported_payload_group; return 1; }
    matched=0; seen_cfg=0; seen_open=0
    while IFS=' ' read -r group target accepted extra; do
        [ -n "$group$target$accepted$extra" ] || continue
        [ "$group" = vendor ] || { PIXEL_COMPAT_REASON=file_table_invalid; return 1; }
        [ -z "$extra" ] || { PIXEL_COMPAT_REASON=file_table_invalid; return 1; }
        PIXEL_COMPAT_TARGET=$target; PIXEL_COMPAT_HASH=""
        PIXEL_COMPAT_REASON=file_table_invalid
        case "$target:$accepted" in
            "/vendor/firmware/carrierconfig/cfg.db:$PIXEL_VENDOR_CFG_STOCK,$PIXEL_VENDOR_CFG_PAYLOAD")
                [ "$seen_cfg" -eq 0 ] || return 1; seen_cfg=1;;
            "/vendor/etc/open_carrier_info.dat:$PIXEL_VENDOR_OPEN_STOCK,$PIXEL_VENDOR_OPEN_PAYLOAD")
                [ "$seen_open" -eq 0 ] || return 1; seen_open=1;;
            *) return 1;;
        esac
        PIXEL_COMPAT_REASON=target_missing
        [ -f "$target" ] && [ -r "$target" ] || return 1
        PIXEL_COMPAT_REASON=target_read_failed
        digest_line=$(sha256sum "$target" 2>/dev/null) || return 1
        actual=${digest_line%% *}
        PIXEL_COMPAT_HASH=$actual
        [ "${#actual}" -eq 64 ] || return 1
        case "$actual" in *[!0-9a-f]*) return 1;; esac
        PIXEL_COMPAT_REASON=target_hash_unverified
        case ",$accepted," in *",$actual,"*) ;; *) return 1;; esac
        matched=$((matched+1))
    done < "$MODDIR/full-files.tsv"
    PIXEL_COMPAT_REASON=file_table_invalid
    [ "$matched" -eq 2 ] && [ "$seen_cfg" -eq 1 ] && [ "$seen_open" -eq 1 ] || return 1
    PIXEL_COMPAT_REASON=verified
}
