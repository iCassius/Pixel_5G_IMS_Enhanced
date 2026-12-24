"""Verify package contents against explicit framework, candidate, or legacy modes."""
import argparse,hashlib,json,pathlib,zipfile
from payload import fields,named

PAYLOADS={'/vendor/firmware/carrierconfig/cfg.db':'vendor_override/cfg.db',
          '/vendor/etc/open_carrier_info.dat':'vendor_override/open_carrier_info.dat',
          '/product/etc/CarrierSettings/others.pb':'product_override/others.pb',
          '/product/etc/CarrierSettings/default.pb':'product_override/default.pb'}
VENDOR_ONLY_MODE='vendor-only-mustang'
VENDOR_PAYLOADS={
    '/vendor/firmware/carrierconfig/cfg.db':'vendor_override/cfg.db',
    '/vendor/etc/open_carrier_info.dat':'vendor_override/open_carrier_info.dat',
}
VENDOR_HASHES={
    '/vendor/firmware/carrierconfig/cfg.db':'e947d6631b7ba889f94606020ea8b53837662579ce155d2c5433e48f6d54227e',
    '/vendor/etc/open_carrier_info.dat':'53c90c629f1591255afb39a13868f8dce3cc1536f3bdd502110acd56fe802898',
}
VENDOR_STOCK_HASHES={
    '/vendor/firmware/carrierconfig/cfg.db':'081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b',
    '/vendor/etc/open_carrier_info.dat':'3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f',
}
VENDOR_ACCEPTED_HASHES={target:[VENDOR_STOCK_HASHES[target],payload_hash]
                        for target,payload_hash in VENDOR_HASHES.items()}
VENDOR_PROFILE={
    'profile':'base','target_device':'mustang','validated_build_id':'CP3A.260905.009',
    'source_verified':True,'allow_global_default':False,
    'private_manifest_sha256':'73d2e942a394476188af16a75550aa8741069cb16c2844064766b4a5793260d6',
    'source_manifest_sha256':'294a0c0ace5f8cee8e7cfa0abce7530414857bb57eef5856ad0b0a2cdf552459',
    'baseline_id':'mustang-CP3A.260905.009-pre-v2.2-snapshot',
}
LEGACY_FULL_MODE='experimental-pixel9-10'
LEGACY_FULL_MAX_VERSION_CODE=40

def validate_policy(policy):
    fallback=policy.get('fallback')
    boolean_keys={'carrier_volte_available_bool','carrier_wfc_ims_available_bool','vonr_enabled_bool','vonr_on_by_default_bool','vonr_setting_visibility_bool'}
    if not isinstance(fallback,dict) or set(fallback)!=boolean_keys|{'carrier_nr_availabilities_int_array'}:
        raise ValueError('Only the six managed framework keys may be packaged')
    if any(type(fallback[k]) is not bool or fallback[k] is not True for k in boolean_keys):
        raise ValueError('Invalid managed boolean policy')
    nr=fallback['carrier_nr_availabilities_int_array']
    if not isinstance(nr,list) or nr!=[1,2] or any(type(v) is not int for v in nr):
        raise ValueError('Invalid managed NR policy')

def _payload_names(names):
    return {name for name in names if name.rstrip('/') in ('vendor_override','product_override') or
            name.startswith(('vendor_override/','product_override/'))}

def _grouped_table(data):
    table={}
    for line in data.decode('utf-8').splitlines():
        parts=line.split(' ')
        if len(parts)!=3:raise ValueError('Invalid grouped baseline row')
        group,target,accepted=parts
        if target in table or group!=('vendor' if target.startswith('/vendor/') else 'product'):
            raise ValueError('Invalid grouped baseline')
        hashes=accepted.split(',')
        if not hashes or any(not value or len(value)!=64 or any(ch not in '0123456789abcdef' for ch in value) for value in hashes):
            raise ValueError('Invalid accepted payload hash')
        table[target]=hashes
    return table

def _verify_native_video(package):
    found=0
    for carrier in fields(package.read('product_override/others.pb')):
        if carrier.number!=2 or carrier.wire!=2 or not named(carrier.value,b'46011'):continue
        for config in fields(carrier.value):
            if config.number!=4 or config.wire!=2:continue
            for entry in fields(config.value):
                if entry.number==2 and entry.wire==2 and named(entry.value,b'carrier_vt_available_bool'):
                    if [f.value for f in fields(entry.value) if f.number==5 and f.wire==0]!=[1]:
                        raise ValueError('Native video disabled')
                    found+=1
    if found!=1:raise ValueError('Native-video check missing or ambiguous')

def verify(path,official=False):
    with zipfile.ZipFile(path) as package:
        names=package.namelist()
        if len(names)!=len(set(names)):raise ValueError('Duplicate ZIP entries')
        for name in names:
            relative=pathlib.PurePosixPath(name)
            if relative.is_absolute() or '..' in relative.parts:raise ValueError('Unsafe ZIP path')
        manifest=json.loads(package.read('manifest.json'))
        if set(names)!=(set(manifest['outputs'])|{'manifest.json'}):raise ValueError('Unregistered ZIP contents')
        for name,record in manifest['outputs'].items():
            data=package.read(name)
            if hashlib.sha256(data).hexdigest()!=record['sha256'] or len(data)!=record['size_bytes']:
                raise ValueError('Payload integrity mismatch: '+name)
        props=dict(line.split('=',1) for line in package.read('module.prop').decode().splitlines() if '=' in line)
        policy=json.loads(package.read('policy.json'));validate_policy(policy)
        if manifest['module_version']!=props['version']:raise ValueError('Version mismatch')
        if 'profile.conf' in names or 'common' in policy or 'vcrbt' in policy:raise ValueError('Legacy video policy present')
        mode=manifest.get('payload')
        framework=mode=='framework-only'
        legacy_full=mode==LEGACY_FULL_MODE
        vendor_only=mode==VENDOR_ONLY_MODE
        if not (framework or legacy_full or vendor_only):raise ValueError('Unknown package payload mode')
        version_code=int(props['versionCode'])
        payload_names=_payload_names(names)
        native_video=False
        if official:
            if path.name!='Pixel_5G_IMS_Enhanced-'+props['version']+'.zip':raise ValueError('Invalid official package name')
            if not props['updateJson'].endswith('/updates/update-framework.json'):raise ValueError('Wrong official update feed')
            if vendor_only or manifest.get('release_channel')=='private-candidate':
                raise ValueError('Private vendor-only candidate cannot be verified as an official release')
        if policy.get('compatibilityMode')!='pixel9_10_experimental':raise ValueError('Wrong install compatibility mode')
        if framework:
            if 'early-modem.sh' in names:raise ValueError('Framework-only package must not contain early-modem.sh')
            if policy.get('payloadMode') not in (None,'framework-only'):
                raise ValueError('Framework manifest and policy modes differ')
            if policy.get('full_files')!={}:raise ValueError('Framework-only package must not define full-file payloads')
            if 'full-files.tsv' not in names or package.read('full-files.tsv')!=b'':
                raise ValueError('Framework-only file baseline must be empty')
            if payload_names:raise ValueError('Unexpected proprietary payload in framework package')
            if 'payload_profile' in manifest:raise ValueError('Framework package has a specialist payload profile')
        elif vendor_only:
            if 'early-modem.sh' not in names:raise ValueError('Vendor-only package must contain early-modem.sh')
            if policy.get('payloadMode')!=VENDOR_ONLY_MODE:raise ValueError('Vendor-only manifest and policy modes differ')
            if manifest.get('release_channel')!='private-candidate':raise ValueError('Vendor-only package is not marked as a private candidate')
            if manifest.get('payload_profile')!=VENDOR_PROFILE:raise ValueError('Unrecognized mustang firmware payload profile')
            if payload_names!=set(VENDOR_PAYLOADS.values()):raise ValueError('Vendor-only package must contain exactly the two vendor payload files')
            if set(policy.get('full_files',{}))!=set(VENDOR_PAYLOADS):
                raise ValueError('Vendor-only policy must name exactly the two vendor targets')
            for target,name in VENDOR_PAYLOADS.items():
                if policy['full_files'][target]!=VENDOR_ACCEPTED_HASHES[target]:
                    raise ValueError('Vendor-only policy must contain exactly the registered stock and payload hashes')
                if hashlib.sha256(package.read(name)).hexdigest()!=VENDOR_HASHES[target]:
                    raise ValueError('Vendor-only payload hash mismatch: '+name)
            table=_grouped_table(package.read('full-files.tsv'))
            if table!=policy['full_files']:raise ValueError('Shell/Java baseline mismatch')
            if any(not target.startswith('/vendor/') for target in table):
                raise ValueError('Vendor-only table contains a product target')
        else:
            if version_code>LEGACY_FULL_MAX_VERSION_CODE:
                raise ValueError('Four-file payload mode is reserved for historical packages')
            if policy.get('payloadMode') not in (None,LEGACY_FULL_MODE):
                raise ValueError('Legacy full manifest and policy modes differ')
            if payload_names!=set(PAYLOADS.values()):raise ValueError('Historical full package must contain exactly four payload files')
            if set(policy.get('full_files',{}))!=set(PAYLOADS):raise ValueError('Incomplete file baseline')
            table=_grouped_table(package.read('full-files.tsv'))
            if table!=policy['full_files']:raise ValueError('Shell/Java baseline mismatch')
            for target,name in PAYLOADS.items():
                if hashlib.sha256(package.read(name)).hexdigest() not in table[target]:
                    raise ValueError('Missing generated payload baseline')
            _verify_native_video(package);native_video=True
        return {'version':props['version'],'versionCode':version_code,'payload':mode,
                'payloadFiles':len(payload_names),'payloadTargets':sorted(VENDOR_PAYLOADS if vendor_only else PAYLOADS if legacy_full else ()),
                'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'nativeVideoChecked':native_video}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=pathlib.Path);parser.add_argument('--official',action='store_true')
    args=parser.parse_args();print(json.dumps(verify(args.archive,args.official),ensure_ascii=False))
