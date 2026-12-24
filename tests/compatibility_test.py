"""Offline tests for Pixel 9/10 install eligibility and mustang vendor gates."""
import hashlib,os,pathlib,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from runtime import bash_tool
BASH=bash_tool()
EXPECTED='g5400i-260604-260807-B-16035863'

def posix(path):
    value=path.as_posix()
    return '/'+value[0].lower()+value[2:] if os.name=='nt' else value

def digest(data):return hashlib.sha256(data).hexdigest()

def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(text,encoding='utf-8',newline='\n')

def run_compat(*,model='Pixel 10 Pro XL',device='mustang',baseband=EXPECTED,cpboot='stopped',zygote='stopped',boot='0',ns_self='mnt:[1]',ns_init='mnt:[1]',helper_result='verified_active_modem_partition',helper_rc='0'):
    temp=tempfile.TemporaryDirectory(prefix='pixelims-compatibility-')
    work=pathlib.Path(temp.name);mod=work/'module';mod.mkdir()
    helper=mod/'early-modem.sh'
    write(helper,'#!/system/bin/sh\nprintf \'%s\\n\' "$HELPER_RESULT" >> "$HELPER_LOG"\nprintf \'%s\\n\' "$HELPER_RESULT"\nexit "$HELPER_RC"\n')
    helper.chmod(0o755)
    env=os.environ.copy();env.update({
        'COMPAT_PATH':posix(ROOT/'module/compatibility.sh'),'MODDIR':posix(mod),
        'TEST_MODEL':model,'TEST_DEVICE':device,'TEST_BASEBAND':baseband,
        'TEST_CBD':cpboot,'TEST_ZYGOTE':zygote,'TEST_BOOT':boot,
        'TEST_NS_SELF':ns_self,'TEST_NS_INIT':ns_init,
        'HELPER_RESULT':helper_result,'HELPER_RC':helper_rc,
        'HELPER_LOG':posix(work/'helper.log'),'TIMEOUT_LOG':posix(work/'timeout.log'),
    })
    script=r'''
getprop() {
    case "$1" in
        ro.product.manufacturer) printf '%s\n' "${TEST_MANUFACTURER-Google}";;
        ro.product.brand) printf '%s\n' "${TEST_BRAND-google}";;
        ro.product.model) printf '%s\n' "$TEST_MODEL";;
        ro.product.device) printf '%s\n' "$TEST_DEVICE";;
        ro.build.version.sdk) printf '%s\n' "${TEST_SDK-37}";;
        gsm.version.baseband) printf '%s\n' "$TEST_BASEBAND";;
        init.svc.cpboot-daemon) printf '%s\n' "$TEST_CBD";;
        init.svc.zygote) printf '%s\n' "$TEST_ZYGOTE";;
        sys.boot_completed) printf '%s\n' "$TEST_BOOT";;
        *) printf '\n';;
    esac
}
readlink() {
    case "$1" in
        /proc/self/ns/mnt) printf '%s\n' "$TEST_NS_SELF";;
        /proc/1/ns/mnt) printf '%s\n' "$TEST_NS_INIT";;
        *) command readlink "$@";;
    esac
}
timeout() {
    [ "$1" = "${EXPECT_TIMEOUT:-10}" ] || return 98
    shift
    printf '%s\n' "$*" >> "$TIMEOUT_LOG"
    "$@"
}
MODDIR="$MODDIR"
. "$COMPAT_PATH"
if pixel_framework_eligible; then echo FRAMEWORK=eligible; else echo FRAMEWORK=denied; fi
if pixel_mount_identity; then echo MOUNT=eligible; else echo "MOUNT=denied:$PIXEL_COMPAT_REASON"; fi
echo MODEM_EVIDENCE=${PIXEL_MODEM_EVIDENCE:-none}
'''
    result=subprocess.run([str(BASH),'-c',script],env=env,capture_output=True,text=True,timeout=10)
    output=result.stdout+result.stderr
    return temp,work,output,result.returncode

def run_file_check(table_rows,target_contents):
    with tempfile.TemporaryDirectory(prefix='pixelims-vendor-files-') as temp:
        work=pathlib.Path(temp);mod=work/'module';mod.mkdir()
        cfg=work/'cfg.db';opened=work/'open_carrier_info.dat'
        cfg.write_bytes(target_contents[0]);opened.write_bytes(target_contents[1])
        stock_cfg=digest(b'stock cfg fixture');payload_cfg=digest(b'payload cfg fixture')
        stock_open=digest(b'stock open fixture');payload_open=digest(b'payload open fixture')
        source= (ROOT/'module/compatibility.sh').read_text(encoding='utf-8')
        for old,new in {
            '/vendor/firmware/carrierconfig/cfg.db':posix(cfg),
            '/vendor/etc/open_carrier_info.dat':posix(opened),
            '081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b':stock_cfg,
            'e947d6631b7ba889f94606020ea8b53837662579ce155d2c5433e48f6d54227e':payload_cfg,
            '3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f':stock_open,
            '53c90c629f1591255afb39a13868f8dce3cc1536f3bdd502110acd56fe802898':payload_open,
        }.items():source=source.replace(old,new)
        compatibility=mod/'compatibility.sh';write(compatibility,source)
        rows=table_rows(posix(cfg),posix(opened),stock_cfg,payload_cfg,stock_open,payload_open)
        write(mod/'full-files.tsv',rows)
        env=os.environ.copy();env['COMPAT_PATH']=posix(compatibility);env['MODDIR']=posix(mod)
        script=r'''
getprop() { case "$1" in ro.product.manufacturer) echo Google;; ro.product.brand) echo google;; ro.product.model) echo 'Pixel 10 Pro XL';; ro.build.version.sdk) echo 37;; *) echo;; esac; }
MODDIR="$MODDIR"; . "$COMPAT_PATH"
if pixel_files_compatible vendor; then echo FILES=verified:$PIXEL_COMPAT_HASH; else echo FILES=denied:$PIXEL_COMPAT_REASON; fi
if pixel_files_compatible product; then echo PRODUCT=eligible; else echo PRODUCT=denied:$PIXEL_COMPAT_REASON; fi
'''
        result=subprocess.run([str(BASH),'-c',script],env=env,capture_output=True,text=True,timeout=10)
        return result.stdout+result.stderr,result.returncode,stock_cfg,payload_cfg,stock_open,payload_open

def table_rows(cfg,opened,stock_cfg,payload_cfg,stock_open,payload_open):
    return (f'vendor {cfg} {stock_cfg},{payload_cfg}\n'
            f'vendor {opened} {stock_open},{payload_open}\n')

def run():
    cases=[
        ('Pixel 9 install retained',dict(model='Pixel 9',device='tokay',baseband=EXPECTED),True,False,'vendor_device_unverified'),
        ('Pixel 10 mustang runtime baseband',dict(),True,True,'verified'),
        ('wrong nonempty runtime baseband',dict(baseband='g5400i-other'),True,False,'modem_unverified'),
        ('mixed dual baseband',dict(baseband=EXPECTED+',other'),True,False,'modem_unverified'),
        ('both SIM modem strings match',dict(baseband=EXPECTED+','+EXPECTED),True,True,'verified'),
        ('empty runtime uses bounded image probe',dict(baseband=''),True,True,'verified'),
        ('empty runtime probe rejects bad image',dict(baseband='',helper_result='early_content_unverified_modem_partition',helper_rc='1'),True,False,'early_content_unverified_modem_partition'),
        ('empty runtime probe timeout distinct',dict(baseband='',helper_result='',helper_rc='124'),True,False,'early_probe_timeout'),
        ('cpboot consumer already active',dict(baseband='',cpboot='running'),True,False,'early_window_closed'),
        ('zygote already active',dict(baseband='',zygote='running'),True,False,'early_window_closed'),
        ('mount namespace differs',dict(baseband='',ns_init='mnt:[2]'),True,False,'early_namespace_unverified'),
        ('boot completed refuses hot mount',dict(baseband='',boot='1'),True,False,'early_window_closed'),
    ]
    for title,kwargs,framework_ok,mount_ok,reason in cases:
        temp,work,output,rc=run_compat(**kwargs)
        try:
            assert ('FRAMEWORK=eligible' in output)==framework_ok,title+': '+output
            assert ('MOUNT=eligible' in output)==mount_ok,title+': '+output
            if not mount_ok:assert 'MOUNT=denied:'+reason in output,title+': '+output
            helper_called=(work/'helper.log').exists()
            timeout_called=(work/'timeout.log').exists()
            if kwargs.get('baseband')=='':
                assert helper_called==(reason=='verified' or 'content' in reason or reason=='early_probe_timeout'),title+': helper call mismatch'
                if helper_called:
                    assert timeout_called and (work/'timeout.log').read_text(encoding='utf-8').startswith('sh '),title+': no bounded timeout call'
            else:
                assert not helper_called and not timeout_called,title+': conflicting/live modem bypassed into early helper'
        finally:temp.cleanup()

    accepted=(b'stock cfg fixture',b'payload open fixture')
    output,rc,stock_cfg,payload_cfg,stock_open,payload_open=run_file_check(table_rows,accepted)
    assert 'FILES=verified:' in output and 'PRODUCT=denied:unsupported_payload_group' in output,output
    mutated=(b'unknown cfg fixture',b'payload open fixture')
    output,rc,*_=run_file_check(table_rows,mutated)
    assert 'FILES=denied:target_hash_unverified' in output,output
    bad_rows=lambda cfg,opened,*hashes:f'vendor {cfg} {hashes[0]},ffffffff\n'+f'vendor {opened} {hashes[2]},{hashes[3]}\n'
    output,rc,*_=run_file_check(bad_rows,accepted)
    assert 'FILES=denied:file_table_invalid' in output,output
    output,rc,*_=run_file_check(lambda cfg,opened,*hashes:f'product {cfg} {hashes[0]},{hashes[1]}\nproduct {opened} {hashes[2]},{hashes[3]}\n',accepted)
    assert 'FILES=denied:file_table_invalid' in output,output

    # Test pixel_manifest_sha256 strictness and MODDIR safe fallback.
    with tempfile.TemporaryDirectory(prefix='pixelims-manifest-fn-') as temp:
        work=pathlib.Path(temp);manifest=work/'manifest.json'
        good='a'*64;other='b'*64
        write(manifest,f'''{{
  "outputs": {{
    "compatibility.sh.bak": {{
      "sha256": "{other}"
    }},
    "compatibility.sh": {{
      "sha256": "{good}"
    }},
    "a_b": {{
      "sha256": "{other}"
    }},
    "empty_block": {{
      "size_bytes": 1
    }},
    "next_block": {{
      "sha256": "{other}"
    }},
    "bad_len": {{
      "sha256": "abcd"
    }},
    "bad_upper": {{
      "sha256": "{'A'*64}"
    }}
  }}
}}
''')
        env=os.environ.copy();env.pop('MODDIR',None)
        env.update(COMPAT_PATH=posix(ROOT/'module/compatibility.sh'),TEST_MANIFEST=posix(manifest),WORK_DIR=posix(work))
        probe=r'''
. "$COMPAT_PATH"
[ -n "$MODDIR" ] || { echo "MODDIR_EMPTY"; exit 1; }
echo "GOOD=$(pixel_manifest_sha256 compatibility.sh "$TEST_MANIFEST")"
if pixel_manifest_sha256 a.b "$TEST_MANIFEST" >/dev/null; then echo "REGEX_LEAK"; exit 1; fi
if pixel_manifest_sha256 empty_block "$TEST_MANIFEST" >/dev/null; then echo "BLOCK_LEAK"; exit 1; fi
if pixel_manifest_sha256 bad_len "$TEST_MANIFEST" >/dev/null; then echo "LEN_LEAK"; exit 1; fi
if pixel_manifest_sha256 bad_upper "$TEST_MANIFEST" >/dev/null; then echo "UPPER_LEAK"; exit 1; fi
if pixel_manifest_sha256 missing "$TEST_MANIFEST" >/dev/null; then echo "MISS_LEAK"; exit 1; fi
echo "MANIFEST_FN=OK"
'''
        res=subprocess.run([str(BASH),'-c',probe],env=env,capture_output=True,text=True,timeout=10)
        out=res.stdout+res.stderr
        assert res.returncode==0 and f'GOOD={good}' in out and 'MANIFEST_FN=OK' in out,out

    # Missing early-modem.sh must fail safely without invoking timeout.
    with tempfile.TemporaryDirectory(prefix='pixelims-missing-early-') as temp:
        work=pathlib.Path(temp);mod=work/'module';mod.mkdir()
        env=os.environ.copy();env.update({
            'COMPAT_PATH':posix(ROOT/'module/compatibility.sh'),'MODDIR':posix(mod),
            'TIMEOUT_LOG':posix(work/'timeout.log'),
        })
        probe=r'''
getprop() {
    case "$1" in
        ro.product.manufacturer) echo Google;;
        ro.product.brand) echo google;;
        ro.product.model) echo 'Pixel 10 Pro XL';;
        ro.product.device) echo mustang;;
        ro.build.version.sdk) echo 37;;
        gsm.version.baseband) echo '';;
        init.svc.cpboot-daemon|init.svc.zygote) echo stopped;;
        sys.boot_completed) echo 0;;
        *) echo '';;
    esac
}
readlink() { echo 'mnt:[1]'; }
timeout() { echo "$*" >> "$TIMEOUT_LOG"; return 99; }
MODDIR="$MODDIR"; . "$COMPAT_PATH"
if pixel_mount_identity; then echo "UNEXPECTED_OK"; exit 1; else echo "MISSING=$PIXEL_COMPAT_REASON"; fi
'''
        res=subprocess.run([str(BASH),'-c',probe],env=env,capture_output=True,text=True,timeout=10)
        assert res.returncode==0 and 'MISSING=early_probe_unavailable' in res.stdout,res.stdout+res.stderr
        assert not (work/'timeout.log').exists(),'missing early-modem.sh invoked timeout'

    print('Pixel 9/10 installation, mustang firmware gate, consumer timing, manifest parser, and vendor hash checks passed')

if __name__=='__main__':run()
