#!/usr/bin/env python3
"""Extract the Slack desktop app's own session (xoxc token + d cookie).

Writes ~/.claude/connections/slack.json (chmod 600). Never prints secrets.
macOS only. Needs: Slack desktop app logged in, keychain access (a prompt
may appear the first time), /usr/bin/openssl.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SLACK_DIR = Path.home() / "Library/Application Support/Slack"
OUT = Path.home() / ".claude/connections/slack.json"
TOKEN_RE = re.compile(rb"xoxc-[A-Za-z0-9-]{20,}")


def find_tokens():
    seen = []
    ldb = SLACK_DIR / "Local Storage/leveldb"
    files = sorted(ldb.glob("*.ldb"), key=os.path.getmtime) + sorted(
        ldb.glob("*.log"), key=os.path.getmtime
    )
    for f in files:
        for m in TOKEN_RE.findall(f.read_bytes()):
            t = m.decode()
            if t in seen:
                seen.remove(t)
            seen.append(t)  # newest file last -> newest token last
    return seen


def keychain_secret():
    return subprocess.check_output(
        ["security", "find-generic-password", "-w",
         "-s", "Slack Safe Storage", "-a", "Slack Key"],
        text=True,
    ).strip()


def decrypt_v10(enc: bytes, secret: str) -> bytes:
    key = hashlib.pbkdf2_hmac("sha1", secret.encode(), b"saltysalt", 1003, 16)
    p = subprocess.run(
        ["/usr/bin/openssl", "enc", "-d", "-aes-128-cbc",
         "-K", key.hex(), "-iv", "20" * 16],
        input=enc[3:], capture_output=True, check=True,
    )
    return p.stdout


def find_d_cookie(secret):
    src = SLACK_DIR / "Cookies"
    if not src.exists():
        src = SLACK_DIR / "Default/Cookies"
    with tempfile.TemporaryDirectory() as td:
        dst = Path(td) / "Cookies"
        shutil.copy2(src, dst)  # live DB is locked
        con = sqlite3.connect(dst)
        rows = con.execute(
            "SELECT value, encrypted_value FROM cookies "
            "WHERE name='d' AND host_key LIKE '%slack.com' "
            "ORDER BY last_access_utc DESC"
        ).fetchall()
        con.close()
    for value, enc in rows:
        if value:
            return value
        if enc and enc[:3] == b"v10":
            plain = decrypt_v10(enc, secret)
            # Newer Chromium prepends sha256(host_key) (32 bytes).
            i = plain.find(b"xoxd-")
            if i >= 0:
                return plain[i:].decode()
    return None


def main():
    if not SLACK_DIR.exists():
        sys.exit(f"Slack desktop data dir missing: {SLACK_DIR}")
    tokens = find_tokens()
    if not tokens:
        sys.exit("No xoxc token found in Slack Local Storage (logged in?)")
    cookie = find_d_cookie(keychain_secret())
    if not cookie:
        sys.exit("No d cookie found/decrypted in Slack Cookies DB")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    old_umask = os.umask(0o077)
    try:
        OUT.write_text(json.dumps(
            {"token": tokens[-1], "cookie_d": cookie, "all_tokens": tokens}))
    finally:
        os.umask(old_umask)
    os.chmod(OUT, 0o600)
    print(f"wrote {OUT} ({len(tokens)} token(s), cookie ok)")


if __name__ == "__main__":
    main()
