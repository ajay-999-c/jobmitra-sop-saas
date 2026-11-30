#Requires -Version 5.1
<#
Run in elevated Windows PowerShell 5.1. No Gmail messages or PostgreSQL writes.
Original plaintext sources are preserved. Enrollment never replaces DPAPI outputs;
normal OAuth refresh may atomically update the managed encrypted runtime token.
On failure: Gmail disabled where safely possible, JobmitraV12 stopped, no rollback
of credentials. Safe retry validates/reuses complete or partial encrypted outputs.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas',
    [string]$ServiceName = 'JobmitraV12',
    [string]$SourceClient = 'D:\JobmitraData\secrets\gmail\gmail_credentials.json',
    [string]$SourceToken = 'D:\JobmitraData\secrets\gmail\gmail_token.json',
    [string]$ServiceOrigin = 'http://192.168.1.51:8002'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
$script:stage = 'administrator preflight'
$script:envPath = $null
$script:python = $null
$script:work = $null
$script:pins = New-Object 'System.Collections.Generic.List[System.IDisposable]'
$script:mutex = $null
$script:ownsMutex = $false
$script:activeTask = $null
$script:manageService = $false
$script:beforeHashes = @{}
$script:sourcePaths = @()
$script:safeReason = $null
$systemSid = 'S-1-5-18'
$adminSid = 'S-1-5-32-544'
$root = 'D:\JobmitraData\secrets\gmail'
$clientDest = Join-Path $root 'gmail_credentials.dpapi.json'
$tokenDest = Join-Path $root 'gmail_token.dpapi.json'

function Require([bool]$condition, [string]$message) {
    if (-not $condition) { $script:safeReason=$message; throw $message }
}
function Stop-OfficeService {
    $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($null -ne $service) {
        if ($service.Status -ne 'Stopped') { Stop-Service -Name $ServiceName -ErrorAction Stop }
        (Get-Service $ServiceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(45))
    }
}
function Invoke-PrivateProcess([string]$program, [string]$arguments, [string]$inputText = '') {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $program; $info.Arguments = $arguments
    $info.WorkingDirectory = $ProjectRoot; $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    $info.RedirectStandardInput = $true; $info.CreateNoWindow = $true
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $info
    try {
        [void]$process.Start()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if ($inputText) {
            $inputBytes=[Text.Encoding]::UTF8.GetBytes($inputText)
            $process.StandardInput.BaseStream.Write($inputBytes,0,$inputBytes.Length)
            $process.StandardInput.BaseStream.Flush()
        }
        $process.StandardInput.Close()
        if (-not $process.WaitForExit(180000)) { $process.Kill(); throw 'Child process timed out' }
        # Never display raw package-manager/Python errors or private ENV content.
        return @{Code=$process.ExitCode; Output=$stdout.Result; Error=$stderr.Result}
    } finally { $process.Dispose() }
}
function Invoke-Python([string]$code, [string]$inputText = '') {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($code))
    Invoke-PrivateProcess $script:python ('-B -X utf8 -c "import base64;exec(base64.b64decode(''' + $encoded + '''))"') $inputText
}
function New-PrivateAcl([bool]$directory) {
    $acl = if ($directory) {
        New-Object System.Security.AccessControl.DirectorySecurity
    } else { New-Object System.Security.AccessControl.FileSecurity }
    $acl.SetAccessRuleProtection($true, $false)
    $inherit = if ($directory) {
        [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    } else { [Security.AccessControl.InheritanceFlags]::None }
    foreach ($sid in @($systemSid,$adminSid)) {
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.SecurityIdentifier]::new($sid),
            [Security.AccessControl.FileSystemRights]::FullControl, $inherit,
            [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        [void]$acl.AddAccessRule($rule)
    }
    return $acl
}
function Assert-PrivateAcl([string]$path) {
    $acl = Get-Acl -LiteralPath $path
    Require $acl.AreAccessRulesProtected 'Private ACL must be protected'
    Require ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -eq $systemSid) 'SYSTEM ownership required'
    $rules = @($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    Require ($rules.Count -eq 2) 'Unexpected access rules; stop'
    foreach ($sid in @($systemSid,$adminSid)) {
        $principalRules = @($rules | Where-Object { $_.IdentityReference.Value -eq $sid })
        Require ($principalRules.Count -eq 1) 'Expected private principal missing'
        Require ($principalRules[0].AccessControlType -eq 'Allow' -and -not $principalRules[0].IsInherited -and
            $principalRules[0].FileSystemRights -eq [Security.AccessControl.FileSystemRights]::FullControl) 'Unexpected private access rule'
    }
}
function Set-PrivateAcl([string]$path) {
    # Paths are pinned against rename/reparse races before calling this function.
    $owner = Invoke-PrivateProcess (Join-Path $env:SystemRoot 'System32\icacls.exe') ('"' + $path + '" /setowner *S-1-5-18')
    Require ($owner.Code -eq 0) 'Could not set SYSTEM ownership'
    Set-Acl -LiteralPath $path -AclObject (New-PrivateAcl (Get-Item -LiteralPath $path -Force).PSIsContainer)
    Assert-PrivateAcl $path
}
function Convert-GmailEnv([string]$text, [hashtable]$values) {
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    foreach ($key in $values.Keys) {
        $pattern = '(?m)^[ \t]*(?:export[ \t]+)?' + [regex]::Escape($key) + '[ \t]*=[^\r\n]*'
        $found = [regex]::Matches($text, $pattern)
        Require ($found.Count -le 1) 'Duplicate managed Gmail ENV keys; reconcile privately'
        $replacement = $key + '=' + $values[$key]
        if ($found.Count -eq 1) {
            $text = $text.Substring(0,$found[0].Index) + $replacement + $text.Substring($found[0].Index+$found[0].Length)
        } else {
            if ($text.Length -gt 0 -and -not $text.EndsWith("`n")) { $text += $newline }
            $text += $replacement + $newline
        }
    }
    return $text
}
function Set-GmailEnv([hashtable]$values) {
    $bytes = [IO.File]::ReadAllBytes($script:envPath)
    Require (-not ($bytes -contains 0)) 'Private ENV must be UTF-8, not UTF-16/binary'
    $bom = $bytes.Length -ge 3 -and $bytes[0] -eq 239 -and $bytes[1] -eq 187 -and $bytes[2] -eq 191
    $utf8 = New-Object Text.UTF8Encoding($false,$true)
    $oldText = $utf8.GetString($bytes)
    if ($bom) { $oldText = $oldText.Substring(1) }
    $newText = Convert-GmailEnv $oldText $values
    $payload = @{before=$oldText; after=$newText; managed=@($values.Keys)} | ConvertTo-Json -Depth 5 -Compress
    $verify = Invoke-Python @'
import io,json,sys
from dotenv import dotenv_values
v=json.load(sys.stdin)
a=dotenv_values(stream=io.StringIO(v['before'])); b=dotenv_values(stream=io.StringIO(v['after']))
managed=set(v['managed'])
if {k:x for k,x in a.items() if k not in managed} != {k:x for k,x in b.items() if k not in managed}: raise SystemExit(1)
print('UNCHANGED_NON_GMAIL_CONFIG')
'@ $payload
    Require ($verify.Code -eq 0 -and $verify.Output.Trim() -eq 'UNCHANGED_NON_GMAIL_CONFIG') 'ENV verification failed; original file retained'
    $temp = Join-Path ([IO.Path]::GetDirectoryName($script:envPath)) ('.gmail-env-' + [guid]::NewGuid().ToString('N') + '.tmp')
    $stream = $null; $created = $false
    try {
        # .NET Framework overload creates a private ACL before writing any secret.
        $stream = [IO.FileStream]::new($temp,[IO.FileMode]::CreateNew,
            [Security.AccessControl.FileSystemRights]::Write,[IO.FileShare]::None,4096,
            [IO.FileOptions]::WriteThrough,(New-PrivateAcl $false))
        $created = $true
        Set-PrivateAcl $temp
        $out = $utf8.GetBytes($newText)
        if ($bom) { $out = [byte[]](@(239,187,191) + $out) }
        $stream.Write($out,0,$out.Length); $stream.Flush($true)
        $stream.Dispose(); $stream = $null
        Require ([Convert]::ToBase64String([IO.File]::ReadAllBytes($script:envPath)) -eq [Convert]::ToBase64String($bytes)) 'ENV changed concurrently; no replacement performed'
        # PowerShell converts ordinary $null to "" for a .NET string argument.
        [IO.File]::Replace($temp,$script:envPath,[System.Management.Automation.Language.NullString]::Value)
    } finally {
        if ($null -ne $stream) { $stream.Dispose() }
        if ($created -and [IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}
function Assert-SourcesUnchanged {
    foreach ($path in $script:sourcePaths) {
        Require ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $script:beforeHashes[$path]) 'Source credential contents changed; keep service stopped'
    }
}
function Add-PathPins([string]$path, [bool]$file = $false) {
    $full = [IO.Path]::GetFullPath($path)
    $directory = if ($file) { [IO.Path]::GetDirectoryName($full) } else { $full }
    $list = New-Object 'System.Collections.Generic.List[string]'
    while ($directory) {
        $list.Insert(0,$directory)
        $parent = [IO.Directory]::GetParent($directory)
        $directory = if ($null -eq $parent) { $null } else { $parent.FullName }
    }
    foreach ($entry in $list) { $script:pins.Add([JobmitraGmailSetup.Pin]::new($entry,$true)) }
    if ($file) { $script:pins.Add([JobmitraGmailSetup.Pin]::new($full,$false)) }
}

# Metadata only travels in task arguments; secret JSON is read only by LocalSystem.
$script:bootstrap = @'
import base64,importlib,importlib.util,json,os,sys,uuid,winreg
from pathlib import Path
p=json.loads(base64.b64decode(sys.argv[1])); stage='environment'; recovery=None

def require(condition):
    if not condition: raise RuntimeError('Mandatory setup validation failed')

def report(value,code):
    with open(p['result'],'x',encoding='utf-8') as f: json.dump(value,f)
    raise SystemExit(code)

def service_environment():
    # Reproduce JOBMITRA_ precedence without the Administrator's shell environment.
    def entries(lines):
        if isinstance(lines,str):lines=lines.split('\0')
        return dict(line.split('=',1) for line in (lines or []) if '=' in line and not line.startswith('='))
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment') as k:
        machine={}
        for i in range(winreg.QueryInfoKey(k)[1]):
            name,value,_=winreg.EnumValue(k,i)
            if name.upper().startswith('JOBMITRA_'): machine[name]=str(value)
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Services'+'\\'+p['service']+r'\Parameters') as k:
        def query(name):
            try:return winreg.QueryValueEx(k,name)[0]
            except FileNotFoundError:return []
        block,extra=query('AppEnvironment'),query('AppEnvironmentExtra')
    environment=entries(block) if block else machine
    environment.update(entries(extra))
    for key in list(os.environ):
        if key.upper().startswith('JOBMITRA_'): del os.environ[key]
    for key,value in environment.items():
        if key.upper().startswith('JOBMITRA_'): os.environ[key]=value
    from dotenv import load_dotenv
    load_dotenv(p['env_file'],override=False)

try:
    service_environment()
    sys.path.insert(0,str(Path(p['repo'])/'src'))
    for name in ('googleapiclient.discovery','google.auth','google_auth_httplib2','httplib2'): importlib.import_module(name)
    from jobmitra.core.config import get_settings
    from jobmitra.core.office_lan import OfficePolicy
    from jobmitra.modules.email_studio import gmail_service as gmail,gmail_windows as gw
    spec=importlib.util.spec_from_file_location('gmail_setup_existing_helper',Path(p['repo'])/'scripts/protect_windows_gmail.py')
    helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    s=get_settings()
    stage='effective Gmail settings'
    require(not s.gmail_enabled)
    require((s.gmail_deployment,s.gmail_mode,s.gmail_sender)==('windows_office','live','jobmitra@gmail.com'))
    require(str(s.gmail_credentials_file).replace('\\','/').lower()==p['client'].replace('\\','/').lower())
    require(str(s.gmail_token_file).replace('\\','/').lower()==p['token'].replace('\\','/').lower())
    stage='effective office database and access policy'
    require((s.v12_backend,s.db_host,s.db_port,s.db_name,s.db_user,s.v12_postgres_schema)==('postgresql','192.168.1.51',5432,'jobmitra_dev','jobmitra_app','jobmitra_v12_dev_20261123_integration'))
    require(OfficePolicy.from_settings(s).enabled and not s.unified_v12_local_direct_editing)
    gmail.validate_configuration(s.model_copy(update={'gmail_enabled':True}))
    stage='LocalSystem and native Windows APIs'
    vault=gw.Vault(); require(vault.api.actor==gw.SYSTEM)
    stage='source validation'
    client_value=json.loads(vault.bytes(p['source_client'])); token_value=json.loads(vault.bytes(p['source_token']))
    gmail.validate_oauth_pair(client_value.get('installed',{}),token_value)
    stage='non-overwriting enrollment'
    client_exists=Path(p['client']).exists(); token_exists=Path(p['token']).exists()
    if not client_exists and not token_exists:
        helper.run(s,client_source=p['source_client'],token_source=p['source_token'])
    else:
        # Reuse trusted existing output. Complete only a missing file after a crash.
        if client_exists:
            require(vault.read(p['client'])==client_value)
        if token_exists:
            gmail.validate_oauth_pair(client_value['installed'],vault.read(p['token']))
        if not client_exists:vault.publish(p['client'],client_value)
        if not token_exists:vault.publish(p['token'],token_value)
        helper.run(s)
    stage='encrypted persistence probe'
    probe=Path(p['client']).parent/('gmail-setup-probe-'+uuid.uuid4().hex+'.json')
    vault.publish(probe,{'probe':1})
    try:
        vault.persist(probe,{'probe':2})
        require(vault.read(probe)=={'probe':2})
    finally:
        vault.store.remove(probe.parent,probe.name) # Only this newly created disposable probe.
    stage='OAuth refresh verification'
    from google.oauth2.credentials import Credentials
    from google_auth_httplib2 import Request
    from httplib2 import Http
    with gmail.token_lock(s) as (client_path,token_path):
        saved=vault.read(token_path)
        gmail.validate_oauth_pair(vault.read(client_path)['installed'],saved)
        value=Credentials.from_authorized_user_info(saved,scopes=[gmail.SCOPE])
        value.refresh(Request(http=Http(timeout=gmail.TIMEOUT))) # Token endpoint only; never Gmail send.
        # Preserve any newly issued refresh token in encrypted form before persistence.
        recovery=Path(p['client']).parent/('gmail-refresh-recovery-'+uuid.uuid4().hex+'.json')
        vault.publish(recovery,json.loads(value.to_json()))
        if value.granted_scopes:require(set(value.granted_scopes)=={gmail.SCOPE})
        require(value.valid)
        gmail._persist(token_path,value)
        require(vault.read(token_path)['token']==value.token)
        vault.store.remove(recovery.parent,recovery.name); recovery=None
    stage='final read-only validation'
    helper.run(s)
    report({'status':'PASS','identity':'S-1-5-18','encryption':'DPAPI CurrentUser',
        'private_acl_check':True,'oauth_refresh_verified':True,'email_sent':False,'database_connected':False},0)
except Exception as e:
    code=None;current=e;seen=set()
    while current is not None and id(current) not in seen:
        seen.add(id(current));code=code or getattr(current,'winerror',None) or getattr(current,'errno',None)
        current=current.__cause__ or current.__context__
    report({'status':'FAIL','stage':stage,'exception_type':type(e).__name__,'windows_error':code,
        'encrypted_recovery':str(recovery) if recovery else None,'email_sent':False,'database_connected':False},1)
'@
function Invoke-SystemEnrollment {
    $taskName = 'Jobmitra-Gmail-Setup-' + [guid]::NewGuid().ToString('N')
    $result = Join-Path $script:work 'result.json'
    $job = @{repo=$ProjectRoot;service=$ServiceName;env_file=$script:envPath;client=$clientDest;
        token=$tokenDest;source_client=$SourceClient;source_token=$SourceToken;result=$result}
    $job64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($job|ConvertTo-Json -Compress)))
    $code64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script:bootstrap))
    $taskArguments = '-B -X utf8 -c "import base64;exec(base64.b64decode(''' + $code64 + '''))" ' + $job64
    Require ($taskArguments.Length -lt 30000) 'Task argument size exceeds the supported limit'
    $action = New-ScheduledTaskAction -Execute $script:python -WorkingDirectory $ProjectRoot -Argument $taskArguments
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromMinutes(4))
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings | Out-Null
    $script:activeTask = $taskName
    Start-ScheduledTask -TaskName $taskName
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Milliseconds 500
        $state = (Get-ScheduledTask -TaskName $taskName).State
        $info = Get-ScheduledTaskInfo -TaskName $taskName
        if ((Get-Date) -gt $deadline) {
            Stop-ScheduledTask -TaskName $taskName
            throw 'LocalSystem task timed out; retain task/reports and keep service stopped'
        }
    } until ($state -notin @('Running','Queued') -and $info.LastRunTime.Year -gt 2000 -and $info.LastTaskResult -ne 267011)
    Require (Test-Path -LiteralPath $result) 'LocalSystem task returned no sanitized report'
    $report = Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
    if ($report.status -ne 'PASS' -or $info.LastTaskResult -ne 0) {
        Write-Host ('LocalSystem validation failed at: ' + $report.stage + '; type=' + $report.exception_type + '; WinError=' + $report.windows_error)
        if ($report.encrypted_recovery) { Write-Host ('Retain encrypted recovery file: ' + $report.encrypted_recovery) }
        throw 'LocalSystem enrollment/refresh failed; inspect the sanitized report'
    }
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    $script:activeTask = $null
}
function Assert-ServiceListener([int]$port) {
    $service = Get-CimInstance Win32_Service -Filter ("Name='" + $ServiceName + "'")
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique)
    Require ($listeners.Count -gt 0) 'Service has no listener'
    foreach ($listener in $listeners) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$listener"
        Require ((Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid).Sid -eq $systemSid) 'Listener is not LocalSystem'
        $cursor = $process; $found = $false
        for ($i=0; $i -lt 12 -and $null -ne $cursor; $i++) {
            if ($cursor.ProcessId -eq $service.ProcessId) { $found=$true;break }
            if ($cursor.ParentProcessId -le 0 -or $cursor.ParentProcessId -eq $cursor.ProcessId) { break }
            $cursor = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $cursor.ParentProcessId)
        }
        Require $found 'Listener does not belong to JobmitraV12'
    }
}

try {
    Require ($env:OS -eq 'Windows_NT' -and $PSVersionTable.PSEdition -eq 'Desktop') 'Use Windows PowerShell 5.1 (powershell.exe), not Mac or PowerShell Core'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    Require ([Security.Principal.WindowsPrincipal]::new($identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'Run as Administrator'
    Require ($ServiceName -match '^[A-Za-z0-9_-]+$') 'Invalid service name'
    $SourceClient=[IO.Path]::GetFullPath($SourceClient)
    $SourceToken=[IO.Path]::GetFullPath($SourceToken)
    Require ($SourceClient -ne $SourceToken) 'Source paths must differ'
    foreach ($source in @($SourceClient,$SourceToken)) {
        Require ([IO.Path]::GetDirectoryName($source) -eq $root -and [IO.Path]::GetExtension($source) -eq '.json' -and $source -notin @($clientDest,$tokenDest)) 'Use distinct existing JSON sources in the private Gmail directory'
    }
    $script:sourcePaths=@(@((Join-Path $root 'gmail_credentials.json'),(Join-Path $root 'gmail_token.json')) + @($SourceClient,$SourceToken) | Select-Object -Unique)
    $ProjectRoot = [IO.Path]::GetFullPath($ProjectRoot)
    Set-Location -LiteralPath $ProjectRoot
    $service = Get-CimInstance Win32_Service -Filter ("Name='" + $ServiceName + "'")
    Require ($null -ne $service -and $service.StartName -in @('LocalSystem','NT AUTHORITY\SYSTEM')) 'NSSM service must run as LocalSystem'
    $confirm = Read-Host 'Original secrets were user-accessible: rotate/reauthorize first if possible. Type jobmitra@gmail.com to confirm the OAuth account of sources AND any existing encrypted outputs'
    Require ($confirm -ceq 'jobmitra@gmail.com') 'Sender/source confirmation not supplied'
    # Global mutex serializes only this installer. Its DACL excludes ordinary users.
    $security=New-Object Security.AccessControl.MutexSecurity
    $security.SetAccessRuleProtection($true,$false)
    foreach ($sid in @($systemSid,$adminSid)) {
        $security.AddAccessRule([Security.AccessControl.MutexAccessRule]::new([Security.Principal.SecurityIdentifier]::new($sid),'FullControl','Allow'))
    }
    $created=$false
    $script:mutex=[Threading.Mutex]::new($false,'Global\JobmitraGmailSetupV1',[ref]$created,$security)
    $mutexAcl=$script:mutex.GetAccessControl()
    Require $mutexAcl.AreAccessRulesProtected 'Unprotected setup mutex'
    Require ($mutexAcl.GetOwner([Security.Principal.SecurityIdentifier]).Value -in @($systemSid,$adminSid,$identity.User.Value)) 'Untrusted setup mutex owner'
    foreach ($rule in $mutexAcl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        Require ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -in @($systemSid,$adminSid)) 'Untrusted setup mutex'
    }
    try {$script:ownsMutex=$script:mutex.WaitOne(0)} catch [Threading.AbandonedMutexException] {$script:ownsMutex=$true}
    Require $script:ownsMutex 'Another Gmail setup is running'
    $script:manageService=$true
    Stop-OfficeService
    $script:stage = 'NSSM configuration'
    $params = Get-ItemProperty ('HKLM:\SYSTEM\CurrentControlSet\Services\' + $ServiceName + '\Parameters')
    $script:python = $params.Application
    Require ([IO.Path]::GetFullPath($params.AppDirectory) -eq $ProjectRoot) 'NSSM AppDirectory differs from the reviewed checkout'
    Require ([IO.Path]::GetFullPath($script:python) -eq (Join-Path $ProjectRoot '.venv\Scripts\python.exe')) 'NSSM must use this checkout virtual environment'
    Require (Test-Path -LiteralPath $script:python -PathType Leaf) 'NSSM Python missing'
    Require ($params.AppParameters -match 'jobmitra\.main:app') 'Unexpected NSSM application entrypoint'
    $script:envPath = Join-Path $ProjectRoot '.env'
    $match = [regex]::Match([string]$params.AppParameters,'--env-file(?:\s+|=)(?:"([^"]+)"|([^\s]+))')
    if ($match.Success) {
        $selected = if ($match.Groups[1].Success) {$match.Groups[1].Value} else {$match.Groups[2].Value}
        $script:envPath = if ([IO.Path]::IsPathRooted($selected)) {$selected} else {Join-Path $ProjectRoot $selected}
    }
    $script:envPath = [IO.Path]::GetFullPath($script:envPath)
    Require (Test-Path -LiteralPath $script:envPath -PathType Leaf) 'Actual private service ENV file missing'
    Require (-not $script:envPath.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) 'Service ENV must be separate from OAuth storage'
    $blocks = @()
    foreach ($name in @('AppEnvironment','AppEnvironmentExtra')) {
        if ($params.PSObject.Properties.Name -contains $name) { $blocks += @($params.$name) }
    }
    foreach ($entry in $blocks) { Require (-not ([string]$entry -match '^JOBMITRA_GMAIL_')) 'NSSM Gmail overrides exist; reconcile privately before setup' }
    foreach ($name in [Environment]::GetEnvironmentVariables('Machine').Keys) {
        Require (-not ([string]$name -match '^JOBMITRA_GMAIL_')) 'Machine Gmail overrides exist; reconcile privately before setup'
    }
    $uri = [uri]$ServiceOrigin
    Require ($uri.IsAbsoluteUri -and $uri.Scheme -in @('http','https') -and -not $uri.UserInfo -and $uri.AbsolutePath -eq '/') 'Use the approved office application origin'
    $localAddresses=@(Get-NetIPAddress | Select-Object -ExpandProperty IPAddress)
    $resolved=@([Net.Dns]::GetHostAddresses($uri.DnsSafeHost) | ForEach-Object {$_.ToString()})
    Require ($resolved.Count -gt 0) 'Service origin does not resolve'
    foreach($address in $resolved) {
        Require ($address -in $localAddresses) 'Service origin must resolve only to this Windows server'
    }
    $port = 8000
    $portMatch = [regex]::Match([string]$params.AppParameters,'--port(?:\s+|=)(\d+)')
    if ($portMatch.Success) { $port=[int]$portMatch.Groups[1].Value }
    Require ($uri.Port -eq $port) 'Service origin port does not match NSSM'
    Require (@(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count -eq 0) 'Another process still owns the app port; stop only that verified instance manually'
    $script:stage = 'dependencies'
    $imports = Invoke-Python "import dotenv,googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2;print('OK')"
    if ($imports.Code -ne 0) {
        $uv = (Get-Command uv -CommandType Application -ErrorAction Stop).Source
        $sync = Invoke-PrivateProcess $uv ('sync --locked --python "' + $script:python + '"')
        Require ($sync.Code -eq 0) 'Locked dependency installation failed; no raw errors displayed'
        $imports = Invoke-Python "import dotenv,googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2;print('OK')"
    }
    Require ($imports.Code -eq 0) 'Required Gmail libraries are missing from NSSM Python'
    $uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $uv) {
        $check = Invoke-PrivateProcess $uv.Source ('pip check --python "' + $script:python + '"')
        Require ($check.Code -eq 0) 'Installed packages conflict; retain service stopped and review dependencies'
    }
    $script:stage = 'path pinning'
    if (-not ('JobmitraGmailSetup.Pin' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;
namespace JobmitraGmailSetup {
 public sealed class Pin : IDisposable {
  public SafeFileHandle Handle;
  [StructLayout(LayoutKind.Sequential)] struct Info {
   public uint Attr,C1,C2,A1,A2,W1,W2,Volume,Size1,Size2,Links,I1,I2;
  }
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern SafeFileHandle CreateFileW(string p,uint a,uint s,IntPtr d,uint m,uint f,IntPtr t);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetFileInformationByHandle(SafeFileHandle h,out Info i);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern uint GetFinalPathNameByHandleW(SafeFileHandle h,StringBuilder s,uint n,uint f);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool GetVolumeInformationByHandleW(SafeFileHandle h,IntPtr n,uint z,IntPtr v,IntPtr c,out uint f,StringBuilder s,uint l);
  public Pin(string path,bool directory) {
   Handle=CreateFileW(path,0x20080,1,IntPtr.Zero,3,0x200000|(directory?0x2000000u:0u),IntPtr.Zero);
   if(Handle.IsInvalid)throw new Win32Exception(Marshal.GetLastWin32Error());
   try {
    Info i;if(!GetFileInformationByHandle(Handle,out i))throw new Win32Exception(Marshal.GetLastWin32Error());
    if((i.Attr&0x400)!=0 || ((i.Attr&0x10)!=0)!=directory || (!directory && i.Links!=1))throw new InvalidOperationException("Unsafe link or file type");
    uint flags;var fs=new StringBuilder(32);
    if(!GetVolumeInformationByHandleW(Handle,IntPtr.Zero,0,IntPtr.Zero,IntPtr.Zero,out flags,fs,32) || fs.ToString()!="NTFS" || (flags&8)==0)throw new InvalidOperationException("Private NTFS required");
    var final=new StringBuilder(32768);uint len=GetFinalPathNameByHandleW(Handle,final,32768,0);
    string actual=final.ToString();
    if(len==0 || len>=32768 || !actual.StartsWith(@"\\?\") || !String.Equals(actual.Substring(4).TrimEnd('\\'),System.IO.Path.GetFullPath(path).TrimEnd('\\'),StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("Path identity mismatch");
   } catch {Handle.Dispose();throw;}
  }
  public void Dispose(){Handle.Dispose();}
 }
}
'@
    }
    Add-PathPins ([IO.Path]::GetDirectoryName($script:envPath))
    $envPin=[JobmitraGmailSetup.Pin]::new($script:envPath,$false)
    $envPin.Dispose()
    Add-PathPins $root
    foreach ($path in $script:sourcePaths) {
        Require (Test-Path -LiteralPath $path -PathType Leaf) 'Original OAuth source file missing'
        Add-PathPins $path $true
        $script:beforeHashes[$path]=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    }
    $script:stage = 'disable Gmail'
    Set-GmailEnv @{JOBMITRA_GMAIL_ENABLED='false'}
    $script:stage = 'private NTFS permissions'
    Set-PrivateAcl $root
    foreach ($path in $script:sourcePaths) { Set-PrivateAcl $path }
    foreach ($path in @($clientDest,$tokenDest,($tokenDest+'.lock'))) {
        if (Test-Path -LiteralPath $path) {
            $pin=[JobmitraGmailSetup.Pin]::new($path,$false)
            try {Set-PrivateAcl $path} finally {$pin.Dispose()}
        }
    }
    $script:work=Join-Path $root ('setup-'+[guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($script:work,(New-PrivateAcl $true))
    Set-PrivateAcl $script:work
    Set-GmailEnv @{JOBMITRA_GMAIL_ENABLED='false';JOBMITRA_GMAIL_DEPLOYMENT='windows_office';
        JOBMITRA_GMAIL_MODE='live';JOBMITRA_GMAIL_SENDER='jobmitra@gmail.com';
        JOBMITRA_GMAIL_CREDENTIALS_FILE=$clientDest.Replace('\','/');
        JOBMITRA_GMAIL_TOKEN_FILE=$tokenDest.Replace('\','/');
        JOBMITRA_GMAIL_TEST_RECIPIENT='';JOBMITRA_GMAIL_TEST_JOB_IDS=''}
    $script:stage = 'LocalSystem enrollment and refresh'
    Invoke-SystemEnrollment
    Assert-SourcesUnchanged
    $script:stage = 'activation'
    Set-GmailEnv @{JOBMITRA_GMAIL_ENABLED='true'}
    Start-Service -Name $ServiceName
    (Get-Service $ServiceName).WaitForStatus('Running',[TimeSpan]::FromSeconds(30))
    $healthy=$false
    for($i=0;$i -lt 20;$i++) {
        try {
            $ready=Invoke-RestMethod ($ServiceOrigin.TrimEnd('/')+'/health/ready') -TimeoutSec 10 -MaximumRedirection 0
            $ats=Invoke-RestMethod ($ServiceOrigin.TrimEnd('/')+'/api/ats-v2/health') -TimeoutSec 10 -MaximumRedirection 0
            if($ready.status -eq 'ok' -and $ats.storage -eq 'postgresql') {$healthy=$true;break}
        } catch { }
        Start-Sleep -Seconds 1
    }
    Require $healthy 'Application readiness failed'
    Assert-ServiceListener $port
    $gmail=Invoke-RestMethod ($ServiceOrigin.TrimEnd('/')+'/api/v12/gmail/status') -TimeoutSec 45 -MaximumRedirection 0
    Require ($gmail.enabled -and $gmail.mode -eq 'live' -and $gmail.deployment -eq 'windows_office' -and $gmail.sender -eq 'jobmitra@gmail.com') 'Gmail status validation failed'
    Assert-SourcesUnchanged
    Write-Host 'PASS: NSSM LocalSystem; Gmail live; PostgreSQL health OK; original source hashes unchanged; no emails sent.'
    Write-Host ('Sanitized setup report: '+$script:work)
} catch {
    # Do not print exception bodies: they might contain private configuration.
    $failure=$_.Exception
    $safeReason=$script:safeReason
    if ($script:manageService) {try {Stop-OfficeService} catch { }}
    if ($script:activeTask) {try {Stop-ScheduledTask -TaskName $script:activeTask} catch { }}
    $disabled=$false
    if ($script:manageService -and $script:envPath -and $script:python) {
        try {Set-GmailEnv @{JOBMITRA_GMAIL_ENABLED='false'};$disabled=$true} catch { }
    }
    $serviceStopped=$false
    if($script:manageService) {try {$serviceStopped=((Get-Service $ServiceName).Status -eq 'Stopped')} catch { }}
    Write-Host ('SETUP FAILED at '+$script:stage+'. ENV file requests Gmail disabled='+$disabled+'. Service stopped='+$serviceStopped+'.')
    if ($safeReason) {Write-Host ('Check: '+$safeReason)}
    Write-Host ('Exception type='+$failure.GetType().Name+'; HRESULT='+$failure.HResult)
    if ($script:work) {Write-Host ('Retain private reports/recovery files: '+$script:work)}
    Write-Host 'Originals and encrypted outputs were not deleted or reset. Correct the cause and rerun; do not overwrite files.'
    throw ('Gmail setup failed at '+$script:stage+'; keep the service stopped and resolve the reported check. No raw exception or credential data displayed.')
} finally {
    if ($script:ownsMutex -and $script:mutex) {$script:mutex.ReleaseMutex()}
    if ($script:mutex) {$script:mutex.Dispose()}
    for($i=$script:pins.Count-1;$i -ge 0;$i--) {$script:pins[$i].Dispose()}
}
