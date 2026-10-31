"""Pure parser regression tests. These tests never invoke ADB or touch a device."""

import importlib.util
import pathlib
import shlex
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools" / "collect_power_audit.py"
SPEC = importlib.util.spec_from_file_location("collect_power_audit", MODULE_PATH)
assert SPEC and SPEC.loader
power_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(power_audit)


class PowerAuditParserTests(unittest.TestCase):
    def test_plus_and_minus_job_are_counted_separately_and_grouped(self):
        text = "\n".join(
            [
                "10-28 09:01:02.003 1000 1000 I JobScheduler: +job(0): com.android.phone/.SatelliteEligibilityJobService",
                "10-28 09:15:19.120 1000 1000 I JobScheduler: -job(0): com.android.phone/.SatelliteEligibilityJobService",
                "10-28 10:02:00.000 1000 1000 I JobScheduler: +job(0): com.android.phone/com.android.phone.SatelliteEligibilityJobService",
            ]
        )
        parsed = power_audit.parse_jobscheduler_events(text)
        self.assertEqual(parsed["counts"], {"+job": 2, "-job": 1})
        self.assertEqual(parsed["byMonthDayHour"]["10-28 09"], {"+job": 1, "-job": 1})
        self.assertEqual(parsed["byMonthDayHour"]["10-28 10"], {"+job": 1, "-job": 0})

    def test_similar_service_names_are_excluded(self):
        text = "\n".join(
            [
                "10-28 09:01:02.003 I JobScheduler: +job com.android.phone/.SatelliteEligibilityJobServiceCompat",
                "10-28 09:01:03.003 I JobScheduler: +job com.android.phone/.FakeSatelliteEligibilityJobService",
                "10-28 09:01:04.003 I JobScheduler: +job com.android.phone/.SatelliteEligibilityJobService$Worker",
                "10-28 09:01:05.003 I JobScheduler: +job com.android.phone/.SatelliteEligibilityJobService",
            ]
        )
        parsed = power_audit.parse_jobscheduler_events(text)
        self.assertEqual(parsed["counts"], {"+job": 1, "-job": 0})

    def test_empty_battery_history_has_zero_transitions(self):
        self.assertEqual(
            power_audit.parse_cellular_high_tx_power(""),
            {"+cellular_high_tx_power": 0, "-cellular_high_tx_power": 0},
        )
        summary = power_audit.summarize_capture_texts({})
        self.assertEqual(summary["batteryHistoryCellularHighTxPower"]["collected"], False)

    def test_unzoned_iso_timestamp_remains_timezone_unknown(self):
        source = "2026-10-28T09:10:11.120 JobScheduler: +job com.android.phone/.SatelliteEligibilityJobService"
        parsed_time = power_audit.parse_timestamp(source)
        parsed_event = power_audit.parse_jobscheduler_events(source)
        self.assertEqual(parsed_time["raw"], "2026-10-28T09:10:11.120")
        self.assertEqual(parsed_time["timezone"], "unknown")
        self.assertFalse(parsed_time["raw"].endswith("Z"))
        self.assertEqual(parsed_event["events"][0]["monthDayHour"], "10-28 09")
        self.assertEqual(parsed_event["events"][0]["timezone"], "unknown")
        self.assertEqual(parsed_event["timestampPolicy"].split(";")[1].strip(), "absent timezone remains unknown")

    def test_phone_id_zero_only_and_apn_values_are_allowlisted(self):
        text = "\n".join(
            [
                "PhoneId=1 mDisconnectTime=2026-10-28T08:00:00.000 mApnName=private.user.name mLastFailCause=ONE",
                "PhoneId=0 mConnectTime=2026-10-28T09:00:00.000 mApnName=ctlte mLastFailCause=NONE",
                "PhoneId=0 mDisconnectTime=2026-10-28T09:30:00.000 apnType=ims,default failCause=RADIO_NOT_AVAILABLE",
                "PhoneId=0 mApnName=private.user.name",
            ]
        )
        parsed = power_audit.parse_telephony_registry(text)
        self.assertEqual(len(parsed["connectionTimes"]), 1)
        self.assertEqual(len(parsed["disconnectionTimes"]), 1)
        self.assertEqual(parsed["apnLabels"], ["ctlte", "default", "ims"])
        self.assertEqual(parsed["redactedApnValueCount"], 1)
        self.assertEqual(parsed["failCauses"], ["NONE", "RADIO_NOT_AVAILABLE"])
        self.assertNotIn("private.user.name", repr(parsed))

    def test_registry_notify_events_capture_phone_zero_state_and_line_start_time(self):
        text = "\n".join(
            [
                "2026-10-28T09:01:02.003 notifyDataConnectionForSubscriber: phoneId=0 state: DISCONNECTED, APN Setting: [ApnSetting] ctlte, fail cause: LOST_CONNECTION (0x10004)",
                "2026-10-28T09:02:02.003 notifyDataConnectionForSubscriber: phoneId=0 state: CONNECTING, APN Setting: [ApnSetting] ims, fail cause: NONE (0x0)",
                "2026-10-28T09:03:02.003 notifyDataConnectionForSubscriber: phoneId=0 state: CONNECTED, APN Setting: [ApnSetting] ims, fail cause: NONE (0x0)",
                "2026-10-28T09:04:02.003 notifyDataConnectionForSubscriber: phoneId=1 state: DISCONNECTED, APN Setting: [ApnSetting] private.user.name, fail cause: LOST_CONNECTION (0x10004)",
            ]
        )
        parsed = power_audit.parse_telephony_registry(text)
        self.assertEqual(parsed["stateCounts"], {"DISCONNECTED": 1, "CONNECTING": 1, "CONNECTED": 1})
        self.assertEqual(len(parsed["disconnectionTimes"]), 1)
        self.assertEqual(len(parsed["connectionTimes"]), 1)
        self.assertEqual(parsed["stateEvents"][0]["timestamp"], "2026-10-28T09:01:02.003")
        self.assertEqual(parsed["stateEvents"][0]["timezone"], "unknown")
        self.assertEqual(parsed["stateEvents"][0]["apnLabel"], "ctlte")
        self.assertEqual(parsed["stateEvents"][0]["failCause"], "LOST_CONNECTION")
        self.assertEqual(parsed["apnLabels"], ["ctlte", "ims"])
        self.assertNotIn("private.user.name", repr(parsed))

    def test_package_disabled_components_reads_indented_fqn_and_stops_at_enabled_field(self):
        service = "com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService"
        disabled = "User 0:\n  disabledComponents:\n    " + service + "\n  enabledComponents:\n    com.example.OtherService"
        parsed = power_audit.parse_package_disabled_components(disabled)
        self.assertTrue(parsed["user0SectionFound"])
        self.assertTrue(parsed["disabledComponentsFieldFound"])
        self.assertTrue(parsed["satelliteEligibilityJobServiceListedDisabled"])
        self.assertFalse(parsed["satelliteEligibilityJobServiceListedEnabled"])
        self.assertEqual(parsed["explicitComponentState"], "disabled")
        self.assertEqual(parsed["enabledState"], "disabled")

        enabled_only = "User 0:\n  disabledComponents:\n  enabledComponents:\n    " + service
        parsed = power_audit.parse_package_disabled_components(enabled_only)
        self.assertFalse(parsed["satelliteEligibilityJobServiceListedDisabled"])
        self.assertTrue(parsed["satelliteEligibilityJobServiceListedEnabled"])
        self.assertEqual(parsed["explicitComponentState"], "enabled")

        similar = service + "Compat"
        parsed = power_audit.parse_package_disabled_components(
            "User 0:\n  disabledComponents:\n    " + similar + "\n  enabledComponents: []"
        )
        self.assertFalse(parsed["satelliteEligibilityJobServiceListedDisabled"])
        self.assertFalse(parsed["satelliteEligibilityJobServiceListedEnabled"])

    def test_package_component_state_uses_user_zero_and_ignores_other_users(self):
        service = "com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService"
        text = (
            "User 0:\n"
            "  disabledComponents: []\n"
            "  enabledComponents:\n"
            "    com.android.settings/.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService\n"
            "User 10:\n"
            "  disabledComponents:\n"
            f"    {service}\n"
            "  enabledComponents: []\n"
        )
        parsed = power_audit.parse_package_disabled_components(text)
        self.assertEqual(parsed["explicitComponentState"], "enabled")
        self.assertTrue(parsed["satelliteEligibilityJobServiceListedEnabled"])
        self.assertFalse(parsed["satelliteEligibilityJobServiceListedDisabled"])

        other_user_only = (
            "User 0: ceDataInode=1 installed=true\n"
            "User 10:\n  disabledComponents:\n    " + service
        )
        parsed = power_audit.parse_package_disabled_components(other_user_only)
        self.assertTrue(parsed["user0SectionFound"])
        self.assertFalse(parsed["disabledComponentsFieldFound"])
        self.assertEqual(parsed["explicitComponentState"], "unknown")

    def test_package_component_state_is_unknown_without_user_zero_component_fields(self):
        parsed = power_audit.parse_package_disabled_components(
            "User 0: ceDataInode=1 installed=true\nUser 10:\n  enabledComponents: []"
        )
        self.assertEqual(parsed["explicitComponentState"], "unknown")
        self.assertEqual(parsed["enabledState"], "unknown")

    def test_nonexistent_service_exceptions_are_attributed_and_deduplicated_across_buffers(self):
        service = "com.android.settings/com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService"
        exception = (
            "10-31 08:33:27.807 24610 26669 E AndroidRuntime: "
            "java.lang.IllegalArgumentException: Tried to schedule job for non-existent component: "
            f"ComponentInfo{{{service}}}"
        )
        stack = "\n".join(
            [
                "\tat android.app.JobSchedulerImpl.schedule(JobSchedulerImpl.java:91)",
                "\tat com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService$Companion.schedule(SatelliteEligibilityJobService.kt:123)",
                "\tat com.android.settings.network.telephony.satellite.quicksettings.SatelliteTileStateReceiver$Companion.scheduleEligibilityJob(SatelliteTileStateReceiver.kt:209)",
                "\tat com.android.settings.network.telephony.satellite.quicksettings.SatelliteTileStateReceiver.handleSubscriptionOrConfigChanged(SatelliteTileStateReceiver.kt:141)",
            ]
        )
        similar_service = exception.replace("SatelliteEligibilityJobService}", "SatelliteEligibilityJobServiceCompat}")
        summary = power_audit.summarize_capture_texts(
            {
                "logcat_crash": exception + "\n" + stack,
                "logcat_main": exception,
                "logcat_system": exception + "\n" + similar_service,
                "logcat_events": "10-31 08:33:28.000 I AndroidRuntime: IllegalArgumentException: non-existent component",
            }
        )
        parsed = summary["satelliteNonexistentComponentExceptions"]
        self.assertEqual(parsed["deduplicatedIncidentCount"], 1)
        self.assertEqual(parsed["bySource"]["logcat_crash"]["matchingExceptionCount"], 1)
        self.assertEqual(parsed["bySource"]["logcat_main"]["matchingExceptionCount"], 1)
        self.assertEqual(parsed["bySource"]["logcat_system"]["matchingExceptionCount"], 1)
        self.assertEqual(parsed["bySource"]["logcat_events"]["matchingExceptionCount"], 0)
        event = parsed["events"][0]
        self.assertEqual(event["sources"], ["logcat_crash", "logcat_main", "logcat_system"])
        self.assertIn(
            "com.android.settings.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService$Companion.schedule(SatelliteEligibilityJobService.kt:123)",
            event["stackFrames"],
        )
        self.assertNotIn("24610", repr(parsed))
        self.assertNotIn("26669", repr(parsed))

    def test_root_shell_compound_command_is_quoted_as_one_remote_argument(self):
        command = "if [ -r /dev/example/write-events.json ]; then cat /dev/example/write-events.json; else exit 44; fi"
        argv = power_audit._root_shell_argv(command)
        self.assertEqual(argv[0], "shell")
        self.assertEqual(shlex.split(argv[1]), ["su", "-c", command])

    def test_power_counts_are_independent_from_job_counts(self):
        texts = {
            "logcat_system": "10-28 09:01:02 I JobScheduler: +job com.android.phone/.SatelliteEligibilityJobService\n"
            "10-28 09:01:03 W RadioPower: high radio transmit power",
            "battery_history": "10-28 09:00:00 +cellular_high_tx_power\n10-28 09:05:00 -cellular_high_tx_power",
        }
        summary = power_audit.summarize_capture_texts(texts)
        self.assertEqual(summary["satelliteJobEvents"]["counts"]["+job"], 1)
        self.assertEqual(summary["highRadioLogEventCount"], 1)
        self.assertEqual(summary["batteryHistoryCellularHighTxPower"]["+cellular_high_tx_power"], 1)
        self.assertEqual(summary["batteryHistoryCellularHighTxPower"]["-cellular_high_tx_power"], 1)
        self.assertIn("cannot establish", summary["unprovenCausality"]["jobToHighRadioPower"])

    def test_write_event_summary_omits_boot_and_subscription_tokens(self):
        data = '{"events":[{"bootId":"hidden","subscriptionToken":"hidden2","event":"attempt","details":{"keys":["key"]}},{"event":"readback_passed","details":{"protectedConfigChanged":false}}]}'
        parsed = power_audit.parse_write_events(data)
        self.assertEqual(parsed["eventCount"], 2)
        self.assertEqual(parsed["eventCounts"]["attempt"], 1)
        self.assertNotIn("hidden", repr(parsed))
        self.assertNotIn("key", repr(parsed))


if __name__ == "__main__":
    unittest.main(verbosity=2)
