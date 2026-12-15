#!/usr/bin/env python3
"""Post (or delete) Slack messages AS THE USER via the desktop app session.

Dry-run by default: prints exactly what would be sent. Nothing leaves the
machine unless --send is given. Reuses slack-read's creds
(~/.claude/connections/slack.json) and its extractor for refresh.

  slack_post.py post C0123ABCD --text "hello"            # dry-run preview
  slack_post.py post C0123ABCD --file msg.txt --send     # really post
  echo hi | slack_post.py post C0123ABCD --thread 1765780000.000100 --send
  slack_post.py delete C0123ABCD 1765781234.000200 --send  # undo own post
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

CREDS = Path.home() / ".claude/connections/slack.json"
EXTRACTOR = Path.home() / ".claude/skills/slack-read/scripts/slack_creds.py"
AUDIT = Path.home() / ".claude/connections/slack_write_audit.jsonl"
ALLOWED = {"auth.test", "conversations.info", "chat.postMessage",
           "chat.delete", "chat.getPermalink"}


def creds(refresh=False):
    if refresh or not CREDS.exists():
        subprocess.run([sys.executable, str(EXTRACTOR)], check=True,
                       stdout=sys.stderr)
    return json.loads(CREDS.read_text())


def call(c, method, **params):
    assert method in ALLOWED, f"refusing method {method}"
    params = {k: v for k, v in params.items() if v is not None}
    for attempt in range(2):
        body = urllib.parse.urlencode({"token": c["token"], **params}).encode()
        req = urllib.request.Request(
            f"https://slack.com/api/{method}", data=body,
            headers={"Cookie": f"d={c['cookie_d']}",
                     "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
        if d.get("ok"):
            return d
        if d.get("error") in ("invalid_auth", "not_authed") and attempt == 0:
            c.update(creds(refresh=True))
            continue
        sys.exit(f"slack {method} error: {d.get('error')}")


def channel_label(c, ch):
    if ch.startswith("U"):
        return f"DM/self-DM with {ch}"
    info = call(c, "conversations.info", channel=ch)["channel"]
    if info.get("is_im"):
        return f"DM with {info.get('user')}"
    kind = "private" if info.get("is_private") else "public"
    return f"#{info.get('name')} ({kind}, member={info.get('is_member')})"


def audit(rec):
    with AUDIT.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    AUDIT.chmod(0o600)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post")
    p.add_argument("channel", help="channel ID (C…/G…/D…) or user ID (U…) for DM")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--text")
    g.add_argument("--file", help="read message text from file")
    p.add_argument("--thread", help="thread_ts to reply in")
    p.add_argument("--broadcast", action="store_true",
                   help="also send thread reply to channel")
    p.add_argument("--send", action="store_true", help="actually post")
    d = sub.add_parser("delete", help="delete one of YOUR messages")
    d.add_argument("channel")
    d.add_argument("ts")
    d.add_argument("--send", action="store_true")
    a = ap.parse_args()

    c = creds()
    me = call(c, "auth.test")
    where = channel_label(c, a.channel)

    if a.cmd == "post":
        text = (a.text if a.text is not None else
                Path(a.file).read_text() if a.file else sys.stdin.read())
        text = text.rstrip("\n")
        if not text.strip():
            sys.exit("empty message")
        print(f"as:      {me['user']} ({me['user_id']}) @ {me['team']}")
        print(f"to:      {a.channel}  {where}")
        if a.thread:
            print(f"thread:  {a.thread}{'  +broadcast' if a.broadcast else ''}")
        print("text:\n" + "\n".join("  | " + ln for ln in text.splitlines()))
        if not a.send:
            print("\nDRY-RUN — nothing sent. Re-run with --send to post.")
            return
        r = call(c, "chat.postMessage", channel=a.channel, text=text,
                 thread_ts=a.thread,
                 reply_broadcast="true" if a.broadcast else None)
        link = call(c, "chat.getPermalink", channel=r["channel"],
                    message_ts=r["ts"]).get("permalink")
        audit({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "post",
               "channel": r["channel"], "ts": r["ts"], "thread": a.thread,
               "permalink": link, "text": text})
        print(f"\nSENT ts={r['ts']} channel={r['channel']}\n{link}")
    else:
        print(f"delete:  {a.channel} {a.ts}  {where}")
        if not a.send:
            print("DRY-RUN — nothing deleted. Re-run with --send.")
            return
        call(c, "chat.delete", channel=a.channel, ts=a.ts)
        audit({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "delete",
               "channel": a.channel, "ts": a.ts})
        print("DELETED")


if __name__ == "__main__":
    main()
