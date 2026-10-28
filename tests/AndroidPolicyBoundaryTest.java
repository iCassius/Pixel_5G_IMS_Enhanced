import android.os.PersistableBundle;
import org.json.JSONArray;
import org.json.JSONObject;
import java.lang.reflect.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;

/** Isolated Android test: own-class reflection, fake bundles and temporary files; no Binder. */
public final class AndroidPolicyBoundaryTest {
    private static int count;
    private static void check(boolean value){count++;if(!value)throw new AssertionError("boundary "+count);}
    public static void main(String[] args)throws Exception {
        Class<?> target=Class.forName("ApplyCarrierOverride");
        Method safe=target.getDeclaredMethod("safePatch",PersistableBundle.class);safe.setAccessible(true);
        for(String key:new String[]{"satellite_entitlement_supported_bool","carrier_supported_satellite_services_int_array"}) {
            PersistableBundle forbidden=new PersistableBundle();forbidden.putBoolean(key,true);
            try{safe.invoke(null,forbidden);throw new AssertionError("Protected key accepted");}
            catch(InvocationTargetException expected){check(expected.getCause() instanceof IllegalArgumentException);}
        }
        Method digest=target.getDeclaredMethod("protectedDigest",PersistableBundle.class);digest.setAccessible(true);
        PersistableBundle left=new PersistableBundle(),right=new PersistableBundle();
        left.putStringArray("satellite_test",new String[]{"a, b","c"});
        right.putStringArray("satellite_test",new String[]{"a","b, c"});
        check(!digest.invoke(null,left).equals(digest.invoke(null,right)));
        Method event=target.getDeclaredMethod("writeEvent",String.class,String.class,String.class,String.class,JSONObject.class);event.setAccessible(true);
        Path directory=Paths.get(args[0]);String state=directory.resolve("test-state.bin").toString();
        String boot="01234567-0123-4567-89ab-0123456789ab",token=new String(new char[64]).replace('\0','a');
        event.invoke(null,state,boot,token,"attempt",new JSONObject().put("persistent",false));
        event.invoke(null,state,boot,token,"readback_passed",new JSONObject().put("protectedConfigChanged",false));
        Path audit=directory.resolve("write-events.json");
        JSONArray saved=new JSONObject(new String(Files.readAllBytes(audit),StandardCharsets.UTF_8)).getJSONArray("events");
        check(saved.length()==2 && "attempt".equals(saved.getJSONObject(0).getString("event")));
        check("readback_passed".equals(saved.getJSONObject(1).getString("event")));
        JSONArray seed=new JSONArray();for(int i=0;i<64;i++)seed.put(new JSONObject().put("id",i));
        Files.write(audit,new JSONObject().put("events",seed).toString().getBytes(StandardCharsets.UTF_8));
        event.invoke(null,state,boot,token,"attempt",new JSONObject());
        saved=new JSONObject(new String(Files.readAllBytes(audit),StandardCharsets.UTF_8)).getJSONArray("events");
        check(saved.length()==64 && saved.getJSONObject(0).getInt("id")==1);
        System.out.println("Android policy boundary assertions: "+count+" passed; no Binder writes");
    }
}
