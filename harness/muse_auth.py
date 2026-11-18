#!/usr/bin/env python3
"""muse_auth.py: one-time muse-cli install + auth + status for muse-cli-bridge.

This is the setup helper behind `muse-cli-bridge auth`. It installs the
pinned muse-cli transport if it is missing, runs `muse-cli auth export`
(which reads your muse.ai browser cookies; see the warning it prints
before doing anything), and verifies the result with `muse-cli status`.
It is not a harness, and it never reads, prints, copies, or logs cookie
values. Standard library only.

Usage: python3 muse_auth.py [--dry-run]
"""
import pathlib, shutil, subprocess, sys

def find_muse_cli():
    return shutil.which("muse-cli") or str(pathlib.Path.home() / ".local" / "bin" / "muse-cli")

# ---------------------------------------------------------------- auth

PINNED_MUSE_CLI = "muse-cli==0.3.14"
COOKIE_WARNING = (
    "WARNING, read before continuing: muse-cli auth works from your muse.ai BROWSER COOKIES.\n"
    "`muse-cli auth export` reads the cookies (including the hatch_sess login cookie) out of\n"
    "your Mac browser, asking once for a macOS Keychain Allow click, and stores them in\n"
    "~/.config/muse-cli/cookies.txt with 0600 permissions. That file IS a full muse.ai login:\n"
    "anyone who reads it can impersonate your Muse account until the session expires.\n"
    "Cookies stay on this Mac only. muse-cli-bridge never reads, prints, copies, or logs cookie\n"
    "values, and nothing in this setup sends them to the VM, the repo, or anywhere else.")

def cmd_auth(dry_run=False):
    print("muse-cli-bridge auth: live switch-on for the muse-cli transport.\n")
    print(COOKIE_WARNING + "\n")
    cli = find_muse_cli()
    have_cli = bool(cli and pathlib.Path(cli).exists())
    pipx = shutil.which("pipx")
    installer = None
    if not have_cli:
        installer = (["pipx", "install", PINNED_MUSE_CLI] if pipx else
                     [sys.executable, "-m", "pip", "install", "--user", PINNED_MUSE_CLI])
    plan = [
        ("1. transport", "already installed: " + cli if have_cli else
         f"install pinned {PINNED_MUSE_CLI} via: {' '.join(installer)} "
         f"({'pipx' if pipx else 'pip --user'})"),
        ("2. auth export", "muse-cli auth export  (reads muse.ai browser cookies; "
         "approve the Keychain Allow click; be logged in at muse.ai in the browser first)"),
        ("3. status", "muse-cli status"),
    ]
    for name, desc in plan:
        print(f"  {name}: {desc}")
    if dry_run:
        print("\n(dry-run: nothing was installed, exported, or run.)")
        return 0
    if not have_cli:
        print(f"\nInstalling {PINNED_MUSE_CLI} ...")
        r = subprocess.run(installer)
        if r.returncode != 0:
            print(f"muse-cli-bridge auth FAILED at install (exit {r.returncode}). "
                  "Fix the installer error above, then rerun `muse-cli-bridge auth`.", file=sys.stderr)
            return 1
        cli = find_muse_cli()
        if not (cli and pathlib.Path(cli).exists()):
            print("muse-cli-bridge auth FAILED: muse-cli still not on PATH after install. "
                  "Open a new terminal (PATH may need a refresh) and rerun.", file=sys.stderr)
            return 1
        print(f"Installed: {cli}")
    print("\nRunning `muse-cli auth export` (watch for the Keychain Allow dialog) ...")
    r = subprocess.run([cli, "auth", "export"])
    if r.returncode != 0:
        print("muse-cli-bridge auth FAILED at auth export. Usual causes: not logged in at muse.ai "
              "in your browser, no muse.ai tab open, or the Keychain prompt was declined. "
              "Fix that, then rerun `muse-cli-bridge auth`.", file=sys.stderr)
        return 1
    print("\nRunning `muse-cli status` ...")
    r = subprocess.run([cli, "status"])
    if r.returncode != 0:
        print("muse-cli-bridge auth: export finished but `muse-cli status` failed (exit "
              f"{r.returncode}). Run `muse-cli status` by hand to see the gateway error.", file=sys.stderr)
        return 1
    print("\nLive mode is ON. Next: run ./install.sh if you have not yet, then start a "
          "harness (for example opencode-muse), or start the bridge with muse-shim.")
    return 0


def main(argv):
    return cmd_auth(dry_run="--dry-run" in argv)

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
