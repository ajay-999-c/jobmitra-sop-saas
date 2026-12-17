"""Explicit LocalSystem OAuth storage check / DPAPI enrollment. No email or DB writes.

Default: read-only check of the configured storage mode, without token refresh.
--provision reads two operator-supplied, protected plaintext files and creates new
encrypted configured files. Existing destinations and source files are never replaced.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jobmitra.core.config import get_settings  # noqa: E402
from jobmitra.modules.email_studio import gmail_service as gmail  # noqa: E402
from jobmitra.modules.email_studio import gmail_windows as windows  # noqa: E402


def run(settings, *, client_source=None, token_source=None, refresh_check=False):
    if sys.platform != "win32" or settings.gmail_deployment != "windows_office":
        raise gmail.GmailError("Use explicit Windows Office deployment under LocalSystem.")
    # Check policy even while the administrator correctly keeps sending disabled.
    gmail.validate_configuration(settings.model_copy(update={"gmail_enabled": True}))
    client, token = windows.paths(settings)
    mode = windows.storage_mode(settings)
    vault = windows.Vault(storage=mode)
    if client_source is not None:
        if mode != "dpapi":
            raise gmail.GmailError("Plaintext JSON uses existing files; enrollment is unnecessary.")
        source_client, source_token = (
            windows.location(client_source),
            windows.location(token_source),
        )
        if {source_client, source_token} & {client, token} or source_client == source_token:
            raise gmail.GmailError("Provisioning sources must be separate from destinations.")
        client_value, token_value = (
            json.loads(vault.bytes(source_client)),
            json.loads(vault.bytes(source_token)),
        )
        if not isinstance(client_value, dict):
            raise gmail.GmailError("Invalid installed-app OAuth client.")
        gmail.validate_oauth_pair(client_value.get("installed", {}), token_value)
        # Both destinations must be absent before any creation. Native CREATE_NEW
        # remains authoritative if a destination appears concurrently.
        for destination in (client, token):
            vault.require_absent(destination)
        vault.publish(client, client_value)
        vault.publish(token, token_value)
    client_value, token_value = vault.read(client), vault.read(token)
    gmail.validate_oauth_pair(client_value.get("installed", {}), token_value)
    if refresh_check:
        gmail.credentials(settings)  # Explicit optional refresh; never sends email.
    return {
        "status": "PASS",
        "identity": "LocalSystem",
        "encryption": "DPAPI CurrentUser" if mode == "dpapi" else "None (private NTFS JSON)",
        "storage_mode": mode,
        "private_ntfs_validation": "PASS",
        "send_scope_only": token_value["scopes"] == [gmail.SCOPE],
        "token_refresh_checked": refresh_check,
        "email_attempted": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provision", action="store_true")
    parser.add_argument("--credentials-source")
    parser.add_argument("--token-source")
    parser.add_argument(
        "--refresh-check",
        action="store_true",
        help="Explicitly allow token refresh and encrypted persistence; never sends email",
    )
    args = parser.parse_args()
    if args.provision != bool(args.credentials_source and args.token_source) or (
        not args.provision and (args.credentials_source or args.token_source)
    ):
        parser.error("--provision requires both source paths; default execution is read-only")
    try:
        result = run(
            get_settings(),
            client_source=args.credentials_source,
            token_source=args.token_source,
            refresh_check=args.refresh_check,
        )
    except (gmail.GmailError, *windows.STORAGE_ERRORS):
        print(
            "FAIL: Windows Gmail credential/policy validation failed; "
            "verify the private paths, LocalSystem, NTFS ACLs and OAuth pair. "
            "No email or database operation was attempted."
        )
        raise SystemExit(1) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
