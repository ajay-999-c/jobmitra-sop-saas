# Optional authenticated remote website ingress

Status: implemented with configuration placeholders, **disabled by default**.
No office ENV, Windows service, Cloudflare resource or database is changed by
installing this code. Do not enable production until the activation gates below pass.

## Protected Quick Tunnel employee pilot

This is a separate, disabled mode for a single authorized employee. All sections
below this pilot guide describe the existing named Access JWT deployment.
[Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
are temporary development endpoints. The [2026.12.2 connector](https://github.com/cloudflare/cloudflared/blob/2026.12.2/quicktunnelauth/session.go)
uses a local HMAC cookie with no employee identity. Jobmitra authenticates the
employee separately and never accepts a forwarded identity or a shared editor key.

After security review and explicit deployment approval, set only these values in
the existing Windows service ENV. Use the approved active staff UUID and exact
Gmail address. A blank directory email requires explicit administrator pairing
through these settings. Conflicting or reassigned email addresses block access.

~~~dotenv
JOBMITRA_REMOTE_ACCESS_ENABLED=false
JOBMITRA_REMOTE_ACCESS_PORT=8010
JOBMITRA_QUICK_PILOT_ENABLED=true
JOBMITRA_QUICK_PILOT_EMAIL=replace-with-confirmed-address
JOBMITRA_QUICK_PILOT_STAFF_ID=replace-with-active-uuid
~~~

Keep Office LAN enabled and direct local editing disabled. Keep NSSM under
LocalSystem with one worker and proxy headers disabled. The approved release
restart loads the same app, pools, authorization and storage on the loopback
socket. Without the temporary authorization file it refuses access. Daily use
does not restart the service. Never tunnel port 8000.

From the checkout in elevated Windows PowerShell 5.1, use the approved cloudflared
2026.12.2 installation. Use the same email address as in the service ENV.

~~~powershell
.\scripts\quick-pilot.ps1 Start -Email 'replace-with-confirmed-address'
# In a second elevated console
.\scripts\quick-pilot.ps1 Status
.\scripts\quick-pilot.ps1 Stop
~~~

Generate a unique random passphrase of 8–128 characters in a password manager.
Prefer a longer passphrase and share it privately with this employee. Enter it at the masked Start prompt.
Keep the console open. Share only the displayed HTTPS URL through a separate
channel. The employee completes Cloudflare email PIN verification, then signs
in with the approved email and Jobmitra passphrase. Never enter a Google password.
A fresh login replaces the previous session. The session expires after 30 minutes
without authenticated requests or eight hours total. Sign out ends the Jobmitra
session. The connector's separate email session can persist until the tunnel ends.

The pilot grants the existing operational editor capability, including private
documents, Gmail sending, employee management and payments. Supervisor actions
remain restricted. Pilot access is broad and a compromised employee session can
perform real business operations. Existing business audit fields are supplemented
by staff UUID, UTC time, method, route template and status in the protected
C:\Program Files\JobmitraQuickPilot\audit.jsonl file. Retain and review that log.

Stop revokes the temporary file. The foreground controller ends its own connector.
A lost heartbeat invalidates the authorization within 20 seconds. Previously
started work may still complete. Start again with a new secret and URL. For
permanent rollback, Stop, set JOBMITRA_QUICK_PILOT_ENABLED=false and restart
JobmitraV12Performance during an approved window. Keep the audit file.
No migrations, new inbound firewall rules or Cloudflare account are required.

## Named Access JWT mode

### Root cause and existing authorization

`core/office_lan.py:OfficeLANGuard` calls `OfficePolicy.allows()`. The latter
requires an allowed direct socket peer, a permitted Host and no forwarding
headers. A tunnel request therefore correctly fails with `Office LAN access
requires a direct connection from an allowed office network.` Configuration is
`JOBMITRA_OFFICE_LAN_ENABLED`, `JOBMITRA_OFFICE_LAN_CIDRS` and optional
`JOBMITRA_OFFICE_LAN_HOSTS`. Expanding those lists or enabling Uvicorn's trust of
proxy headers is not a remote authentication solution.

Office mode intentionally grants shared office authorization. The current app
does not have individual employee login/RBAC: it has signed operator/supervisor
capability sessions, declared audit names and separate employee/recruiter data.
Recruiter assignment does not authenticate an employee. There is no existing
`/login` page to redirect to. The Cloudflare OTP page is the external login gate;
the existing workspace editing unlock remains required remotely. No new login UI
or automatic mapping of an email address to staff/supervisor authority is added.

## Boundary

```text
Office client --> 192.168.1.51:8000 --> unchanged direct OfficePolicy

Remote browser --> HTTPS + Cloudflare Access email OTP
               --> named Tunnel --> http://127.0.0.1:8010
               --> signed Access assertion validation
               --> SAME FastAPI application and database pools
               --> existing capability/session and business validation
```

The remote socket is always bound to IPv4 loopback, with proxy-header processing
disabled. Every remote page, API, static asset, download and health route requires
one signed `Cf-Access-Jwt-Assertion`. The validator pins the configured HTTPS team
certificate endpoint, RS256, exact issuer, application audience, app-token type,
subject, lifetime and not-before, and the explicit email allowlist. Missing,
expired, forged, wrong-audience and service assertions fail closed. Cookies,
plain email headers, socket addresses and forwarded IPs cannot replace this proof.
Certificate fetches use TLS verification, no redirects/environment HTTP proxy,
bounded response size/time and bounded caching/rotation attempts. Failures return
a sanitized 403 without logging assertions, credentials or employee details.

After validation only an in-process marker permits passage through the LAN guard.
It **never** sets the shared Office LAN authorization flag. Remote writes require
the existing signed editing capability, and supervisor operations still require
the supervisor capability. This applies globally to remote mutations, including
legacy APIs. Existing route-specific validation remains active. Gmail's separate
direct-Office-LAN send authorization is unchanged: remote sending is not enabled
by this feature. Remote preview/copy remains available where already supported.

The public Host must match one configured HTTPS origin. Scheme is reconstructed
from that configuration, not `X-Forwarded-Proto`. Forwarding and Cloudflare
identity headers are removed after validation. Remote mutations additionally
require the exact Origin and existing `X-Jobmitra-UI: 1` header; cross-origin
requests are rejected. The current capability cookie is Secure, HttpOnly and
SameSite=Strict over this ingress. Application redirects retain public HTTPS.
No permissive CORS is added. Responses are private/no-store with no-referrer.

The extra Uvicorn socket is started inside the existing lifespan with its own
lifespan disabled. There is no second app instance, scheduler, migration, database
pool or background-job startup. The main process owns shutdown signals. Use one
worker and no reload, as on the existing NSSM deployment. A port conflict or
invalid enabled configuration fails startup; disabled mode opens no extra socket.
Resume/proposal limits, path/ownership/security checks, streaming downloads,
canonical ownership, stale updates, eligibility and idempotency are unchanged.
No TCP forwarding, private-network routes, PostgreSQL or Windows-management
services are published by this implementation.

## Why the existing Quick Tunnel is not activated

[Protected Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
can perform email OTP, but the connector verifies its process-local session and
removes that cookie before proxying. It does not supply the ordinary application
Access JWT. See the official connector's
[session implementation](https://github.com/cloudflare/cloudflared/blob/master/quicktunnelauth/session.go).
Do not invent a team issuer/AUD from its hostname, reuse an unverified email
header, or proxy the existing Quick Tunnel to the LAN port. A Quick Tunnel will
remain rejected here, even after its OTP succeeds. Its URL also changes after
restart and it has no production uptime guarantee.

Use a named Tunnel and a self-hosted Access application with an email-OTP Allow
policy for `leena.jobmitra@gmail.com`, no Bypass or Service Auth alternative, and
coverage for the entire hostname including `/api`, `/static` and downloads.
Configure a short reviewed session duration and revoke sessions when access is
withdrawn. Origin validation follows Cloudflare's
[application JWT guidance](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/).

## Configuration (not activation)

Both tracked ENV examples contain:

```dotenv
JOBMITRA_REMOTE_ACCESS_ENABLED=false
JOBMITRA_REMOTE_ACCESS_PORT=8010
JOBMITRA_REMOTE_ACCESS_ORIGIN=https://replace-with-reviewed-hostname.example
JOBMITRA_REMOTE_ACCESS_ISSUER=https://replace-team.cloudflareaccess.com
JOBMITRA_REMOTE_ACCESS_AUDIENCE=replace-with-access-application-aud-tag
JOBMITRA_REMOTE_ACCESS_EMAILS=leena.jobmitra@gmail.com
```

Keep the existing PostgreSQL settings and schema, storage roots/ACLs and Gmail
configuration. Remote mode requires `JOBMITRA_OFFICE_LAN_ENABLED=true` and
`JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=false`. Do not replace the private ENV
file with an example. The issuer is the exact `https://TEAM.cloudflareaccess.com`
value; the AUD is the Access application's 64-character hexadecimal tag, not the
tunnel UUID. The origin is one stable public HTTPS hostname without a path/port.
The allowlist accepts exact emails, not domains or wildcards.

Private `JOBMITRA_UNIFIED_V12_OPERATOR_TOKEN` and, only if approved,
`JOBMITRA_UNIFIED_V12_SUPERVISOR_TOKEN` continue defining the editing capabilities.
If no operator token is configured, OTP-authenticated remote users can view the
workspace but cannot mutate records. There is no default editing password. Have
the administrator supply the existing authorized capability privately; do not
publish it, put it in Cloudflare headers, or grant supervisor authority merely
because Leena is in the email allowlist.

## Windows commands and activation gates

These commands are a runbook, **not permission to activate now**. The implementation
is a local checkpoint until a separate push/deployment is approved. Run update
commands only once that reviewed commit is available on the remote branch.

Administrator PowerShell, existing checkout:

```powershell
Set-Location 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas'
git status --short
git branch --show-current
# Stop if there are unrelated tracked changes or the branch differs.
git pull --ff-only origin feature/unified-workspace-v12
uv sync --locked
.\.venv\Scripts\python.exe -c "from jobmitra.core.config import get_settings; from jobmitra.core.remote_access import RemotePolicy; p=RemotePolicy.from_settings(get_settings()); print('Remote enabled:',p.enabled)"
```

Leave ENABLED=false during preparation. Obtain the public hostname, team issuer
and AUD through the administrator's own Cloudflare account. This need not use
`jobmitra.com`, but direct named-Tunnel public routing requires a domain the
administrator can manage on Cloudflare. Creating a named Tunnel alone is not a
public hostname or an Access application.

For a locally managed named Tunnel, store the **existing** tunnel JSON credentials
and configuration outside Git, for example under
`D:\JobmitraData\secrets\cloudflared`. Apply the existing private-secret storage
practice (SYSTEM ownership, protected ACL, SYSTEM/Administrators only); do not
copy account-wide `cert.pem` to the application or share tunnel credentials with
the employee. A remotely managed Tunnel can instead use its existing service
and dashboard route; do not replace its token or create another tunnel.

Minimal private named-Tunnel YAML, with real non-secret IDs/host substituted:

```yaml
tunnel: REPLACE_EXISTING_TUNNEL_UUID
credentials-file: D:/JobmitraData/secrets/cloudflared/REPLACE_EXISTING_TUNNEL_UUID.json
ingress:
  - hostname: REPLACE_REVIEWED_PUBLIC_HOSTNAME
    service: http://127.0.0.1:8010
    originRequest:
      httpHostHeader: REPLACE_REVIEWED_PUBLIC_HOSTNAME
  - service: http_status:404
```

Cloudflare **origin URL: `http://127.0.0.1:8010`**, not the LAN address/port8000.
For dashboard-managed configuration, use this exact origin and public Host as
the single published application. Do not add catch-all LAN or TCP routes.
Do not set `noTLSVerify` or open port8010 in Windows Firewall/router.

Read-only YAML validation, locally managed Tunnel:

```powershell
$CF = (Get-Command cloudflared.exe -ErrorAction Stop).Source
$Config = 'D:\JobmitraData\secrets\cloudflared\config.yml'
& $CF tunnel --config $Config ingress validate
& $CF tunnel --config $Config ingress rule 'https://REPLACE_REVIEWED_PUBLIC_HOSTNAME/workspace-v12/companies'
```

Before production activation, test signed Access assertions against an isolated
development store and private document roots on Windows. Verify Leena's OTP,
an unauthorized email, missing/forged/expired assertions, cookies/redirects,
registration, upload/download and supervisor denial. Do not use actual office
records as write-test fixtures. The tests in `tests/test_remote_access.py` are
synthetic; they are not native Windows or live Cloudflare acceptance results.

Only **after** those checks and separate activation approval: update the actual
NSSM-loaded private ENV with the real values and ENABLED=true. Inspect NSSM's
AppEnvironment/AppEnvironmentExtra for overrides without printing private values.
Do not change DB configuration. Retain the existing service Python and working
directory. The supported application command remains:

```powershell
.\.venv\Scripts\python.exe -m uvicorn jobmitra.main:app --app-dir src --host 0.0.0.0 --port 8000 --workers 1 --no-access-log --no-proxy-headers
```

This is the NSSM application/arguments pattern, not a command to start a second
manual copy while the service is running. Preserve the actual ENV-loading
arguments if present. There is no need for a second Uvicorn service. Add
`--no-proxy-headers` to the reviewed existing service arguments if absent; never
set `--forwarded-allow-ips=*`.

Post-approval service checks:

```powershell
Restart-Service JobmitraV12
Get-Service JobmitraV12
Get-NetTCPConnection -State Listen -LocalPort 8000,8010 |
  Select-Object LocalAddress,LocalPort,OwningProcess
# 8010 must be 127.0.0.1 and have the same PID as the main application listener.
Invoke-RestMethod 'http://192.168.1.51:8000/health/live'
# Expect 403 from the unauthenticated private ingress, not an unguarded health page:
curl.exe --noproxy '*' -i -H 'Host: REPLACE_REVIEWED_PUBLIC_HOSTNAME' http://127.0.0.1:8010/health/live
```

For an already installed named-Tunnel connector, use its existing service and
private configuration. If it is currently manual, this separate reviewed NSSM
example supports reconnecting automatically after the server starts (no token in
the arguments):

```powershell
# Only after approval; stop if this service name already exists.
if (Get-Service JobmitraTunnel -ErrorAction SilentlyContinue) { throw 'Review existing connector service first.' }
$CF = (Get-Command cloudflared.exe -ErrorAction Stop).Source
nssm install JobmitraTunnel $CF 'tunnel --config "D:\JobmitraData\secrets\cloudflared\config.yml" run REPLACE_EXISTING_TUNNEL_UUID'
nssm set JobmitraTunnel ObjectName LocalSystem
nssm set JobmitraTunnel Start SERVICE_AUTO_START
nssm set JobmitraTunnel DependOnService JobmitraV12
nssm set JobmitraTunnel AppExit Default Restart
Start-Service JobmitraTunnel
```

The employee opens `https://REPLACE_REVIEWED_PUBLIC_HOSTNAME/` in their browser.
No employee VPN, DNS changes, exit node or internet-traffic routing is involved.
Stopping the office server at 7 PM makes the website unavailable. On morning
boot, existing NSSM auto-start plus the connector service reconnects the same
named Tunnel/hostname. This does not make the website available while powered off.

## Rollback

Stop the dedicated connector service first, or remove only this published
application route from an existing shared connector. Do not stop a shared
connector without reviewing its other applications. Set only
`JOBMITRA_REMOTE_ACCESS_ENABLED=false` in the actual loaded ENV (and remove any
NSSM override of that flag), then restart JobmitraV12 in an approved window.

```powershell
# Only if JobmitraTunnel is the dedicated connector created above:
Stop-Service JobmitraTunnel
Set-Service JobmitraTunnel -StartupType Disabled
# Edit the actual service ENV: JOBMITRA_REMOTE_ACCESS_ENABLED=false
Restart-Service JobmitraV12
Invoke-RestMethod 'http://192.168.1.51:8000/health/live'
Get-NetTCPConnection -State Listen -LocalPort 8010 -ErrorAction SilentlyContinue
# Expect no 8010 listener; direct office access remains unchanged.
```

Revoke the Access application's active sessions and disable its remote route if
appropriate. No migration, database restoration, credential rotation or Git
reset is needed for this rollback. Preserve existing Cloudflare credentials.

## Domain-independent assessment (not deployed)

| Option | Browser-only / restart | Cost and security finding |
| --- | --- | --- |
| Named Tunnel + self-hosted Access | Yes; stable hostname and automatic reconnect | Appropriate to this ingress, but direct public routing needs a manageable Cloudflare domain; not necessarily jobmitra.com |
| Protected Quick Tunnel | Browser OTP; reconnect creates a new URL | Free temporary option, but lacks the application JWT used here and is not a drop-in activation path |
| Access-protected workers.dev + Workers VPC Service + existing named Tunnel | Technically domain-independent; browser-only with a stable Worker URL | Plausible separate design, currently free beta within free Worker quotas; no permanent zero-cost guarantee |
| ngrok free development domain + OAuth | Domain-independent, browser-only; agent can auto-start | Currently limited to 3 OAuth/OIDC monthly identities, 1GB outbound and 20,000 requests/month; requires a separately reviewed origin-auth boundary |
| Tailscale Funnel alone | Browser-only stable HTTPS | Public ingress is not employee authentication; Personal free plan is non-commercial, so do not treat it as a free business solution |

The Worker alternative does not need DNS access to jobmitra.com. Use a
hostname-based self-hosted Access application on the exact Worker URL, forward
the signed application assertion, preserve that public Host and use a **VPC
Service scoped only to `127.0.0.1:8010`** through the existing connector. Avoid a
VPC Network binding that exposes arbitrary office destinations. The application
still verifies the issuer, AUD and email; a Worker cannot replace that with a
plain identity header. Origin binding, forwarding behavior, upload limits and
Access assertion forwarding need their own prototype/acceptance test. No Worker,
VPC configuration or account resource is included or activated by this change.

Sources checked December 1, 2026:
[named-Tunnel requirements](https://developers.cloudflare.com/tunnel/get-started/),
[workers.dev Access](https://developers.cloudflare.com/workers/configuration/cloudflare-access/),
[Workers VPC Services, currently free beta](https://developers.cloudflare.com/workers-vpc/configuration/vpc-services/),
[VPC fetch Host behavior](https://developers.cloudflare.com/workers-vpc/api/),
[Worker pricing](https://developers.cloudflare.com/workers/platform/pricing/),
[ngrok free limits](https://ngrok.com/docs/pricing-limits),
[Tailscale plans and commercial-use restriction](https://tailscale.com/pricing).

## Verification and limitations

Focused verification passed: 51 remote-ingress/configuration/workflow checks,
plus 58 existing Office LAN and Windows Gmail regression cases. Ruff, syntax,
Git whitespace and approved generated-source checks passed. The immutable
approved reference HTML checksum remains unchanged. No full test suite was run.

Regression tests cover existing LAN access, protected capability sessions,
supervisor denial, signed/forged/expired/wrong-issuer/audience/email assertions,
same-origin/Host/header spoofing, all-page/static/API protection, real private
listener startup/shutdown with one lifespan, uploads/downloads and existing
recruitment workflows. Certificates and assertions are synthetic; no real OTP,
office DB write or live Gmail send is performed. Use the existing google-auth
RS256 verifier; no dependency or OAuth/Gmail configuration changes are needed.

Native Windows/NSSM, actual Cloudflare policy/keys and live remote browser tests
remain blocked until the account/hostname/Access application exists. No real
production access is claimed. Immediate revocation depends on Access session
revocation and JWT expiry (the origin checks the token on each request, not a
remote introspection API); keep sessions short and remove the local allowed email
and restart if urgent revocation is needed. Existing audit names and capability
roles remain shared/declared; this is not a new employee RBAC system.
