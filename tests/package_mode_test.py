"""Exercise package modes without Android tools or private device payloads."""
import contextlib,hashlib,io,json,pathlib,shutil,sys,tempfile,types,zipfile

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tools'))
import verify_package as verifier
from payload import message,varint
from verify_package import verify

PAYLOADS={
    '/vendor/firmware/carrierconfig/cfg.db':'vendor_override/cfg.db',
    '/vendor/etc/open_carrier_info.dat':'vendor_override/open_carrier_info.dat',
    '/product/etc/CarrierSettings/others.pb':'product_override/others.pb',
    '/product/etc/CarrierSettings/default.pb':'product_override/default.pb',
}
VENDOR_PAYLOADS={target:PAYLOADS[target] for target in (
    '/vendor/firmware/carrierconfig/cfg.db','/vendor/etc/open_carrier_info.dat')}
BOOLEAN_KEYS=('carrier_volte_available_bool','carrier_wfc_ims_available_bool','vonr_enabled_bool',
              'vonr_on_by_default_bool','vonr_setting_visibility_bool')
VENDOR_BYTES={name:('synthetic '+name).encode() for name in VENDOR_PAYLOADS.values()}

def digest(data):return hashlib.sha256(data).hexdigest()

def make_archive(path,version,version_code,mode='framework-only',*,full_files=None,table=None,extra=None,remove=(),profile=None,policy_mode=None,vendor_accepted=None):
    fallback={key:True for key in BOOLEAN_KEYS}
    fallback['carrier_nr_availabilities_int_array']=[1,2]
    policy={'schema':1,'fallback':fallback,'compatibilityMode':'pixel9_10_experimental',
            'payloadMode':policy_mode or mode,'full_files':full_files or {}}
    files={
        'module.prop':('name=Pixel_5G_IMS_Enhanced\nversion='+version+'\nversionCode='+str(version_code)+
            '\nupdateJson=https://raw.githubusercontent.com/iCassius/Pixel_5G_IMS_Enhanced/updates/update-framework.json\n').encode(),
        'policy.json':json.dumps(policy,separators=(',',':')).encode(),
        'full-files.tsv':b'' if table is None else table,
    }
    if mode=='experimental-pixel9-10':
        opaque=varint(100<<3)+varint(42)
        entry=message(1,b'carrier_vt_available_bool')+varint(5<<3)+varint(1)+opaque
        others=message(2,message(1,b'46011')+message(4,message(2,entry)))
        for target,name in PAYLOADS.items():
            files[name]=others if name.endswith('others.pb') else ('synthetic '+name).encode()
        policy['full_files']={target:[digest(files[name])] for target,name in PAYLOADS.items()}
        if table is None:
            files['full-files.tsv']=''.join(
                ('vendor' if target.startswith('/vendor/') else 'product')+' '+target+' '+','.join(policy['full_files'][target])+'\n'
                for target in PAYLOADS).encode()
    elif mode==verifier.VENDOR_ONLY_MODE:
        files['early-modem.sh']=b'#!/system/bin/sh\nexit 1\n'
        for target,name in VENDOR_PAYLOADS.items():files[name]=VENDOR_BYTES[name]
        policy['full_files']=(vendor_accepted if vendor_accepted is not None else
                              {target:[verifier.VENDOR_STOCK_HASHES[target],digest(files[name])]
                               for target,name in VENDOR_PAYLOADS.items()})
        if table is None:
            files['full-files.tsv']=''.join('vendor '+target+' '+','.join(policy['full_files'][target])+'\n'
                                            for target in VENDOR_PAYLOADS).encode()
    if extra:files.update(extra)
    for name in remove:files.pop(name,None)
    files['policy.json']=json.dumps(policy,separators=(',',':')).encode()
    manifest={'module_version':version,'payload':mode,'outputs':{
        name:{'sha256':digest(data),'size_bytes':len(data)} for name,data in files.items()}}
    if mode==verifier.VENDOR_ONLY_MODE:
        manifest['release_channel']='private-candidate'
        manifest['payload_profile']=profile if profile is not None else verifier.VENDOR_PROFILE
    files['manifest.json']=json.dumps(manifest,separators=(',',':')).encode()
    path.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in files.items():archive.writestr(name,data)
    return path

def rejects(path,**kwargs):
    try:verify(path,**kwargs)
    except (ValueError,KeyError,TypeError):return True
    return False

def run():
    expected_vendor_hashes={
        '/vendor/firmware/carrierconfig/cfg.db':'e947d6631b7ba889f94606020ea8b53837662579ce155d2c5433e48f6d54227e',
        '/vendor/etc/open_carrier_info.dat':'53c90c629f1591255afb39a13868f8dce3cc1536f3bdd502110acd56fe802898',
    }
    assert verifier.VENDOR_HASHES==expected_vendor_hashes,'Reviewed vendor payload hashes changed'
    expected_stock_hashes={
        '/vendor/firmware/carrierconfig/cfg.db':'081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b',
        '/vendor/etc/open_carrier_info.dat':'3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f',
    }
    assert verifier.VENDOR_STOCK_HASHES==expected_stock_hashes,'Reviewed stock file hashes changed'
    assert verifier.VENDOR_ACCEPTED_HASHES=={target:[expected_stock_hashes[target],expected_vendor_hashes[target]]
                                              for target in expected_vendor_hashes}
    with tempfile.TemporaryDirectory(prefix='pixelims-package-mode-') as temp:
        work=pathlib.Path(temp)
        framework=make_archive(work/'Pixel_5G_IMS_Enhanced-v2.6.7-dev3.zip','v2.6.7-dev3',42)
        result=verify(framework,official=True)
        assert result['payload']=='framework-only' and result['payloadFiles']==0 and not result['nativeVideoChecked']

        bad_full_map=make_archive(work/'bad-full-map.zip','v2.6.7-dev3',42,full_files={
            '/vendor/firmware/carrierconfig/cfg.db':['0'*64]})
        assert rejects(bad_full_map),'non-empty framework full_files was accepted'
        bad_table=make_archive(work/'bad-table.zip','v2.6.7-dev3',42,table=b'vendor legacy\n')
        assert rejects(bad_table),'non-empty framework file table was accepted'
        bad_payload=make_archive(work/'bad-payload.zip','v2.6.7-dev3',42,extra={'vendor_override/cfg.db':b'private'})
        assert rejects(bad_payload),'framework package with vendor payload entry was accepted'
        bad_early_modem=make_archive(work/'bad-early-modem.zip','v2.6.7-dev3',42,extra={'early-modem.sh':b'#!/system/bin/sh\nexit 1\n'})
        assert rejects(bad_early_modem),'framework package with early-modem.sh was accepted'
        unknown=make_archive(work/'unknown.zip','v2.6.7-dev3',42,'future-mode')
        assert rejects(unknown),'unknown package mode was accepted'

        historical=make_archive(work/'Pixel_5G_IMS_Enhanced-v2.6.7-dev1.zip','v2.6.7-dev1',40,
                                'experimental-pixel9-10',policy_mode=None)
        historical_result=verify(historical,official=True)
        assert historical_result['payload']=='experimental-pixel9-10' and historical_result['payloadFiles']==4 and historical_result['nativeVideoChecked']
        for version in ('v2.6.6','v2.6.7-dev1'):
            archived=ROOT/'dist/release'/version/('Pixel_5G_IMS_Enhanced-'+version+'.zip')
            if archived.exists():
                archived_result=verify(archived,official=True)
                assert archived_result['payload']=='experimental-pixel9-10' and archived_result['nativeVideoChecked']
        new_full=make_archive(work/'new-full.zip','v2.6.7-dev3',42,'experimental-pixel9-10')
        assert rejects(new_full),'new version accepted the historical four-file mode'

        original_hashes=verifier.VENDOR_HASHES
        original_accepted=verifier.VENDOR_ACCEPTED_HASHES
        original_profile=verifier.VENDOR_PROFILE
        fake_hashes={target:digest(VENDOR_BYTES[name]) for target,name in VENDOR_PAYLOADS.items()}
        verifier.VENDOR_HASHES=fake_hashes
        verifier.VENDOR_ACCEPTED_HASHES={target:[verifier.VENDOR_STOCK_HASHES[target],fake_hashes[target]]
                                         for target in VENDOR_PAYLOADS}
        candidate=make_archive(work/'vendor-only.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE)
        candidate_result=verify(candidate)
        assert candidate_result['payload']==verifier.VENDOR_ONLY_MODE and candidate_result['payloadFiles']==2
        assert candidate_result['payloadTargets']==sorted(VENDOR_PAYLOADS)
        assert not candidate_result['nativeVideoChecked']
        assert rejects(candidate,official=True),'private vendor-only candidate was accepted as official'

        missing_vendor=make_archive(work/'missing-vendor.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                    remove=('vendor_override/open_carrier_info.dat',))
        assert rejects(missing_vendor),'vendor-only package missing one required file was accepted'
        missing_early_modem=make_archive(work/'missing-early-modem.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                         remove=('early-modem.sh',))
        assert rejects(missing_early_modem),'vendor-only package missing early-modem.sh was accepted'
        vendor_with_pb=make_archive(work/'vendor-with-pb.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                    extra={'product_override/default.pb':b'PB'})
        assert rejects(vendor_with_pb),'vendor-only package with PB was accepted'
        wrong_table=make_archive(work/'wrong-vendor-table.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                 table=b'product /product/etc/CarrierSettings/default.pb '+b'0'*64+b'\n')
        assert rejects(wrong_table),'vendor-only table with product target was accepted'
        third_hashes={target:[verifier.VENDOR_STOCK_HASHES[target],fake_hashes[target],'f'*64]
                      for target in VENDOR_PAYLOADS}
        third_hash=make_archive(work/'third-vendor-hash.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                vendor_accepted=third_hashes)
        assert rejects(third_hash),'vendor-only policy accepted an unregistered third hash'
        no_stock={target:[fake_hashes[target]] for target in VENDOR_PAYLOADS}
        missing_stock=make_archive(work/'missing-stock-hash.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                   vendor_accepted=no_stock)
        assert rejects(missing_stock),'vendor-only policy accepted without the registered stock hash'
        no_payload={target:[verifier.VENDOR_STOCK_HASHES[target]] for target in VENDOR_PAYLOADS}
        missing_payload_hash=make_archive(work/'missing-payload-hash.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                          vendor_accepted=no_payload)
        assert rejects(missing_payload_hash),'vendor-only policy accepted without the payload hash'
        wrong_policy_mode=make_archive(work/'wrong-policy-mode.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                       policy_mode='framework-only')
        assert rejects(wrong_policy_mode),'manifest/policy payload mode mismatch was accepted'
        wrong_profile=make_archive(work/'wrong-profile.zip','v2.6.7-dev3',42,verifier.VENDOR_ONLY_MODE,
                                   profile={'target_device':'pixel9'})
        assert rejects(wrong_profile),'unrecognized vendor payload profile was accepted'

        import build
        original_build=vars(build).copy()
        fake_root=work/'build-root'
        shutil.copytree(ROOT/'module',fake_root/'module')
        shutil.copytree(ROOT/'docs',fake_root/'docs')
        (fake_root/'src').mkdir(parents=True)
        (fake_root/'src'/'Placeholder.java').write_text('class Placeholder {}\n',encoding='utf-8')
        vendor_manifest=fake_root/'private/payloads/base/manifest.json'
        vendor_manifest.parent.mkdir(parents=True)
        fake_profile={
            'profile':'base','target_device':'mustang','validated_build_id':'CP3A.260905.009',
            'source_verified':True,'allow_global_default':False,
            'source_manifest_sha256':'a'*64,'baseline_id':'mustang-CP3A.260905.009-pre-v2.2-snapshot',
        }
        source_outputs={}
        for relative,(_,_,_) in build.VENDOR_FILES.items():
            data=VENDOR_BYTES[relative]
            target=fake_root/'private/payloads/base'/relative
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            source_outputs[relative]={'sha256':digest(data),'size_bytes':len(data)}
        source_manifest=dict(fake_profile,outputs=source_outputs)
        vendor_manifest.write_text(json.dumps(source_manifest),encoding='utf-8')
        fake_manifest_hash=digest(vendor_manifest.read_bytes())
        candidate_profile=dict(fake_profile,private_manifest_sha256=fake_manifest_hash)
        fake_vendor_files={relative:(target,digest(VENDOR_BYTES[relative]),len(VENDOR_BYTES[relative]))
                           for relative,(target,_,_) in build.VENDOR_FILES.items()}
        build.ROOT=fake_root
        build.PRIVATE_BASE_MANIFEST_SHA256=fake_manifest_hash
        build.VENDOR_PROFILE=candidate_profile
        build.VENDOR_FILES=fake_vendor_files
        verifier.VENDOR_PROFILE=candidate_profile
        build.android_sdk=lambda:work/'android-sdk'
        build.java_tool=lambda name:name
        original_subprocess=build.subprocess
        def fake_run(args,check):
            if '-d' in args:
                output=pathlib.Path(args[args.index('-d')+1]);output.mkdir(parents=True,exist_ok=True)
                (output/'Placeholder.class').write_bytes(b'class')
            if '--output' in args:
                output=pathlib.Path(args[args.index('--output')+1]);output.mkdir(parents=True,exist_ok=True)
                (output/'classes.dex').write_bytes(b'fake-dex')
            return types.SimpleNamespace(returncode=0)
        build.subprocess=types.SimpleNamespace(run=fake_run)
        original_argv=sys.argv
        try:
            for args in (['build.py'],['build.py','--official-release']):
                sys.argv=args
                with contextlib.redirect_stdout(io.StringIO()):build.main()
            props=dict(line.split('=',1) for line in (fake_root/'module/module.prop').read_text(encoding='utf-8').splitlines() if '=' in line)
            version=props['version']
            filename=f"{props['name']}-{version}.zip"
            dev_package=fake_root/'dist/development'/version/filename
            release_package=fake_root/'dist/release'/version/filename
            assert verify(dev_package)['payload']=='framework-only'
            assert verify(release_package,official=True)['payload']=='framework-only'
            with zipfile.ZipFile(dev_package) as archive:
                assert 'early-modem.sh' not in archive.namelist(),'dev framework package shipped early-modem.sh'
                assert archive.read('full-files.tsv')==b'','dev framework package has non-empty full-files.tsv'
            with zipfile.ZipFile(release_package) as archive:
                assert 'early-modem.sh' not in archive.namelist(),'release framework package shipped early-modem.sh'
                assert archive.read('full-files.tsv')==b'','release framework package has non-empty full-files.tsv'
                packaged_policy=json.loads(archive.read('policy.json'))
                assert packaged_policy['payloadMode']=='framework-only'
                assert packaged_policy['description'].startswith('Six managed framework CarrierConfig keys only')

            sys.argv=['build.py','--with-private-payload']
            try:
                with contextlib.redirect_stderr(io.StringIO()):build.main()
            except SystemExit as error:
                assert error.code==2
            else:raise AssertionError('legacy private-payload flag was accepted')
            sys.argv=['build.py','--with-vendor-payload','--official-release']
            try:
                with contextlib.redirect_stderr(io.StringIO()):build.main()
            except SystemExit as error:
                assert error.code==2
            else:raise AssertionError('vendor candidate entered official release build')

            sys.argv=['build.py','--with-vendor-payload']
            with contextlib.redirect_stdout(io.StringIO()):build.main()
            candidate_path=fake_root/'dist/candidates/vendor-only-mustang'/version/filename
            assert candidate_path.exists()
            sidecar=candidate_path.with_name(candidate_path.name+'.sha256')
            assert sidecar.read_text(encoding='utf-8').startswith(digest(candidate_path.read_bytes()))
            candidate_result=verify(candidate_path)
            assert candidate_result['payload']==verifier.VENDOR_ONLY_MODE and candidate_result['payloadFiles']==2
            with zipfile.ZipFile(candidate_path) as archive:
                names=set(archive.namelist())
                module_props=dict(line.split('=',1) for line in archive.read('module.prop').decode().splitlines() if '=' in line)
                packaged_manifest=json.loads(archive.read('manifest.json'))
                packaged_policy=json.loads(archive.read('policy.json'))
            assert names.isdisjoint({'product_override/default.pb','product_override/others.pb'})
            assert 'early-modem.sh' in names,'vendor-only candidate omitted early-modem.sh'
            assert 'early-modem.sh' in packaged_manifest['outputs'],'early-modem.sh missing from candidate manifest'
            assert module_props['updateJson'].endswith('/updates/update-framework.json')
            assert '仅已核验 mustang 固件' in module_props['description']
            assert packaged_manifest['release_channel']=='private-candidate'
            assert packaged_policy['payloadMode']==verifier.VENDOR_ONLY_MODE
            candidate_dir=candidate_path.parent
            assert not list(candidate_dir.glob('update-*.json')),'private candidate generated a feed JSON'
            assert not (candidate_dir/'CHANGELOG.md').exists(),'private candidate copied the previous release notes'
            assert 'COMPATIBILITY.md' not in names,'private candidate packaged framework-only compatibility notes'
            assert verify(release_package)['payload']=='framework-only','candidate overwrote the official-release directory'

            original_data=(fake_root/'private/payloads/base/vendor_override/cfg.db').read_bytes()
            (fake_root/'private/payloads/base/vendor_override/cfg.db').write_bytes(b'changed')
            try:build.load_vendor_payloads(fake_root)
            except ValueError:pass
            else:raise AssertionError('changed private payload passed the pinned manifest check')
            (fake_root/'private/payloads/base/vendor_override/cfg.db').write_bytes(original_data)
        finally:
            sys.argv=original_argv
            build.subprocess=original_subprocess
            for name in ('ROOT','PRIVATE_BASE_MANIFEST_SHA256','VENDOR_PROFILE','VENDOR_FILES','android_sdk','java_tool'):
                setattr(build,name,original_build[name])
            verifier.VENDOR_HASHES=original_hashes
            verifier.VENDOR_ACCEPTED_HASHES=original_accepted
            verifier.VENDOR_PROFILE=original_profile
        print('Framework, vendor-only candidate, and historical four-file package checks passed')

if __name__=='__main__':run()
