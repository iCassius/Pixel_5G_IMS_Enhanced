"""Run supervisor transitions with finite sleeps and synthetic helpers; no Android writes."""
import json,os,pathlib,subprocess,tempfile

def run(root,bash,fixture,execute,write,sha,check):
    for name in ('success','steady backoff','failure resets backoff','unready resets backoff',
                 'SIM not ready','no target bounded','readiness resets retry window','malformed status','string status',
                 'boolean status','decimal status','exponent status',
                 'helper failure','service missing','boot timeout','collector failure','corrupt gate'):
        with tempfile.TemporaryDirectory(prefix='pixelims-supervisor-') as temp:
            work=pathlib.Path(temp);mod,env,actions,info=fixture(work)
            # The sleep shim records intervals and stops each scenario without wall-clock delay.
            script=(mod/'service.sh').read_text(encoding='utf-8').replace('/dev/enable_pixel_5g_supervisor.lock',(work/'supervisor.lock').as_posix()).replace('/data/adb/ksud',(work/'bin/ksud').as_posix())
            if name=='boot timeout':script=script.replace('[ "$waited" -ge 180 ]','[ "$waited" -ge 2 ]')
            write(mod/'service.sh',script)
            write(mod/'health.sh','#!/bin/sh\necho "health $1 $2" >> "$ACTIONS"\n[ "$COLLECTOR_FAIL" != 1 ]\n')
            write(mod/'control.sh','''#!/bin/sh
echo "control $1" >> "$ACTIONS"
if [ "$HELPER_FAIL" = 1 ]; then exit 1; fi
calls=$(cat "$TEST_MOD/control.count" 2>/dev/null); calls=$((${calls:-0}+1)); printf '%s\\n' "$calls" > "$TEST_MOD/control.count"
if [ -n "$FAIL_ON_CALL" ] && [ "$calls" = "$FAIL_ON_CALL" ]; then exit 1; fi
if [ -n "$HELPER_OUTPUT" ]; then printf '%s\\n' "$HELPER_OUTPUT"; exit 0; fi
target_count=${TARGET_COUNT:-1}
if [ -n "$READY_SEQUENCE" ]; then target_count=$(printf '%s' "$READY_SEQUENCE" | awk -F, -v n="$calls" '{print $n}'); fi
printf '{"subscriptions":[], "targetCount":%s}\\n' "$target_count"
''')
            write(work/'bin/service','#!/bin/sh\n[ "$SERVICE_MISSING" != 1 ] && echo "Service carrier_config: found"\n')
            write(work/'bin/sleep','''#!/bin/sh
echo "sleep $1" >> "$ACTIONS"
[ "$BOOT_TIMEOUT" = 1 ] && exit 0
sleep_count=$(cat "$TEST_MOD/sleep.count" 2>/dev/null); sleep_count=$((${sleep_count:-0}+1)); printf '%s\\n' "$sleep_count" > "$TEST_MOD/sleep.count"
[ "$sleep_count" = "${STOP_AFTER_SLEEP:-1}" ] && touch "$TEST_MOD/disable"
''')
            write(work/'bin/timeout','#!/bin/sh\nshift\nexec "$@"\n')
            write(work/'bin/ksud','#!/bin/sh\necho "card $*" >> "$ACTIONS"\n')
            for p in (work/'bin').iterdir():p.chmod(0o755)
            env.update(TEST_MOD=mod.as_posix(),TEST_BOOT_COMPLETED='1')
            if name=='helper failure':env['HELPER_FAIL']='1'
            if name=='steady backoff':env.update(TARGET_COUNT='1',STOP_AFTER_SLEEP='5')
            if name=='failure resets backoff':env.update(TARGET_COUNT='1',FAIL_ON_CALL='5',STOP_AFTER_SLEEP='5')
            if name=='unready resets backoff':env.update(READY_SEQUENCE='1,1,0',STOP_AFTER_SLEEP='3')
            if name in ('SIM not ready','no target bounded'):env['TARGET_COUNT']='0'
            if name=='no target bounded':env['STOP_AFTER_SLEEP']='13'
            if name=='readiness resets retry window':
                env.update(READY_SEQUENCE='0,0,1,0',STOP_AFTER_SLEEP='4')
            if name=='malformed status':env['HELPER_OUTPUT']='{"subscriptions":[]}'
            if name=='string status':env['HELPER_OUTPUT']='{"subscriptions":[],"targetCount":"0"}'
            if name=='boolean status':env['HELPER_OUTPUT']='{"subscriptions":[],"targetCount":true}'
            if name=='decimal status':env['HELPER_OUTPUT']='{"subscriptions":[],"targetCount":1.5}'
            if name=='exponent status':env['HELPER_OUTPUT']='{"subscriptions":[],"targetCount":1e3}'
            if name=='service missing':env['SERVICE_MISSING']='1'
            if name=='collector failure':env['COLLECTOR_FAIL']='1'
            if name=='boot timeout':env.update(TEST_BOOT_COMPLETED='0',BOOT_TIMEOUT='1')
            manifest=json.loads((mod/'manifest.json').read_text())
            manifest['outputs']['compatibility.sh']['sha256']=sha(mod/'compatibility.sh')
            write(mod/'manifest.json',json.dumps(manifest,indent=2))
            if name=='corrupt gate':write(mod/'compatibility.sh','invalid shell gate')
            result=execute(mod/'service.sh',env);observed=actions.read_text()
            expected={'success':'health checked framework_readback_completed',
                'steady backoff':'health checked framework_readback_completed',
                'failure resets backoff':'health failed framework_check_failed',
                'unready resets backoff':'health checked no_ready_target_subscription',
                'SIM not ready':'health checked no_ready_target_subscription',
                'no target bounded':'health checked no_ready_target_subscription','readiness resets retry window':'health checked no_ready_target_subscription',
                'malformed status':'health failed framework_check_failed','string status':'health failed framework_check_failed',
                'boolean status':'health failed framework_check_failed','decimal status':'health failed framework_check_failed',
                'exponent status':'health failed framework_check_failed',
                'helper failure':'health failed framework_check_failed',
                'service missing':'health waiting carrier_service_unavailable','boot timeout':'health stopped boot_wait_timeout',
                'collector failure':'card module config set --temp override.description','corrupt gate':'health stopped module_integrity_failed'}[name]
            check('supervisor '+name,expected in observed and not (work/'supervisor.lock').exists())
            expected_sleep={'success':'sleep 120','steady backoff':'sleep 1800',
                'failure resets backoff':'sleep 20','unready resets backoff':'sleep 10',
                'SIM not ready':'sleep 10','no target bounded':'sleep 120',
                'readiness resets retry window':'sleep 10','malformed status':'sleep 20','string status':'sleep 20',
                'boolean status':'sleep 20','decimal status':'sleep 20','exponent status':'sleep 20','helper failure':'sleep 20',
                'service missing':'sleep 10','collector failure':'sleep 120','corrupt gate':None,'boot timeout':None}[name]
            sleep_lines=[line for line in observed.splitlines() if line.startswith('sleep ')]
            if expected_sleep:check('supervisor '+name+' retry delay',sleep_lines and sleep_lines[-1]==expected_sleep)
            if name=='steady backoff':
                check('supervisor steady backoff sequence',sleep_lines==['sleep 120','sleep 300','sleep 900','sleep 1800','sleep 1800'])
            if name=='failure resets backoff':
                check('supervisor failure resets backoff sequence',sleep_lines==['sleep 120','sleep 300','sleep 900','sleep 1800','sleep 20'])
            if name=='unready resets backoff':
                check('supervisor unready resets backoff sequence',sleep_lines==['sleep 120','sleep 300','sleep 10'])
            if name=='SIM not ready':
                check('supervisor SIM not ready status saved','"targetCount":0' in (mod/'status.json').read_text())
                check('supervisor SIM not ready no write action','overrideConfig' not in observed and 'card ' not in observed)
            if name=='no target bounded':
                check('supervisor no target short polls bounded',observed.count('sleep 10')==12 and observed.count('control maintain')==13)
                check('supervisor no target no longer polls frequently',sleep_lines[-1:]==['sleep 120'])
            if name=='readiness resets retry window':
                check('supervisor readiness returns to stable interval','sleep 120' in observed)
                check('supervisor readiness restarts short window',sleep_lines[-1:]==['sleep 10'])
            if name in ('helper failure','service missing','boot timeout','corrupt gate','malformed status',
                        'string status','boolean status','decimal status','exponent status'):
                check('supervisor '+name+' no stale success','health checked' not in observed)
            if name in ('malformed status','string status','boolean status','decimal status','exponent status'):
                check('supervisor '+name+' status rejected',not (mod/'status.json').exists() and not (mod/'status.json.new').exists())
    for name in ('readback','failure'):
        with tempfile.TemporaryDirectory(prefix='pixelims-diagnose-') as temp:
            work=pathlib.Path(temp);mod,env,actions,info=fixture(work)
            write(work/'bin/timeout','#!/bin/sh\nshift\nexec "$@"\n');(work/'bin/timeout').chmod(0o755)
            write(mod/'health.sh','#!/bin/sh\necho "health $1 $2" >> "$ACTIONS"\n')
            if name=='failure':env['SU_FAIL']='1'
            result=execute(mod/'action.sh',env)
            observed=actions.read_text()
            check('manual '+name,(result.returncode==0)==(name=='readback') and '--status' in observed and 'am ' not in observed)
            check('manual '+name+' health',('health checked manual_readback' if name=='readback' else 'health failed framework_check_failed') in observed)
