$ErrorActionPreference = 'Stop'
$service = Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'"
if ($service.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) { throw 'Service is not LocalSystem' }
if ($service.State -ne 'Stopped') { throw 'Keep JobmitraV12 stopped for this diagnostic; no service was changed' }
$p = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\JobmitraV12\Parameters'
$repo = $p.AppDirectory
$python = $p.Application
$envFile = Join-Path $repo '.env'
$m = [regex]::Match([string]$p.AppParameters, '--env-file(?:\s+|=)(?:"([^"]+)"|([^\s]+))')
if ($m.Success) {
    $selected = if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value }
    $envFile = if ([IO.Path]::IsPathRooted($selected)) { $selected } else { Join-Path $repo $selected }
}
foreach ($name in @('AppEnvironment','AppEnvironmentExtra')) {
    foreach ($line in @($p.$name) -split "`0") {
        if ($line -match '^JOBMITRA_') { throw 'NSSM ENV overrides exist: stop and report this message without their values' }
    }
}
if (@([Environment]::GetEnvironmentVariables('Machine').Keys | Where-Object { $_ -like 'JOBMITRA_*' }).Count) {
    throw 'Machine ENV overrides exist: stop and report this message without their values'
}
$report = Join-Path $env:TEMP ('jobmitra-gmail-check-' + [guid]::NewGuid().ToString('N') + '.json')
$code = @'
import sys,os,json,importlib.util
from pathlib import Path
repo,env_file,output=sys.argv[1:]
r={'status':'FAIL','stage':'imports/configuration','checks':[]}
try:
    sys.path.insert(0,str(Path(repo)/'src'))
    from dotenv import load_dotenv
    for key in list(os.environ):
        if key.upper().startswith('JOBMITRA_'):del os.environ[key]
    if not Path(env_file).is_file():raise FileNotFoundError(2,'Service ENV missing')
    load_dotenv(env_file,override=True)
    from jobmitra.core.config import get_settings
    from jobmitra.modules.email_studio import gmail_windows as w
    from jobmitra.modules.ats_v2 import storage_diagnostics as d
    spec=importlib.util.spec_from_file_location('existing_enrollment',Path(repo)/'scripts/protect_windows_gmail.py')
    helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    def check(label,fn):
        r['stage']=label
        context=d.CURRENT.set({'failure':None,'native_failure':None})
        try:
            value=fn();r['checks'].append(label+': PASS');return value
        except Exception as error:
            d.capture(label,error)
            r['failure']=d.CURRENT.get()['failure']
            current=error;seen=set()
            while current is not None and id(current) not in seen:
                seen.add(id(current))
                code=getattr(current,'winerror',None) or getattr(current,'errno',None)
                if code:r['error_code']=code;break
                current=current.__cause__ or current.__context__
            raise
        finally:d.CURRENT.reset(context)
    s=check('effective service settings',get_settings)
    check('Windows Office Gmail policy',lambda:helper.gmail.validate_configuration(s.model_copy(update={'gmail_enabled':True})))
    client,token=check('configured Windows paths',lambda:w.paths(s))
    r['paths']={'credentials':str(client),'token':str(token)}
    r['storage_mode']=w.storage_mode(s)
    v=check('LocalSystem identity/native APIs',lambda:w.Vault(storage=r['storage_mode']))
    r['process_sid']=v.api.actor
    def directory():
        with v.store.root(client.parent):pass
    check('directory NTFS/owner/protected ACL/reparse checks',directory)
    r['dpapi_envelope']={}
    for label,path in (('client',client),('token',token)):
        blob=check(label+' file access/ACL/link checks',lambda:v.bytes(path))
        envelope=check(label+' JSON parsing',lambda:json.loads(blob))
        r['dpapi_envelope'][label]=isinstance(envelope,dict) and envelope.get('format')==w.FORMAT
        check(label+' configured storage decoding',lambda:v.read(path))
    check('existing enrollment helper/OAuth pair (no refresh)',lambda:helper.run(s))
    def lock():
        with w.token_lock(s):pass
    check('native token lock access/acquisition',lock)
    r['status']='PASS'
except Exception as error:
    r['exception_type']=type(error).__name__
finally:
    with open(output,'x',encoding='utf-8') as f:json.dump(r,f)
'@
$encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($code))
$arguments = '-B -X utf8 -c "import base64;exec(base64.b64decode(''' + $encoded + '''))" "' + $repo + '" "' + $envFile + '" "' + $report + '"'
$task = 'Jobmitra-Gmail-Check-' + [guid]::NewGuid().ToString('N')
$action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $repo -Argument $arguments
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromSeconds(60))
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings | Out-Null
try {
    Start-ScheduledTask -TaskName $task
    $deadline = (Get-Date).AddSeconds(65)
    do {
        Start-Sleep -Seconds 1
        if ((Get-Date) -gt $deadline) { throw 'Diagnostic timed out; no fix attempted' }
        $state = (Get-ScheduledTask -TaskName $task).State
        $info = Get-ScheduledTaskInfo -TaskName $task
    } until ($state -notin @('Running','Queued') -and $info.LastRunTime.Year -gt 2000 -and $info.LastTaskResult -ne 267011)
    if (-not (Test-Path -LiteralPath $report)) { throw 'No report: task launch/interpreter access failed; no fix attempted' }
    Get-Content -LiteralPath $report -Raw
    "Report: $report"
} finally {
    Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
}
