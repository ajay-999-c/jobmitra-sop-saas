"""Windows-only companion to jobmitra-storage-acl.ps1. No database or mail calls."""

import argparse
import base64
import ctypes as c
import hashlib
import json
import os
import re
import struct
import sys
import traceback
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

D = c.c_uint32
P = c.c_void_p
FULL = 0x1F01FF
stage = "startup"


def require(ok):
    if not ok:
        raise RuntimeError("unsafe or changed storage")


def settings(repo, service):
    import winreg

    from dotenv import dotenv_values

    def registry(key):
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as h:
            return dict(winreg.EnumValue(h, i)[:2] for i in range(winreg.QueryInfoKey(h)[1]))

    def overrides(rows):
        return dict(line.split("=", 1) for line in rows if "=" in line)

    base = rf"SYSTEM\CurrentControlSet\Services\{service}"
    svc = registry(base)
    nssm = registry(base + r"\Parameters")
    require(svc["ObjectName"].lower() == "localsystem")
    require(Path(os.path.expandvars(nssm["AppDirectory"])) == repo)
    env = registry(r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
    env.update(overrides(svc.get("Environment", [])))
    if "AppEnvironment" in nssm:
        env = overrides(nssm["AppEnvironment"])
    env.update(overrides(nssm.get("AppEnvironmentExtra", [])))
    values = dict(dotenv_values(repo / ".env", interpolate=False))
    found = re.search(r'--env-file(?:=|\s+)(?:"([^"]+)"|(\S+))', nssm.get("AppParameters", ""))
    if found:
        file = repo / (found[1] or found[2])
        require(file.is_file())
        values.update(dotenv_values(file, interpolate=False))
    values.update(env)
    return {k.upper(): v for k, v in values.items() if v}


def bind():
    api.bind(api.a, "GetSecurityDescriptorLength", [P], D)
    api.bind(api.a, "SetKernelObjectSecurity", [P, D, P], c.c_int)
    api.bind(api.a, "LookupPrivilegeValueW", [P, c.c_wchar_p, P], c.c_int)
    api.bind(api.a, "AdjustTokenPrivileges", [P, D, P, D, P, P], c.c_int)


def restore_privilege():
    # Required to restore an owner SID that no longer belongs to the new machine.
    token = P()
    api.check(api.a.OpenProcessToken(api.k.GetCurrentProcess(), 0x28, c.byref(token)))
    try:
        privileges = (D * 4)(1, 0, 0, 2)
        api.check(api.a.LookupPrivilegeValueW(None, "SeRestorePrivilege", c.byref(privileges, 4)))
        c.set_last_error(0)
        api.check(api.a.AdjustTokenPrivileges(token, 0, privileges, 0, None, None))
        require(c.get_last_error() == 0)
    finally:
        api.k.CloseHandle(token)


@contextmanager
def private_sd(directory):
    descriptor = P()
    flags = "OICI" if directory else ""
    sddl = f"O:BAD:P(A;{flags};FA;;;SY)(A;{flags};FA;;;BA)"
    api.check(
        api.a.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, c.byref(descriptor), None
        )
    )
    try:
        yield descriptor
    finally:
        api.k.LocalFree(descriptor)


def snapshot(h):
    owner, acl, sd = P(), P(), P()
    api.check(
        api.a.GetSecurityInfo(h, 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(sd)) == 0
    )
    try:
        return base64.b64encode(c.string_at(sd, api.a.GetSecurityDescriptorLength(sd))).decode()
    finally:
        api.k.LocalFree(sd)


def policy(encoded):
    # Self-relative descriptors can repack unused group bytes on owner changes.
    # Compare exactly the owner SID, DACL control bits and complete ACL, not offsets.
    raw = base64.b64decode(encoded, validate=True)
    revision, _, control, owner, _, _, acl = struct.unpack_from("<BBHIIII", raw)
    require(revision == 1 and control & 0x8000 and owner and acl)
    owner_size = 8 + 4 * raw[owner + 1]
    acl_size = struct.unpack_from("<H", raw, acl + 2)[0]
    require(acl_size >= 8 and len(raw) >= max(owner + owner_size, acl + acl_size))
    return control & 0x150C, raw[owner : owner + owner_size], raw[acl : acl + acl_size]


def issues(details, strict=True):
    rules = details["rules"]
    trusted = {win.SYSTEM, win.ADMINS}
    result = []
    if details["owner_sid"] not in trusted:
        result.append("owner")
    if strict and not details["protected"]:
        result.append("unprotected")
    if details["null_dacl"] or not rules:
        result.append("empty")
    if any(r["type"] != 0 for r in rules):
        result.append("manual_review")
    if any(
        r["type"] == 0
        and int(r["mask"], 16)
        and r["sid"] not in (trusted if strict else trusted | {"S-1-3-4"})
        for r in rules
    ):
        result.append("foreign_allow")
    for sid, label in [(win.SYSTEM, "system"), (win.ADMINS, "admins")]:
        if not any(
            r.get("sid") == sid
            and r["type"] == 0
            and not int(r["flags"], 16) & 8
            and int(r["mask"], 16) & FULL == FULL
            for r in rules
        ):
            result.append(label + "_not_full")
    return result


def identity(info):
    return [info.volume, info.index_high, info.index_low, info.created_high, info.created_low]


@contextmanager
def opened(path, directory, change=False):
    # Metadata only. Deny delete/rename and never follow a reparse point.
    access = win.READ_CONTROL | 0x80 | (0xC0000 if change else 0)
    flags = win.OPEN_REPARSE | (win.BACKUP if directory else 0)
    h = api.k.CreateFileW(str(path), access, 1 if directory else 3, None, 3, flags, None)
    api.check(h not in {None, P(-1).value})
    try:
        info = api.info(h, directory=directory)
        require(api.final(h).casefold() == str(path).casefold())
        yield h, identity(info)
    finally:
        api.k.CloseHandle(h)


def anchor(stack, root):
    drive, parts = win.path_parts(root)
    h = stack.enter_context(api.open(drive, directory=True))
    api.info(h, directory=True)
    api.volume(h)
    name = api.final(h)
    for part in parts[:-1]:
        name += "\\" + part
        stack.enter_context(opened(name, True))
    return name + "\\" + parts[-1]


def recognized(label, relative, directory):
    parts = relative.parts
    if not parts:
        return directory
    if label == "proposals":
        return (
            not directory
            and len(parts) == 1
            and bool(re.fullmatch(r"[a-f0-9-]{36}\.pdf", parts[0]))
        )
    if parts[0] not in {"original", "altered", "parsed"}:
        return False
    if len(parts) > 1 and not re.fullmatch(r"candidate_[0-9]+", parts[1]):
        return False
    if directory:
        return len(parts) <= 2
    return len(parts) == 3 and bool(
        re.fullmatch(r"[a-f0-9-]{32,36}\.(pdf|docx|json|html)", parts[2])
    )


def inventory(label, root, oauth_names=()):
    global stage
    stage = "audit_" + label
    counts, changes = Counter(), {}
    strict = label in {"resumes", "proposals"}
    with ExitStack() as stack:
        canonical = anchor(stack, root)

        def visit(relative, directory):
            path = str(Path(canonical) / relative)
            with opened(path, directory) as (h, ident):
                acl = diag.acl_details(api, h)
                counts["folders" if directory else "files"] += 1
                if (
                    label == "oauth"
                    and relative.parts
                    and relative.name.casefold() not in oauth_names
                ):
                    counts["ancillary"] += 1
                else:
                    problems = issues(acl, strict or label == "oauth")
                    counts.update(problems)
                    if strict:
                        if not recognized(label, relative, directory):
                            counts["unexpected"] += 1
                        if problems and set(problems) <= {"system_not_full", "admins_not_full"}:
                            counts["manual_review"] += 1
                        if problems:
                            changes[str(relative)] = dict(
                                id=ident, folder=directory, sd=snapshot(h)
                            )
                        else:
                            win.private_acl(
                                acl["owner_sid"],
                                acl["protected"],
                                acl["policy_entries"],
                                win.SYSTEM,
                            )
                if directory:
                    with os.scandir(path) as entries:
                        for item in entries:
                            require(
                                not item.stat(follow_symlinks=False).st_file_attributes
                                & win.REPARSE
                            )
                            visit(relative / item.name, item.is_dir(follow_symlinks=False))

        visit(Path("."), True)
    print(label, dict(counts), "repair_candidates", len(changes), flush=True)
    return changes, counts


def backup_file(digest=None, data=None):
    global stage
    stage = "backup"
    folder = Path(os.environ["ProgramFiles"]) / "Jobmitra-Storage-ACL"
    with ExitStack() as stack:
        name = anchor(stack, folder)
        if data is not None and not folder.exists():
            sd = stack.enter_context(private_sd(True))
            attr = win.SecurityAttributes(c.sizeof(win.SecurityAttributes), sd, False)
            api.check(api.k.CreateDirectoryW(name, c.byref(attr)))
        h, _ = stack.enter_context(opened(name, True))
        require(not issues(diag.acl_details(api, h)))
        if data is not None:
            digest = hashlib.sha256(data).hexdigest()
        require(re.fullmatch("[0-9a-f]{64}", digest))
        path = name + "\\" + digest + ".json"
        if data is not None and not Path(path).exists():
            sd = stack.enter_context(private_sd(False))
            attr = win.SecurityAttributes(c.sizeof(win.SecurityAttributes), sd, False)
            f = api.k.CreateFileW(
                path,
                win.WRITE | win.READ_CONTROL,
                0,
                c.byref(attr),
                1,
                win.WRITE_THROUGH | win.OPEN_REPARSE,
                None,
            )
            api.check(f not in {None, P(-1).value})
            try:
                api.info(f)
                require(not issues(diag.acl_details(api, f)))
                api.write(f, data)
            finally:
                api.k.CloseHandle(f)
        with api.open(path) as f:
            api.info(f)
            require(not issues(diag.acl_details(api, f)))
            content = api.read(f, 16 * 1024 * 1024)
            require(hashlib.sha256(content).hexdigest() == digest)
        if data is not None:
            print("Verified backup SHA256", digest, flush=True)
        return json.loads(content)


def apply(roots, plan, rollback=False):
    global stage
    stage = "restore_privilege"
    restore_privilege()
    with ExitStack() as stack:
        pending = []
        stage = "preflight"
        for label, entries in plan.items():
            root = roots[label]
            require(root.name.lower() == label and len(root.parts) >= 3)
            canonical = anchor(stack, root)
            pinned = set()
            for key, row in entries.items():
                rel = Path(key)
                require(
                    not rel.anchor
                    and ".." not in rel.parts
                    and recognized(label, rel, row["folder"])
                )
                for parent in reversed(rel.parents):
                    if parent not in pinned:
                        stack.enter_context(opened(str(Path(canonical) / parent), True))
                        pinned.add(parent)
                h, ident = stack.enter_context(
                    opened(str(Path(canonical) / rel), row["folder"], True)
                )
                require(ident == row["id"])
                current = snapshot(h)
                if rollback:
                    if policy(current) == policy(row["sd"]):
                        continue
                    acl = diag.acl_details(api, h)
                    require(
                        not issues(acl)
                        and acl["owner_sid"] == win.ADMINS
                        and len(acl["rules"]) == 2
                        and all(
                            int(r["flags"], 16) == (3 if row["folder"] else 0)
                            and int(r["mask"], 16) == FULL
                            for r in acl["rules"]
                        )
                    )
                else:
                    require(policy(current) == policy(row["sd"]))
                pending.append((len(rel.parts), h, row, current))
        if not pending:
            print("No changes required")
            return
        if not rollback:
            backup_file(
                data=json.dumps(
                    dict(roots={k: str(v) for k, v in roots.items()}, plan=plan), sort_keys=True
                ).encode()
            )
        # Change only pinned objects after the entire plan has been backed up.
        stage = "rollback" if rollback else "repair"
        # Protect children first. Restore parents first so inherited grants are stable.
        pending.sort(key=lambda entry: entry[0], reverse=not rollback)
        for _, h, row, previous in pending:
            require(policy(snapshot(h)) == policy(previous))
            if rollback:
                original = base64.b64decode(row["sd"], validate=True)
                api.check(api.a.SetKernelObjectSecurity(h, 5, c.c_char_p(original)))
                require(policy(snapshot(h)) == policy(row["sd"]))
            else:
                with private_sd(row["folder"]) as sd:
                    api.check(api.a.SetKernelObjectSecurity(h, 5, sd))
                require(not issues(diag.acl_details(api, h)))
                api.private(h)
        print(stage, "verified objects", len(pending))


def main():
    global api, win, diag, stage
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("service")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--repair", action="store_true")
    mode.add_argument("--rollback")
    args = parser.parse_args()
    require(os.name == "nt" and args.repo.is_absolute() and re.fullmatch(r"[\w .-]+", args.service))
    sys.path[:0] = [str(args.repo / "src"), str(args.repo / "scripts")]
    import diagnose_windows_proposal_storage as diag

    from jobmitra.modules.ats_v2 import proposal_windows as win

    api = win.Win32()
    bind()
    stage = "configuration"
    cfg = settings(args.repo, args.service)
    roots = {
        "resumes": Path(cfg["JOBMITRA_ATS_V2_RESUME_STORAGE_ROOT"]),
        "proposals": Path(cfg["JOBMITRA_UNIFIED_V12_PROPOSAL_STORAGE_ROOT"]),
    }
    print("Running as LocalSystem", api.actor == win.SYSTEM)
    other = {}
    for key, label in [
        ("JOBMITRA_DOCUMENT_STORAGE_ROOT", "legacy"),
        ("JOBMITRA_CANDIDATE_INTAKE_ROOT", "inbox"),
    ]:
        if key in cfg:
            other[label] = Path(cfg[key])
    names = []
    for key in ["JOBMITRA_GMAIL_CREDENTIALS_FILE", "JOBMITRA_GMAIL_TOKEN_FILE"]:
        if key in cfg:
            path = Path(cfg[key])
            require(other.setdefault("oauth", path.parent) == path.parent)
            names.append(path.name)
            if key.endswith("TOKEN_FILE"):
                names.append(path.name + ".lock")
    all_roots = [*roots.values(), *other.values()]
    for root in all_roots:
        # Do not guess where a substituted or ambiguous directory might resolve.
        require("${" not in str(root) and "%" not in str(root))
        win.path_parts(root)
        require(sum(root.is_relative_to(r) for r in all_roots) == 1)
    for label, root in other.items():
        if root.exists():
            inventory(label, root, {n.casefold() for n in names})
            if label == "oauth":
                print(
                    "OAuth missing configured files",
                    sum(
                        not (root / name).is_file() for name in names if not name.endswith(".lock")
                    ),
                )
        else:
            print(label, "MISSING (audit only)")
    plan = {}
    for label, root in roots.items():
        require(not {"static", "templates"} & {p.lower() for p in root.parts})
        changes, counts = inventory(label, root)
        require(not counts["unexpected"] and not counts["manual_review"] and not counts["empty"])
        if changes:
            plan[label] = changes
    if args.rollback:
        backup = backup_file(args.rollback)
        require(backup["roots"] == {k: str(v) for k, v in roots.items()})
        apply(roots, backup["plan"], True)
    elif args.repair and plan:
        apply(roots, plan)
        for label, root in roots.items():
            remaining, counts = inventory(label, root)
            require(not remaining and not counts["unexpected"])
    elif plan:
        return 2
    else:
        print("V12 resumes and proposals: no changes required")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(
            "BLOCKED",
            stage,
            type(exc).__name__,
            "code",
            getattr(exc, "errno", None),
            "line",
            traceback.extract_tb(exc.__traceback__)[-1].lineno,
        )
        sys.exit(1)
