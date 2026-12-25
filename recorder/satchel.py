#!/usr/bin/python3 -I
"""satchel: a per-device clipboard history on top of UClip.

`satchel record` runs as a user service and stores every copy UClip reports.
The other commands read and change the history; the Satchel window uses them.
Only the Python standard library is needed.
"""
import argparse
import hashlib
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get("SATCHEL_DATA") or
            Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "satchel")
WINDOW = Path.home() / ".local/lib/satchel/satchel-window"
UCLIP = os.environ.get("SATCHEL_UCLIP", "http://127.0.0.1:8377")
KEEP = 5000            # unpinned clips kept per device
UNDO_SECONDS = 30      # a deleted clip can be restored for this long
PREVIEW_CHARS = 260
DEVICES = ("iphone", "mac", "laptop", "other")

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device TEXT NOT NULL,
  text TEXT NOT NULL,
  hash TEXT NOT NULL,
  kind TEXT NOT NULL,
  secret INTEGER NOT NULL DEFAULT 0,
  pinned INTEGER NOT NULL DEFAULT 0,
  copies INTEGER NOT NULL DEFAULT 1,
  last REAL NOT NULL,
  deleted REAL,
  UNIQUE(device, hash)
);
CREATE INDEX IF NOT EXISTS clips_recent ON clips(device, last DESC);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


# ---------- storage ----------

def connect():
    os.umask(0o077)
    DATA.mkdir(parents=True, exist_ok=True)
    DATA.chmod(0o700)
    db = sqlite3.connect(DATA / "history.db", timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA secure_delete=ON")
    db.executescript(SCHEMA)
    return db


def get_meta(db, key, default=""):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(db, key, value):
    db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, str(value)))


def touch(db):
    """Bump the revision the window watches, so it reloads only when something changed."""
    db.execute("INSERT INTO meta VALUES('rev','1') "
               "ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")
    tmp = DATA / f".rev.{os.getpid()}"
    tmp.write_text(get_meta(db, "rev"))
    tmp.replace(DATA / "rev")


def digest(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def purge(db, now=None):
    """Erase clips whose undo window has passed. Returns how many went."""
    now = now or time.time()
    n = db.execute("DELETE FROM clips WHERE deleted IS NOT NULL AND deleted < ?",
                   (now - UNDO_SECONDS,)).rowcount
    if n:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return n


def add(db, device, text, now=None):
    """Store one copy. The same text on the same device moves to the top instead of repeating."""
    now = now or time.time()
    h = digest(text)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(
            "INSERT INTO clips(device,text,hash,kind,secret,last) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(device,hash) DO UPDATE SET last=excluded.last, deleted=NULL, copies=copies+1",
            (device, text, h, kind_of(text), int(looks_secret(text)), now))
        db.execute(
            "DELETE FROM clips WHERE id IN (SELECT id FROM clips WHERE device=? AND pinned=0 "
            "ORDER BY last DESC, id DESC LIMIT -1 OFFSET ?)", (device, KEEP))
        set_meta(db, "current", h)
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    touch(db)


# ---------- what a clip is ----------

URL = re.compile(r"^(https?://|www\.)\S+$", re.I)
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
COLOR = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$", re.I)
PHONE = re.compile(r"^\+?[\d][\d\s().-]{6,18}\d$")
CODE_LINE = re.compile(
    r"(^\s*(def|class|import|from|fn|func|let|const|var|return|if|for|while|public|private|sudo|git|npm|cd|curl)\b)"
    r"|[{};]\s*$|=>|->|</\w+>|^\s*[$#]\s", re.M)
SECRET_PREFIX = re.compile(
    r"^(sk-|sk_|pk_|rk_|ghp_|gho_|ghs_|github_pat_|glpat-|xox[abprs]-|AKIA|AIza|eyJ[\w-]+\.)"
    r"|^-----BEGIN [A-Z ]*PRIVATE KEY-----")


def kind_of(text):
    t = text.strip()
    if URL.match(t):
        return "link"
    if EMAIL.match(t):
        return "email"
    if COLOR.match(t):
        return "color"
    if PHONE.match(t) and sum(c.isdigit() for c in t) >= 7:
        return "number"
    if len(CODE_LINE.findall(t)) >= (1 if "\n" not in t else 2):
        return "code"
    return "text"


def looks_secret(text):
    """Guess whether this is a password, key or one-time code. Only affects masking."""
    t = text.strip()
    if SECRET_PREFIX.search(t):
        return True
    if re.fullmatch(r"\d{4,8}", t):
        return True
    if not 8 <= len(t) <= 128 or re.search(r"\s", t):
        return False
    if URL.match(t) or EMAIL.match(t) or COLOR.match(t) or re.match(r"^[~./]", t) or "/" in t and "." in t:
        return False
    lower, upper = re.search(r"[a-z]", t), re.search(r"[A-Z]", t)
    digit, symbol = re.search(r"\d", t), re.search(r"[^\w.-]", t)
    classes = sum(map(bool, (lower, upper, digit, symbol)))
    return classes >= 3 and bool(digit or symbol)


# ---------- recording ----------

def uclip_status():
    with urllib.request.urlopen(f"{UCLIP}/v1/status", timeout=5) as r:
        return json.load(r)


def device_of(origin, local, peers):
    """Map the name UClip gives a copy to one of the lanes."""
    low = origin.lower()
    if "iphone" in low or "apple universal clipboard" in low:
        return "iphone"
    if origin == local:
        return "laptop"
    for p in peers:
        if p.get("os") == "darwin":
            return "mac"
    return "other"


def events(stream):
    """Yield the clip payloads from a server-sent event stream."""
    name, data = "", []
    for raw in stream:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if name == "clip" and data:
                yield json.loads("\n".join(data))
            name, data = "", []
        elif line.startswith("event:"):
            name = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        else:
            yield None  # a keepalive, which lets the caller do housekeeping


def handle(db, clip, local, peers):
    text = clip.get("text", "")
    if not text.strip() or get_meta(db, "paused") == "1":
        return False
    restored, _, at = get_meta(db, "restored").partition(":")
    if restored == digest(text) and time.time() - float(at or 0) < 15:
        return False  # we put this back on the clipboard ourselves; it keeps its own lane
    add(db, device_of(clip.get("origin", ""), local, peers), text)
    return True


def record():
    db = connect()
    touch(db)
    delay = 1
    while True:
        try:
            status = uclip_status()
            local, peers = status.get("device", socket.gethostname()), status.get("sync_peers") or []
            with urllib.request.urlopen(f"{UCLIP}/v1/ios/stream", timeout=70) as stream:
                print("recording", flush=True)
                set_meta(db, "recorder", os.getpid())
                delay = 1
                for clip in events(stream):
                    if clip is None:
                        if purge(db):
                            touch(db)
                        continue
                    if device_of(clip.get("origin", ""), local, peers) == "other":
                        peers = uclip_status().get("sync_peers") or []
                    handle(db, clip, local, peers)
            print("stream ended, reconnecting", flush=True)
        except (OSError, ValueError) as e:
            print(f"UClip is not reachable ({type(e).__name__}), retrying in {delay}s", flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 30)


def recorder_alive(db):
    try:
        cmd = Path(f"/proc/{int(get_meta(db, 'recorder', '0'))}/cmdline").read_bytes()
        return b"satchel" in cmd and b"record" in cmd
    except (OSError, ValueError):
        return False


# ---------- commands the window uses ----------

def ago(last, now):
    s = max(0, int(now - last))
    if s < 60:
        return "Just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if time.localtime(last)[:3] == time.localtime(now)[:3]:
        return time.strftime("%H:%M", time.localtime(last))
    if s < 6 * 86400:
        return time.strftime("%a %H:%M", time.localtime(last))
    return time.strftime("%-d %b", time.localtime(last))


def preview(text):
    lines = [l.expandtabs(4).rstrip() for l in text.strip("\n").splitlines()]
    lines = [l for l in lines if l.strip()]
    indent = min((len(l) - len(l.lstrip()) for l in lines), default=0)
    out = "\n".join(l[indent:] for l in lines[:4])
    cut = len(lines) > 4 or len(out) > PREVIEW_CHARS
    return out[:PREVIEW_CHARS].rstrip() + ("…" if cut else "")


def row_json(r, current, now):
    short = preview(r["text"])
    return {
        "id": r["id"], "device": r["device"], "kind": r["kind"],
        "secret": bool(r["secret"]), "pinned": bool(r["pinned"]),
        "current": r["hash"] == current, "ago": ago(r["last"], now),
        "preview": short, "more": short.endswith("…") and not r["text"].rstrip().endswith("…"),
        "chars": len(r["text"]), "lines": len(r["text"].strip("\n").splitlines()),
    }


def snapshot(db, query="", limit=60):
    now, current = time.time(), get_meta(db, "current")
    like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    # A masked clip never matches a search, or typing would reveal what it holds.
    match = "deleted IS NULL AND (?='' OR (secret=0 AND text LIKE ? ESCAPE '\\'))"
    lanes = []
    for device in DEVICES:
        total = db.execute(f"SELECT COUNT(*) FROM clips WHERE device=? AND {match}",
                           (device, query, like)).fetchone()[0]
        rows = db.execute(f"SELECT * FROM clips WHERE device=? AND {match} "
                          "ORDER BY pinned DESC, last DESC, id DESC LIMIT ?",
                          (device, query, like, limit)).fetchall()
        lanes.append({"device": device, "total": total, "clips": [row_json(r, current, now) for r in rows]})
    return {"rev": int(get_meta(db, "rev", "0")), "paused": get_meta(db, "paused") == "1",
            "recording": recorder_alive(db), "lanes": lanes}


def one(db, clip_id):
    row = db.execute("SELECT * FROM clips WHERE id=? AND deleted IS NULL", (clip_id,)).fetchone()
    if not row:
        sys.exit(f"satchel: no clip {clip_id}")
    return row


def copy(db, clip_id):
    row = one(db, clip_id)
    set_meta(db, "restored", f"{row['hash']}:{time.time()}")
    subprocess.run([os.environ.get("SATCHEL_COPY", "wl-copy"), "--type", "text/plain;charset=utf-8"],
                   input=row["text"].encode("utf-8", "surrogatepass"), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    set_meta(db, "current", row["hash"])
    touch(db)


def close_window():
    """Close any open window. True if there was one."""
    found = False
    for exe in Path("/proc").glob("[0-9]*/exe"):
        try:
            # After an update, the running copy's file reads as "... (deleted)".
            if os.readlink(exe).removesuffix(" (deleted)") == str(WINDOW):
                os.kill(int(exe.parent.name), signal.SIGTERM)
                found = True
        except OSError:
            pass  # another user's, or it has just ended
    return found


def main():
    p = argparse.ArgumentParser(prog="satchel", description="Clipboard history for every device. "
                                "Without a command, opens the window.")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("record", help="record copies from UClip until stopped")
    s = sub.add_parser("list", help="print the history as JSON")
    s.add_argument("--query", default="")
    s.add_argument("--limit", type=int, default=60)
    for name, text in (("show", "print one clip"), ("copy", "put a clip back on the clipboard"),
                       ("pin", "keep a clip at the top"), ("unpin", "stop keeping it at the top"),
                       ("delete", "delete a clip"), ("restore", "undo a delete")):
        sub.add_parser(name, help=text).add_argument("id", type=int)
    sub.add_parser("clear", help="delete a device's unpinned clips").add_argument("device", choices=DEVICES)
    sub.add_parser("undo", help="bring back whatever was deleted last")
    sub.add_parser("pause", help="stop saving new copies")
    sub.add_parser("resume", help="save new copies again")
    sub.add_parser("toggle", help="open the window, or close it if it's open; for a keyboard shortcut")
    a = p.parse_args()
    if a.cmd in (None, "toggle"):
        if a.cmd == "toggle" and close_window():
            return
        os.execv(WINDOW, [str(WINDOW)])
    if a.cmd == "record":
        return record()
    db = connect()
    if a.cmd == "list":
        json.dump(snapshot(db, a.query.strip(), max(1, min(a.limit, 1000))), sys.stdout, ensure_ascii=False)
        return
    if a.cmd == "show":
        sys.stdout.write(one(db, a.id)["text"])
        return
    if a.cmd == "copy":
        return copy(db, a.id)
    purge(db)
    if a.cmd in ("pin", "unpin"):
        db.execute("UPDATE clips SET pinned=? WHERE id=?", (int(a.cmd == "pin"), one(db, a.id)["id"]))
    elif a.cmd == "delete":
        db.execute("UPDATE clips SET deleted=? WHERE id=?", (time.time(), one(db, a.id)["id"]))
    elif a.cmd == "restore":
        db.execute("UPDATE clips SET deleted=NULL WHERE id=?", (a.id,))
    elif a.cmd == "clear":
        db.execute("UPDATE clips SET deleted=? WHERE device=? AND pinned=0 AND deleted IS NULL",
                   (time.time(), a.device))
    elif a.cmd == "undo":
        db.execute("UPDATE clips SET deleted=NULL WHERE deleted=(SELECT MAX(deleted) FROM clips)")
    else:
        set_meta(db, "paused", int(a.cmd == "pause"))
    touch(db)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:
        os._exit(1)
