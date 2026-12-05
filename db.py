"""
db.py
Flat CSV databases (spec section 4). Headers are checked and migrated on every load,
so an old file with missing or extra columns never breaks the pipeline.
"""
import os
from datetime import datetime

import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RECRUITERS_CSV = os.path.join(BASE_DIR, "recruiters.csv")
HISTORY_CSV = os.path.join(BASE_DIR, "email_sent_history.csv")
SESSION_FILE = os.path.join(BASE_DIR, "session.json")
CLIENTS_DIR = os.path.join(BASE_DIR, "clients")
SCRATCH_DIR = os.path.join(BASE_DIR, "scratch")

RECRUITER_COLUMNS = [
    "recruiter_name", "recruiter_email", "role", "post_url",
    "job_description", "email_sent_status", "timestamp",
]
HISTORY_COLUMNS = [
    "recruiter_name", "recruiter_email", "role", "post_url", "candidate",
    "email_sent_status", "timestamp", "subject", "message_id",
    "followup_count", "last_followup_at", "replied",
]
INT_COLUMNS = {"followup_count": 0, "replied": 0}

STATUS_PENDING = "pending"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
STATUS_MISMATCHED = "mismatched_role"

TIME_FMT = "%Y-%m-%d %H:%M:%S"


def now_str():
    return datetime.now().strftime(TIME_FMT)


def parse_time(value):
    try:
        return datetime.strptime(str(value).strip(), TIME_FMT)
    except (TypeError, ValueError):
        return None


def _load(path, columns):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        df = pd.DataFrame(columns=columns)
        df.to_csv(path, index=False)
        return df
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    changed = False
    for col in columns:  # migrate: add missing columns
        if col not in df.columns:
            df[col] = str(INT_COLUMNS.get(col, ""))
            changed = True
    extra = [c for c in df.columns if c not in columns]
    if extra or list(df.columns) != columns:
        changed = True
    df = df[columns]  # drop unknown columns, fix order
    for col, default in INT_COLUMNS.items():
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(default).astype(int)
    if changed:
        df.to_csv(path, index=False)
    return df


def load_recruiters():
    return _load(RECRUITERS_CSV, RECRUITER_COLUMNS)


def save_recruiters(df):
    df[RECRUITER_COLUMNS].to_csv(RECRUITERS_CSV, index=False)


def load_history():
    return _load(HISTORY_CSV, HISTORY_COLUMNS)


def save_history(df):
    df[HISTORY_COLUMNS].to_csv(HISTORY_CSV, index=False)


def norm_email(email):
    return str(email or "").strip().lower()


def add_recruiters(records):
    """Append new scraped records. Skips a (recruiter_email, role) pair that is already stored.
    Returns the rows that were added."""
    df = load_recruiters()
    index = {(norm_email(e), str(r).strip().lower()): i for i, (e, r) in enumerate(zip(df["recruiter_email"], df["role"]))}
    seen = set(index)
    rows = []
    upgraded = False
    for rec in records:
        key = (norm_email(rec["recruiter_email"]), str(rec["role"]).strip().lower())
        if key in seen:
            # a later scrape found the real post link for a row saved with a profile link
            i = index.get(key)
            if i is not None and is_post_link(rec.get("post_url")) and not is_post_link(df.at[i, "post_url"]):
                df.at[i, "post_url"] = rec["post_url"]
                upgraded = True
            continue
        seen.add(key)
        rows.append({c: rec.get(c, "") for c in RECRUITER_COLUMNS})
    if rows:
        df = pd.concat([df, pd.DataFrame(rows, columns=RECRUITER_COLUMNS)], ignore_index=True)
    if rows or upgraded:
        save_recruiters(df)
    return rows


def is_post_link(url):
    u = str(url or "")
    return "lnkd.in/" in u or "/feed/update/" in u or "/posts/" in u


def set_recruiter_status(recruiter_email, role, status):
    df = load_recruiters()
    mask = (df["recruiter_email"].str.lower() == norm_email(recruiter_email)) & \
           (df["role"].str.lower() == str(role).strip().lower())
    df.loc[mask, "email_sent_status"] = status
    save_recruiters(df)


def already_contacted(history_df, recruiter_email, candidate_name):
    """True when this candidate already has a successful outreach to this recruiter."""
    if history_df.empty:
        return False
    mask = (history_df["recruiter_email"].str.lower() == norm_email(recruiter_email)) & \
           (history_df["candidate"] == candidate_name) & \
           (history_df["email_sent_status"] == STATUS_SENT)
    return bool(mask.any())


def append_history(row):
    df = load_history()
    full = {c: row.get(c, INT_COLUMNS.get(c, "")) for c in HISTORY_COLUMNS}
    df = pd.concat([df, pd.DataFrame([full], columns=HISTORY_COLUMNS)], ignore_index=True)
    save_history(df)


def sent_today_count(history_df):
    if history_df.empty:
        return 0
    today = datetime.now().strftime("%Y-%m-%d")
    mask = (history_df["email_sent_status"] == STATUS_SENT) & history_df["timestamp"].str.startswith(today)
    return int(mask.sum())


def ensure_dirs():
    os.makedirs(CLIENTS_DIR, exist_ok=True)
    os.makedirs(SCRATCH_DIR, exist_ok=True)


# --- console logging in the "[Tag] message" style -----------------------------
from rich.console import Console  # noqa: E402

console = Console(highlight=False)

TAG_COLORS = {
    "Scraper": "cyan", "Extractor": "magenta", "Filter": "yellow", "Gmail": "green",
    "Resume": "blue", "AI": "bright_blue", "Followup": "green", "IMAP": "bright_cyan",
    "Login": "cyan", "Analytics": "bright_magenta", "Setup": "white", "Batch": "bright_white",
}


def log(tag, message):
    color = TAG_COLORS.get(tag, "white")
    console.print(f"[{color}][{tag}][/{color}] {message}", markup=True)
