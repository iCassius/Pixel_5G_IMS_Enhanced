import android.os.SystemClock;
import android.system.Os;
import android.system.StructStat;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.TimeUnit;

/** Root observer only: no Binder writes, mount operations or telephony process restarts. */
public final class ModuleHealth {
    private static Path mod;
    private static long now;
    private static final String[] TARGETS={"/vendor/firmware/carrierconfig/cfg.db",
        "/vendor/etc/open_carrier_info.dat","/product/etc/CarrierSettings/others.pb","/product/etc/CarrierSettings/default.pb"};
    private static final String[] PAYLOADS={"vendor_override/cfg.db","vendor_override/open_carrier_info.dat",
        "product_override/others.pb","product_override/default.pb"};
    private static final String[] CONSUMERS={"init","rild_exynos","cbd","com.shannon.imsservice",
        "com.android.phone","com.google.android.carrier"};
    private static String text(Path p)throws Exception {return new String(Files.readAllBytes(p),StandardCharsets.UTF_8).trim();}
    private static JSONObject json(Path p){try{return new JSONObject(text(p));}catch(Exception e){return new JSONObject();}}
    private static String sha(Path p)throws Exception {
        MessageDigest md=MessageDigest.getInstance("SHA-256");byte[] bytes=new byte[65536];
        try(InputStream in=Files.newInputStream(p)){int n;while((n=in.read(bytes))!=-1)md.update(bytes,0,n);}
        StringBuilder s=new StringBuilder();for(byte b:md.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));return s.toString();
    }
    private static void atomic(Path p,JSONObject value)throws Exception {
        Path tmp=p.resolveSibling(p.getFileName()+".new");
        Files.write(tmp,(value.toString()+"\n").getBytes(StandardCharsets.UTF_8));
        Files.move(tmp,p,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    private static String prop(String key)throws Exception {
        return (String)Class.forName("android.os.SystemProperties").getMethod("get",String.class).invoke(null,key);
    }
    private static String identity(Path proc)throws Exception {
        String s=text(proc.resolve("stat"));String[] fields=s.substring(s.lastIndexOf(')')+2).split(" +");
        return fields[19]+":"+Files.readSymbolicLink(proc.resolve("ns/mnt"));
    }
    private static String startTime(String pid)throws Exception {
        if(pid==null || !pid.matches("[0-9]+"))return "";
        String s=text(Paths.get("/proc",pid,"stat"));return s.substring(s.lastIndexOf(')')+2).split(" +")[19];
    }
    private static String fileIdentity(Path p)throws Exception {
        StructStat s=Os.stat(p.toString());return s.st_dev+":"+s.st_ino+":"+s.st_size+":"+s.st_mtime+":"+s.st_ctime;
    }
    private static JSONArray openTargets(Path proc,JSONArray files,int expectedFiles) {
        JSONArray opened=new JSONArray();
        try(DirectoryStream<Path> stream=Files.newDirectoryStream(proc.resolve("fd"))) {
            for(Path fd:stream)try {
                String target=Files.readSymbolicLink(fd).toString();int index=Arrays.asList(TARGETS).indexOf(target);
                if(index<0 || index>=expectedFiles || !files.getJSONObject(index).optBoolean("verified"))continue;
                String expected=fileIdentity(proc.resolve("root"+target));
                if(!expected.equals(fileIdentity(fd)))continue;
                if(!target.equals(Files.readSymbolicLink(fd).toString()) || !expected.equals(fileIdentity(fd)))continue;
                JSONObject evidence=new JSONObject();evidence.put("target",target);evidence.put("fd",fd.getFileName().toString());
                evidence.put("evidence","open_fd_same_inode_as_verified_payload");opened.put(evidence);
            }catch(Exception unavailable){}
        }catch(Exception unavailable){}
        return opened;
    }
    private static JSONObject view(Path proc,JSONObject manifest,JSONObject cache,JSONObject nextCache,JSONObject bootFiles,boolean bootValid,int expectedFiles)throws Exception {
        JSONObject report=new JSONObject();String before=identity(proc);String mounts=text(proc.resolve("mountinfo"));
        JSONArray files=new JSONArray();int passed=0,mounted=0;
        for(int i=0;i<expectedFiles;i++) {
            JSONObject f=new JSONObject();f.put("target",TARGETS[i]);boolean verified=false;
            try {
                int count=0;for(String line:mounts.split("\n")){String[] columns=line.split(" +");if(columns.length>5 && TARGETS[i].equals(columns[4]))count++;}
                Path p=proc.resolve("root"+TARGETS[i]);String stamp=before+":"+fileIdentity(p);
                String key=proc.getFileName()+":"+TARGETS[i];JSONObject old=cache.optJSONObject(key);
                String actual;long checked;
                if(old!=null && stamp.equals(old.optString("identity")) && now>=old.optLong("hashedAt",-1) && now-old.optLong("hashedAt",-1)<300) {
                    actual=old.getString("sha256");checked=old.getLong("hashedAt");
                } else {actual=sha(p);checked=now;}
                // Reject a file replaced during hashing, including changes hidden by the current PID.
                if(!stamp.equals(before+":"+fileIdentity(p)))throw new IllegalStateException("file_changed_during_check");
                String expected=manifest.getJSONObject("outputs").getJSONObject(PAYLOADS[i]).getString("sha256");
                verified=HealthRules.fileVerified(count,expected.equals(actual),bootValid,bootFiles.optString(PAYLOADS[i]));
                if(verified && count==1)mounted++;
                f.put("verificationMode",verified?(count==0?"original_identical":"mounted_payload"):"unverified");
                JSONObject entry=new JSONObject();entry.put("identity",stamp);entry.put("sha256",actual);entry.put("hashedAt",checked);nextCache.put(key,entry);
                f.put("mountEntries",count);f.put("matchesPayload",expected.equals(actual));f.put("hashedAtElapsedSeconds",checked);
            } catch(Exception e){f.put("reason",e.getClass().getSimpleName());}
            f.put("verified",verified);if(verified)passed++;files.put(f);
        }
        JSONArray opened=openTargets(proc,files,expectedFiles);boolean stable=before.equals(identity(proc));report.put("pid",Integer.parseInt(proc.getFileName().toString()));
        report.put("processIdentity",before);report.put("stable",stable);report.put("files",files);
        report.put("expectedFiles",expectedFiles);report.put("mountedFiles",stable?mounted:0);report.put("verifiedFiles",stable?passed:0);report.put("verified",stable && passed==expectedFiles);
        report.put("openedTargets",stable?opened:new JSONArray());return report;
    }
    private static String label(String reason) {
        switch(reason) {
            case "boot_record_missing_or_stale":return "等待重启后验证";
            case "update_pending_reboot":return "更新已暂存，重启后生效";
            case "mount_interrupted_reboot_required":return "挂载曾中断，请重启后复查";
            case "no_ready_target_subscription":return "等待目标 SIM 就绪";
            case "framework_readback_incomplete":return "框架配置未全部通过";
            case "framework_write_deferred":return "重复写入已限频，等待复查";
            case "framework_write_guard_blocked":return "写入保护状态异常，已暂停写入";
            case "protected_config_changed":return "卫星配置在读回期间变化，请查审计";
            case "framework_boot_record_invalid":return "框架包开机记录异常";
            case "mounts_incomplete":return "配置文件未全部通过";
            case "consumer_views_incomplete":return "相关进程尚未全部通过";
            case "module_integrity_failed":return "模块文件校验失败";
            case "payload_layout_invalid":return "载荷清单模式异常";
            case "vendor_profile_unverified":return "早期基带分区画像未通过核验";
            case "vendor_device_unverified":return "此机型跳过 vendor 挂载";
            case "early_window_closed":return "早期挂载窗口已关闭";
            case "modem_read_failed":return "无法读取基带版本";
            case "modem_unavailable":return "基带版本不可用";
            case "modem_unverified":return "基带版本未通过核验";
            case "early_property_unreadable":return "早期启动属性读取失败";
            case "early_namespace_unverified":return "开机挂载命名空间未通过核验";
            case "early_probe_unavailable":return "早期基带分区核验不可用";
            case "early_probe_timeout":return "早期基带分区核验超时";
            case "early_probe_failed":return "早期基带分区核验失败";
            case "early_modem_content_unverified":return "早期基带文件校验失败";
            case "target_hash_unverified":return "目标系统文件摘要未通过核验";
            case "target_missing":return "目标系统文件缺失";
            case "target_read_failed":return "目标系统文件读取失败";
            case "file_table_unavailable":return "载荷文件清单不可用";
            case "file_table_invalid":return "载荷文件清单核验失败";
            case "framework_check_failed":return "框架检查失败，稍后重试";
            case "carrier_service_unavailable":return "等待系统配置服务";
            case "boot_in_progress":return "等待系统启动完成";
            case "boot_wait_timeout":return "等待系统启动超时";
            case "unsupported_platform":return "当前手机不在支持范围";
            case "early_device_unverified":return "此机型跳过 vendor 挂载";
            case "early_expected_version_mismatch":return "预期基带版本不匹配";
            case "early_selection_override":return "检测到基带启动配置覆盖";
            case "early_slot_unverified":return "当前启动槽未通过核验";
            case "early_partition_property_conflict":return "活动基带分区属性冲突";
            case "early_partition_unavailable":return "活动基带分区不可用";
            case "early_partition_size_mismatch":return "活动基带分区大小不匹配";
            case "early_mount_unverified":return "基带分区挂载未通过核验";
            case "early_mounted_slot_mismatch":return "挂载的基带分区与当前槽不匹配";
            case "early_image_path_unverified":return "活动基带镜像路径未通过核验";
            case "status_record_write_failed":return "无法保存检查结果";
            case "observation_expired":return "上次检查已过期";
            case "module_disabled_or_removed":return "模块已停用";
            case "boot_mount_not_completed":return "开机挂载未全部完成";
            case "boot_rollback_failed":return "开机挂载回滚失败";
            default:return "检查服务已停止";
        }
    }
    private static String card(String state,int mounts,int expectedFiles,int targets,int matched,String reason,long wall,boolean frameworkOnly) {
        SimpleDateFormat format=new SimpleDateFormat("HH:mm",Locale.ROOT);format.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));
        String time=format.format(new Date(wall));
        if("healthy".equals(state))return frameworkOnly?"✅ 框架六项配置 · "+matched+"/"+targets+" 卡通过 · "+time:
            "✅ 文件 "+expectedFiles+"/"+expectedFiles+" · 框架 "+matched+"/"+targets+" 卡通过 · "+time;
        if("error".equals(state))return "❌ "+label(reason)+" · "+time;
        if("waiting".equals(state))return "⏳ "+label(reason)+" · "+time;
        if(frameworkOnly)return "⚠️ 框架六项配置 "+matched+"/"+targets+" 卡通过 · "+label(reason)+" · "+time;
        return "⚠️ 文件 "+(mounts<0?"未检查":mounts+"/"+expectedFiles)+" · 框架 "+matched+"/"+targets+" 卡通过 · "+label(reason)+" · "+time;
    }
    private static Map<String,String> outputs(JSONObject manifest) {
        Map<String,String> result=new LinkedHashMap<>();JSONObject values=manifest.optJSONObject("outputs");
        if(values!=null)for(Iterator<String> it=values.keys();it.hasNext();) {
            String key=it.next();JSONObject value=values.optJSONObject(key);result.put(key,value==null?"":value.optString("sha256"));
        }
        return result;
    }
    private static boolean publish(String description)throws Exception {
        ProcessBuilder builder=new ProcessBuilder("/data/adb/ksud","module","config","set","--temp","override.description",description);
        builder.environment().put("KSU_MODULE","EnablePixel5G");
        builder.redirectOutput(ProcessBuilder.Redirect.to(new java.io.File("/dev/null")));
        builder.redirectError(ProcessBuilder.Redirect.to(new java.io.File("/dev/null")));
        Process p=builder.start();if(!p.waitFor(3,TimeUnit.SECONDS)){p.destroyForcibly();return false;}return p.exitValue()==0;
    }
    public static void main(String[] args)throws Exception {
        if(args.length!=3)throw new IllegalArgumentException("Expected module directory, phase, reason");
        mod=Paths.get(args[0]).toAbsolutePath().normalize();String phase=args[1],reason=args[2];now=SystemClock.elapsedRealtime()/1000;
        String boot=text(Paths.get("/proc/sys/kernel/random/boot_id")),manifestHash=sha(mod.resolve("manifest.json"));
        JSONObject previous=json(mod.resolve("health.json"));
        if("inspect".equals(phase) || "summary".equals(phase)) {
            boolean fresh=HealthRules.fresh(previous.optString("bootId"),boot,previous.optString("manifestSha256"),manifestHash,
                previous.optLong("checkedAtElapsedSeconds",-1),now);
            boolean frameworkOnly=previous.optBoolean("frameworkOnlyPackage");
            int priorExpectedFiles=previous.optInt("expectedFiles",
                "vendor-only-mustang".equals(previous.optString("payloadMode"))?2:(frameworkOnly?0:4));
            String expiredReason="observation_expired";
            String owner=previous.optString("supervisorPid"),start=previous.optString("supervisorStart");
            if(!owner.isEmpty())try{if(start.isEmpty() || !start.equals(startTime(owner))){fresh=false;expiredReason="supervisor_stopped";}}
                catch(Exception dead){fresh=false;expiredReason="supervisor_stopped";}
            previous.put("fresh",fresh);if(!fresh){previous.put("state","waiting");
                previous.put("reason",expiredReason);previous.put("description",card("waiting",-1,priorExpectedFiles,0,0,expiredReason,System.currentTimeMillis(),frameworkOnly));}
            System.out.println("summary".equals(phase)?previous.optString("description","尚无检查结果"):previous.toString());return;
        }
        JSONObject result=new JSONObject(),manifest=json(mod.resolve("manifest.json")),bootRecord=json(mod.resolve("boot-mount.json"));
        boolean bootValid=boot.equals(bootRecord.optString("bootId")) && manifestHash.equals(bootRecord.optString("manifestSha256")) && bootRecord.optInt("schema")==1;
        Map<String,String> currentOutputs=outputs(manifest);
        int payloadLayout=HealthRules.payloadLayout(manifest.optString("mode",""),manifest.optString("payload",""),currentOutputs.keySet());
        boolean payloadLayoutValid=payloadLayout!=HealthRules.LAYOUT_INVALID;
        boolean frameworkOnly=payloadLayout==HealthRules.LAYOUT_FRAMEWORK_ONLY;
        boolean vendorOnly=payloadLayout==HealthRules.LAYOUT_VENDOR_ONLY_MUSTANG;
        int expectedFiles=HealthRules.expectedFiles(payloadLayout);
        boolean bootMountResultVerified=bootValid && "verified_in_script_namespace".equals(bootRecord.optString("result"));
        boolean vendorProfileVerified=vendorOnly && HealthRules.vendorOnlyBootRecord(bootValid,
            bootRecord.optString("result"),bootRecord.optString("modemEvidence"));
        boolean bootPassed=bootMountResultVerified && (!vendorOnly || vendorProfileVerified);
        boolean frameworkOnlyBootExpected=HealthRules.frameworkOnlyBootRecord(bootValid,
            bootRecord.optString("result"),bootRecord.optString("reason"));
        List<String> integrityList=ModuleIntegrity.errors(mod,currentOutputs);
        boolean pending=false;
        if(integrityList.equals(Collections.singletonList("module.prop"))) {
            Path staged=mod.getParent().getParent().resolve("modules_update").resolve(mod.getFileName());
            try {
                String stagedHash=sha(staged.resolve("manifest.json"));JSONObject next=json(staged.resolve("manifest.json"));
                pending=ModuleIntegrity.pendingUpdate(mod,staged,currentOutputs,outputs(next),next.optString("module_version")) &&
                    stagedHash.equals(sha(staged.resolve("manifest.json")));
            }catch(Exception unavailable){pending=false;}
        }
        boolean integrity=(integrityList.isEmpty() || pending) && payloadLayoutValid;
        List<String> reportedIntegrityErrors=new ArrayList<>(pending?Collections.<String>emptyList():integrityList);
        if(!payloadLayoutValid)reportedIntegrityErrors.add("payload_layout_invalid");
        JSONArray integrityErrors=new JSONArray(reportedIntegrityErrors);
        boolean platform=Compatibility.eligible(prop("ro.product.manufacturer"),prop("ro.product.brand"),prop("ro.product.model"),Integer.parseInt(prop("ro.build.version.sdk")));
        boolean probe="probe".equals(phase),checked="checked".equals(phase) || probe;
        if(probe)phase="checked";
        JSONObject framework=checked?json(mod.resolve("status.json")):new JSONObject();
        JSONObject observation=framework.optJSONObject("observation");
        boolean frameworkFresh=observation!=null && HealthRules.fresh(observation.optString("bootId"),boot,
            observation.optString("manifestSha256"),manifestHash,observation.optLong("checkedAtElapsedSeconds",-1),now);
        JSONArray rows=framework.optJSONArray("subscriptions");int targets=framework.optInt("targetCount",0),matched=0;
        boolean writeDeferred=false,writeGuardFault=false,protectedChanged=false;
        if(rows!=null)for(int i=0;i<rows.length();i++) {
            JSONObject row=rows.optJSONObject(i);
            if(row!=null){writeDeferred|=row.optBoolean("writeDeferred");protectedChanged|=row.optBoolean("protectedConfigChanged");
                if(row.optBoolean("writeDeferred") && !Arrays.asList("per_subscription_interval","subscription_window_limit","global_window_limit","rate_limited","subscription_capacity").contains(row.optString("writeGuardReason")))writeGuardFault=true;}
            if(row!=null && !row.optBoolean("protectedConfigChanged") && row.optInt("managedKeyCount")==6 && row.optBoolean("matchesPolicy") && "framework".equals(row.optString("effectivePolicy")))matched++;
        }
        boolean frameworkGood=frameworkFresh && targets>0 && matched==targets && rows!=null && rows.length()==targets;
        JSONObject cache=new JSONObject();
        if(boot.equals(previous.optString("bootId")) && manifestHash.equals(previous.optString("manifestSha256")))cache=previous.optJSONObject("hashCache");
        if(cache==null)cache=new JSONObject();JSONObject nextCache=new JSONObject();JSONArray processes=new JSONArray();
        Set<String> names=new HashSet<>();int mountCount=0,verifiedCount=-1;boolean consumersGood=true;
        boolean mountChecked=checked && integrity && platform && !frameworkOnly;
        JSONObject bootFiles=bootRecord.optJSONObject("files");if(bootFiles==null)bootFiles=new JSONObject();
        if(mountChecked) {
            verifiedCount=0;
            try(DirectoryStream<Path> stream=Files.newDirectoryStream(Paths.get("/proc"))) {
                for(Path proc:stream) {
                    if(!proc.getFileName().toString().matches("[0-9]+"))continue;
                    String name;try{name=new String(Files.readAllBytes(proc.resolve("cmdline")),StandardCharsets.UTF_8).split("\u0000",-1)[0];name=name.substring(name.lastIndexOf('/')+1);}
                    catch(Exception e){continue;}
                    if(!Arrays.asList(CONSUMERS).contains(name))continue;
                    // init also has a vendor subcontext worker; only PID 1 proves the global view.
                    if("init".equals(name) && !"1".equals(proc.getFileName().toString()))continue;
                    names.add(name);JSONObject report;
                    try{report=view(proc,manifest,cache,nextCache,bootFiles,bootPassed,expectedFiles);}catch(Exception e){report=new JSONObject();report.put("verified",false);report.put("reason","process_unavailable_or_changed");}
                    report.put("name",name);processes.put(report);
                    if("init".equals(name)){verifiedCount=report.optInt("verifiedFiles");mountCount=report.optInt("mountedFiles");}
                    if(!report.optBoolean("verified"))consumersGood=false;
                }
            }
        }
        JSONArray missing=new JSONArray();for(String name:CONSUMERS)if(mountChecked && !names.contains(name)){missing.put(name);consumersGood=false;}
        String state=frameworkOnly?
            HealthRules.frameworkOnlyState(phase,frameworkGood,targets,frameworkOnlyBootExpected,platform,integrity):
            HealthRules.state(phase,frameworkGood,targets,bootPassed,platform,verifiedCount==expectedFiles,consumersGood,integrity);
        JSONObject bootGroups=bootRecord.optJSONObject("groups");
        JSONObject vendorGroup=bootGroups==null?null:bootGroups.optJSONObject("vendor");
        String vendorGroupReason=vendorGroup==null?"":vendorGroup.optString("reason","");
        String bootDiagnosticReason=HealthRules.bootDiagnosticReason(payloadLayout,bootValid,platform,bootPassed,
            bootRecord.optString("result"),bootRecord.optString("reason"),vendorGroupReason);
        if(checked) {
            if(!payloadLayoutValid)reason="payload_layout_invalid";
            else if(!integrity)reason="module_integrity_failed";
            else if(bootDiagnosticReason!=null)reason=bootDiagnosticReason;
            else if(targets==0)reason="no_ready_target_subscription";
            else if(protectedChanged)reason="protected_config_changed";
            else if(writeGuardFault)reason="framework_write_guard_blocked";
            else if(writeDeferred)reason="framework_write_deferred";
            else if(!frameworkGood)reason="framework_readback_incomplete";
            else if(!frameworkOnly && verifiedCount!=expectedFiles)reason="mounts_incomplete";
            else if(!consumersGood)reason="consumer_views_incomplete";
            else reason=frameworkOnly?"framework_only_verified":"mounts_and_framework_verified";
        }
        if(checked && bootValid && "rollback_failed".equals(bootRecord.optString("result"))) {
            state="error";reason="boot_rollback_failed";
        }
        boolean interrupted=bootValid && "interrupted".equals(bootRecord.optString("result"));
        try {interrupted|=text(mod.resolve("mount-transaction")).startsWith(boot+"\n");}catch(Exception absent){}
        if(checked && interrupted){state="error";reason="mount_interrupted_reboot_required";}
        if(pending && "healthy".equals(state)){state="waiting";reason="update_pending_reboot";}
        long wall=System.currentTimeMillis();result.put("schema",2);result.put("bootId",boot);result.put("manifestSha256",manifestHash);
        result.put("checkedAtElapsedSeconds",now);result.put("checkedAt",wall);result.put("validForSeconds",HealthRules.MAX_AGE_SECONDS);
        result.put("supervisorPid",System.getenv("PIXELIMS_SUPERVISOR_PID"));result.put("supervisorStart",System.getenv("PIXELIMS_SUPERVISOR_START"));
        result.put("state",state);result.put("phase",phase);result.put("reason",reason);result.put("bootRecordValid",bootValid);
        String payloadMode=frameworkOnly?"framework-only":(vendorOnly?"vendor-only-mustang":(payloadLayout==HealthRules.LAYOUT_LEGACY_FOUR_FILE?"full-files":"invalid"));
        result.put("payloadMode",payloadMode);result.put("payloadLayoutValid",payloadLayoutValid);result.put("frameworkOnlyPackage",frameworkOnly);
        result.put("vendorOnlyPackage",vendorOnly);result.put("expectedFiles",vendorOnly || payloadLayout==HealthRules.LAYOUT_LEGACY_FOUR_FILE?expectedFiles:JSONObject.NULL);
        result.put("vendorPayloadEligibilityVerified",vendorOnly?vendorProfileVerified:JSONObject.NULL);
        result.put("vendorPayloadEligibilityEvidence",vendorOnly?(vendorProfileVerified?"early_active_modem_partition_profile":"unverified"):"not_applicable");
        result.put("bootMountRequired",payloadLayoutValid?!frameworkOnly:JSONObject.NULL);result.put("bootRecordExpected",frameworkOnly?frameworkOnlyBootExpected:(payloadLayoutValid?bootPassed:JSONObject.NULL));
        result.put("bootMountSucceeded",bootMountResultVerified);
        result.put("integrityErrors",integrityErrors);result.put("integrityDifferences",new JSONArray(integrityList));result.put("platformEligible",platform);result.put("compatibilityMode","pixel9_10_experimental");result.put("firmwareValidation","not_performed");result.put("observedBaseband",prop("gsm.version.baseband"));result.put("mountCheckPerformed",mountChecked);result.put("mountedFiles",mountChecked?mountCount:JSONObject.NULL);result.put("verifiedFiles",mountChecked?verifiedCount:JSONObject.NULL);result.put("updatePending",pending);
        result.put("bootResult",bootRecord.optString("result","unknown"));result.put("bootReason",bootRecord.optString("reason","record_unavailable"));
        result.put("bootGroups",bootGroups);result.put("modemEvidence",bootRecord.optString("modemEvidence","unknown"));
        result.put("device",prop("ro.product.device"));result.put("build",prop("ro.build.display.id"));
        result.put("slot",prop("ro.boot.slot_suffix"));
        result.put("targetCount",targets);result.put("matchedSubscriptions",matched);result.put("frameworkReadbackVerified",checked && frameworkGood);
        result.put("frameworkObservationFresh",frameworkFresh);result.put("frameworkWriteDeferred",writeDeferred);result.put("protectedConfigChanged",protectedChanged);
        result.put("mountCheckState",frameworkOnly?"not_required":(mountChecked?"performed":"not_performed"));
        result.put("consumerViewsVerified",mountChecked?consumersGood:JSONObject.NULL);result.put("processes",processes);result.put("missingProcesses",missing);result.put("hashCache",nextCache);
        result.put("consumerLoad","parsing_and_application_unproven");result.put("businessValidation","not_tested");
        String description=card(state,verifiedCount,expectedFiles,targets,matched,reason,wall,frameworkOnly);result.put("description",description);
        String supportTier=platform?(prop("ro.product.model").startsWith("Pixel 9")?"experimental":"supported"):"unsupported";
        result.put("supportTier",supportTier);
        if("healthy".equals(state) && "experimental".equals(supportTier)){description+=" · Pixel 9 实验适配";result.put("description",description);}
        if(pending && !"update_pending_reboot".equals(reason)){description+=" · 更新待重启";result.put("description",description);}
        // Save evidence before publishing. Card failures never erase the actual check result.
        atomic(mod.resolve("health.json"),result);
        boolean cardPublished=false;if(!probe)try{cardPublished=publish(description);}catch(Exception unsupported){}
        result.put("cardPublished",cardPublished);atomic(mod.resolve("health.json"),result);
        if("healthy".equals(state))atomic(mod.resolve("health-last-good.json"),result);
        // Bounded history contains only boot summary, no subscriber or hardware identities.
        if(!boot.equals(previous.optString("bootId")) || !manifestHash.equals(previous.optString("manifestSha256"))) {
            JSONObject history=json(mod.resolve("health-history.json"));JSONArray entries=history.optJSONArray("entries"), kept=new JSONArray();
            if(entries!=null)for(int i=Math.max(0,entries.length()-3);i<entries.length();i++)kept.put(entries.get(i));
            JSONObject summary=new JSONObject();summary.put("checkedAt",wall);summary.put("version",manifest.optString("module_version"));
            summary.put("bootRecordValid",bootValid);
            summary.put("bootResult",bootValid?bootRecord.optString("result","unknown"):"unknown");
            summary.put("bootReason",bootValid?bootRecord.optString("reason","record_unavailable"):"record_missing_or_stale");
            kept.put(summary);history.put("entries",kept);atomic(mod.resolve("health-history.json"),history);
        }
        System.out.println(result);
    }
}
