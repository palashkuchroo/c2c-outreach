"""
imap_reply_detector.py
Scans the Gmail inbox (read-only) for mail from contacted recruiters and sets replied = 1
in email_sent_history.csv (spec 5.5).
"""
import email
import imaplib
from datetime import datetime, timedelta
from email.utils import parseaddr

import db
from db import log

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
BATCH = 100
DEFAULT_WINDOW_DAYS = 30
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def imap_date(dt):
    """DD-Mon-YYYY with English month names whatever the system locale."""
    return f"{dt.day:02d}-{MONTHS[dt.month - 1]}-{dt.year}"


def search_since(history, now=None):
    """Oldest unreplied sent email, or 30 days back when there is none."""
    now = now or datetime.now()
    pending = history[(history["email_sent_status"] == db.STATUS_SENT) & (history["replied"] == 0)]
    times = [t for t in (db.parse_time(v) for v in pending["timestamp"]) if t]
    return min(times) if times else now - timedelta(days=DEFAULT_WINDOW_DAYS)


def sender_addresses(fetch_data):
    out = set()
    for part in fetch_data or []:
        if isinstance(part, tuple) and len(part) >= 2:
            msg = email.message_from_bytes(part[1])
            addr = parseaddr(msg.get("From", ""))[1].strip().lower()
            if addr:
                out.add(addr)
    return out


def apply_replies(history, senders):
    """Marks matching pending rows. Returns how many rows changed."""
    mask = (history["email_sent_status"] == db.STATUS_SENT) & (history["replied"] == 0) & \
           (history["recruiter_email"].str.lower().isin(senders))
    history.loc[mask, "replied"] = 1
    return int(mask.sum())


def check_replies(imap_factory=None):
    from gmail_sender import gmail_credentials
    history = db.load_history()
    pending = history[(history["email_sent_status"] == db.STATUS_SENT) & (history["replied"] == 0)]
    if pending.empty:
        log("IMAP", "No sent emails waiting for a reply.")
        return 0
    user, password = gmail_credentials()
    if not imap_factory and (not user or not password):
        raise RuntimeError("GMAIL_EMAIL / GMAIL_APP_PASSWORD missing in .env")
    since = search_since(history)
    log("IMAP", f"Connecting to {IMAP_HOST}:{IMAP_PORT} (SSL), searching INBOX SINCE {imap_date(since)}")
    imap = imap_factory() if imap_factory else imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    try:
        if not imap_factory:
            imap.login(user, password)
        imap.select("INBOX", readonly=True)
        typ, data = imap.search(None, "SINCE", imap_date(since))
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        log("IMAP", f"{len(ids)} messages to check")
        senders = set()
        for i in range(0, len(ids), BATCH):
            chunk = b",".join(ids[i:i + BATCH])
            typ, fetched = imap.fetch(chunk, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            if typ == "OK":
                senders |= sender_addresses(fetched)
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    changed = apply_replies(history, senders)
    if changed:
        db.save_history(history)
    log("IMAP", f"[green]{changed} new repl{'y' if changed == 1 else 'ies'} found[/green]")
    return changed
