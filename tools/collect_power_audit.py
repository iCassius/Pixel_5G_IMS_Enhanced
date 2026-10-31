#!/usr/bin/env python3
"""Collect a read-only PixelIMS/satellite power evidence snapshot through ADB.

Raw command output is written to a local evidence directory. Standard output only
contains file sizes, return codes, and a sanitized summary. This tool never runs
control.sh, changes package state, clears logs, or reboots the device.
"""

from __future__ import annotations

import argparse
import datetime as _datetime
import json
import pathlib
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from typing import Any, Mapping


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_TIMEOUT_SECONDS = 45
SATELLITE_SERVICE = "SatelliteEligibilityJobService"
SATELLITE_SERVICE_FQN = (
    "com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService"
)
SAFE_APN_LABELS = frozenset(
    {
        "ims",
        "ctlte",
        "ctnet",
        "ctwap",
        "cmnet",
        "cmwap",
        "uninet",
        "unim2m",
        "3gnet",
        "default",
        "mms",
        "supl",
        "dun",
        "hipri",
        "fota",
        "ia",
        "emergency",
        "xcap",
    }
)

_ISO_TIME = re.compile(
    r"(?<!\d)(?P<stamp>\d{4}-(?P<month>\d{2})-(?P<day>\d{2})"
    r"[T ](?P<hour>\d{2}):\d{2}:\d{2}(?:\.\d+)?"
    r"(?P<zone>Z|[+-]\d{2}:?\d{2})?)"
)
_LOGCAT_TIME = re.compile(
    r"(?<!\d)(?P<month>\d{2})-(?P<day>\d{2})[ T]"
    r"(?P<hour>\d{2}):\d{2}:\d{2}(?:\.\d+)?"
)
_JOB_MARKER = re.compile(r"(?<![A-Za-z0-9_])(?P<sign>[+-])job(?![A-Za-z0-9_])")
_COMPONENT = re.compile(r"(?<![A-Za-z0-9_$])(?P<component>[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+)")
_PHONE_ID = re.compile(r"\b(?:m?phone\s*id|phoneId|mPhoneId)\s*[:= ]\s*(\d+)\b", re.I)
_PHONE_BRACKET = re.compile(r"\bPhone\s*\[\s*(\d+)\s*\]", re.I)
_CONNECT_FIELD = re.compile(r"\b(?:mLast|last|m)?connect(?:ion)?(?:time|at)\b\s*[:=]\s*([0-9TZ:._+/-]+)", re.I)
_DISCONNECT_FIELD = re.compile(r"\b(?:mLast|last|m)?disconnect(?:ion)?(?:time|at)\b\s*[:=]\s*([0-9TZ:._+/-]+)", re.I)
_FAIL_CAUSE = re.compile(
    r"\b(?:mLast(?:Data)?FailCause|last(?:Data)?FailCause|failCause|failcause|fail\s*cause)"
    r"\s*[:=]\s*([A-Za-z0-9_]+)",
    re.I,
)
_APN_VALUE = re.compile(r"\b(?:mApnName|apnName|apnType|apn)\s*[:=]\s*[\"']?([A-Za-z0-9_.,-]+)", re.I)
_APN_SETTING_LABEL = re.compile(
    r"\bAPN\s+Setting\s*:\s*\[ApnSetting\]\s*([A-Za-z0-9_.-]+)", re.I
)
_REGISTRY_STATE = re.compile(
    r"\bnotifyDataConnectionForSubscriber\s*:\s*.*?\bstate\s*:\s*"
    r"(DISCONNECTED|CONNECTING|CONNECTED)\b",
    re.I,
)
_PACKAGE_FIELD = re.compile(r"^(?P<indent>\s*)(?P<name>[A-Za-z][A-Za-z0-9_]*)\s*:\s*(?P<tail>.*)$")
_SATELLITE_SERVICE_FQN = re.compile(
    rf"(?<![A-Za-z0-9_.$]){re.escape(SATELLITE_SERVICE_FQN)}(?![A-Za-z0-9_.$])"
)
_HIGH_RADIO = re.compile(
    r"\b(?:high[ _-]+radio(?:[ _-]+power)?|radio[ _-]+high[ _-]+power|"
    r"high[ _-]+(?:tx|transmit)[ _-]+power)\b",
    re.I,
)


def _decode(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return value.decode("utf-8", errors="replace")


def parse_timestamp(value: str) -> dict[str, str] | None:
    """Parse a source timestamp without assigning a timezone or converting it."""
    match = _ISO_TIME.search(value)
    if match:
        zone = match.group("zone") or ""
        timezone = "UTC" if zone == "Z" else ("explicit_offset" if zone else "unknown")
        return {
            "raw": match.group("stamp"),
            "monthDayHour": f"{match.group('month')}-{match.group('day')} {match.group('hour')}",
            "timezone": timezone,
        }
    match = _LOGCAT_TIME.search(value)
    if match:
        return {
            "raw": match.group(0),
            "monthDayHour": f"{match.group('month')}-{match.group('day')} {match.group('hour')}",
            "timezone": "unknown",
        }
    return None


def _target_component(line: str) -> tuple[str, str] | None:
    for match in _COMPONENT.finditer(line):
        component = match.group("component")
        package, class_name = component.split("/", 1)
        if class_name.rsplit(".", 1)[-1] == SATELLITE_SERVICE and "$" not in class_name:
            return package, component
    return None


def parse_jobscheduler_events(text: str) -> dict[str, Any]:
    """Count exact-service +job/-job records separately, grouped by month/day/hour."""
    counts: Counter[str] = Counter()
    grouped: dict[str, Counter[str]] = defaultdict(Counter)
    events: list[dict[str, Any]] = []
    packages: set[str] = set()
    unknown_time = 0

    for line in text.splitlines():
        marker = _JOB_MARKER.search(line)
        component = _target_component(line)
        if marker is None or component is None:
            continue
        sign = f"{marker.group('sign')}job"
        counts[sign] += 1
        packages.add(component[0])
        timestamp = parse_timestamp(line)
        if timestamp is None:
            unknown_time += 1
            hour = None
            raw_time = None
            timezone = "unknown"
        else:
            hour = timestamp["monthDayHour"]
            raw_time = timestamp["raw"]
            timezone = timestamp["timezone"]
            grouped[hour][sign] += 1
        events.append(
            {
                "action": sign,
                "component": component[1],
                "timestamp": raw_time,
                "monthDayHour": hour,
                "timezone": timezone,
            }
        )

    return {
        "counts": {"+job": counts["+job"], "-job": counts["-job"]},
        "byMonthDayHour": {
            hour: {"+job": grouped[hour]["+job"], "-job": grouped[hour]["-job"]}
            for hour in sorted(grouped)
        },
        "events": events,
        "unknownTimestampEvents": unknown_time,
        "servicePackages": sorted(packages),
        "timestampPolicy": "Source civil time is retained; absent timezone remains unknown; no UTC conversion is performed.",
    }


def parse_cellular_high_tx_power(text: str) -> dict[str, int]:
    """Count battery-history state transitions independently from job events."""
    transitions = Counter(re.findall(r"(?<![A-Za-z0-9_])([+-])cellular_high_tx_power(?![A-Za-z0-9_])", text))
    return {"+cellular_high_tx_power": transitions["+"], "-cellular_high_tx_power": transitions["-"]}


def count_high_radio_log_events(text: str) -> int:
    """Count explicit high-radio/high-transmit-power log lines without job attribution."""
    return sum(1 for line in text.splitlines() if _HIGH_RADIO.search(line))


def parse_uptime_seconds(text: str) -> float | None:
    match = re.match(r"\s*(\d+(?:\.\d+)?)", text)
    return round(float(match.group(1)), 3) if match else None


def _safe_registry_time(value: str) -> dict[str, str] | None:
    parsed = parse_timestamp(value)
    if parsed:
        return {"value": parsed["raw"], "timezone": parsed["timezone"]}
    if re.fullmatch(r"\d{1,18}", value):
        return {"value": value, "timezone": "unknown", "unit": "not_reported"}
    return None


def _line_start_iso_timestamp(line: str) -> dict[str, str] | None:
    candidate = line.lstrip()
    match = _ISO_TIME.match(candidate)
    return parse_timestamp(match.group("stamp")) if match else None


def _safe_apn_label(value: str) -> str | None:
    label = value.strip().strip("[]{}()'\".,;:").lower()
    return label if label in SAFE_APN_LABELS else None


def parse_telephony_registry(text: str) -> dict[str, Any]:
    """Extract phoneId=0 notifyDataConnection events and sanitized registry fields."""
    current_phone: int | None = None
    connections: list[dict[str, str]] = []
    disconnections: list[dict[str, str]] = []
    state_events: list[dict[str, Any]] = []
    state_counts: Counter[str] = Counter()
    apn_labels: set[str] = set()
    fail_causes: set[str] = set()
    redacted_apn_values = 0
    phone_zero_lines = 0

    for line in text.splitlines():
        id_match = _PHONE_ID.search(line) or _PHONE_BRACKET.search(line)
        if id_match:
            current_phone = int(id_match.group(1))
        phone_zero = current_phone == 0
        if phone_zero:
            phone_zero_lines += 1

            for match in _CONNECT_FIELD.finditer(line):
                parsed = _safe_registry_time(match.group(1))
                if parsed and parsed not in connections:
                    connections.append(parsed)
            for match in _DISCONNECT_FIELD.finditer(line):
                parsed = _safe_registry_time(match.group(1))
                if parsed and parsed not in disconnections:
                    disconnections.append(parsed)

            candidates: set[str] = set()
            for match in _APN_SETTING_LABEL.finditer(line):
                candidates.add(match.group(1))
            for match in _APN_VALUE.finditer(line):
                candidates.update(match.group(1).split(","))
            normalized_candidates = {
                candidate.strip().strip("[]{}()'\".,;:").lower() for candidate in candidates
            }
            safe_candidates = normalized_candidates & SAFE_APN_LABELS
            if safe_candidates:
                apn_labels.update(safe_candidates)
            if normalized_candidates - SAFE_APN_LABELS:
                redacted_apn_values += 1

            for match in _FAIL_CAUSE.finditer(line):
                fail_causes.add(match.group(1)[:64].upper())

        state_match = _REGISTRY_STATE.search(line)
        if state_match:
            event_id = _PHONE_ID.search(line) or _PHONE_BRACKET.search(line)
            event_phone = int(event_id.group(1)) if event_id else current_phone
            if event_phone != 0:
                continue
            state = state_match.group(1).upper()
            timestamp = _line_start_iso_timestamp(line)
            if timestamp:
                time_record = {"value": timestamp["raw"], "timezone": timestamp["timezone"]}
                hour = timestamp["monthDayHour"]
            else:
                time_record = None
                hour = None

            candidates = set()
            for match in _APN_SETTING_LABEL.finditer(line):
                candidates.add(match.group(1))
            for match in _APN_VALUE.finditer(line):
                candidates.update(match.group(1).split(","))
            safe_candidates = sorted(
                label for label in {_safe_apn_label(candidate) for candidate in candidates} if label
            )
            fail_match = _FAIL_CAUSE.search(line)
            fail_cause = fail_match.group(1).upper() if fail_match else None
            if fail_cause:
                fail_causes.add(fail_cause)
            state_counts[state] += 1
            event = {
                "state": state,
                "timestamp": time_record["value"] if time_record else None,
                "monthDayHour": hour,
                "timezone": time_record["timezone"] if time_record else "unknown",
                "apnLabel": safe_candidates[0] if safe_candidates else None,
                "failCause": fail_cause,
            }
            state_events.append(event)
            if time_record and state == "CONNECTED" and time_record not in connections:
                connections.append(time_record)
            if time_record and state == "DISCONNECTED" and time_record not in disconnections:
                disconnections.append(time_record)

    return {
        "phoneId": 0,
        "phoneId0LinesScanned": phone_zero_lines,
        "stateEventCount": len(state_events),
        "stateCounts": {state: state_counts[state] for state in ("DISCONNECTED", "CONNECTING", "CONNECTED")},
        "stateEvents": state_events,
        "connectionTimes": connections,
        "disconnectionTimes": disconnections,
        "apnLabels": sorted(apn_labels),
        "redactedApnValueCount": redacted_apn_values,
        "failCauses": sorted(fail_causes),
        "timestampPolicy": "Source timestamps are retained; timezone is unknown unless the source states one; no UTC conversion is performed.",
    }


def parse_write_events(text: str) -> dict[str, Any]:
    """Summarize write guard events without returning boot IDs or subscription tokens."""
    try:
        root = json.loads(text)
        events = root.get("events", [])
        if not isinstance(events, list):
            raise ValueError("events is not an array")
    except Exception:
        return {"valid": False, "eventCount": 0, "reason": "unreadable_or_invalid_json"}

    counts: Counter[str] = Counter()
    protected_changed = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        name = event.get("event")
        if name in {"attempt", "readback_passed", "write_or_readback_failed"}:
            counts[name] += 1
        details = event.get("details")
        if isinstance(details, dict) and details.get("protectedConfigChanged") is True:
            protected_changed += 1
    return {
        "valid": True,
        "eventCount": len(events),
        "eventCounts": {name: counts[name] for name in ("attempt", "readback_passed", "write_or_readback_failed")},
        "protectedConfigChangedCount": protected_changed,
        "subscriptionTokensIncludedInSummary": False,
        "bootIdsIncludedInSummary": False,
    }


def parse_package_disabled_components(text: str) -> dict[str, Any]:
    """Report this service's explicit component override for User 0 only."""
    lines = text.splitlines()
    user_header = re.compile(r"^(?P<indent>\s*)User\s+(?P<user_id>\d+)\s*:")
    user_zero_blocks: list[list[str]] = []
    current: list[str] | None = None
    current_indent = 0
    for line in lines:
        header = user_header.match(line)
        if header:
            if current is not None:
                user_zero_blocks.append(current)
            current = [] if header.group("user_id") == "0" else None
            current_indent = len(header.group("indent"))
            continue
        if current is None:
            continue
        line_indent = len(line) - len(line.lstrip())
        if line.strip() and line_indent <= current_indent:
            user_zero_blocks.append(current)
            current = None
            continue
        current.append(line)
    if current is not None:
        user_zero_blocks.append(current)

    def component_field(block: list[str], name: str) -> tuple[bool, list[str]]:
        found = False
        values: list[str] = []
        for index, line in enumerate(block):
            field = _PACKAGE_FIELD.match(line)
            if not field or field.group("name").lower() != name.lower():
                continue
            found = True
            field_indent = len(field.group("indent"))
            tail = field.group("tail").strip()
            if tail and tail.lower() not in {"[]", "null"}:
                values.append(tail)
            if tail:
                continue
            for child in block[index + 1 :]:
                if not child.strip():
                    break
                child_indent = len(child) - len(child.lstrip())
                child_field = _PACKAGE_FIELD.match(child)
                if child_indent <= field_indent or (
                    child_field and len(child_field.group("indent")) == field_indent
                ):
                    break
                values.append(child.strip())
        return found, values

    enabled_field_found = False
    disabled_field_found = False
    enabled_lines: list[str] = []
    disabled_lines: list[str] = []
    for block in user_zero_blocks:
        found, values = component_field(block, "enabledComponents")
        enabled_field_found |= found
        enabled_lines.extend(values)
        found, values = component_field(block, "disabledComponents")
        disabled_field_found |= found
        disabled_lines.extend(values)

    def is_target_component(line: str) -> bool:
        if _SATELLITE_SERVICE_FQN.search(line):
            return True
        for match in _COMPONENT.finditer(line):
            package, class_name = match.group("component").split("/", 1)
            if package != "com.android.settings":
                continue
            if class_name.startswith(package + "."):
                normalized_class = class_name
            elif class_name.startswith("."):
                normalized_class = package + class_name
            else:
                normalized_class = package + "." + class_name
            if normalized_class == SATELLITE_SERVICE_FQN:
                return True
        return False

    enabled_listed = any(is_target_component(line) for line in enabled_lines)
    disabled_listed = any(is_target_component(line) for line in disabled_lines)
    if enabled_listed and disabled_listed:
        component_state = "conflict"
    elif disabled_listed:
        component_state = "disabled"
    elif enabled_listed:
        component_state = "enabled"
    elif enabled_field_found or disabled_field_found:
        component_state = "not_listed"
    else:
        component_state = "unknown"

    def listed_components(values: list[str]) -> set[str]:
        result: set[str] = set()
        for value in values:
            result.update(match.group(0) for match in _COMPONENT.finditer(value))
            result.update(match.group(0) for match in _SATELLITE_SERVICE_FQN.finditer(value))
        return result

    enabled_tokens = listed_components(enabled_lines)
    disabled_tokens = listed_components(disabled_lines)
    return {
        "userId": 0,
        "user0SectionFound": bool(user_zero_blocks),
        "disabledComponentsFieldFound": disabled_field_found,
        "enabledComponentsFieldFound": enabled_field_found,
        "disabledComponentCount": len(disabled_tokens) if disabled_tokens else sum(1 for line in disabled_lines if line),
        "enabledComponentCount": len(enabled_tokens) if enabled_tokens else sum(1 for line in enabled_lines if line),
        "satelliteEligibilityJobServiceListedDisabled": disabled_listed,
        "satelliteEligibilityJobServiceListedEnabled": enabled_listed,
        "explicitComponentState": component_state,
        "enabledState": component_state,
    }


_SATELLITE_NONEXISTENT_EXCEPTION = re.compile(
    r"\bIllegalArgumentException\b.*\bnon-existent component\b", re.I
)
_SATELLITE_EXCEPTION_SIGNATURE = (
    "IllegalArgumentException: non-existent component: SatelliteEligibilityJobService"
)
_LOGCAT_PID = re.compile(
    r"(?:\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?|"
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
    r"(?P<pid>\d+)\s+\d+\s+[VDIWEF]\b"
)


def _parse_satellite_nonexistent_component_events(text: str) -> list[dict[str, Any]]:
    """Parse exact SatelliteEligibilityJobService schedule failures from one buffer."""
    lines = text.splitlines()
    events: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        if (
            not _SATELLITE_NONEXISTENT_EXCEPTION.search(line)
            or not _SATELLITE_SERVICE_FQN.search(line)
        ):
            continue
        timestamp = parse_timestamp(line)
        pid_match = _LOGCAT_PID.search(line)
        stamp = timestamp["raw"] if timestamp else None
        # PID is used only to distinguish simultaneous crashes while deduplicating buffers.
        # It is deliberately removed from every user-visible summary.
        identity = (stamp, _SATELLITE_EXCEPTION_SIGNATURE, pid_match.group("pid") if pid_match else None)
        frames: list[str] = []
        for stack_line in lines[index + 1 :]:
            if _SATELLITE_NONEXISTENT_EXCEPTION.search(stack_line) or "FATAL EXCEPTION" in stack_line:
                break
            if not re.search(r"\bat\s+", stack_line):
                if frames:
                    break
                continue
            frame = re.search(r"\bat\s+([A-Za-z0-9_.$]+)\(([^)]*)\)", stack_line)
            if not frame:
                continue
            method = frame.group(1)
            if (
                method == "android.app.JobSchedulerImpl.schedule"
                or "SatelliteEligibilityJobService" in method
                or "SatelliteTileStateReceiver" in method
            ):
                rendered = f"{method}({frame.group(2)})"
                if rendered not in frames:
                    frames.append(rendered)
        events.append(
            {
                "_identity": identity,
                "timestamp": stamp,
                "timezone": timestamp["timezone"] if timestamp else "unknown",
                "stackFrames": frames,
            }
        )
    return events


def summarize_satellite_nonexistent_component_exceptions(
    texts: Mapping[str, str],
) -> dict[str, Any]:
    """Deduplicate exact service failures repeated across logcat buffers."""
    by_source: dict[str, dict[str, Any]] = {}
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for name in sorted(name for name in texts if name.startswith("logcat_")):
        parsed = _parse_satellite_nonexistent_component_events(texts[name])
        source_events: dict[tuple[Any, ...], dict[str, Any]] = {}
        for event in parsed:
            identity = event["_identity"]
            # Without a source timestamp, the record cannot safely be joined to another buffer.
            if identity[0] is None:
                identity = (*identity, name, len(source_events))
            source_events.setdefault(identity, event)
            if identity not in unique:
                unique[identity] = {
                    "timestamp": event["timestamp"],
                    "timezone": event["timezone"],
                    "sources": [],
                    "stackFrames": list(event["stackFrames"]),
                }
            else:
                for frame in event["stackFrames"]:
                    if frame not in unique[identity]["stackFrames"]:
                        unique[identity]["stackFrames"].append(frame)
            if name not in unique[identity]["sources"]:
                unique[identity]["sources"].append(name)
        by_source[name] = {
            "matchingExceptionCount": len(source_events),
            "timestamps": sorted(
                event["timestamp"] for event in source_events.values() if event["timestamp"] is not None
            ),
            "undatedEventCount": sum(1 for event in source_events.values() if event["timestamp"] is None),
        }
    ordered = sorted(
        unique.values(),
        key=lambda event: (event["timestamp"] is None, event["timestamp"] or "", event["sources"]),
    )
    return {
        "signature": _SATELLITE_EXCEPTION_SIGNATURE,
        "deduplicatedIncidentCount": len(ordered),
        "bySource": by_source,
        "events": ordered,
        "deduplicationRule": (
            "Dedupe timestamped entries by source timestamp, exact exception signature, and process identity; "
            "process identifiers are not included in the summary. Undated entries stay separate by buffer."
        ),
    }


def _safe_json_summary(name: str, text: str) -> dict[str, Any] | None:
    if name not in {"module_prop", "health_json", "status_json"}:
        return None
    try:
        if name == "module_prop":
            values = dict(
                line.split("=", 1)
                for line in text.splitlines()
                if "=" in line and line.split("=", 1)[0] in {"version", "versionCode"}
            )
            return values
        value = json.loads(text)
        if name == "health_json":
            keys = ("state", "phase", "reason", "bootMountSucceeded", "frameworkReadbackVerified", "consumerLoad", "businessValidation")
            return {key: value[key] for key in keys if key in value}
        rows = value.get("subscriptions", [])
        return {
            "statusSchema": value.get("statusSchema"),
            "targetCount": value.get("targetCount"),
            "subscriptionRows": len(rows) if isinstance(rows, list) else 0,
            "wroteCount": sum(1 for row in rows if isinstance(row, dict) and row.get("wrote") is True),
            "deferredCount": sum(1 for row in rows if isinstance(row, dict) and row.get("writeDeferred") is True),
            "matchedCount": sum(1 for row in rows if isinstance(row, dict) and row.get("matchesPolicy") is True),
            "protectedConfigChangedCount": sum(1 for row in rows if isinstance(row, dict) and row.get("protectedConfigChanged") is True),
        }
    except Exception:
        return {"parseStatus": "invalid_or_unavailable"}


def summarize_capture_texts(
    texts: Mapping[str, str], command_results: Mapping[str, Mapping[str, Any]] | None = None
) -> dict[str, Any]:
    """Build a sanitized summary from captured text; safe for tests and offline use."""
    command_results = command_results or {}
    job_sources = [name for name in texts if name == "jobscheduler" or name.startswith("logcat_")]
    jobs_by_source = {name: parse_jobscheduler_events(texts[name]) for name in sorted(job_sources)}
    total_counts = Counter()
    total_hours: dict[str, Counter[str]] = defaultdict(Counter)
    for result in jobs_by_source.values():
        total_counts.update(result["counts"])
        for hour, counts in result["byMonthDayHour"].items():
            total_hours[hour].update(counts)

    battery_text = texts.get("battery_history", "")
    battery_history_result = command_results.get("battery_history", {})
    battery_history_ok = "battery_history" in texts and battery_history_result.get("returncode", 0) == 0
    radio_text = "\n".join(texts.get(name, "") for name in ("logcat_radio", "logcat_main", "logcat_system", "logcat_events"))
    registry = parse_telephony_registry(texts.get("telephony_registry", ""))
    package_states = {
        name.removeprefix("package_"): parse_package_disabled_components(text)
        for name, text in texts.items()
        if name.startswith("package_")
    }
    satellite_exceptions = summarize_satellite_nonexistent_component_exceptions(texts)
    file_names = sorted(set(texts) | set(command_results))
    file_coverage = {}
    for name in file_names:
        result = command_results.get(name, {})
        file_coverage[name] = {
            "returncode": result.get("returncode"),
            "bytes": result.get("stdoutBytes", len(texts.get(name, "").encode("utf-8"))),
            "stderrBytes": result.get("stderrBytes", 0),
            "file": result.get("file", f"{name}.txt"),
            "captured": result.get("returncode", 0) == 0 if result else name in texts,
        }
    return {
        "evidenceCoverage": {
            "capturedSources": file_names,
            "sourceFiles": file_coverage,
            "batteryHistoryRequested": "battery_history" in command_results or "battery_history" in texts,
            "packageDumpCount": len(package_states),
        },
        "deviceClock": parse_timestamp(texts.get("device_date", "")),
        "uptimeSeconds": parse_uptime_seconds(texts.get("uptime", "")),
        "module": _safe_json_summary("module_prop", texts.get("module_prop", "")),
        "health": _safe_json_summary("health_json", texts.get("health_json", "")),
        "status": _safe_json_summary("status_json", texts.get("status_json", "")),
        "writeEvents": parse_write_events(texts["write_events"]) if "write_events" in texts else {"present": False},
        "packageDisabledComponents": package_states,
        "satelliteNonexistentComponentExceptions": satellite_exceptions,
        "satelliteJobEvents": {
            "counts": {"+job": total_counts["+job"], "-job": total_counts["-job"]},
            "byMonthDayHour": {
                hour: {"+job": total_hours[hour]["+job"], "-job": total_hours[hour]["-job"]}
                for hour in sorted(total_hours)
            },
            "bySource": {
                source: result["counts"] for source, result in jobs_by_source.items()
            },
            "unknownTimestampEvents": sum(result["unknownTimestampEvents"] for result in jobs_by_source.values()),
            "utcConversion": "not_performed",
        },
        "highRadioLogEventCount": count_high_radio_log_events(radio_text),
        "batteryHistoryCellularHighTxPower": (
            {"collected": True, **parse_cellular_high_tx_power(battery_text)}
            if battery_history_ok
            else {
                "collected": False,
                "reason": "command_failed" if "battery_history" in command_results else "use --battery-history to capture this source",
                "returncode": battery_history_result.get("returncode"),
            }
        ),
        "telephonyRegistryPhoneId0": registry,
        "unprovenCausality": {
            "jobToHighRadioPower": "The snapshot can compare event counts and timestamps; it cannot establish that the job caused radio power use.",
            "jobToCellularHighTxPower": "Battery-history transitions are counted independently from JobScheduler events; causal attribution is not established.",
            "registryTimeline": "A registry snapshot does not by itself identify which process or event changed the connection state.",
        },
    }


def _default_output_directory(now: _datetime.datetime | None = None) -> pathlib.Path:
    now = now or _datetime.datetime.now()
    parent = REPO_ROOT.parent / "evidence"
    stem = f"satellite_power_{now.strftime('%Y%m%d_%H%M%S')}"
    candidate = parent / stem
    suffix = 1
    while candidate.exists():
        candidate = parent / f"{stem}_{suffix:02d}"
        suffix += 1
    return candidate


def _root_shell_argv(command: str) -> list[str]:
    """Keep a compound root command as one remote-shell argument to ``su -c``."""
    return ["shell", "su -c " + shlex.quote(command)]


def _store_command_result(
    out_dir: pathlib.Path, name: str, argv: list[str], serial: str | None = None
) -> tuple[dict[str, Any], str]:
    command = ["adb"]
    if serial:
        command += ["-s", serial]
    command += argv
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=DEFAULT_TIMEOUT_SECONDS,
            check=False,
        )
        stdout = completed.stdout or b""
        stderr = completed.stderr or b""
        returncode = completed.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = _decode(exc.stdout).encode("utf-8", errors="replace")
        stderr = _decode(exc.stderr).encode("utf-8", errors="replace")
        returncode = 124
    except FileNotFoundError as exc:
        stdout = b""
        stderr = (str(exc) + "\n").encode("utf-8", errors="replace")
        returncode = 127
    except Exception as exc:  # Keep the audit running and record a sanitized status.
        stdout = b""
        stderr = (type(exc).__name__ + "\n").encode("utf-8")
        returncode = 125

    output_path = out_dir / f"{name}.txt"
    output_path.write_bytes(stdout)
    stderr_bytes = 0
    if stderr:
        (out_dir / f"{name}.stderr.txt").write_bytes(stderr)
        stderr_bytes = len(stderr)
    result = {
        "returncode": returncode,
        "stdoutBytes": len(stdout),
        "stderrBytes": stderr_bytes,
        "file": output_path.name,
    }
    return result, _decode(stdout)


def _adb_preflight() -> tuple[dict[str, Any], str | None]:
    """Select exactly one online physical device without exposing its serial."""
    try:
        result = subprocess.run(
            ["adb", "devices", "-l"], capture_output=True, timeout=DEFAULT_TIMEOUT_SECONDS, check=False
        )
        output = _decode(result.stdout)
        online: list[str] = []
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device" and not parts[0].startswith("emulator-"):
                online.append(parts[0])
        info = {
            "returncode": result.returncode,
            "stdoutBytes": len(result.stdout or b""),
            "onlinePhysicalDeviceCount": len(online),
            "selected": result.returncode == 0 and len(online) == 1,
        }
        return info, online[0] if result.returncode == 0 and len(online) == 1 else None
    except subprocess.TimeoutExpired as exc:
        return {"returncode": 124, "stdoutBytes": len(_decode(exc.stdout).encode()), "onlinePhysicalDeviceCount": 0, "selected": False}, None
    except FileNotFoundError:
        return {"returncode": 127, "stdoutBytes": 0, "onlinePhysicalDeviceCount": 0, "selected": False}, None
    except Exception as exc:
        return {"returncode": 125, "stdoutBytes": 0, "onlinePhysicalDeviceCount": 0, "selected": False, "errorType": type(exc).__name__}, None


def collect(out_dir: pathlib.Path, battery_history: bool = False) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=False)
    preflight, serial = _adb_preflight()
    command_results: dict[str, dict[str, Any]] = {}
    texts: dict[str, str] = {}

    if serial is not None:
        commands: list[tuple[str, list[str]]] = [
            ("device_date", ["shell", "date", "+%Y-%m-%dT%H:%M:%S%z"]),
            ("uptime", ["shell", "cat", "/proc/uptime"]),
            ("battery", ["shell", "dumpsys", "battery"]),
            ("thermalservice", ["shell", "dumpsys", "thermalservice"]),
            ("jobscheduler", ["shell", "dumpsys", "jobscheduler", "-a"]),
            ("telephony_registry", ["shell", "dumpsys", "telephony.registry"]),
            ("logcat_crash", ["logcat", "-d", "-b", "crash", "-t", "40000", "-v", "threadtime"]),
            ("logcat_radio", ["logcat", "-d", "-b", "radio", "-t", "40000", "-v", "threadtime"]),
            ("logcat_main", ["logcat", "-d", "-b", "main", "-t", "40000", "-v", "threadtime"]),
            ("logcat_system", ["logcat", "-d", "-b", "system", "-t", "40000", "-v", "threadtime"]),
            ("logcat_events", ["logcat", "-d", "-b", "events", "-t", "40000", "-v", "threadtime"]),
        ]
        if battery_history:
            commands.append(("battery_history", ["shell", "dumpsys", "batterystats", "--history"]))

        module_files = {
            "module_prop": "/data/adb/modules/EnablePixel5G/module.prop",
            "health_json": "/data/adb/modules/EnablePixel5G/health.json",
            "status_json": "/data/adb/modules/EnablePixel5G/status.json",
            "service_error": "/data/adb/modules/EnablePixel5G/service.error",
            "health_error": "/data/adb/modules/EnablePixel5G/health.error",
            "diagnose_error": "/data/adb/modules/EnablePixel5G/diagnose.error",
            "mount_log": "/data/adb/modules/EnablePixel5G/mount.log",
            "write_events": "/dev/enable_pixel_5g_write_guard/write-events.json",
        }
        for name, path in module_files.items():
            # These commands only test readability and cat existing files.
            root_command = f"if [ -r {path} ]; then cat {path}; else exit 44; fi"
            commands.append((name, _root_shell_argv(root_command)))

        for name, argv in commands:
            result, text = _store_command_result(out_dir, name, argv, serial)
            command_results[name] = result
            if name == "write_events" and result["returncode"] == 44:
                continue
            if name in {"device_date", "uptime", "battery", "thermalservice", "module_prop", "health_json", "status_json", "write_events", "jobscheduler", "telephony_registry", "battery_history"} or name.startswith("logcat_"):
                texts[name] = text

        # Dump only package state needed to inspect the exact service's disabledComponents.
        package_names = {"com.android.phone", "com.android.settings", "com.google.android.carrier", "com.google.android.ims"}
        for result in texts.values():
            package_names.update(parse_jobscheduler_events(result)["servicePackages"])
        for package in sorted(name for name in package_names if re.fullmatch(r"[A-Za-z0-9_.]+", name)):
            name = "package_" + package
            result, text = _store_command_result(
                out_dir, name, _root_shell_argv(f"dumpsys package {package}"), serial
            )
            command_results[name] = result
            texts[name] = text

    summary = summarize_capture_texts(texts, command_results)
    summary["audit"] = {
        "hostCollectedAt": _datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "adbPreflight": preflight,
        "commandTimeoutSeconds": DEFAULT_TIMEOUT_SECONDS,
        "batteryHistoryRequested": battery_history,
        "phoneStateChanged": False,
        "packageStateChanged": False,
        "logsCleared": False,
        "rebootRequested": False,
        "controlMaintainCalled": False,
        "rawCommandOutputWrittenToEvidenceFiles": True,
        "rawCommandOutputPrinted": False,
    }
    # Even when no device is selected, this records the evidence gap without serial data.
    summary["evidenceCoverage"]["adbPreflight"] = preflight
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def _print_report(out_dir: pathlib.Path, summary: Mapping[str, Any]) -> None:
    files = []
    source_files = summary.get("evidenceCoverage", {}).get("sourceFiles", {})
    for path in sorted(out_dir.iterdir()):
        if path.is_file():
            source = path.name[:-len(".stderr.txt")] if path.name.endswith(".stderr.txt") else path.stem
            row = {"file": path.name, "bytes": path.stat().st_size}
            if source in source_files:
                row["returncode"] = source_files[source].get("returncode")
            files.append(row)
    safe_summary = {
        "adbPreflight": summary.get("audit", {}).get("adbPreflight"),
        "satelliteJobEvents": summary.get("satelliteJobEvents"),
        "satelliteNonexistentComponentExceptions": summary.get("satelliteNonexistentComponentExceptions"),
        "highRadioLogEventCount": summary.get("highRadioLogEventCount"),
        "batteryHistoryCellularHighTxPower": summary.get("batteryHistoryCellularHighTxPower"),
        "telephonyRegistryPhoneId0": summary.get("telephonyRegistryPhoneId0"),
        "evidenceSources": summary.get("evidenceCoverage", {}).get("capturedSources", []),
    }
    print(json.dumps({"outputDirectory": out_dir.name, "files": files, "summary": safe_summary}, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=pathlib.Path, help="Evidence output directory (must not already exist).")
    parser.add_argument("--battery-history", action="store_true", help="Also save `dumpsys batterystats --history`.")
    args = parser.parse_args(argv)
    out_dir = args.out or _default_output_directory()
    try:
        summary = collect(out_dir, battery_history=args.battery_history)
    except FileExistsError:
        parser.error("output directory already exists; choose a new --out path")
    except OSError as exc:
        parser.error(f"cannot create evidence directory: {type(exc).__name__}")
    _print_report(out_dir, summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
