#Requires -RunAsAdministrator
# LocalSystem performs the same native NTFS checks as NSSM. Only the operator opens a browser.
[CmdletBinding()]
param([switch]$Authorize)
$ErrorActionPreference = 'Stop'
$service = 'JobmitraV12Performance'
$svc = Get-CimInstance Win32_Service -Filter "Name='$service'"
if (!$svc -or $svc.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) {
    throw 'Expected JobmitraV12Performance under LocalSystem.'
}
$p = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$service\Parameters"
$repo = [IO.Path]::GetFullPath($p.AppDirectory)
$python = Join-Path $repo '.venv\Scripts\python.exe'
$script = Join-Path $repo 'scripts\authorize_gmail.py'
$envFile = Join-Path $repo '.env'
$m = [regex]::Match([string]$p.AppParameters, '--env-file(?:=|\s+)(?:"([^"]+)"|([^\s]+))')
if ($m.Success) {
    $file = $m.Groups[1].Value + $m.Groups[2].Value
    $envFile = if ([IO.Path]::IsPathRooted($file)) { $file } else { Join-Path $repo $file }
}
if ($python -ne $p.Application -or !(Test-Path -LiteralPath $python) -or
    !(Test-Path -LiteralPath $script) -or !(Test-Path -LiteralPath $envFile)) {
    throw 'Check the NSSM application, service checkout, .env and virtual environment.'
}
if ((@($p.AppEnvironment) + @($p.AppEnvironmentExtra)) -match '(?i)^JOBMITRA_') {
    throw 'NSSM has custom configuration. Reconcile its environment before using this helper.'
}
$task = 'Jobmitra-Gmail-' + [guid]::NewGuid().ToString('N')
$arguments = '-I -B "' + $script + '" --env-file "' + $envFile + '"'
if ($Authorize) {
    $port = Get-Random -Minimum 49152 -Maximum 65536
    $arguments += " --authorize --port $port"
}
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $repo
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$options = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 8) -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $options | Out-Null
try {
    $started = (Get-Date).AddSeconds(-2)
    Start-ScheduledTask -TaskName $task
    $opened = $false
    do {
        Start-Sleep -Milliseconds 500
        $info = Get-ScheduledTaskInfo -TaskName $task
        $state = (Get-ScheduledTask -TaskName $task).State
        if ($info.LastRunTime -ge $started -and $state -eq 'Ready' -and $info.LastTaskResult -ne 267009) {
            break
        }
        if ($Authorize -and !$opened) {
            $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue
            if ($listener) {
                $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
                if ($owner.CommandLine -notlike "*authorize_gmail.py*--authorize --port $port" -or
                    (Invoke-CimMethod -InputObject $owner -MethodName GetOwnerSid).Sid -ne 'S-1-5-18') {
                    throw 'Unexpected loopback listener.'
                }
                Start-Process "http://127.0.0.1:$port/start"
                $opened = $true
            }
        }
        if ((Get-Date) -gt $started.AddMinutes(8)) { throw 'Gmail verification timed out.' }
    } while ($true)
    if ($info.LastTaskResult -eq 2) { throw 'Shared grant required. Run with -Authorize and approve both permissions for the configured sender.' }
    if ($info.LastTaskResult -ne 0) { throw 'Check service settings, private NTFS permissions, mailbox binding and Google consent.' }
    Write-Host 'Verified Gmail profile and shared OAuth. No mail sent or imported.'
} finally {
    if ((Get-ScheduledTask -TaskName $task).State -eq 'Running') { Stop-ScheduledTask -TaskName $task }
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
}
