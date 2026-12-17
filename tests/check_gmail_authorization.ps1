# Exercise the actual wrapper with synthetic NSSM and Scheduler responses.
# No real task, service, OAuth connection or browser is used.
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path $PSScriptRoot '../scripts/authorize_windows_gmail.ps1'
$messagesFile = Join-Path $PSScriptRoot '../scripts/gmail_authorization_errors.json'
$testRepo = Join-Path ([IO.Path]::GetTempPath()) 'Jobmitra [test] app'
function Get-ItemProperty {
    [pscustomobject]@{
        AppDirectory=$testRepo
        Application=Join-Path $testRepo '.venv\Scripts\python.exe'
        AppParameters='--env-file "settings with spaces.env"'
    }
}
function Test-Path { $true }
function Get-Content { param($LiteralPath, [switch]$Raw)
    if ($LiteralPath -notlike '*gmail_authorization_errors.json') { throw 'Unexpected read' }
    [IO.File]::ReadAllText($messagesFile)
}
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory)
    [pscustomobject]@{Execute=$Execute; Arguments=$Argument}
}
function New-ScheduledTaskPrincipal { param($UserId, $LogonType, $RunLevel)
    if ($UserId -ne 'SYSTEM' -or $LogonType -ne 'ServiceAccount') { throw 'Wrong principal' }
    'checked'
}
function New-ScheduledTaskSettingsSet { 'mock' }
function Register-ScheduledTask { param($TaskName,$Action,$Principal,$Settings)
    if ($Principal -ne 'checked') { throw 'Missing principal' }
    $sim.action = $Action
    $sim.id = $TaskName.Substring('Jobmitra-Gmail-'.Length)
}
function Start-ScheduledTask { $sim.running = $true }
function Stop-ScheduledTask { $sim.running = $false }
function Unregister-ScheduledTask { $sim.removed = $true }
function Start-Sleep {}
function Get-ScheduledTask {
    $registered = $sim.action.PSObject.Copy()
    if ($sim.fault -eq 'dropped') { $registered.Arguments = $registered.Arguments.Replace('--authorize','') }
    [pscustomobject]@{Actions=@($registered); State=$(if ($sim.running) {'Running'} else {'Ready'})}
}
function Get-ScheduledTaskInfo {
    if (!$sim.listen -or $sim.opened) { $sim.running = $false }
    [pscustomobject]@{LastRunTime=Get-Date; LastTaskResult=$sim.result}
}
function Get-NetTCPConnection { param($LocalAddress,$LocalPort,$State,$ErrorAction)
    if ($LocalAddress -ne '127.0.0.1' -or $State -ne 'Listen') { throw 'Unexpected interface' }
    $sim.port=$LocalPort
    [pscustomobject]@{OwningProcess=4001}
}
function Get-CimInstance { param($ClassName, $Filter)
    if ($ClassName -eq 'Win32_Service') { return [pscustomobject]@{StartName='LocalSystem'} }
    if ($Filter -ne 'ProcessId=4001') { throw 'Unexpected process' }
    $line = '"C:\Python Apps\Python312\python.exe" ' + $sim.action.Arguments
    switch ($sim.fault) {
        'script' { $line = $line.Replace('authorize_gmail.py','other_authorize_gmail.py') }
        'port' { $line = $line.Replace("--port $($sim.port)",'--port 1000') }
        'id' { $line = $line.Replace($sim.id,'other-task') }
        'extra' { $line += ' --check' }
        'quoting' { $line = $line.Replace('--authorize --port','"--authorize"   --port') }
    }
    [pscustomobject]@{CommandLine=$line}
}
function Invoke-CimMethod { param($InputObject, $MethodName)
    if ($MethodName -ne 'GetOwnerSid') { throw 'Expected SID verification' }
    [pscustomobject]@{ReturnValue=0; Sid=$(if ($sim.fault -eq 'sid') {'S-1-5-19'} else {'S-1-5-18'})}
}
function Start-Process { param($FilePath)
    if ($FilePath -ne "http://127.0.0.1:$($sim.port)/start" -or $sim.opened) { throw 'Bad browser URL' }
    $sim.opened=$true
}
function Test-WrapperCase($fault, $result, $listen, $authorize, $expected, $opens) {
    $sim = @{fault=$fault; result=$result; listen=$listen; opened=$false}
    $message=''
    try { & $wrapper -Authorize:$authorize } catch { $message=$_.Exception.Message }
    if (!$sim.removed -or $sim.running -or $sim.opened -ne $opens -or
        ($expected -and $message -notmatch $expected) -or (!$expected -and $message)) {
        throw "Unexpected wrapper behavior in $fault result $result. $message"
    }
    $mode = if ($authorize) { '--authorize --port \d+' } else { '--check' }
    if ($sim.action.Arguments -notmatch (' --env-file "[^"]+settings with spaces.env" ' + $mode + ' --task-id ' + $sim.id + '$')) {
        throw 'Incorrect action arguments'
    }
}
Test-WrapperCase 'ok' 0 $true $true '' $true
Test-WrapperCase 'quoting' 0 $true $true '' $true
Test-WrapperCase 'already' 0 $false $true '' $false
Test-WrapperCase 'check' 15 $false $false 'Shared grant required' $false
Test-WrapperCase 'mode' 15 $false $true 'check-only' $false
Test-WrapperCase 'launch' 2 $false $true 'before a recognized OAuth result' $false
Test-WrapperCase 'declined' 18 $true $true 'denied or cancelled' $true
Test-WrapperCase 'permissions' 21 $true $true 'gmail.send and gmail.readonly' $true
Test-WrapperCase 'account' 24 $true $true 'JOBMITRA_GMAIL_SENDER' $true
Test-WrapperCase 'storage' 13 $false $true 'NTFS' $false
Test-WrapperCase 'dropped' 0 $true $true 'did not retain' $false
foreach ($fault in 'sid','script','port','id','extra') {
    Test-WrapperCase $fault 0 $true $true 'validation' $false
}
'PASS: 16 simulated Windows authorization scenarios'
