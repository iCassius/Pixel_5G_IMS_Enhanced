import android.os.IBinder;
import android.os.PersistableBundle;
import android.os.SystemClock;
import android.telephony.SubscriptionInfo;
import android.telephony.TelephonyManager;
import android.telephony.CarrierConfigManager;
import java.security.MessageDigest;
import org.json.JSONObject;
import org.json.JSONArray;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.*;

/** Single Binder boundary; no Xposed/companion API or package dependency. */
public final class ApplyCarrierOverride {
    // control.sh runs this helper as system UID 1000; use that UID's package identity.
    private static final String CALLER_PACKAGE="android";
    private static Object service(String name, String stub) throws Exception {
        Object binder = Class.forName("android.os.ServiceManager").getMethod("getService", String.class).invoke(null,name);
        if (binder == null) throw new IllegalStateException("Service unavailable: " + name);
        return Class.forName(stub).getMethod("asInterface", IBinder.class).invoke(null,binder);
    }
    private static String prop(String key) throws Exception {
        return (String) Class.forName("android.os.SystemProperties").getMethod("get",String.class).invoke(null,key);
    }
    private static PersistableBundle bundle(JSONObject values) throws Exception {
        PersistableBundle result = new PersistableBundle();
        Iterator<String> keys = values.keys();
        while(keys.hasNext()) {
            String k=keys.next(); Object v=values.get(k);
            if(v instanceof Boolean) result.putBoolean(k,(Boolean)v);
            else if(v instanceof Integer) result.putInt(k,(Integer)v);
            else if(v instanceof JSONArray) {
                JSONArray a=(JSONArray)v; int[] data=new int[a.length()];
                for(int i=0;i<data.length;i++) data[i]=a.getInt(i);
                result.putIntArray(k,data);
            } else throw new IllegalArgumentException("Unsupported policy value: "+k);
        }
        return result;
    }
    private static PersistableBundle read(Object loader, int sid) throws Exception {
        try {
            return (PersistableBundle)loader.getClass().getMethod("getConfigForSubIdWithFeature",int.class,String.class,String.class)
                    .invoke(loader,sid,CALLER_PACKAGE,null);
        } catch(NoSuchMethodException older) {
            return (PersistableBundle)loader.getClass().getMethod("getConfigForSubId",int.class,String.class)
                    .invoke(loader,sid,CALLER_PACKAGE);
        }
    }
    private static boolean equal(PersistableBundle current,PersistableBundle desired) {
        if(current==null) return false;
        for(String k:desired.keySet()) {
            if(!current.containsKey(k))return false;
            Object a=current.get(k),b=desired.get(k);
            if(a instanceof int[] && b instanceof int[]) { if(!Arrays.equals((int[])a,(int[])b))return false; }
            else if(!Objects.equals(a,b))return false;
        }
        return true;
    }
    private static void safePatch(PersistableBundle patch) {
        Map<String,Object> values=new LinkedHashMap<>();for(String key:patch.keySet())values.put(key,patch.get(key));
        Compatibility.assertSafePatch(values);
    }
    private static String digest(String value)throws Exception {
        StringBuilder result=new StringBuilder();for(byte b:MessageDigest.getInstance("SHA-256").digest(value.getBytes("UTF-8")))result.append(String.format(Locale.ROOT,"%02x",b&255));return result.toString();
    }
    private static String canonical(Object value) {
        if(value instanceof PersistableBundle) {
            PersistableBundle b=(PersistableBundle)value;StringBuilder result=new StringBuilder("bundle{");
            for(String key:new TreeSet<>(b.keySet()))result.append(key.length()).append(':').append(key).append('=').append(canonical(b.get(key))).append(';');
            return result.append('}').toString();
        }
        if(value instanceof int[])return "int[]"+Arrays.toString((int[])value);
        if(value instanceof long[])return "long[]"+Arrays.toString((long[])value);
        if(value instanceof boolean[])return "boolean[]"+Arrays.toString((boolean[])value);
        if(value instanceof double[])return "double[]"+Arrays.toString((double[])value);
        if(value instanceof String[]){StringBuilder out=new StringBuilder("String[]{");for(String item:(String[])value)out.append(canonical(item)).append(';');return out.append('}').toString();}
        return value==null?"null":value.getClass().getName()+":"+value.toString().length()+":"+value;
    }
    private static String protectedDigest(PersistableBundle bundle)throws Exception {
        PersistableBundle protectedKeys=new PersistableBundle();
        for(String key:bundle.keySet())if(key.contains("satellite") || key.contains("ntn")) {
            // Observe only; never pass this bundle to overrideConfig.
            protectedKeys.putString(key,canonical(bundle.get(key)));
        }
        return digest(canonical(protectedKeys));
    }
    private static void writeEvent(String guardPath,String boot,String token,String event,JSONObject details)throws Exception {
        java.nio.file.Path file=Paths.get(guardPath).getParent().resolve("write-events.json");
        JSONArray old=new JSONArray();
        if(Files.exists(file))try {
            if(Files.size(file)>65536)throw new IllegalStateException("Audit file too large");
            old=new JSONObject(new String(Files.readAllBytes(file),"UTF-8")).getJSONArray("events");
        }catch(Exception invalid){throw new IllegalStateException("Write audit unreadable; no further writes",invalid);}
        JSONArray events=new JSONArray();for(int i=Math.max(0,old.length()-63);i<old.length();i++)events.put(old.get(i));
        JSONObject row=new JSONObject();row.put("bootId",boot);row.put("elapsedSeconds",SystemClock.elapsedRealtime()/1000);
        row.put("event",event);row.put("subscriptionToken",token);row.put("details",details);events.put(row);
        java.nio.file.Path tmp=file.resolveSibling("write-events.json.new");
        Files.write(tmp,(new JSONObject().put("events",events).toString()+"\n").getBytes("UTF-8"));
        Files.move(tmp,file,java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);
    }
    private interface ConfigReader {PersistableBundle get() throws Exception;}
    private static PersistableBundle await(ConfigReader reader,PersistableBundle desired,long timeout)throws Exception {
        long until=SystemClock.elapsedRealtime()+timeout;
        PersistableBundle actual;
        do {actual=reader.get();if(equal(actual,desired))return actual;SystemClock.sleep(250);}while(SystemClock.elapsedRealtime()<until);
        throw new IllegalStateException("Full managed read-back timed out");
    }
    private static void selfTest(JSONObject policy)throws Exception {
        PersistableBundle desired=bundle(policy.getJSONObject("fallback"));
        final PersistableBundle previous=new PersistableBundle(desired);
        previous.putBoolean("carrier_volte_available_bool",false);
        previous.putString("other_owner_key","retained");
        previous.putBoolean("satellite_entitlement_supported_bool",false);
        previous.putIntArray("carrier_supported_satellite_services_int_array",new int[]{1,3});
        String protectedBefore=protectedDigest(previous);
        if(equal(previous,desired))throw new AssertionError("Stale IMS value matched policy");
        long start=SystemClock.elapsedRealtime();
        PersistableBundle result=await(()->{if(SystemClock.elapsedRealtime()-start>=300)previous.putAll(desired);return previous;},desired,2000);
        if(!"retained".equals(result.getString("other_owner_key")))throw new AssertionError("Unrelated owner erased");
        if(!protectedBefore.equals(protectedDigest(result)))throw new AssertionError("Protected satellite values changed");
        for(String key:new String[]{"satellite_entitlement_supported_bool","carrier_supported_satellite_services_int_array"}) {
            PersistableBundle forbidden=new PersistableBundle();forbidden.putBoolean(key,true);
            try{safePatch(forbidden);throw new AssertionError("Protected key accepted");}catch(IllegalArgumentException expected){}
        }
        PersistableBundle missing=new PersistableBundle(desired);missing.remove("carrier_volte_available_bool");
        if(equal(missing,desired))throw new AssertionError("Missing managed key accepted");
        PersistableBundle wrongArray=new PersistableBundle(desired);wrongArray.putIntArray("carrier_nr_availabilities_int_array",new int[]{1});
        if(equal(wrongArray,desired))throw new AssertionError("Array mismatch accepted");
        try {await(()->missing,desired,300);throw new AssertionError("Timeout not enforced");}catch(IllegalStateException expected){}
        System.out.println("{\"selfTest\":\"passed\",\"assertions\":8,\"evidence\":\"android_bundle_and_async_model_not_binder_write\"}");
    }
    @SuppressWarnings("unchecked")
    private static List<SubscriptionInfo> subscriptions(Object sub) throws Exception {
        List<SubscriptionInfo> result;
        try {result=(List<SubscriptionInfo>)sub.getClass().getMethod("getActiveSubscriptionInfoList",String.class,String.class,boolean.class)
            .invoke(sub,CALLER_PACKAGE,null,false);}
        catch(NoSuchMethodException older) {result=(List<SubscriptionInfo>)sub.getClass().getMethod("getActiveSubscriptionInfoList",String.class,String.class)
            .invoke(sub,CALLER_PACKAGE,null);}
        return result==null?Collections.emptyList():result;
    }
    private static boolean loaded(SubscriptionInfo info) throws Exception {
        return Compatibility.simLoaded(info.getSimSlotIndex(),prop("gsm.sim.state"));
    }
    private static boolean callIdle() throws Exception {
        Object telecom=service("telecom","com.android.internal.telecom.ITelecomService$Stub");
        return !(Boolean)telecom.getClass().getMethod("isInCall",String.class,String.class).invoke(telecom,CALLER_PACKAGE,null);
    }
    private static void idle() throws Exception {
        if(!callIdle())
            throw new IllegalStateException("Call in progress; policy write deferred");
    }
    private static JSONObject bootObservation(String path,String manifest) throws Exception {
        JSONObject unknown=new JSONObject();unknown.put("result","unknown");unknown.put("reason","record_unavailable");
        // Historical boot observation only; never authorizes a mount or a framework write.
        try {
            if(path==null)return unknown;
            JSONObject record=new JSONObject(new String(Files.readAllBytes(Paths.get(path)),"UTF-8"));
            String boot=new String(Files.readAllBytes(Paths.get("/proc/sys/kernel/random/boot_id")),"UTF-8").trim();
            if(record.optInt("schema")!=1 || !Compatibility.sameBootEvidence(record.optString("bootId"),boot,
                    record.optString("manifestSha256"),manifest)) {
                unknown.put("reason","record_stale_or_invalid");return unknown;
            }
            record.put("evidence","boot_script_record");
            record.put("currentMountsVerified",false);
            // Keep the boot nonce internal to validation, out of the public status.
            record.remove("bootId");return record;
        } catch(Exception unavailable){return unknown;}
    }
    private static PersistableBundle fallback(PersistableBundle current) {
        Map<String,Object> values=new HashMap<>();for(String key:current.keySet())values.put(key,current.get(key));
        PersistableBundle result=new PersistableBundle();
        for(Map.Entry<String,Object> entry:Compatibility.fallback(values).entrySet()) {
            if(entry.getValue() instanceof Boolean)result.putBoolean(entry.getKey(),(Boolean)entry.getValue());
            else result.putIntArray(entry.getKey(),(int[])entry.getValue());
        }
        return result;
    }
    private static void stillTarget(Object sub,SubscriptionInfo previous)throws Exception {
        for(SubscriptionInfo now:subscriptions(sub))if(now.getSubscriptionId()==previous.getSubscriptionId() &&
            now.getSimSlotIndex()==previous.getSimSlotIndex() && now.getCarrierId()==previous.getCarrierId() &&
            Objects.equals(now.getMccString(),previous.getMccString()) && Objects.equals(now.getMncString(),previous.getMncString()) && loaded(now))return;
        throw new IllegalStateException("Subscription changed; write deferred");
    }
    public static void main(String[] args) {
        try {
            String path=null,bootPath=null,manifest=null,guardPath=null; boolean status=false,selfTest=false;
            for(int i=0;i<args.length;i++) {
                switch(args[i]) {
                    case "--policy": path=args[++i];break;
                    case "--boot-status": bootPath=args[++i];break;
                    case "--manifest-sha256": manifest=args[++i];break;
                    case "--write-guard": guardPath=args[++i];break;
                    case "--status": status=true;break;
                    case "--self-test": selfTest=true;break;
                    case "--restore": throw new IllegalArgumentException("Full override clear is unsafe in a shared store. Use managed IMS policy; factory restore requires ownership audit.");
                    default: throw new IllegalArgumentException("Unknown argument: "+args[i]);
                }
            }
            if(path==null)throw new IllegalArgumentException("Required: --policy FILE [--status]");
            JSONObject policy=new JSONObject(new String(Files.readAllBytes(Paths.get(path)),"UTF-8"));
            int sdk=Integer.parseInt(prop("ro.build.version.sdk"));
            if(policy.getInt("schema")!=1 || !Compatibility.eligible(prop("ro.product.manufacturer"),prop("ro.product.brand"),prop("ro.product.model"),sdk))
                throw new IllegalStateException("Unsupported Pixel/platform; no writes");
            safePatch(bundle(policy.getJSONObject("fallback")));
            if(selfTest){selfTest(policy);return;}
            if(!status && (guardPath==null || !Paths.get(guardPath).isAbsolute()))throw new IllegalArgumentException("Required absolute --write-guard for writes");
            String bootId=new String(Files.readAllBytes(Paths.get("/proc/sys/kernel/random/boot_id")),"UTF-8").trim();
            String policyHash=digest(new String(Files.readAllBytes(Paths.get(path)),"UTF-8"));
            String observedBaseband=prop("gsm.version.baseband");
            Object loader=service("carrier_config","com.android.internal.telephony.ICarrierConfigLoader$Stub");
            Object sub=service("isub","com.android.internal.telephony.ISub$Stub");
            Method writer=null;
            try {writer=loader.getClass().getMethod("overrideConfig",int.class,PersistableBundle.class,boolean.class);}
            catch(NoSuchMethodException unavailable) {if(!status)throw new IllegalStateException("CarrierConfig write interface unavailable");}
            int matches=0;JSONArray reports=new JSONArray();
            List<SubscriptionInfo> active=subscriptions(sub);
            Set<Integer> seen=new HashSet<>();
            for(SubscriptionInfo info:active)if(!seen.add(info.getSubscriptionId()))throw new IllegalStateException("Duplicate active subscription");
            for(SubscriptionInfo info:active) {
                String operator=Compatibility.carrier(info.getMccString(),info.getMncString());
                if(operator==null)continue; // International and unknown PLMNs retain native policy.
                if(!loaded(info))continue;
                matches++;int sid=info.getSubscriptionId();PersistableBundle actual=read(loader,sid);
                if(!CarrierConfigManager.isConfigForIdentifiedCarrier(actual))throw new IllegalStateException("Carrier config not identified");
                // All subscriptions use the same typed, nonpersistent framework keys.
                // Enhanced modem/PB capability is supplied only by independently gated mounts.
                PersistableBundle desired=fallback(actual);
                boolean wrote=false,deferred=false;String guardReason="not_needed";long nextAllowed=-1;
                String protectedBefore=protectedDigest(actual);boolean protectedChanged=false;
                if(!status && !desired.isEmpty() && !equal(actual,desired)) {
                    stillTarget(sub,info);idle();
                    // Re-read after readiness checks so a concurrent native update can converge without a write.
                    actual=read(loader,sid);
                    if(!CarrierConfigManager.isConfigForIdentifiedCarrier(actual))throw new IllegalStateException("Carrier config no longer identified");
                    desired=fallback(actual);safePatch(desired);protectedBefore=protectedDigest(actual);
                    if(!desired.isEmpty() && !equal(actual,desired)) {
                        String token=digest(sid+":"+info.getSimSlotIndex()+":"+info.getCarrierId()+":"+info.getMccString()+":"+info.getMncString());
                        WriteGuard.Decision decision=WriteGuard.claim(Paths.get(guardPath),bootId,policyHash,token,SystemClock.elapsedRealtime()/1000);
                        guardReason=decision.reason;nextAllowed=decision.nextAllowedSeconds;
                        if(!decision.allowed)deferred=true;
                        else {
                            safePatch(desired);
                            JSONObject details=new JSONObject();details.put("keys",new JSONArray(new TreeSet<>(desired.keySet())));details.put("persistent",false);
                            writeEvent(guardPath,bootId,token,"attempt",details);
                            try {
                                writer.invoke(loader,sid,desired,false);wrote=true;
                                final PersistableBundle expected=desired;
                                actual=await(()->read(loader,sid),expected,12000);
                                protectedChanged=!protectedBefore.equals(protectedDigest(actual));
                                writeEvent(guardPath,bootId,token,"readback_passed",new JSONObject().put("protectedConfigChanged",protectedChanged));
                            }catch(Exception failure){
                                writeEvent(guardPath,bootId,token,"write_or_readback_failed",new JSONObject().put("errorType",failure.getClass().getSimpleName()));throw failure;
                            }
                        }
                    }
                }
                JSONObject row=new JSONObject();row.put("subId",sid);row.put("slot",info.getSimSlotIndex());
                row.put("operator",operator);row.put("tier","framework-only");row.put("wrote",wrote);
                row.put("writeDeferred",deferred);row.put("writeGuardReason",guardReason);row.put("nextAllowedWriteElapsedSeconds",nextAllowed);
                row.put("protectedConfigChanged",protectedChanged);row.put("protectedConfigDigest",protectedDigest(actual));
                row.put("observedAt",System.currentTimeMillis());
                row.put("effectivePolicy","framework");row.put("managedKeyCount",desired.size());
                row.put("matchesPolicy",equal(actual,desired));row.put("evidence","effective_config_readback");
                JSONObject values=new JSONObject();
                for(String k:desired.keySet())if(actual!=null&&actual.containsKey(k)) {
                    Object v=actual.get(k);values.put(k,v instanceof int[]?new JSONArray((int[])v):v);
                }
                row.put("values",values);reports.put(row);
            }
            JSONObject result=new JSONObject();result.put("statusSchema",4);result.put("subscriptions",reports);
            JSONObject observation=new JSONObject();
            observation.put("bootId",new String(Files.readAllBytes(Paths.get("/proc/sys/kernel/random/boot_id")),"UTF-8").trim());
            observation.put("manifestSha256",manifest);
            observation.put("checkedAtElapsedSeconds",SystemClock.elapsedRealtime()/1000);
            observation.put("checkedAt",System.currentTimeMillis());
            result.put("observation",observation);
            JSONObject compatibility=new JSONObject();compatibility.put("mode","pixel9_10_experimental");
            compatibility.put("platformEligible",true);compatibility.put("firmwareValidation","not_performed");compatibility.put("observedBaseband",observedBaseband);
            compatibility.put("evidence","current_helper_namespace");result.put("compatibilityNow",compatibility);
            JSONObject bootMount=bootObservation(bootPath,manifest);
            result.put("bootMount",bootMount);
            result.put("consumerView","unknown");result.put("consumerLoad","unproven");result.put("businessValidation","not_tested");
            result.put("apiLevel",sdk);result.put("writeInterfaceAvailable",writer!=null);
            try {result.put("callIdle",callIdle());result.put("callStateInterfaceAvailable",true);}
            catch(Exception unavailable) {result.put("callStateInterfaceAvailable",false);}
            result.put("targetCount",matches);result.put("internationalPolicy","unchanged");System.out.println(result.toString());
        }catch(Throwable t){System.err.println("[ERROR] "+t);System.exit(1);}
    }
}
