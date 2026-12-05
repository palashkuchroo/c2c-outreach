"""
main.py
Interactive CLI console: menus, setup validation, pipeline orchestration and batch runs.
Run:  python main.py
"""
import os
import sys

from dotenv import load_dotenv
from rich.panel import Panel
from rich.prompt import Prompt, IntPrompt
from rich.table import Table

import db
from db import console, log

load_dotenv()

MENU = [
    ("1", "Run Pipeline for a Client Candidate (Scrape -> Review -> Send)"),
    ("2", "Setup/Test LinkedIn Login Session"),
    ("3", "Scrape LinkedIn Only (save to recruiters.csv)"),
    ("4", "View Pending Recruiters"),
    ("5", "Send Outreach to Pending Recruiters"),
    ("6", "Send Follow-Ups (no reply after X days)"),
    ("7", "Check Replies (IMAP Sync)"),
    ("8", "Run Full Pipeline for ALL Candidates (Automated Batch Mode)"),
    ("9", "Export Analytics Report (analytics_report.html)"),
    ("10", "Validate Setup"),
    ("0", "Exit"),
]


def headless():
    return os.getenv("HEADLESS", "true").strip().lower() != "false"


def default_daily_limit():
    try:
        return int(os.getenv("DAILY_LIMIT", "50"))
    except ValueError:
        return 50


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
def choose_candidate():
    from client_config import CLIENTS, CANDIDATE_ROLES, candidate_keys
    keys = candidate_keys()
    if not keys:
        console.print("[red]No candidates in client_config.py[/red]")
        return None
    console.print("\nSelect the role you want to apply for:")
    for i, k in enumerate(keys, 1):
        console.print(f"{i}. {CANDIDATE_ROLES[k]['primary_role']} (C2C)  -  {CLIENTS[k]['name']}")
    n = IntPrompt.ask("Choice", default=1)
    if not 1 <= n <= len(keys):
        console.print("[red]Invalid choice[/red]")
        return None
    key = keys[n - 1]
    from linkedin_scraper import build_query
    cfg = CANDIDATE_ROLES[key]
    log("Setup", f"Selected: {CLIENTS[key]['name']} / {cfg['primary_role']} (C2C)")
    exclusions = cfg.get("exclusion_keywords")
    log("Setup", "Keywords: " + ", ".join(build_query(r, exclusions) for r in cfg["search_roles"]))
    return key


def choose_mode():
    mode = Prompt.ask("Sending mode", choices=["test", "live"], default="test")
    if mode == "test":
        log("Setup", "TEST mode: every mail goes to your own GMAIL_EMAIL, nothing is recorded.")
    return mode


def approve_send(count, mode):
    if mode == "test":
        return True
    console.print(Panel(f"About to send [bold]{count}[/bold] LIVE email(s) to recruiters.",
                        title="Approval", border_style="red"))
    return Prompt.ask('Type "SEND" to approve outreach') == "SEND"


def show_records(rows, title="Pending Recruiters"):
    t = Table(title=title, header_style="bold cyan", show_lines=False)
    for col in ("#", "Recruiter", "Email", "Role", "Job title", "Post"):
        t.add_column(col, overflow="fold")
    from gmail_sender import job_title_for
    for i, r in enumerate(rows, 1):
        t.add_row(str(i), r.get("recruiter_name", ""), r.get("recruiter_email", ""), r.get("role", ""),
                  job_title_for(r)[:60], (r.get("post_url", "") or "")[:60])
    console.print(t)


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
def init_banner():
    console.print(Panel.fit("[bold]Recruitment and Outreach Automation System[/bold]\n"
                            "LinkedIn C2C scraper + Gmail outreach (Client Application Mode)", border_style="cyan"))
    log("Setup", "[1] Initializing database...")
    db.ensure_dirs()
    db.load_recruiters()
    db.load_history()
    log("Setup", "* Database ready")


def action_login():
    from linkedin_login import login, session_is_valid
    if os.path.exists(db.SESSION_FILE):
        log("Login", "Testing existing session.json...")
        if session_is_valid(headless=headless()):
            log("Login", "[green]Session is valid.[/green]")
            if Prompt.ask("Log in again anyway?", choices=["y", "n"], default="n") == "n":
                return True
    return login()


def action_scrape(candidate_key=None):
    from linkedin_scraper import scrape_for_candidate
    key = candidate_key or choose_candidate()
    if not key:
        return None
    return scrape_for_candidate(key, headless=headless())


def action_view_pending():
    from client_config import CLIENTS
    from gmail_sender import eligible_records
    key = choose_candidate()
    if not key:
        return
    rows = eligible_records(key, CLIENTS[key])
    show_records(rows, f"Pending for {CLIENTS[key]['name']} ({len(rows)})")


def action_send(candidate_key=None, mode=None, limit=None):
    from client_config import CLIENTS
    from gmail_sender import eligible_records, send_outreach
    key = candidate_key or choose_candidate()
    if not key:
        return None
    rows = eligible_records(key, CLIENTS[key], verbose=True)
    show_records(rows)
    if not rows:
        log("Gmail", "No pending recruiters for this candidate.")
        return None
    mode = mode or choose_mode()
    limit = limit if limit is not None else IntPrompt.ask("Daily limit", default=default_daily_limit())
    if not approve_send(min(len(rows), limit), mode):
        log("Gmail", "Not approved. Nothing sent.")
        return None
    log("Gmail", "[5] Sending application emails...")
    return send_outreach(key, mode=mode, daily_limit=limit, records=rows)


def check_gmail():
    """[2] Gmail login check before the long LinkedIn run, so a bad App Password shows up early."""
    from gmail_sender import connect_smtp
    log("Setup", "[2] Initializing Gmail...")
    try:
        connect_smtp().quit()
        log("Gmail", "Gmail service ready")
        return True
    except Exception as e:  # noqa: BLE001
        log("Gmail", f"[red]Gmail not ready: {str(e)[:120]}. Fix .env, then send with option 5.[/red]")
        return False


def show_resume(key):
    from client_config import CLIENTS
    from gmail_sender import resume_path_for
    path = resume_path_for(CLIENTS[key])
    log("Resume", f"Found resume: {os.path.relpath(path, db.BASE_DIR)}" if path
        else f"[red]No resume found for {CLIENTS[key]['name']} (resume_candidates)[/red]")


def action_pipeline():
    from client_config import CANDIDATE_ROLES
    key = choose_candidate()
    if not key:
        return
    log("Info", f"Starting pipeline for {CANDIDATE_ROLES[key]['primary_role']} (C2C)...")
    check_gmail()
    show_resume(key)
    log("Scraper", "[3] Scraping LinkedIn...")
    summary = action_scrape(key)
    if summary is None:
        return
    action_send(key)


def action_followups():
    from followup_sender import send_followups, DEFAULT_DAYS
    days = IntPrompt.ask("Follow up after how many days without reply", default=DEFAULT_DAYS)
    mode = choose_mode()
    if mode == "live" and Prompt.ask('Type "SEND" to approve follow-ups') != "SEND":
        log("Followup", "Not approved. Nothing sent.")
        return
    send_followups(days=days, mode=mode)


def action_replies():
    from imap_reply_detector import check_replies
    check_replies()


def action_batch():
    """Spec 7.2: mode + global daily limit, one LinkedIn session, then every candidate in turn."""
    from client_config import CLIENTS, candidate_keys
    from gmail_sender import eligible_records, send_outreach, resume_path_for
    from linkedin_scraper import open_session, scrape_for_candidate
    mode = choose_mode()
    limit = IntPrompt.ask("Global daily limit", default=default_daily_limit())
    if mode == "live" and Prompt.ask('Type "SEND" to approve LIVE batch outreach') != "SEND":
        log("Batch", "Not approved.")
        return
    keys = candidate_keys()
    sent_total = 0
    with open_session(headless=headless()) as page:
        log("Batch", f"LinkedIn session ready. {len(keys)} candidate(s).")
        for key in keys:
            client = CLIENTS[key]
            log("Batch", f"=== {client['name']} ===")
            show_resume(key)
            problems = validate_candidate(key)
            if problems:
                for p in problems:
                    log("Batch", f"[red]{p}[/red]")
                continue
            try:
                scrape_for_candidate(key, page=page)
            except Exception as e:  # noqa: BLE001 - one candidate failing must not stop the batch
                log("Batch", f"[red]Scrape failed: {str(e)[:160]}[/red]")
                continue
            remaining = limit - sent_total if mode == "test" else limit
            if remaining <= 0:
                log("Batch", "Global daily limit reached.")
                break
            rows = eligible_records(key, client, verbose=True)
            log("Batch", f"{len(rows)} eligible recruiter(s)")
            if rows:
                log("Gmail", "[5] Sending application emails...")
            if rows and resume_path_for(client):
                res = send_outreach(key, mode=mode, daily_limit=remaining, records=rows)
                sent_total += res["sent"]
    log("Batch", f"Batch finished. Sent {sent_total}.")


def validate_candidate(key):
    from client_config import CLIENTS, CANDIDATE_ROLES
    from gmail_sender import resume_path_for
    problems = []
    client = CLIENTS.get(key, {})
    for field in ("name", "email", "phone", "linkedin", "location", "relocation", "work_auth",
                  "availability", "experience"):
        if not str(client.get(field, "")).strip():
            problems.append(f"{key}: '{field}' is empty in CLIENTS")
    if not CANDIDATE_ROLES.get(key, {}).get("search_roles"):
        problems.append(f"{key}: no search_roles in CANDIDATE_ROLES")
    if not resume_path_for(client):
        problems.append(f"{key}: resume file not found ({client.get('resume_candidates')})")
    return problems


def action_validate(test_connections=True):
    from client_config import candidate_keys, CLIENTS, TEAM_LEAD_EMAIL, ADMIN_EMAIL
    t = Table(title="Setup Check", header_style="bold cyan")
    t.add_column("Item")
    t.add_column("Status")
    ok = "[green]OK[/green]"

    def env_row(name, required=True):
        val = os.getenv(name, "").strip()
        t.add_row(name, ok if val else ("[red]missing[/red]" if required else "[yellow]not set (optional)[/yellow]"))

    for name in ("GMAIL_EMAIL", "GMAIL_APP_PASSWORD"):
        env_row(name)
    for name in ("LINKEDIN_EMAIL", "LINKEDIN_PASSWORD", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        env_row(name, required=False)
    t.add_row("TEAM_LEAD_EMAIL (CC)", ok if TEAM_LEAD_EMAIL else "[yellow]not set[/yellow]")
    t.add_row("ADMIN_EMAIL (BCC)", ok if ADMIN_EMAIL else "[yellow]not set[/yellow]")
    t.add_row("session.json", ok if os.path.exists(db.SESSION_FILE) else "[red]missing: run option 2[/red]")
    for key in candidate_keys():
        problems = validate_candidate(key)
        t.add_row(f"Candidate: {CLIENTS[key]['name']}", ok if not problems else "[red]" + "; ".join(problems) + "[/red]")
    from resume_customizer import _word_installed
    import shutil
    pdf_tool = "Word" if _word_installed() else ("LibreOffice" if shutil.which("soffice") or
                                                 os.path.exists("/Applications/LibreOffice.app") else None)
    t.add_row("DOCX -> PDF", ok + f" ({pdf_tool})" if pdf_tool else "[yellow]no Word/LibreOffice: DOCX is attached[/yellow]")
    if test_connections:
        if os.getenv("GMAIL_EMAIL") and os.getenv("GMAIL_APP_PASSWORD"):
            try:
                from gmail_sender import connect_smtp
                connect_smtp().quit()
                t.add_row("Gmail SMTP login", ok)
            except Exception as e:  # noqa: BLE001
                t.add_row("Gmail SMTP login", f"[red]{str(e)[:80]}[/red]")
            try:
                import imaplib
                from gmail_sender import gmail_credentials
                u, p = gmail_credentials()
                m = imaplib.IMAP4_SSL("imap.gmail.com", 993)
                m.login(u, p)
                m.logout()
                t.add_row("Gmail IMAP login", ok)
            except Exception as e:  # noqa: BLE001
                t.add_row("Gmail IMAP login", f"[red]{str(e)[:80]}[/red]")
    console.print(t)


ACTIONS = {
    "1": action_pipeline, "2": action_login, "3": action_scrape, "4": action_view_pending, "5": action_send,
    "6": action_followups, "7": action_replies, "8": action_batch,
    "9": lambda: __import__("analytics").export_report(), "10": action_validate,
}


def main():
    init_banner()
    while True:
        console.print()
        for num, label in MENU:
            console.print(f"  [bold cyan]{num:>2}[/bold cyan]. {label}")
        choice = Prompt.ask("\nSelect an option", choices=[m[0] for m in MENU], show_choices=False)
        if choice == "0":
            console.print("Bye.")
            return
        try:
            ACTIONS[choice]()
        except KeyboardInterrupt:
            console.print("\n[yellow]Cancelled.[/yellow]")
        except Exception as e:  # noqa: BLE001 - show the error, keep the menu running
            console.print(f"[red]Error: {e}[/red]")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        console.print("\nBye.")
        sys.exit(0)
