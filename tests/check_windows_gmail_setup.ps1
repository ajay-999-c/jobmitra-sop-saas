# Parse/review the setup without invoking Windows APIs, service control or OAuth.
param([string]$SetupScript = (Join-Path $PSScriptRoot '../scripts/setup_windows_gmail.ps1'))
$ErrorActionPreference='Stop'
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($SetupScript,[ref]$tokens,[ref]$errors)
if($errors.Count){throw ($errors | Out-String)}
foreach($name in @('Require','Convert-GmailEnv')) {
    $definition=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name},$true)
    Invoke-Expression $definition.Extent.Text
}
foreach($newline in @("`n","`r`n")) {
    $original=@('JOBMITRA_DB_PASSWORD="private-example#not-a-real-secret"','export JOBMITRA_GMAIL_ENABLED = true # prior setting','JOBMITRA_DB_NAME=jobmitra_dev') -join $newline
    $updated=Convert-GmailEnv $original @{JOBMITRA_GMAIL_ENABLED='false';JOBMITRA_GMAIL_MODE='live'}
    if(-not $updated.Contains('JOBMITRA_GMAIL_ENABLED=false'+$newline)){throw 'Enabled replacement failed'}
    if(-not $updated.Contains('JOBMITRA_GMAIL_MODE=live'+$newline)){throw 'Mode append failed'}
    foreach($line in @('JOBMITRA_DB_PASSWORD="private-example#not-a-real-secret"','JOBMITRA_DB_NAME=jobmitra_dev')) {
        if(-not $updated.Contains($line)){throw 'Non-Gmail settings changed'}
    }
    if($newline -eq "`r`n" -and $updated.Replace("`r`n",'').Contains("`n")){throw 'Line endings changed'}
}
$failed=$false
try {Convert-GmailEnv "JOBMITRA_GMAIL_ENABLED=true`nJOBMITRA_GMAIL_ENABLED=false" @{JOBMITRA_GMAIL_ENABLED='false'} | Out-Null} catch {$failed=$true}
if(-not $failed){throw 'Duplicate ENV keys accepted'}
# Exercise the actual ENV replacement expression using synthetic disposable files.
# This also runs on Windows PowerShell 5.1 without opening a real ENV file.
$envFunction=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Set-GmailEnv'},$true)
$replace=$envFunction.FindAll({param($node) $node -is [Management.Automation.Language.InvokeMemberExpressionAst] -and $node.Member.Value -eq 'Replace' -and $node.Expression.Extent.Text -eq '[IO.File]'},$true)
if(@($replace).Count -ne 1){throw 'Expected one atomic ENV replacement'}
$probe=Join-Path ([IO.Path]::GetTempPath()) ('jobmitra-env-test-'+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($probe)
try {
    $temp=Join-Path $probe 'source.txt'
    $script:envPath=Join-Path $probe 'target.txt'
    [IO.File]::WriteAllText($temp,'synthetic-new')
    [IO.File]::WriteAllText($script:envPath,'synthetic-old')
    Invoke-Expression $replace[0].Extent.Text
    if([IO.File]::ReadAllText($script:envPath) -ne 'synthetic-new'){throw 'Replacement failed'}
    if(@(Get-ChildItem -LiteralPath $probe -Force).Count -ne 1){throw 'Unexpected backup/artifact'}
} finally {[IO.Directory]::Delete($probe,$true)}
# Compile only; never instantiate the native pin or call kernel32 on Mac.
$csharp=$ast.FindAll({param($node) $node -is [Management.Automation.Language.StringConstantExpressionAst] -and $node.Value.StartsWith('using System;')},$true)
if(@($csharp).Count -ne 1){throw 'Native pin source missing'}
Add-Type -TypeDefinition $csharp[0].Value
'PASS: PowerShell parser, ENV conversion, duplicate rejection, atomic replacement and C# compilation (no native Windows execution on Mac)'
