"""Build public framework packages and isolated mustang vendor-only candidates."""
import argparse, hashlib, json, os, pathlib, re, shutil, subprocess, tempfile, zipfile
from runtime import android_sdk, java_tool
ROOT=pathlib.Path(__file__).resolve().parent
VENDOR_ONLY_MODE='vendor-only-mustang'
PRIVATE_BASE_MANIFEST_SHA256='73d2e942a394476188af16a75550aa8741069cb16c2844064766b4a5793260d6'
VENDOR_PROFILE={
    'profile':'base','target_device':'mustang','validated_build_id':'CP3A.260905.009',
    'source_verified':True,'allow_global_default':False,
    'private_manifest_sha256':PRIVATE_BASE_MANIFEST_SHA256,
    'source_manifest_sha256':'294a0c0ace5f8cee8e7cfa0abce7530414857bb57eef5856ad0b0a2cdf552459',
    'baseline_id':'mustang-CP3A.260905.009-pre-v2.2-snapshot',
}
VENDOR_FILES={
    'vendor_override/cfg.db':('/vendor/firmware/carrierconfig/cfg.db',
        'e947d6631b7ba889f94606020ea8b53837662579ce155d2c5433e48f6d54227e',1458176),
    'vendor_override/open_carrier_info.dat':('/vendor/etc/open_carrier_info.dat',
        '53c90c629f1591255afb39a13868f8dce3cc1536f3bdd502110acd56fe802898',1003),
}
VENDOR_STOCK_HASHES={
    '/vendor/firmware/carrierconfig/cfg.db':'081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b',
    '/vendor/etc/open_carrier_info.dat':'3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f',
}
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,text):path.write_text(text,encoding='utf-8',newline='\n')
def load_vendor_payloads(root):
    """Return the two reviewed vendor files only after pinning their local source manifest."""
    private=root/'private/payloads/base'
    manifest_path=private/'manifest.json'
    if not manifest_path.is_file() or manifest_path.is_symlink() or sha(manifest_path)!=PRIVATE_BASE_MANIFEST_SHA256:
        raise ValueError('Private mustang source manifest is missing or has changed')
    source=json.loads(manifest_path.read_text(encoding='utf-8'))
    for key,value in {'profile':'base','target_device':'mustang','validated_build_id':'CP3A.260905.009',
                      'source_verified':True,'allow_global_default':False,
                      'source_manifest_sha256':VENDOR_PROFILE['source_manifest_sha256'],
                      'baseline_id':VENDOR_PROFILE['baseline_id']}.items():
        if source.get(key)!=value:raise ValueError('Private mustang source profile mismatch: '+key)
    outputs=source.get('outputs')
    if not isinstance(outputs,dict):raise ValueError('Private mustang source manifest has no output table')
    result={}
    for relative,(_,expected_hash,expected_size) in VENDOR_FILES.items():
        record=outputs.get(relative)
        path=private/relative
        if not isinstance(record,dict) or record.get('sha256')!=expected_hash or record.get('size_bytes')!=expected_size:
            raise ValueError('Private mustang source output record mismatch: '+relative)
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=expected_size or sha(path)!=expected_hash:
            raise ValueError('Private mustang source output failed integrity check: '+relative)
        result[relative]=path
    return result
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--with-private-payload',action='store_true')
    parser.add_argument('--with-vendor-payload',action='store_true')
    parser.add_argument('--official-release',action='store_true')
    parser.add_argument('--update-repository',default='iCassius/Pixel_5G_IMS_Enhanced')
    args=parser.parse_args()
    if args.with_private_payload:
        parser.error('The legacy --with-private-payload option is disabled; use --with-vendor-payload for the isolated candidate')
    if args.with_vendor_payload and args.official_release:
        parser.error('Vendor-only mustang builds are private candidates and cannot use the official-release directory')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',args.update_repository):
        parser.error('Expected GitHub owner/repository')
    try:
        vendor_sources=load_vendor_payloads(ROOT) if args.with_vendor_payload else {}
    except ValueError as invalid_payload:
        parser.error(str(invalid_payload))
    props=dict(line.split('=',1) for line in (ROOT/'module/module.prop').read_text(encoding='utf-8').splitlines() if '=' in line)
    version=props['version'];version_code=int(props['versionCode'])
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?',version) or version_code<=0:
        parser.error('Invalid module version/versionCode')
    label='framework'
    package_mode=VENDOR_ONLY_MODE if args.with_vendor_payload else 'framework-only'
    sdk=android_sdk()
    jar=sdk/'platforms/android-36.1/android.jar'
    d8=sdk/'build-tools/35.0.0'/('d8.bat' if os.name=='nt' else 'd8')
    with tempfile.TemporaryDirectory(prefix='pixelims-build-') as temp:
        work=pathlib.Path(temp);mod=work/'module';shutil.copytree(ROOT/'module',mod)
        props['updateJson']='https://raw.githubusercontent.com/'+args.update_repository+'/updates/update-'+label+'.json'
        if args.with_vendor_payload:
            props['description']='六项 IMS/VoNR/NR 框架参数；仅已核验 mustang 固件加载两项 vendor 文件。'
            for relative,source in vendor_sources.items():
                destination=mod/relative;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination)
        else:
            props['description']='仅更新六项 IMS/VoNR/NR 框架参数；不附带厂商运营商文件。'
            early_modem=mod/'early-modem.sh'
            if early_modem.exists():early_modem.unlink()
        write(mod/'module.prop',''.join(key+'='+value+'\n' for key,value in props.items()))
        write(mod/'update-repository',args.update_repository+'\n')
        classes=work/'classes';classes.mkdir()
        subprocess.run([java_tool('javac'),'-encoding','UTF-8','-source','8','-target','8','-cp',str(jar),'-d',str(classes),*[str(p) for p in sorted((ROOT/'src').glob('*.java'))]],check=True)
        subprocess.run([str(d8),'--min-api','31','--lib',str(jar),'--output',str(classes),*[str(p) for p in classes.glob('*.class')]],check=True)
        shutil.copy2(classes/'classes.dex',mod/'override.dex')
        policy=json.loads((mod/'policy.json').read_text(encoding='utf-8'))
        if args.with_vendor_payload:
            policy['description']='Six managed framework CarrierConfig keys; two vendor files are restricted to the reviewed mustang firmware profile.'
            policy['payloadMode']=VENDOR_ONLY_MODE
            policy['full_files']={target:[VENDOR_STOCK_HASHES[target],expected_hash]
                                  for _,(target,expected_hash,_) in VENDOR_FILES.items()}
        else:
            policy['description']='Six managed framework CarrierConfig keys only; no modem or carrier settings files are bundled.'
            policy['payloadMode']='framework-only'
            policy['full_files']={}
        write(mod/'policy.json',json.dumps(policy,ensure_ascii=False,indent=2)+'\n')
        write(mod/'full-files.tsv',''.join(('vendor' if path.startswith('/vendor/') else 'product')+' '+path+' '+','.join(hashes)+'\n' for path,hashes in policy['full_files'].items()))
        if not args.with_vendor_payload:
            shutil.copy2(ROOT/'docs/COMPATIBILITY.md',mod/'COMPATIBILITY.md')
        manifest={'module_version':version,'maintainer':'iCassius','original_author':'Sun_Dream',
            'payload':package_mode,'outputs':{}}
        if args.with_vendor_payload:
            manifest['release_channel']='private-candidate'
            manifest['payload_profile']=VENDOR_PROFILE
        for path in sorted(mod.rglob('*')):
            if path.is_file():manifest['outputs'][path.relative_to(mod).as_posix()]={'sha256':sha(path),'size_bytes':path.stat().st_size}
        write(mod/'manifest.json',json.dumps(manifest,indent=2)+'\n')
        if args.with_vendor_payload:
            out=ROOT/'dist'/'candidates'/VENDOR_ONLY_MODE/version
        else:
            out=ROOT/'dist'/('release' if args.official_release else 'development')/version
        out.mkdir(parents=True,exist_ok=True)
        archive=out/(props['name']+'-'+version+'.zip')
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as result:
            for path in sorted(mod.rglob('*')):
                if path.is_file():
                    entry=zipfile.ZipInfo(path.relative_to(mod).as_posix(),date_time=(2020,1,1,0,0,0))
                    entry.compress_type=zipfile.ZIP_DEFLATED;entry.create_system=3
                    entry.external_attr=(0o100755 if path.suffix=='.sh' else 0o100644)<<16
                    result.writestr(entry,path.read_bytes())
        write(out/(archive.name+'.sha256'),sha(archive)+'  '+archive.name+'\n')
        if not args.with_vendor_payload:
            release='https://github.com/'+args.update_repository+'/releases/download/'+version+'/'
            update={'version':version,'versionCode':version_code,'zipUrl':release+archive.name,'changelog':'https://raw.githubusercontent.com/'+args.update_repository+'/updates/release-notes.md'}
            write(out/('update-'+label+'.json'),json.dumps(update,ensure_ascii=False,indent=2)+'\n')
        if not args.with_vendor_payload:
            shutil.copy2(ROOT/'docs/RELEASE_NOTES.md',out/'CHANGELOG.md')
        print(archive)
if __name__=='__main__':main()
