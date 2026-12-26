import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Pure health decisions. A successful historical observation is never a live guarantee. */
public final class HealthRules {
    public static final long MAX_AGE_SECONDS=300;
    public static final int LAYOUT_INVALID=-1;
    public static final int LAYOUT_FRAMEWORK_ONLY=0;
    public static final int LAYOUT_VENDOR_ONLY_MUSTANG=2;
    public static final int LAYOUT_LEGACY_FOUR_FILE=4;
    private static final Set<String> VENDOR_PAYLOAD_OUTPUTS=new HashSet<>(Arrays.asList(
        "vendor_override/cfg.db","vendor_override/open_carrier_info.dat"));
    private static final Set<String> LEGACY_PAYLOAD_OUTPUTS=new HashSet<>(Arrays.asList(
        "vendor_override/cfg.db","vendor_override/open_carrier_info.dat",
        "product_override/others.pb","product_override/default.pb"));

    /** Classify only the three reviewed package layouts; unrelated module files remain in the manifest. */
    public static int payloadLayout(String mode,String payload,Set<String> outputNames) {
        if(outputNames==null)return LAYOUT_INVALID;
        String selected=mode!=null && !mode.isEmpty()?mode:payload;
        String selectedLayout=canonicalLayout(selected);
        if(selectedLayout==null)return LAYOUT_INVALID;
        if(mode!=null && !mode.isEmpty() && payload!=null && !payload.isEmpty()) {
            String payloadLayout=canonicalLayout(payload);
            if(payloadLayout==null || !selectedLayout.equals(payloadLayout))return LAYOUT_INVALID;
        }
        Set<String> found=new HashSet<>();
        for(String name:outputNames) {
            if(name==null)return LAYOUT_INVALID;
            if(name.equals("vendor_override") || name.startsWith("vendor_override/") ||
               name.equals("product_override") || name.startsWith("product_override/"))found.add(name);
        }
        if("framework-only".equals(selectedLayout))return found.isEmpty()?LAYOUT_FRAMEWORK_ONLY:LAYOUT_INVALID;
        if("vendor-only-mustang".equals(selectedLayout))return found.equals(VENDOR_PAYLOAD_OUTPUTS)?LAYOUT_VENDOR_ONLY_MUSTANG:LAYOUT_INVALID;
        return found.equals(LEGACY_PAYLOAD_OUTPUTS)?LAYOUT_LEGACY_FOUR_FILE:LAYOUT_INVALID;
    }

    private static String canonicalLayout(String value) {
        if("framework-only".equals(value))return "framework-only";
        if("vendor-only-mustang".equals(value))return "vendor-only-mustang";
        if("legacy-four-file".equals(value) || "experimental-pixel9-10".equals(value))return "legacy-four-file";
        return null;
    }

    public static int expectedFiles(int layout) {
        return layout==LAYOUT_VENDOR_ONLY_MUSTANG?2:layout==LAYOUT_LEGACY_FOUR_FILE?4:
            layout==LAYOUT_FRAMEWORK_ONLY?0:-1;
    }

    public static boolean frameworkOnlyPackage(String payload,Set<String> outputNames) {
        return payloadLayout(null,payload,outputNames)==LAYOUT_FRAMEWORK_ONLY;
    }

    public static boolean frameworkOnlyBootRecord(boolean currentBootAndManifest,String result,String reason) {
        return currentBootAndManifest && "skipped".equals(result) && "no_eligible_group".equals(reason);
    }

    public static boolean vendorOnlyBootRecord(boolean currentBootAndManifest,String result,String modemEvidence) {
        return currentBootAndManifest && "verified_in_script_namespace".equals(result) &&
            "verified_active_modem_partition".equals(modemEvidence);
    }

    /** Explain boot-related health failures without changing the mount or health decisions. */
    public static String bootDiagnosticReason(int layout,boolean bootRecordValid,boolean platformEligible,
                                              boolean bootPassed,String bootResult,String bootReason,
                                              String vendorGroupReason) {
        if(!bootRecordValid)return "boot_record_missing_or_stale";
        if(!platformEligible || ("skipped".equals(bootResult) && "unsupported_platform".equals(bootReason)))
            return "unsupported_platform";
        if(layout==LAYOUT_FRAMEWORK_ONLY)
            return frameworkOnlyBootRecord(true,bootResult,bootReason)?null:"framework_boot_record_invalid";
        if(bootPassed)return null;
        if(layout!=LAYOUT_VENDOR_ONLY_MUSTANG)return "boot_mount_not_completed";
        if("verified_in_script_namespace".equals(bootResult))return "vendor_profile_unverified";
        if(!"skipped".equals(bootResult) || !"no_eligible_group".equals(bootReason))return "boot_mount_not_completed";
        if(vendorGroupReason!=null && (vendorGroupReason.startsWith("early_content_unreadable_") ||
            vendorGroupReason.startsWith("early_content_unverified_")))return "early_modem_content_unverified";
        if(isVendorVerificationFailure(vendorGroupReason))return vendorGroupReason;
        return "boot_mount_not_completed";
    }

    private static boolean isVendorVerificationFailure(String reason) {
        return "vendor_device_unverified".equals(reason) || "early_window_closed".equals(reason) ||
            "modem_read_failed".equals(reason) || "modem_unavailable".equals(reason) ||
            "modem_unverified".equals(reason) || "early_property_unreadable".equals(reason) ||
            "early_namespace_unverified".equals(reason) || "early_probe_unavailable".equals(reason) ||
            "early_probe_timeout".equals(reason) || "early_probe_failed".equals(reason) ||
            "early_device_unverified".equals(reason) || "early_expected_version_mismatch".equals(reason) ||
            "early_selection_override".equals(reason) || "early_slot_unverified".equals(reason) ||
            "early_partition_property_conflict".equals(reason) || "early_partition_unavailable".equals(reason) ||
            "early_partition_size_mismatch".equals(reason) || "early_mount_unverified".equals(reason) ||
            "early_mounted_slot_mismatch".equals(reason) || "early_image_path_unverified".equals(reason) ||
            "target_hash_unverified".equals(reason) || "target_missing".equals(reason) ||
            "target_read_failed".equals(reason) || "file_table_unavailable".equals(reason) ||
            "file_table_invalid".equals(reason);
    }

    public static boolean fresh(String boot,String expectedBoot,String manifest,String expectedManifest,
                                long checked,long now) {
        return boot!=null && !boot.isEmpty() && boot.equals(expectedBoot) && manifest!=null &&
            manifest.matches("[0-9a-f]{64}") && manifest.equals(expectedManifest) &&
            checked>=0 && now>=checked && now-checked<=MAX_AGE_SECONDS;
    }
    public static boolean fileVerified(int mountEntries,boolean matchesPayload,boolean sameBoot,String bootFileState) {
        return matchesPayload && (mountEntries==1 || (mountEntries==0 && sameBoot && "already_identical".equals(bootFileState)));
    }
    public static String state(String phase,boolean framework,int targets,boolean bootValid,
                               boolean platform,boolean mounts,boolean consumers,boolean integrity) {
        if(!integrity || "failed".equals(phase))return "error";
        if(!"checked".equals(phase))return "waiting";
        if(targets==0)return "waiting";
        if(!framework)return "warning";
        return bootValid && platform && mounts && consumers ? "healthy" : "warning";
    }

    public static String frameworkOnlyState(String phase,boolean framework,int targets,boolean bootRecordExpected,
                                            boolean platform,boolean integrity) {
        if(!integrity || "failed".equals(phase))return "error";
        if(!"checked".equals(phase))return "waiting";
        if(targets==0)return "waiting";
        if(!framework)return "warning";
        return bootRecordExpected && platform ? "healthy" : "warning";
    }

    private HealthRules(){}
}
