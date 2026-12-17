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
$taskId = [guid]::NewGuid().ToString('N')
$task = 'Jobmitra-Gmail-' + $taskId
$errorsByCode = @{}
$messages = Get-Content -LiteralPath (Join-Path $repo 'scripts\gmail_authorization_errors.json') -Raw | ConvertFrom-Json
foreach ($property in $messages.PSObject.Properties) {
    $errorsByCode[[int]$property.Value[0]] = [string]$property.Value[1]
}
$arguments = '-I -B "' + $script + '" --env-file "' + $envFile + '"'
if ($Authorize.IsPresent) {
    $port = Get-Random -Minimum 49152 -Maximum 65536
    $arguments += " --authorize --port $port"
} else {
    $arguments += " --check"
}
$arguments += " --task-id $taskId"

function Test-GmailListenerOwner($Owner, $Identity, [string]$ExpectedArguments) {
    if (!$Owner -or !$Identity -or $Identity.ReturnValue -ne 0 -or $Identity.Sid -ne 'S-1-5-18') {
        return $false
    }
    # A Windows venv can forward to the base python.exe. Verify the full argument
    # vector, including both absolute paths and the unique ID of this task.
    $pattern = '^\s*(?:"[^"]*[\\/]python\.exe"|(?:[^"\s]*[\\/])?python\.exe)\s+'
    $parts = foreach ($match in [regex]::Matches($ExpectedArguments, '"[^"]+"|[^\s"]+')) {
        $arg = $match.Value.Trim('"')
        $literal = [regex]::Escape($arg)
        if ($arg -match '\s') { '"' + $literal + '"' } else { '(?:"' + $literal + '"|' + $literal + ')' }
    }
    return $Owner.CommandLine -match ($pattern + ($parts -join '\s+') + '\s*$')
}

$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $repo
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$options = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 8) -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $options | Out-Null
try {
    $started = (Get-Date).AddSeconds(-2)
    $registered = (Get-ScheduledTask -TaskName $task).Actions
    if (@($registered).Count -ne 1 -or $registered.Execute -ne $python -or $registered.Arguments -cne $arguments) {
        throw 'Task Scheduler did not retain the expected Gmail helper arguments.'
    }
    Start-ScheduledTask -TaskName $task
    $opened = $false
    do {
        Start-Sleep -Milliseconds 500
        $info = Get-ScheduledTaskInfo -TaskName $task
        $state = (Get-ScheduledTask -TaskName $task).State
        if ($info.LastRunTime -ge $started -and $state -eq 'Ready' -and $info.LastTaskResult -ne 267009) {
            break
        }
        if ($Authorize.IsPresent -and !$opened) {
            $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue
            if ($listener) {
                if (@($listener).Count -ne 1) { throw 'Ambiguous Gmail loopback listener.' }
                $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
                if (!$owner) { throw 'Cannot identify the Gmail loopback process.' }
                $identity = Invoke-CimMethod -InputObject $owner -MethodName GetOwnerSid
                if (!(Test-GmailListenerOwner $owner $identity $arguments)) {
                    throw 'Loopback listener failed LocalSystem or task argument validation. Browser was not opened.'
                }
                Start-Process "http://127.0.0.1:$port/start"
                $opened = $true
            }
        }
        if ((Get-Date) -gt $started.AddMinutes(8)) { throw 'Gmail verification timed out.' }
    } while ($true)
    $result = [long]$info.LastTaskResult
    if ($result -eq 17 -and !$opened) {
        throw 'Gmail authorization failed [17] No verified listener observed. Check Get-NetTCPConnection and loopback access.'
    }
    if ($result -eq 2) {
        throw 'Task returned 2 before a recognized OAuth result. Check the service Python and helper script paths and versions.'
    }
    if ($result -eq 15 -and $Authorize.IsPresent) {
        throw 'The task unexpectedly ran in check-only mode. Verify both helper scripts are from the same commit.'
    }
    if ($result -gt 0 -and $result -lt 256 -and $errorsByCode.ContainsKey([int]$result)) {
        throw "Gmail authorization failed [$result] $($errorsByCode[[int]$result])"
    }
    if ($result -ne 0) {
        throw ('Gmail helper launch or runtime failure [0x{0:X8}]. Check Task Scheduler and the service Python environment.' -f $result)
    }
    Write-Host 'Verified Gmail profile and shared OAuth. No mail sent or imported.'
} finally {
    if ((Get-ScheduledTask -TaskName $task).State -eq 'Running') { Stop-ScheduledTask -TaskName $task }
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
}
