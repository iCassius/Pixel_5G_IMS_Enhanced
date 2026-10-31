import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;

public final class HealthRulesTest {
    private static int n;
    private static void check(boolean condition){n++;if(!condition)throw new AssertionError("health assertion "+n);}
    public static void main(String[] args){
        String h=new String(new char[64]).replace('\0','a');
        check(HealthRules.fresh("boot","boot",h,h,100,100));
        check(HealthRules.fresh("boot","boot",h,h,100,400));
        check(!HealthRules.fresh("boot","boot",h,h,100,401));
        check(!HealthRules.fresh("old","boot",h,h,100,101));
        check(!HealthRules.fresh("boot","boot",h,h.replace('a','b'),100,101));
        check(!HealthRules.fresh("boot","boot","","",100,101));
        check(!HealthRules.fresh("boot","boot",h,h,102,101));
        check(!HealthRules.fresh("boot","boot",h,h,-1,101));
        check(!HealthRules.fresh("","",h,h,100,101));
        check(HealthRules.frameworkOnlyPackage("framework-only",Collections.<String>emptySet()));
        check(!HealthRules.frameworkOnlyPackage("experimental-pixel9-10",Collections.<String>emptySet()));
        check(!HealthRules.frameworkOnlyPackage(null,Collections.<String>emptySet()));
        check(!HealthRules.frameworkOnlyPackage("framework-only",null));
        check(!HealthRules.frameworkOnlyPackage("framework-only",new HashSet<>(Arrays.asList("vendor_override/cfg.db"))));
        check(!HealthRules.frameworkOnlyPackage("framework-only",new HashSet<>(Arrays.asList("vendor_override/open_carrier_info.dat"))));
        check(!HealthRules.frameworkOnlyPackage("framework-only",new HashSet<>(Arrays.asList("product_override/others.pb"))));
        check(!HealthRules.frameworkOnlyPackage("framework-only",new HashSet<>(Arrays.asList("product_override/default.pb"))));
        check(HealthRules.frameworkOnlyBootRecord(true,"skipped","no_eligible_group"));
        check(!HealthRules.frameworkOnlyBootRecord(false,"skipped","no_eligible_group"));
        check(!HealthRules.frameworkOnlyBootRecord(true,"verified_in_script_namespace","no_eligible_group"));
        check(!HealthRules.frameworkOnlyBootRecord(true,"skipped","unsupported_platform"));
        check("healthy".equals(HealthRules.state("checked",true,1,true,true,true,true,true)));
        check("healthy".equals(HealthRules.state("checked",true,2,true,true,true,true,true)));
        check("waiting".equals(HealthRules.state("checked",true,0,true,true,true,true,true)));
        check("waiting".equals(HealthRules.state("waiting",true,1,true,true,true,true,true)));
        check("waiting".equals(HealthRules.state("stopped",true,1,true,true,true,true,true)));
        check("error".equals(HealthRules.state("failed",true,1,true,true,true,true,true)));
        check("error".equals(HealthRules.state("checked",true,1,true,true,true,true,false)));
        check("warning".equals(HealthRules.state("checked",false,1,true,true,true,true,true)));
        check("warning".equals(HealthRules.state("checked",true,1,false,true,true,true,true)));
        check("warning".equals(HealthRules.state("checked",true,1,true,false,true,true,true)));
        check("warning".equals(HealthRules.state("checked",true,1,true,true,false,true,true)));
        check("warning".equals(HealthRules.state("checked",true,1,true,true,true,false,true)));
        check("healthy".equals(HealthRules.frameworkOnlyState("checked",true,1,true,true,true)));
        check("healthy".equals(HealthRules.frameworkOnlyState("checked",true,2,true,true,true)));
        check("waiting".equals(HealthRules.frameworkOnlyState("checked",true,0,true,true,true)));
        check("waiting".equals(HealthRules.frameworkOnlyState("waiting",true,1,true,true,true)));
        check("error".equals(HealthRules.frameworkOnlyState("failed",true,1,true,true,true)));
        check("error".equals(HealthRules.frameworkOnlyState("checked",true,1,true,true,false)));
        check("warning".equals(HealthRules.frameworkOnlyState("checked",false,1,true,true,true)));
        check("warning".equals(HealthRules.frameworkOnlyState("checked",true,1,false,true,true)));
        check("warning".equals(HealthRules.frameworkOnlyState("checked",true,1,true,false,true)));
        check(HealthRules.fileVerified(1,true,false,""));
        check(HealthRules.fileVerified(0,true,true,"already_identical"));
        check(!HealthRules.fileVerified(0,true,false,"already_identical"));
        check(!HealthRules.fileVerified(0,true,true,"mounted_verified"));
        check(!HealthRules.fileVerified(0,false,true,"already_identical"));
        check(!HealthRules.fileVerified(2,true,true,"already_identical"));
        System.out.println("Health assertions: "+n+" passed");
    }
}
