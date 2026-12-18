# Private employee access through Tailscale Serve

## What failed

On Windows at `5612277`, the same loopback request to `/health/live` returned 200 with Host `127.0.0.1:8000` and the exact Office LAN 403 with Host `100.90.102.20:18000`. In `core/office_lan.py`, `OfficePolicy.allows` requires a direct allowed peer, no proxy headers and one allowed Host. The configured networks are the office /24 and loopback, with no extra hostnames. A TCP forward can replace the peer with loopback while preserving the browser's Host. A caller can also choose a LAN Host. Adding a hostname would risk shared office access without employee authentication. Keep port 8000 and its policy unchanged.

[Serve HTTPS](https://tailscale.com/docs/features/tailscale-serve) includes identity for accepted external shares on user-owned devices. [Version 1.104.7](https://github.com/tailscale/tailscale/blob/v1.104.7/ipn/ipnlocal/serve.go#L923-L945) preserves Host and [replaces caller identity headers](https://github.com/tailscale/tailscale/blob/v1.104.7/ipn/ipnlocal/serve.go#L1066-L1103). No identity is supplied for tagged clients. Use a dedicated HTTPS route to `127.0.0.1:8010`. The application verifies the Windows TCP peer image and SYSTEM SID, exact HTTPS origin, mapped login, private employee passphrase and active staff UUID. The existing Office editor workflows and supervisor restrictions apply. No migrations, new packages or Cloudflare services are needed.

## Manual activation after approval

Use the signed-in Tailscale owner's elevated **Windows PowerShell 5.1** console on HR. If status fails or reports another device, stop. The SSH account got 401 from the local Tailscale API. Windows showed Tailscale listening on 18000, so check that rule first. Run the off command only for the old 18000 rule. [Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve) documents removal by matching flags.

```powershell
$ErrorActionPreference = 'Stop'
Set-Location 'C:\Users\HP\Documents\jobmitra-sop-saas\jobmitra-sop-saas'
tailscale serve status
tailscale funnel status
tailscale serve --bg --tcp=18000 off
tailscale serve status
```

Confirm 18000 is gone, 443 is free, Funnel is off and no other forwarding reaches ATS. Keep Quick Tunnel stopped. Do not reset unrelated Serve rules. Before enabling access, install the approved local checkpoint through the normal reviewed release process. Confirm the checkout includes `scripts\tailscale-employee.ps1`. Record the previous revision and securely back up the private service configuration. The inspected service reads the repository's private `.env` with no remote mode overrides.

### Restrict access first

Share **only hr** with Leena's individually verified Tailscale account. If her accepted account matches her confirmed employee email, merge this [grant](https://tailscale.com/docs/reference/syntax/grants) into the existing policy. Otherwise substitute her confirmed Tailscale login here and in the mapping.

```json
{"grants":[{"src":["leena.jobmitra@gmail.com"],"dst":["100.90.102.20"],"ip":["tcp:443"]}]}
```

[Shared machine rules](https://tailscale.com/docs/features/sharing) can use the recipient email. Grants and ACLs are additive. Remove overlapping wildcard, default allow-all, group and shared-user permissions affecting this recipient. Keep unrelated administrator access. The recipient's tailnet must also permit the connection. This grant limits the destination device and port but covers all the user's devices. For a single approved source device, use its verified Tailscale IP as the sole source selector where supported and retain the employee login check. Combining source selectors grants either one. For external users whose devices you cannot constrain, require device controls in their tailnet or use a managed account before allowing device-restricted access.

Verify effective access from her device to HR only on TCP 443. Deny SSH, PostgreSQL, RDP, SMB, 8000, 8010, 18000, other administration and subnet routes, including alternate IPv6 paths. Verify an unrelated user has no access. Enable MagicDNS and tailnet HTTPS certificates if approved. Never enable Funnel.

### Provision and configure

Run in the same console after reconnecting manually. This uses the existing Leena mapping, obtains the real browser origin and prompts for a **new private Jobmitra passphrase**. Provide it through an approved password manager. The previous Quick Pilot credential belongs to its temporary lease.

```powershell
$state = tailscale status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $state.BackendState -ne 'Running' -or $state.Self.TailscaleIPs -notcontains '100.90.102.20') { throw 'Check HR Tailscale status' }
$dns = $state.Self.DNSName.TrimEnd('.').ToLowerInvariant()
if ($dns -notmatch '^hr\.[a-z0-9-]+\.ts\.net$') { throw 'Check HR MagicDNS name' }
$origin = "https://$dns"
function Get-PilotValue([string]$Key) {
    $lines = @(Get-Content -LiteralPath .\.env | Where-Object { $_ -match "^\s*$Key\s*=" })
    if ($lines.Count -ne 1) { throw "Check $Key in the private service file" }
    return ($lines[0] -split '=',2)[1].Trim().Trim('"').Trim("'").ToLowerInvariant()
}
$email = Get-PilotValue 'JOBMITRA_QUICK_PILOT_EMAIL'
$id = [guid](Get-PilotValue 'JOBMITRA_QUICK_PILOT_STAFF_ID')
if ($email -ne 'leena.jobmitra@gmail.com' -or $id -eq [guid]::Empty) { throw 'Check employee identity' }
$login = (Read-Host 'Confirmed Tailscale login of the accepted share recipient').Trim().ToLowerInvariant()
$mapping = "$login|$email|$id"
.\scripts\tailscale-employee.ps1 -Mapping $mapping
@"
JOBMITRA_QUICK_PILOT_ENABLED=false
JOBMITRA_REMOTE_ACCESS_ENABLED=false
JOBMITRA_REMOTE_ACCESS_PORT=8010
JOBMITRA_TAILSCALE_ENABLED=true
JOBMITRA_TAILSCALE_ORIGIN=$origin
JOBMITRA_TAILSCALE_EMPLOYEES=$mapping
"@
```

Apply the printed six lines to the private `.env` once, replacing matching keys. Preserve every other setting, including the Quick Pilot email and UUID. Keep the file private. The three new defaults in `.env.example` are `JOBMITRA_TAILSCALE_ENABLED=false`, `JOBMITRA_TAILSCALE_ORIGIN=` and `JOBMITRA_TAILSCALE_EMPLOYEES=`. Add employees with separate `login|email|uuid` values joined by commas without spaces, one provisioning call per mapping and separate network approval. Use unique lowercase logins, addresses and canonical UUIDs.

```powershell
Restart-Service JobmitraV12Performance
Get-Service JobmitraV12Performance
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health/live).StatusCode
Get-NetTCPConnection -State Listen -LocalPort 8010 | Select-Object LocalAddress,OwningProcess
```

Proceed only after HTTP 200 and confirmation that Jobmitra alone listens on **127.0.0.1:8010**. If a different process owns the port, stop. Start private Serve and read the browser URL.

```powershell
tailscale serve --bg --https=443 http://127.0.0.1:8010
tailscale serve status
tailscale funnel status
"$origin/workspace-v12/jobs"
```

Leena installs Tailscale on her approved, untagged device, signs in with her own account, accepts the HR share and opens the printed HTTPS URL in a full browser. Check the certificate, sign in with her Jobmitra email and passphrase, confirm the dashboard and sign out. Verify logout blocks access. Check the staff ID and result in `C:\Program Files\JobmitraTailscale\audit.jsonl`. No business writes are needed.

One session per employee expires after 30 minutes idle or eight hours total. Service restarts clear sessions. Serve restarts retain the per-employee salted PBKDF2 verifier in the protected directory. The verifier is checked on each request. A new login replaces the prior session.

### Revoke or roll back

For one employee, use her exact mapping from the private file and remove her grant/share. This removes only her verifier. Reissue with a new passphrase if required.

```powershell
.\scripts\tailscale-employee.ps1 -Mapping $mapping -Revoke
```

For shutdown and rollback, stop only this HTTPS listener.

```powershell
tailscale serve --bg --https=443 off
tailscale serve status
```

Set `JOBMITRA_TAILSCALE_ENABLED=false`, restore the prior remote settings from the protected backup and restart `JobmitraV12Performance`. Verify LAN health again. If code rollback is needed, restore the recorded deployment revision using the approved release procedure before restarting. Leave raw TCP forwarding off. Preserve audit files and office data.
