#!/usr/bin/env python3
"""Read-only Slack Web API helper using the desktop app's session.

Subcommands: whoami, search, history, replies, permalink, user, channel.
No write methods are implemented on purpose.
Output: JSON lines (one message per line) or --pretty text.
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CREDS = Path.home() / ".claude/connections/slack.json"
USER_CACHE = Path.home() / ".claude/connections/slack_users_cache.json"
READ_METHODS = {
    "auth.test", "search.messages", "conversations.history",
    "conversations.replies", "conversations.info", "users.info",
}


def load_creds(refresh=False):
    if refresh or not CREDS.exists():
        subprocess.run([sys.executable, str(HERE / "slack_creds.py")],
                       check=True, stdout=sys.stderr)
    return json.loads(CREDS.read_text())


class Slack:
    def __init__(self):
        self.creds = load_creds()
        self.refreshed = False
        self._users = (json.loads(USER_CACHE.read_text())
                       if USER_CACHE.exists() else {})

    def call(self, method, **params):
        assert method in READ_METHODS, f"refusing non-read method {method}"
        params = {k: v for k, v in params.items() if v is not None}
        while True:
            body = urllib.parse.urlencode(
                {"token": self.creds["token"], **params}).encode()
            req = urllib.request.Request(
                f"https://slack.com/api/{method}", data=body,
                headers={"Cookie": f"d={self.creds['cookie_d']}",
                         "Content-Type": "application/x-www-form-urlencoded"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(int(e.headers.get("Retry-After", "5")))
                    continue
                raise
            if data.get("ok"):
                return data
            err = data.get("error")
            if err in ("invalid_auth", "not_authed", "token_revoked") \
                    and not self.refreshed:
                print(f"[{err}] refreshing creds from Slack app…",
                      file=sys.stderr)
                self.creds = load_creds(refresh=True)
                self.refreshed = True
                continue
            if err == "ratelimited":
                time.sleep(5)
                continue
            sys.exit(f"slack {method} error: {err}")

    def user_name(self, uid):
        if not uid:
            return ""
        if uid not in self._users:
            u = self.call("users.info", user=uid)["user"]
            p = u.get("profile", {})
            self._users[uid] = (p.get("display_name") or u.get("real_name")
                                or u.get("name") or uid)
            USER_CACHE.write_text(json.dumps(self._users))
            time.sleep(0.3)
        return self._users[uid]


def parse_permalink(url):
    """https://x.slack.com/archives/C123/p1700000000123456?thread_ts=..."""
    u = urllib.parse.urlparse(url)
    parts = [p for p in u.path.split("/") if p]
    i = parts.index("archives")
    channel = parts[i + 1]
    ts = None
    if len(parts) > i + 2 and parts[i + 2].startswith("p"):
        raw = parts[i + 2][1:]
        ts = f"{raw[:-6]}.{raw[-6:]}"
    q = urllib.parse.parse_qs(u.query)
    thread_ts = q.get("thread_ts", [None])[0]
    return channel, ts, thread_ts


def emit(sl, msgs, pretty, channel=None):
    for m in msgs:
        uid = m.get("user") or m.get("bot_id")
        rec = {
            "ts": m.get("ts"),
            "time": time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(float(m.get("ts", 0)))),
            "user": uid,
            "name": m.get("username") or sl.user_name(m.get("user")),
            "channel": channel or (m.get("channel") or {}).get("name"),
            "thread_ts": m.get("thread_ts"),
            "reply_count": m.get("reply_count"),
            "text": m.get("text", ""),
        }
        if m.get("permalink"):
            rec["permalink"] = m["permalink"]
            if not rec["thread_ts"]:
                rec["thread_ts"] = parse_permalink(m["permalink"])[2]
        if pretty:
            ch = f"#{rec['channel']} " if rec["channel"] else ""
            th = " ↳" if rec["thread_ts"] and rec["thread_ts"] != rec["ts"] else ""
            print(f"[{rec['time']}] {ch}{rec['name']}{th}: {rec['text']}")
        else:
            print(json.dumps({k: v for k, v in rec.items() if v is not None},
                             ensure_ascii=False))


def paged(sl, method, key, limit, **params):
    out, cursor = [], None
    while len(out) < limit:
        d = sl.call(method, cursor=cursor,
                    limit=min(200, limit - len(out)), **params)
        out += d.get(key, [])
        cursor = (d.get("response_metadata") or {}).get("next_cursor")
        if not cursor or not d.get("has_more", True):
            break
        time.sleep(1)
    return out[:limit]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pretty", action="store_true", help="human text output")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    sub.add_parser("refresh", help="re-extract creds from Slack app")
    s = sub.add_parser("search", help="search.messages (includes thread replies)")
    s.add_argument("query", help='e.g. "from:<@U123> in:#chan after:2026-01-01"')
    s.add_argument("--limit", type=int, default=100)
    s.add_argument("--desc", action="store_true", help="newest first")
    h = sub.add_parser("history", help="conversations.history (thread parents only)")
    h.add_argument("channel", help="channel ID (C…/G…/D…) or permalink")
    h.add_argument("--limit", type=int, default=100)
    h.add_argument("--oldest", help="unix ts or YYYY-MM-DD")
    h.add_argument("--latest", help="unix ts or YYYY-MM-DD")
    r = sub.add_parser("replies", help="conversations.replies (full thread)")
    r.add_argument("channel", help="channel ID, or a permalink (then omit ts)")
    r.add_argument("ts", nargs="?")
    r.add_argument("--limit", type=int, default=1000)
    p = sub.add_parser("permalink", help="fetch the thread a permalink points to")
    p.add_argument("url")
    u = sub.add_parser("user", help="users.info → name")
    u.add_argument("uid")
    c = sub.add_parser("channel", help="conversations.info")
    c.add_argument("channel_id")
    a = ap.parse_args()

    def to_ts(v):
        if v and "-" in v:
            return str(time.mktime(time.strptime(v, "%Y-%m-%d")))
        return v

    if a.cmd == "refresh":
        load_creds(refresh=True)
        return
    sl = Slack()
    if a.cmd == "whoami":
        d = sl.call("auth.test")
        print(json.dumps({k: d.get(k) for k in
                          ("url", "team", "user", "user_id", "team_id")}))
    elif a.cmd == "search":
        out, page = [], 1
        while len(out) < a.limit:
            d = sl.call("search.messages", query=a.query, sort="timestamp",
                        sort_dir="desc" if a.desc else "asc",
                        count=min(100, a.limit), page=page)
            mm = d["messages"]
            out += mm.get("matches", [])
            if page >= mm.get("paging", {}).get("pages", 1):
                break
            page += 1
            time.sleep(1)
        emit(sl, out[:a.limit], a.pretty)
    elif a.cmd == "history":
        ch = parse_permalink(a.channel)[0] if "/" in a.channel else a.channel
        msgs = paged(sl, "conversations.history", "messages", a.limit,
                     channel=ch, oldest=to_ts(a.oldest), latest=to_ts(a.latest))
        emit(sl, list(reversed(msgs)), a.pretty, channel=ch)
    elif a.cmd in ("replies", "permalink"):
        src = a.url if a.cmd == "permalink" else a.channel
        if "/" in src:
            ch, ts, thread_ts = parse_permalink(src)
            ts = thread_ts or ts
        else:
            ch, ts = src, a.ts
        if not ts:
            sys.exit("need thread ts (or a message permalink)")
        msgs = paged(sl, "conversations.replies", "messages",
                     getattr(a, "limit", 1000), channel=ch, ts=ts)
        emit(sl, msgs, a.pretty, channel=ch)
    elif a.cmd == "user":
        print(sl.user_name(a.uid))
    elif a.cmd == "channel":
        d = sl.call("conversations.info", channel=a.channel_id)["channel"]
        print(json.dumps({k: d.get(k) for k in
                          ("id", "name", "is_private", "is_im", "is_member")}))


if __name__ == "__main__":
    main()
