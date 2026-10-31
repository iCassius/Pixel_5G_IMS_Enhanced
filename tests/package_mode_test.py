"""Exercise framework-only builds and historical package verification without Android tools."""
import contextlib,hashlib,io,json,pathlib,shutil,subprocess,sys,tempfile,types,zipfile

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tools'))
from payload import message,varint
from verify_package import verify

PAYLOADS={
    '/vendor/firmware/carrierconfig/cfg.db':'vendor_override/cfg.db',
    '/vendor/etc/open_carrier_info.dat':'vendor_override/open_carrier_info.dat',
    '/product/etc/CarrierSettings/others.pb':'product_override/others.pb',
    '/product/etc/CarrierSettings/default.pb':'product_override/default.pb',
}
BOOLEAN_KEYS=('carrier_volte_available_bool','carrier_wfc_ims_available_bool','vonr_enabled_bool',
              'vonr_on_by_default_bool','vonr_setting_visibility_bool')

def make_archive(path,version,version_code,mode='framework-only',*,full_files=None,table=None,extra=None):
    fallback={key:True for key in BOOLEAN_KEYS}
    fallback['carrier_nr_availabilities_int_array']=[1,2]
    policy={'schema':1,'fallback':fallback,'compatibilityMode':'pixel9_10_experimental','full_files':full_files or {}}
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
            content=others if name.endswith('others.pb') else ('synthetic '+name).encode()
            files[name]=content
        policy['full_files']={target:[hashlib.sha256(files[name]).hexdigest()] for target,name in PAYLOADS.items()}
        files['policy.json']=json.dumps(policy,separators=(',',':')).encode()
        if table is None:
            files['full-files.tsv']=''.join(
                ('vendor' if target.startswith('/vendor/') else 'product')+' '+target+' '+','.join(policy['full_files'][target])+'\n'
                for target in PAYLOADS).encode()
    if extra:
        files.update(extra)
    manifest={'module_version':version,'payload':mode,'outputs':{
        name:{'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data)} for name,data in files.items()}}
    files['manifest.json']=json.dumps(manifest,separators=(',',':')).encode()
    path.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in files.items():archive.writestr(name,data)
    return path

def rejects(path,**kwargs):
    try:verify(path,**kwargs)
    except (ValueError,KeyError):return True
    return False

def run():
    with tempfile.TemporaryDirectory(prefix='pixelims-package-mode-') as temp:
        work=pathlib.Path(temp)
        official=make_archive(work/'Pixel_5G_IMS_Enhanced-v2.6.7-dev2.zip','v2.6.7-dev2',41)
        result=verify(official,official=True)
        assert result['payload']=='framework-only' and not result['nativeVideoChecked']

        bad_full_map=make_archive(work/'bad-full-map.zip','v2.6.7-dev2',41,full_files={
            '/vendor/firmware/carrierconfig/cfg.db':['0'*64]})
        assert rejects(bad_full_map),'non-empty policy full_files was accepted'

        bad_table=make_archive(work/'bad-table.zip','v2.6.7-dev2',41,table=b'vendor legacy\n')
        assert rejects(bad_table),'non-empty framework-only file table was accepted'

        bad_payload=make_archive(work/'bad-payload.zip','v2.6.7-dev2',41,extra={'vendor_override/cfg.db':b'private'})
        assert rejects(bad_payload),'framework package with vendor payload entry was accepted'

        candidate_full=make_archive(work/'candidate-full.zip','v2.6.7-dev2',41,'experimental-pixel9-10')
        assert rejects(candidate_full),'new candidate with full payload mode was accepted'

        historical=make_archive(work/'Pixel_5G_IMS_Enhanced-v2.6.7-dev1.zip','v2.6.7-dev1',40,
                                'experimental-pixel9-10')
        historical_result=verify(historical,official=True)
        assert historical_result['payload']=='experimental-pixel9-10' and historical_result['nativeVideoChecked']
        for version in ('v2.6.6','v2.6.7-dev1'):
            archived=ROOT/'dist/release'/version/('Pixel_5G_IMS_Enhanced-'+version+'.zip')
            if archived.exists():
                archived_result=verify(archived,official=True)
                assert archived_result['payload']=='experimental-pixel9-10' and archived_result['nativeVideoChecked']

        import build
        source_root=ROOT
        fake_root=work/'build-root'
        shutil.copytree(ROOT/'module',fake_root/'module')
        shutil.copytree(ROOT/'docs',fake_root/'docs')
        (fake_root/'src').mkdir(parents=True)
        (fake_root/'src'/'Placeholder.java').write_text('class Placeholder {}\n',encoding='utf-8')
        build.ROOT=fake_root
        build.android_sdk=lambda:work/'android-sdk'
        build.java_tool=lambda name:name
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
            dev_package=fake_root/'dist/development/v2.6.7-dev2/Pixel_5G_IMS_Enhanced-v2.6.7-dev2.zip'
            release_package=fake_root/'dist/release/v2.6.7-dev2/Pixel_5G_IMS_Enhanced-v2.6.7-dev2.zip'
            assert verify(dev_package)['payload']=='framework-only'
            assert verify(release_package,official=True)['payload']=='framework-only'
            with zipfile.ZipFile(release_package) as archive:
                packaged_policy=json.loads(archive.read('policy.json'))
                assert packaged_policy['description'].startswith('Six managed framework CarrierConfig keys only')

            sys.argv=['build.py','--with-private-payload']
            try:
                with contextlib.redirect_stderr(io.StringIO()):build.main()
            except SystemExit as error:
                assert error.code==2
            else:raise AssertionError('private-payload build flag was accepted')
            assert not (fake_root/'dist/private').exists()
        finally:
            sys.argv=original_argv
            build.ROOT=source_root
        print('Framework-only build and historical package compatibility checks passed')

if __name__=='__main__':run()
