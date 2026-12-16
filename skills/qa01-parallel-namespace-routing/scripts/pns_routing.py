#!/usr/bin/env python3
"""QA01 parallel namespace tenant routing: inspect, and emit gated mutations.

  show    read the current tenant binding for every / one rtp namespace (safe)
  add     emit the commands to bind a tenant     (emits only, never executes)
  remove  emit the commands to unbind a tenant   (emits only, never executes)

This script NEVER mutates the VM. Every write path prints a command sequence for
a human to review and run, because the target nginx serves ALL of QA01 and a bad
config there is everyone's outage. Reads go over `tsh ssh` without sudo: most
generated configs are 0644. Three are 0600 root (rtp11/rtp14/rtp16 as of
2026-10-30); those report as unreadable rather than as "no tenants bound".
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from typing import NamedTuple

# --- pinned target ----------------------------------------------------------

TSH_CLUSTER = "iad0"
VM_HOST = "ngsslwebui01.qa01-mp-npe.nc1.iad0.nsscloud.net"
CONF_DIR = "/etc/nginx/conf.d"
NGINX_CONF = "/etc/nginx/nginx-sslwebui.conf"
PNS_SCRIPT = f"{CONF_DIR}/pns_setup.sh"

NS_ID_RE = re.compile(r"^rtp\d{1,2}$")
CONF_TEMPLATE = f"{CONF_DIR}/webui_proxy_{{ns}}.nginx.conf"
# Anchored on purpose: an unanchored match also hits `proxy_ssl_server_name`.
SERVER_NAME_GREP = r"^[[:space:]]*server_name[[:space:]]"

VALIDATE = f"sudo nginx -t -c {NGINX_CONF}"
RELOAD = "sudo supervisorctl signal HUP nginx"

# Printed wherever the script detects that this login cannot run sudo. Naming the
# permission matters more than naming the console: the request is for
# `qa01-mp-npe/root`, and asking Lumo for bare "sudo" gets the wrong thing.
SUDO_HELP = (
    "No sudo for this login on the QA01 nginx VM.\n"
    "Request the `qa01-mp-npe/root` permission in Lumo (the SSH permission for\n"
    "qa01-mp-npe, shown as `SSH: qa01-mp-npe/root`), then re-login with tsh.\n"
    "Put the reason in the business-justification field: what you are changing\n"
    "on the VM and why. Without it the nginx -t dry run and the reload cannot\n"
    "be run at all."
)


class Fail(Exception):
    pass


def assert_target() -> None:
    """Structural guard: this skill is scoped to the QA01 NPE nginx VM only."""
    if "prod" in VM_HOST or TSH_CLUSTER != "iad0" or "qa01-mp-npe" not in VM_HOST:
        raise Fail(
            "refusing to run: target host is not the QA01 NPE nginx VM. "
            "This skill must never be pointed at a production POP."
        )


def ssh(remote_cmd: str) -> str:
    assert_target()
    proc = subprocess.run(
        ["tsh", "ssh", "--cluster", TSH_CLUSTER, VM_HOST, "--", remote_cmd],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        hint = ""
        if "offline or does not exist" in err:
            hint = (
                "\nhint: this message also appears when the teleport profile is "
                "expired, and when --cluster is wrong. Run `tsh status`, then "
                "`tsh login --proxy=teleport.netskope.io` if needed. "
                "See references/teleport-access.md"
            )
        raise Fail(f"tsh ssh failed ({proc.returncode}): {err}{hint}")
    return proc.stdout


def validate_ns_id(ns_id: str) -> str:
    if not NS_ID_RE.match(ns_id):
        raise Fail(f"--ns-id must look like 'rtp12', got {ns_id!r}")
    return ns_id


_SUDO_CACHE: bool | None = None


def has_sudo() -> bool:
    """Whether this login can run sudo non-interactively on the VM.

    Probed separately from any read so that "cannot read" and "matched nothing"
    stay distinguishable. A teleport login is commonly unprivileged with a
    locked password, so this is a normal state, not an error.
    """
    global _SUDO_CACHE
    if _SUDO_CACHE is None:
        _SUDO_CACHE = ssh("sudo -n true 2>/dev/null && echo yes || echo no").strip() == "yes"
    return _SUDO_CACHE


class Binding(NamedTuple):
    tenants: list[str]
    # A config we cannot read is NOT a config with no tenants. Conflating the two
    # is how `show` reported every namespace as unbound for readers without sudo.
    unreadable: bool = False


def read_bindings(ns_id: str | None = None) -> dict[str, Binding]:
    """Return {ns_id: Binding} straight from the VM."""
    glob = f"webui_proxy_{ns_id}.nginx.conf" if ns_id else "webui_proxy_rtp*.nginx.conf"
    remote = (
        f'for f in {CONF_DIR}/{glob}; do '
        '[ -e "$f" ] || continue; '
        'b=$(basename "$f" .nginx.conf); '
        # Most generated configs are 0644. Three are 0600 root and need sudo,
        # which not every login holds. Readability is decided by `[ -r ]` and by
        # whether sudo works at all, never by grep's exit status: an anchored
        # grep legitimately finds nothing and also exits nonzero.
        'if [ -r "$f" ]; then '
        f'sn=$(grep -m1 -E {shlex.quote(SERVER_NAME_GREP)} "$f" 2>/dev/null '
        r"""| sed -e 's/^[[:space:]]*server_name[[:space:]]*//' -e 's/;[[:space:]]*$//'); st=ok; """
        "elif sudo -n true 2>/dev/null; then "
        f'sn=$(sudo -n grep -m1 -E {shlex.quote(SERVER_NAME_GREP)} "$f" 2>/dev/null '
        r"""| sed -e 's/^[[:space:]]*server_name[[:space:]]*//' -e 's/;[[:space:]]*$//'); st=ok; """
        "else sn=; st=unreadable; fi; "
        'echo "${b#webui_proxy_}|$st|$sn"; '
        "done"
    )
    out: dict[str, Binding] = {}
    for line in ssh(remote).splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        ns, status, sn = parts
        out[ns.strip()] = Binding(sn.split(), status.strip() == "unreadable")
    return out


# --- subcommands ------------------------------------------------------------


def cmd_show(args: argparse.Namespace) -> int:
    ns_id = validate_ns_id(args.ns_id) if args.ns_id else None
    bindings = read_bindings(ns_id)
    if not bindings:
        target = ns_id or "any rtp namespace"
        print(f"no nginx routing config found for {target} on {VM_HOST}")
        print("Nothing is bound, so those tenants fall through to qa01-mp-npe--webui.")
        return 1
    print(f"host: {VM_HOST} (cluster {TSH_CLUSTER})\n")
    unreadable: list[str] = []
    for ns in sorted(bindings):
        binding = bindings[ns]
        if binding.unreadable:
            unreadable.append(ns)
            tenants = ["(unreadable - config is 0600 root; needs sudo)"]
        else:
            tenants = binding.tenants or ["(none - suspicious, see nginx-internals.md)"]
        print(f"{ns}:")
        for t in tenants:
            print(f"    {t}")
    if unreadable:
        print(
            f"\n{len(unreadable)} config(s) unreadable as this login: "
            f"{' '.join(unreadable)}.\n"
            "'unreadable' is NOT 'no tenants bound'.\n\n" + SUDO_HELP
        )
    print(
        "\nSource of truth is the server_name line in "
        f"{CONF_TEMPLATE.format(ns='<ns>')}.\n"
        "A tenant listed here still needs a running pod in the matching namespace "
        "-> qa01-parallel-namespace-deploy verify."
    )
    return 0


def emit_header(action: str, ns_id: str) -> None:
    print(f"# {action} for {ns_id} on {VM_HOST}")
    print("# Review these before running. This script executed nothing.\n")


def emit_login() -> None:
    """Emit an interactive login rather than one-shot wrapped commands.

    Nested quoting through `tsh ssh -- '<cmd>'` turns a sed expression into
    unreadable '"'"' soup, and an unreviewable command defeats the whole point
    of emitting instead of executing. Log in, then run plain commands.
    """
    print("# 0. log in to the VM (run the rest ON the VM)")
    print(f"tsh ssh --cluster {TSH_CLUSTER} {VM_HOST}")
    print()


def warn_if_no_sudo() -> None:
    """Every command in a write sequence needs root; say so before they scroll by."""
    if not has_sudo():
        for line in SUDO_HELP.splitlines():
            print(f"# !! {line}")
        print()


def _require_readable(ns_id: str, existing: Binding | None, action: str) -> list[str]:
    """Refuse to guess at a binding we could not read.

    Treating an unreadable config as absent would have `add` announce a
    first-time generation (and lose the existing tenant list from the emitted
    command) and `remove` claim there is nothing to remove. Both are wrong in the
    one direction that matters -- straight at a live shared config.
    """
    if existing is not None and existing.unreadable:
        raise Fail(
            f"{ns_id}: config exists but is unreadable as this login, so the "
            f"current tenants cannot be checked before {action}.\n\n{SUDO_HELP}"
        )
    return list(existing.tenants) if existing is not None else []


def cmd_add(args: argparse.Namespace) -> int:
    ns_id = validate_ns_id(args.ns_id)
    if not args.emit:
        print(
            "This script never mutates the VM. Re-run with --emit to print the\n"
            "command sequence, then run it yourself after an AskUserQuestion gate."
        )
        return 3

    binding = read_bindings(ns_id).get(ns_id)
    existing = _require_readable(ns_id, binding, "adding a tenant")
    webui_address = args.webui_address or f"webui-{ns_id}.qa01-mp-npe-{ns_id}--webui"

    emit_header("Add tenant(s)", ns_id)
    if binding is None:
        print("# NOTE: no config exists yet for this ns-id -> FIRST-TIME generation.")
        print("#       The script refuses to overwrite pre-existing generated files.")
        if not args.apiv1_address:
            print("#       Pass --apiv1-address too if you need /api/v1/* routed;")
            print("#       it only takes effect at first-time generation.\n")
    else:
        print(f"# current server_name: {' '.join(existing)}")
        print("# append mode: existing tenants are preserved\n")
        already = [t for t in args.tenants if t in existing]
        if already:
            print(f"# ALREADY BOUND, nothing to do for: {' '.join(already)}\n")
            if len(already) == len(args.tenants):
                return 0

    setup = [
        f"sudo bash {PNS_SCRIPT}",
        f"--ns-id {ns_id}",
        f"--webui-address {webui_address}",
    ]
    if args.apiv1_address:
        setup.append(f"--apiv1-address {args.apiv1_address}")
    setup.append("--tenants " + " ".join(shlex.quote(t) for t in args.tenants))

    emit_login()
    warn_if_no_sudo()
    print("# 1. generate / append")
    print("  " + " \\\n    ".join(setup))
    print("\n# 2. dry run - MUST pass before reloading")
    print(f"  {VALIDATE}")
    print("\n# 3. AskUserQuestion gate here, showing the nginx -t output")
    print("\n# 4. reload (prints: nginx: signalled)")
    print(f"  {RELOAD}")
    print("\n# 5. confirm, back on your machine")
    print(f"python3 scripts/pns_routing.py show --ns-id {ns_id}")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    ns_id = validate_ns_id(args.ns_id)
    if not args.emit:
        print(
            "This script never mutates the VM. Re-run with --emit to print the\n"
            "command sequence, then run it yourself after an AskUserQuestion gate.\n"
            "Removal is a hand edit of a live root-owned config - the highest-risk\n"
            "operation in this skill. Read the emitted commands carefully."
        )
        return 3

    binding = read_bindings(ns_id).get(ns_id)
    existing = _require_readable(ns_id, binding, "removing a tenant")
    if binding is None:
        print(f"no config for {ns_id}; nothing to remove")
        return 1

    unknown = [t for t in args.tenants if t not in existing]
    survivors = [t for t in existing if t not in args.tenants]
    conf = CONF_TEMPLATE.format(ns=ns_id)

    emit_header("Remove tenant(s)", ns_id)
    print(f"# current server_name : {' '.join(existing)}")
    print(f"# removing            : {' '.join(args.tenants)}")
    print(f"# resulting           : {' '.join(survivors) if survivors else '(empty)'}\n")

    if unknown:
        print(f"# WARNING: not currently bound, check for a typo: {' '.join(unknown)}")
        print("#          A regex-form entry will not match a literal hostname here.\n")
    if not survivors:
        print(
            "# STOP: every tenant would be removed. An empty server_name is not a\n"
            "#       valid disabled state. Tear the namespace routing down instead:\n"
            f"#         sudo rm {conf}\n"
            f"#         sudo rm -rf {CONF_DIR}/pns_{ns_id}\n"
            f"#         {VALIDATE}\n"
            f"#         {RELOAD}\n"
            "#       See the 'Tear down' section in SKILL.md. Re-read the rm paths\n"
            "#       before running them."
        )
        return 2

    new_line = "    server_name         " + " ".join(survivors) + ";"

    emit_login()
    warn_if_no_sudo()
    print("# 1. back up (this backup is your rollback)")
    print(f"  sudo cp -p {conf} {conf}.bak.$(date +%Y%m%d%H%M%S)")
    print(f"  sudo ls -la {conf}.bak.*")
    print("\n# 2. rewrite the FIRST server_name line only. Check the diff after.")
    print(f"  sudo sed -i '0,/^[[:space:]]*server_name[[:space:]]/{{")
    print(f"    s|^[[:space:]]*server_name[[:space:]].*|{new_line}|")
    print(f"  }}' {conf}")
    print("\n#    Prefer a real editor if you are at all unsure:")
    print(f"  sudo vi {conf}      # and set the server_name line to:")
    print(f"  #   {new_line.strip()}")
    print("\n# 3. eyeball the result before validating")
    print(f'  sudo grep -nE "{SERVER_NAME_GREP}" {conf}')
    print(f"  sudo diff {conf}.bak.* {conf}")
    print("\n# 4. dry run - MUST pass. If it fails, restore the backup and")
    print("#    re-validate before doing anything else.")
    print(f"  {VALIDATE}")
    print("\n# 5. AskUserQuestion gate here, showing the nginx -t output")
    print("\n# 6. reload (prints: nginx: signalled)")
    print(f"  {RELOAD}")
    print("\n# 7. confirm, back on your machine")
    print(f"python3 scripts/pns_routing.py show --ns-id {ns_id}")
    print(
        "\n# Rollback, on the VM:\n"
        f"#   sudo cp -p {conf}.bak.<ts> {conf}\n"
        f"#   {VALIDATE}\n"
        f"#   {RELOAD}"
    )
    print(
        "\n# Status: this removal path has not been exercised against the VM from\n"
        "# this repo. Treat it as a reviewed proposal, not a proven runbook."
    )
    return 0


# --- cli --------------------------------------------------------------------


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("show", help="read current tenant bindings (safe)")
    s.add_argument("--ns-id", help="e.g. rtp12; omit for all")

    a = sub.add_parser("add", help="emit commands to bind tenant(s)")
    a.add_argument("--ns-id", required=True)
    a.add_argument("--tenants", required=True, nargs="+")
    a.add_argument("--webui-address", help="default webui-<ns>.qa01-mp-npe-<ns>--webui")
    a.add_argument("--apiv1-address", help="only meaningful at first-time generation")
    a.add_argument("--emit", action="store_true", help="print the command sequence")

    r = sub.add_parser("remove", help="emit commands to unbind tenant(s)")
    r.add_argument("--ns-id", required=True)
    r.add_argument("--tenants", required=True, nargs="+")
    r.add_argument("--emit", action="store_true", help="print the command sequence")

    args = p.parse_args()
    handlers = {"show": cmd_show, "add": cmd_add, "remove": cmd_remove}
    try:
        return handlers[args.cmd](args)
    except Fail as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
