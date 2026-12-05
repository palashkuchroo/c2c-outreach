"""
followup_sender.py
Threaded follow-ups (spec 5.4) for outreach that got no reply after X days (default 7):
same thread via In-Reply-To / References, "Re: " subject, a short AI value proposition
(OpenRouter first), the resume re-attached, CC candidate + team lead, BCC admin.
"""
import re
import time
from datetime import datetime

import pandas as pd

import db
from db import log
from gmail_sender import (build_message, connect_smtp, send_message, gmail_credentials, resume_path_for,
                          attachment_filename, greeting_name, job_title_for, extract_jd_keywords, build_hook,
                          jd_keyword_hits, SEND_DELAY_SECONDS)
from resume_customizer import ai_complete

DEFAULT_DAYS = 7


def resume_text(path):
    try:
        if path.lower().endswith(".pdf"):
            from pypdf import PdfReader
            return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        from docx import Document
        from resume_customizer import _iter_paragraphs
        return "\n".join(p.text for p in _iter_paragraphs(Document(path)))
    except Exception:  # noqa: BLE001
        return ""


def eligible_followups(history, days=DEFAULT_DAYS, now=None):
    """Sent, never followed up, no reply, first mail at least `days` days ago, has a Message-ID."""
    now = now or datetime.now()
    rows = []
    for idx, row in history.iterrows():
        if row["email_sent_status"] != db.STATUS_SENT or int(row["followup_count"]) != 0 or int(row["replied"]) != 0:
            continue
        if not str(row["message_id"]).strip():
            continue
        sent_at = db.parse_time(row["timestamp"])
        if sent_at is None or (now - sent_at).days < days:
            continue
        rows.append(idx)
    return rows


def value_proposition(client_resume_text, job_description):
    """1-2 sentences tying the candidate's real skills to the JD. Falls back to the keyword hook."""
    shared = sorted(set(jd_keyword_hits(client_resume_text)) & set(jd_keyword_hits(job_description)))
    fallback = build_hook([k for k in extract_jd_keywords(job_description, top=6) if k in shared][:3])
    if not client_resume_text.strip():
        return fallback
    prompt = (
        "Write a 1 to 2 sentence value proposition for a follow-up email from a job candidate to a recruiter. "
        "Link the candidate's real skills to the job. Use only skills that appear in the resume. "
        "No numbers, no greetings, no sign-off, plain text only.\n\n"
        f"Skills shared by resume and job: {', '.join(shared) or 'none'}\n\n"
        f"JOB DESCRIPTION:\n{job_description[:3000]}\n\nRESUME:\n{client_resume_text[:4000]}"
    )
    text, _ = ai_complete(prompt, json_mode=False, order=("openrouter", "groq", "gemini"))
    if not text:
        return fallback
    text = re.sub(r"\s+", " ", text.strip().strip('"'))
    sentences = re.split(r"(?<=[.!?])\s+", text)
    text = " ".join(sentences[:2]).strip()
    invented = set(jd_keyword_hits(text)) - set(jd_keyword_hits(client_resume_text))
    if invented or re.search(r"\d", text) or len(text) > 450:
        return fallback
    return text


def build_followup_body(row, client, job_title, value_prop):
    return "\n".join([
        f"Dear {greeting_name(row.get('recruiter_name', ''))},",
        "",
        f"I wanted to follow up on my earlier email about the {job_title} opportunity. {value_prop}",
        "",
        "I have re-attached my resume for your convenience and would be glad to discuss the role "
        "at a time that suits you.",
        "",
        "Candidate Details",
        f"Name: {client['name']}",
        f"Email: {client['email']}",
        f"Phone: {client['phone']}",
        f"Work Authorization: {client['work_auth']}",
        f"Availability: {client['availability']}",
        "",
        "Best regards,",
        client["name"],
        client["phone"],
        client["email"],
    ])


def send_followups(days=DEFAULT_DAYS, mode="test"):
    from client_config import CLIENTS, TEAM_LEAD_EMAIL, ADMIN_EMAIL
    history = db.load_history()
    indexes = eligible_followups(history, days)
    log("Followup", f"{len(indexes)} outreach email(s) without reply after {days}+ days")
    if not indexes:
        return {"sent": 0, "failed": 0}
    clients_by_name = {c["name"]: c for c in CLIENTS.values()}
    recruiters = db.load_recruiters()
    live = mode == "live"
    operator, _ = gmail_credentials()
    result = {"sent": 0, "failed": 0}
    server = connect_smtp()
    try:
        for n, idx in enumerate(indexes, 1):
            row = history.loc[idx].to_dict()
            client = clients_by_name.get(row["candidate"])
            if not client:
                log("Followup", f"Skip {row['recruiter_email']}: candidate '{row['candidate']}' not in client_config.py")
                continue
            match = recruiters[(recruiters["recruiter_email"].str.lower() == db.norm_email(row["recruiter_email"])) &
                               (recruiters["role"].str.lower() == str(row["role"]).lower())]
            jd = match.iloc[0]["job_description"] if not match.empty else ""
            row["job_description"] = jd
            job_title = job_title_for(row)
            resume = resume_path_for(client)
            vp = value_proposition(resume_text(resume) if resume else "", jd)
            original_subject = row["subject"] or f"Submission: {job_title} - {client['name']}"
            subject = original_subject if original_subject.lower().startswith("re:") else "Re: " + original_subject
            body = build_followup_body(row, client, job_title, vp)
            to = db.norm_email(row["recruiter_email"])
            cc = [e for e in (client["email"], TEAM_LEAD_EMAIL) if e]
            bcc = [ADMIN_EMAIL] if ADMIN_EMAIL else []
            name = attachment_filename(client["name"], resume) if resume else None
            if live:
                msg = build_message(operator, to, subject, body, resume, name, cc, bcc,
                                    in_reply_to=row["message_id"], sender_name=client["name"])
            else:
                note = f"[TEST MODE] Live mode would send this follow-up to {to} in reply to {row['message_id']}\n\n"
                msg = build_message(operator or "test@localhost", operator or "test@localhost", "[TEST] " + subject,
                                    note + body, resume, name, in_reply_to=row["message_id"],
                                    sender_name=client["name"])
            log("Followup", f"{n}/{len(indexes)} {to} | {subject}")
            try:
                send_message(server, msg)
                result["sent"] += 1
                if live:
                    history.loc[idx, "followup_count"] = int(history.loc[idx, "followup_count"]) + 1
                    history.loc[idx, "last_followup_at"] = db.now_str()
                    db.save_history(history)
            except Exception as e:  # noqa: BLE001
                result["failed"] += 1
                log("Followup", f"[red]Failed: {str(e)[:120]}[/red]")
            if n < len(indexes):
                time.sleep(SEND_DELAY_SECONDS)
    finally:
        try:
            server.quit()
        except Exception:
            pass
    log("Followup", f"Done: sent {result['sent']}, failed {result['failed']}")
    return result
