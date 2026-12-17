# One Gmail account for Inbox and Email Studio

Use this procedure for `jobs@jobmitra.com` on `feature/gmail-inbox`. The existing Desktop OAuth client needs Gmail API access and consent for exactly `gmail.send` and `gmail.readonly`. Configure both permissions in the Google project if necessary. The account must be allowed by the project's audience and Workspace policy. See [Google's Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) and [Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app).

## Windows service configuration

Update only these entries in the service's private ENV. Preserve the **existing intake root** containing `mailbox.json`, `inbox.sqlite3` and saved email files, and any custom attachment cap (1–25 MB). The last two lines show an example root and the default cap. Keep all PostgreSQL, LAN, ATS and NSSM settings. This change requires no database migration or new package on an existing Inbox deployment.

```dotenv
JOBMITRA_GMAIL_ENABLED=true
JOBMITRA_GMAIL_DEPLOYMENT=windows_office
JOBMITRA_GMAIL_WINDOWS_STORAGE=plaintext_json
JOBMITRA_GMAIL_MODE=live
JOBMITRA_GMAIL_SENDER=jobs@jobmitra.com
JOBMITRA_GMAIL_SENDER_NAME=Jobmitra
JOBMITRA_GMAIL_CREDENTIALS_FILE=D:/JobmitraData/secrets/gmail/gmail_credentials.hr.source.json
JOBMITRA_GMAIL_TOKEN_FILE=D:/JobmitraData/secrets/gmail/gmail_token.hr.source.json
JOBMITRA_CANDIDATE_INTAKE_ROOT=D:/JobmitraData/gmail_inbox
JOBMITRA_GMAIL_INBOX_MAX_MB=15
```

Remove the obsolete `JOBMITRA_GMAIL_INBOX_SECRETS` and `JOBMITRA_GMAIL_INBOX_EXPECTED` entries. Preserve old files for rollback. Keep the local NTFS secrets directory and its files restricted to LocalSystem and administrators, with protected ACLs and trusted ownership. Keep intake data in its own private directory outside secrets, repositories and web roots. Existing DPAPI installations should keep their encrypted paths and `dpapi` mode. Never copy plaintext over encrypted files.

## Activate in elevated Windows PowerShell on the service machine

Use the trusted NSSM checkout and its existing virtual environment. Stop any standalone importer. Allow active sends and syncs to finish. Back up the current ENV and token securely with the same private ACLs. The following locates the service ENV, including a Uvicorn `--env-file` override.

```powershell
$ErrorActionPreference = 'Stop'
$svc = 'JobmitraV12Performance'
$p = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$svc\Parameters"
Set-Location -LiteralPath $p.AppDirectory
$envFile = '.env'
$m = [regex]::Match([string]$p.AppParameters, '--env-file(?:=|\s+)(?:"([^"]+)"|([^\s]+))')
if ($m.Success) { $envFile = $m.Groups[1].Value + $m.Groups[2].Value }
if (!(Test-Path -LiteralPath $envFile)) { throw 'Check the service ENV path' }
if (git status --porcelain -uno) { throw 'Review local edits first' }
git fetch origin
if ($LASTEXITCODE) { throw 'Fetch failed' }
Stop-Service $svc
git switch feature/gmail-inbox
if ($LASTEXITCODE) { throw 'Branch switch failed' }
git pull --ff-only origin feature/gmail-inbox
if ($LASTEXITCODE) { throw 'Fast-forward failed' }
Start-Process notepad.exe -ArgumentList ('"' + (Resolve-Path -LiteralPath $envFile).Path + '"') -Wait
```

Save the Gmail settings above and close the editor. Then run in the same console.

```powershell
.\scripts\authorize_windows_gmail.ps1 -Authorize
Start-Service $svc
(Get-Service $svc).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
nssm status $svc
git log -1 --oneline
```

The helper checks the existing grant first. When prompted, use **jobs@jobmitra.com** and grant both permissions within five minutes. The temporary LocalSystem task uses the existing Windows vault and removes its task registration on exit. Only the administrator's browser opens the loopback consent page. If a check fails, resolve it before starting the updated service. To verify again without opening consent, run `.\scripts\authorize_windows_gmail.ps1`. Verification refreshes the token and checks the Google profile without importing or sending mail. Check the connected address in Inbox and Email Studio. A later ordinary restart is `nssm restart JobmitraV12Performance`.

### Troubleshooting the Windows helper

The wrapper verifies the registered task arguments and opens the browser only after the loopback listener matches the LocalSystem SID, Python command, exact helper and ENV paths, port and per-run task ID. The helper reads the existing grant offline first. A send-only or read-only grant goes straight to consent with `-Authorize`. A valid shared grant needs no browser.

| Result | Action |
| --- | --- |
| 2 or 10 | Confirm the NSSM checkout, virtual environment and updated scripts are together. The old wrapper used 2 for several unrelated failures. |
| 13 or 14 | Verify the protected NTFS files, lock and Desktop client. Preserve the original files and ACLs. |
| 15 | Verification only. Run `.\scripts\authorize_windows_gmail.ps1 -Authorize`. |
| 16–18 | Check the loopback listener and complete consent in the local browser within five minutes. |
| 20 or 21 | Approve offline access and both Gmail permissions. Never edit scopes in the token file. |
| 24 | Select the Google account configured in `JOBMITRA_GMAIL_SENDER`. |
| 25 or 26 | Check for a competing refresh or failed publication. Verify the token before retrying. |
| 29 or 32 | Check Gmail API enablement, Workspace policy or the Desktop client as indicated. |

The [complete result list](../../scripts/gmail_authorization_errors.json) contains only fixed messages. Share the numeric result and message for troubleshooting. Keep OAuth JSON, callback URLs, browser codes and command lines private.

## Mac

Use the same sender and file variables with absolute paths in a single owner-only directory outside the repository (directory 700, files 600). Keep the intake root separate. Use `JOBMITRA_GMAIL_DEPLOYMENT=mac_loopback`, the existing local direct editing profile and Office LAN disabled. The saved-data preview launcher intentionally disables Gmail. From the integrated checkout with its virtual environment active, use the following commands.

```sh
python -I -B scripts/authorize_gmail.py --authorize
python -I -B scripts/authorize_gmail.py
```

## Safety and recovery

A legacy send-only grant can continue sending until upgraded. Inbox requires the exact pair. Shared credentials are checked against the Google profile and configured sender before use. An existing mailbox binding must match. The inbound transport allows only message and attachment GET requests, and the shared manager reads the profile. Sending retains the reviewed single-POST path and its existing access checks.

The new grant stays in memory during verification. Its returned permissions, client, offline refresh and profile must pass before atomic replacement. The helper refuses to overwrite files changed during consent. If that happens, let other operations finish and rerun the command. Never edit token scopes by hand or delete a working token to force consent. Both consumers use the same token lock during refresh. A separate lock in the intake root prevents concurrent imports. Older send-only versions reject the shared grant, so restore matching private files and ENV if rolling back.
