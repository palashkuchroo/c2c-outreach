"""
gmail_sender.py
Builds personalized outreach (subject, JD keyword hook, candidate details), connects to Gmail
SMTP (587 STARTTLS, falling back to 465 SSL), attaches the customized resume and records every
send in email_sent_history.csv (spec 5.2).

Modes:
  test - every mail goes to GMAIL_EMAIL only (no CC/BCC), subject starts with [TEST],
         nothing is written to the databases.
  live - To the recruiter, CC the client candidate + team lead, BCC the admin.
"""
import importlib
import mimetypes
import os
import re
import smtplib
import socket
import ssl
import time
import unicodedata
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from dotenv import load_dotenv

import db
from db import log

load_dotenv()

SEND_DELAY_SECONDS = 3

# 60+ technology keywords used for the email hook, the Skills log line and the resume truth guard.
JD_KEYWORDS = [
    "Java", "Spring Boot", "Spring MVC", "Spring Security", "Spring Cloud", "Hibernate", "JPA", "J2EE",
    "Microservices", "REST APIs", "RESTful", "GraphQL", "SOAP", "Kafka", "RabbitMQ", "JMS", "Kotlin",
    "Scala", "Python", "Django", "Flask", "FastAPI", "JavaScript", "TypeScript", "Node.js", "React",
    "Angular", "Vue.js", "HTML5", "CSS3", "Redux", "Next.js", "C#", ".NET", "ASP.NET", "Golang", "Ruby",
    "PHP", "SQL", "PL/SQL", "PostgreSQL", "MySQL", "Oracle", "SQL Server", "MongoDB", "Cassandra",
    "DynamoDB", "Redis", "Elasticsearch", "AWS", "Azure", "GCP", "Lambda", "EC2", "S3", "Docker",
    "Kubernetes", "OpenShift", "Terraform", "Jenkins", "CI/CD", "GitHub Actions", "Git", "Maven", "Gradle",
    "JUnit", "Mockito", "Selenium", "Cucumber", "Linux", "Unix", "Shell Scripting", "Agile", "Scrum",
    "JIRA", "Splunk", "Grafana", "Prometheus", "Spark", "Hadoop", "Airflow", "Snowflake", "Databricks",
    "Power BI", "Tableau", "Machine Learning", "TensorFlow", "PyTorch", "Pandas", "OAuth", "JWT",
    "Apache Camel", "Tomcat", "WebLogic", "WebSphere", "Struts", "Thymeleaf", "Swagger",
]
_KW_ALIASES = {
    "Spring Boot": ["spring boot", "springboot"], "REST APIs": ["rest api", "rest apis", "restful api"],
    "Node.js": ["node.js", "nodejs", "node js"], "Vue.js": ["vue.js", "vuejs", "vue"],
    "Next.js": ["next.js", "nextjs"], "Golang": ["golang"], "CI/CD": ["ci/cd", "cicd", "ci cd"],
    "Kubernetes": ["kubernetes", "k8s"], "PostgreSQL": ["postgresql", "postgres"],
    "Shell Scripting": ["shell scripting", "bash"], "Machine Learning": ["machine learning"],
    "GCP": ["gcp", "google cloud"], "HTML5": ["html5", "html"], "CSS3": ["css3", "css"],
}


def _kw_re(word):
    return re.compile(r"(?<![a-z0-9])" + re.escape(word.lower()) + r"(?![a-z0-9+#])")


_KW_PATTERNS = [(kw, [_kw_re(a) for a in _KW_ALIASES.get(kw, [kw])]) for kw in JD_KEYWORDS]


def jd_keyword_hits(text):
    """{keyword: (count, first_index)} for every JD keyword in the text."""
    low = (text or "").lower()
    hits = {}
    for kw, patterns in _KW_PATTERNS:
        count, first = 0, None
        for rx in patterns:
            for m in rx.finditer(low):
                count += 1
                first = m.start() if first is None else min(first, m.start())
        if count:
            hits[kw] = (count, first)
    # "Spring Boot" already covers a bare "Spring" style hit inside it; "Java" inside "J2EE" is separate
    return hits


def extract_jd_keywords(text, top=3):
    hits = jd_keyword_hits(text)
    ranked = sorted(hits.items(), key=lambda kv: (-kv[1][0], kv[1][1]))
    return [kw for kw, _ in ranked[:top]]


def build_hook(keywords):
    if not keywords:
        return "My experience and skills align well with the requirements mentioned in your post."
    if len(keywords) == 1:
        joined = keywords[0]
    elif len(keywords) == 2:
        joined = f"{keywords[0]} and {keywords[1]}"
    else:
        joined = f"{', '.join(keywords[:-1])}, and {keywords[-1]}"
    return f"My hands-on experience with {joined} maps directly to what you are looking for in this role."


COMPANY_WORDS_RE = re.compile(r"\b(inc|llc|ltd|corp|corporation|technologies|technology|solutions|systems|group|"
                              r"staffing|consulting|services|informatics|software|labs|global|it|careers|jobs|"
                              r"hiring|recruitment|talent)\b", re.I)


def greeting_name(recruiter_name):
    """First name of a person, or 'Hiring Manager' for company pages / unclear names."""
    name = re.sub(r"[^\w\s.'-]", " ", recruiter_name or "", flags=re.U).strip()
    words = [w for w in name.split() if w.replace(".", "").replace("'", "").replace("-", "").isalpha()]
    if not words or COMPANY_WORDS_RE.search(name) or len(words) > 5:
        return "Hiring Manager"
    first = words[0].strip(".")
    if len(first) < 2:
        return "Hiring Manager"
    return first[0].upper() + first[1:].lower() if first.isupper() or first.islower() else first


TITLE_CUT_RE = re.compile(r"\s+(?:with|who|having|for\s+(?:our|a|an|the)|in\s+(?:our|a)|needed|required|"
                          r"to\s+join|location|loc)\b.*$|\s*[|•].*$|[.!?;](\s.*)?$", re.I)


LEAD_IN_RE = re.compile(r"^(?:(?:for\s+)?the\s+(?:role|position)(?:\s+of)?|(?:role|position)\s+of|"
                        r"an?\s+(?=\w))\s*[:\-–]?\s*", re.I)
KEEP_UPPER = {"AI", "ML", "UI", "UX", "QA", "AWS", "GCP", "API", "SAP", "ETL", "BI", "FS", "SDET", "DBA", "IT",
              "SRE", "IAM", "MGA", "P&C", "US", "USA", "C2C", "W2", "F2F", "II", "III", "IV", "SR", "JR"}


def _smart_case(t):
    """ALL CAPS titles -> Title Case, keeping known acronyms."""
    if not t.isupper():
        return t
    return " ".join(w if w.strip("()/,-") in KEEP_UPPER else w.capitalize() for w in t.split())


def clean_title(title):
    """'Java Backend Developer with React and AI skills.' -> 'Java Backend Developer'"""
    t = re.sub(r"\s+", " ", title or "").strip(" -:–|")
    t = LEAD_IN_RE.sub("", t)
    t = _smart_case(t)
    t = TITLE_CUT_RE.sub("", t).strip(" -:–|,")
    if len(t) > 70:
        t = t[:70].rsplit(" ", 1)[0].strip(" -:–|,")
    return t


def job_title_for(row):
    from linkedin_scraper import detect_job_title
    title = clean_title(detect_job_title(row.get("job_description", "")))
    return title if len(title) >= 4 else row.get("role", "")


def build_subject(job_title, candidate_name):
    return f"Submission: {job_title} - {candidate_name}".replace("\n", " ").strip()


def hook_keywords(job_description, resume_text):
    """Top JD keywords the candidate really has (in the resume). Never claims a skill they lack."""
    have = set(jd_keyword_hits(resume_text or ""))
    return [k for k in extract_jd_keywords(job_description, top=len(JD_KEYWORDS)) if k in have][:3]


def resume_text(path):
    try:
        if not path:
            return ""
        if path.lower().endswith(".pdf"):
            from pypdf import PdfReader
            return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        from docx import Document
        from resume_customizer import _iter_paragraphs
        return "\n".join(p.text for p in _iter_paragraphs(Document(path)))
    except Exception:  # noqa: BLE001
        return ""


def availability_line(client):
    """Closing line from the demo. Says "immediate interview" only when the candidate really is immediate."""
    avail = str(client.get("availability", "")).strip()
    when = ("for an immediate interview" if avail.lower() in ("immediate", "immediately", "asap", "now")
            else f"for interviews ({avail})" if avail else "for interviews")
    return (f"The candidate is available {when}. Please feel free to reach out if you require any "
            "additional information.")


def build_body(row, client, job_title, candidate_resume_text=""):
    hook = build_hook(hook_keywords(row.get("job_description", ""), candidate_resume_text))
    lines = [
        f"Dear {greeting_name(row.get('recruiter_name', ''))},",
        "",
        f"I came across your LinkedIn post regarding the {job_title} opportunity and would like to submit my "
        f"profile for consideration. {hook} Please find my resume attached for your review.",
        "",
        "Candidate Details",
        f"Name: {client['name']}",
        f"Email: {client['email']}",
        f"Phone: {client['phone']}",
        f"LinkedIn: {client['linkedin']}",
        f"Location: {client['location']}",
        f"Open to Relocate: {client['relocation']}",
        f"Work Authorization: {client['work_auth']}",
        f"Availability: {client['availability']}",
        f"Total Experience: {client['experience']}",
        f"Expected Rate: {client.get('expected_rate', 'C2C Only (discuss with employer)')}",
        "",
        "Role Reference",
        f"Job Title: {job_title}",
        f"LinkedIn Post URL: {row.get('post_url', '')}",
        "",
        availability_line(client),
        "",
        "Best regards,",
        client["name"],
        client["phone"],
        client["email"],
    ]
    return "\n".join(lines)


def attachment_filename(candidate_name, path):
    ascii_name = unicodedata.normalize("NFKD", candidate_name or "Candidate").encode("ascii", "ignore").decode()
    ascii_name = re.sub(r"[^A-Za-z0-9]+", "", ascii_name.title()) or "Candidate"
    ext = os.path.splitext(path)[1].lower() or ".pdf"
    return f"{ascii_name}_Resume_{int(time.time())}{ext}"


def build_message(sender, to, subject, body, attachment=None, attach_name=None, cc=None, bcc=None,
                  in_reply_to=None, sender_name=None):
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender)) if sender_name else sender
    msg["To"] = to
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "gmail.com")
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    if attachment:
        ctype, _ = mimetypes.guess_type(attachment)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        with open(attachment, "rb") as f:
            msg.add_attachment(f.read(), maintype=maintype, subtype=subtype,
                               filename=attach_name or os.path.basename(attachment))
    return msg


# ---------------------------------------------------------------------------
# SMTP
# ---------------------------------------------------------------------------
def gmail_credentials():
    user = os.getenv("GMAIL_EMAIL", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    return user, password


def connect_smtp():
    """smtp.gmail.com:587 STARTTLS first; 465 SSL when 587 is blocked or times out.
    SMTP_HOST=localhost (with SMTP_PORT) is a local test server: plain, no login."""
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    user, password = gmail_credentials()
    if host in ("localhost", "127.0.0.1"):
        return smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "1025")), timeout=20)
    if not user or not password:
        raise RuntimeError("GMAIL_EMAIL / GMAIL_APP_PASSWORD missing in .env")
    ctx = ssl.create_default_context()
    try:
        server = smtplib.SMTP(host, 587, timeout=20)
        server.ehlo()
        server.starttls(context=ctx)
        server.ehlo()
        server.login(user, password)
        log("Gmail", "Connected (587 STARTTLS)")
        return server
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError("Gmail rejected the login. Use a Gmail App Password (2-Step Verification on).")
    except (OSError, socket.timeout, smtplib.SMTPException) as e:
        log("Gmail", f"587 failed ({str(e)[:80]}), trying 465 SSL...")
    server = smtplib.SMTP_SSL(host, 465, context=ctx, timeout=20)
    try:
        server.login(user, password)
    except smtplib.SMTPAuthenticationError:
        server.close()
        raise RuntimeError("Gmail rejected the login. Use a Gmail App Password (2-Step Verification on).")
    log("Gmail", "Connected (465 SSL)")
    return server


def send_message(server, msg):
    server.send_message(msg)  # strips the Bcc header but still delivers to Bcc
    return msg["Message-ID"]


# ---------------------------------------------------------------------------
# Resume dispatcher (spec 8.2: client-specific customizers hook in here)
# ---------------------------------------------------------------------------
def resume_path_for(client):
    for rel in client.get("resume_candidates", []):
        path = rel if os.path.isabs(rel) else os.path.join(db.BASE_DIR, rel)
        if os.path.exists(path):
            return path
    return None


def customize_resume(candidate_key, client, job_description):
    """Returns the file to attach. Falls back to the original resume when tailoring fails."""
    original = resume_path_for(client)
    if not original:
        raise RuntimeError(f"No resume file found for {client['name']} (resume_candidates in client_config.py)")
    try:
        custom = client.get("custom_customizer")
        if custom:
            module = importlib.import_module(custom)
            return module.customize(original, job_description, db.SCRATCH_DIR, candidate_name=client["name"]) \
                or original
        from resume_customizer import customize_resume as default_customizer
        return default_customizer(original, job_description, client["name"])
    except Exception as e:  # noqa: BLE001 - outreach still goes out with the original resume
        log("Resume", f"[yellow]Customization failed ({str(e)[:120]}): using the original resume.[/yellow]")
        return original


# ---------------------------------------------------------------------------
# Outreach run
# ---------------------------------------------------------------------------
def eligible_records(candidate_key, client, verbose=False):
    """Rows for this candidate's roles that are not mismatched and not yet sent by this candidate.
    verbose=True logs every recruiter skipped because this candidate already applied to them."""
    from client_config import CANDIDATE_ROLES
    roles = {r.lower() for r in CANDIDATE_ROLES[candidate_key]["search_roles"]}
    df = db.load_recruiters()
    history = db.load_history()
    operator, _ = gmail_credentials()
    blocked = {db.norm_email(client["email"]), db.norm_email(operator)}
    out, skipped = [], set()
    for _, row in df.iterrows():
        email = db.norm_email(row["recruiter_email"])
        if not email or email in blocked:
            continue
        if row["role"].lower() not in roles or row["email_sent_status"] == db.STATUS_MISMATCHED:
            continue
        if db.already_contacted(history, email, client["name"]):
            if verbose and email not in skipped:
                skipped.add(email)
                log("Filter", f"Already applied to {email}, skipping")
            continue
        if any(db.norm_email(o["recruiter_email"]) == email for o in out):
            continue
        out.append(row.to_dict())
    return out


def send_outreach(candidate_key, mode="test", daily_limit=50, records=None):
    """Sends to eligible recruiters for one candidate. Returns {'sent': n, 'failed': n, 'skipped': n}."""
    from client_config import CLIENTS, TEAM_LEAD_EMAIL, ADMIN_EMAIL
    client = CLIENTS[candidate_key]
    records = eligible_records(candidate_key, client, verbose=True) if records is None else records
    live = mode == "live"
    history = db.load_history()
    room = max(int(daily_limit) - db.sent_today_count(history), 0) if live else int(daily_limit)
    result = {"sent": 0, "failed": 0, "skipped": max(len(records) - room, 0)}
    records = records[:room]
    if not records:
        log("Gmail", "Nothing to send (no eligible recruiters or daily limit reached).")
        return result

    operator, _ = gmail_credentials()
    cv_text = resume_text(resume_path_for(client))
    server = connect_smtp()
    try:
        for i, row in enumerate(records, 1):
            to = db.norm_email(row["recruiter_email"])
            job_title = job_title_for(row)
            subject = build_subject(job_title, client["name"])
            body = build_body(row, client, job_title, cv_text)
            cc = [e for e in (client["email"], TEAM_LEAD_EMAIL) if e]
            bcc = [ADMIN_EMAIL] if ADMIN_EMAIL else []
            log("Gmail", f"{i}/{len(records)} {to} | {subject}")
            attachment = customize_resume(candidate_key, client, row.get("job_description", ""))
            attach_name = attachment_filename(client["name"], attachment)
            log("Resume", f"Attachment name: {attach_name}")
            if cc:
                log("CC", f"cc: {', '.join(cc)}" + (" (test mode: not sent)" if not live else ""))
            if live:
                msg = build_message(operator, to, subject, body, attachment, attach_name, cc, bcc,
                                    sender_name=client["name"])
            else:
                note = (f"[TEST MODE] Live mode would send this to {to}"
                        f"{' | CC ' + ', '.join(cc) if cc else ''}{' | BCC ' + ', '.join(bcc) if bcc else ''}\n\n")
                msg = build_message(operator or "test@localhost", operator or "test@localhost", "[TEST] " + subject,
                                    note + body, attachment, attach_name, sender_name=client["name"])
            try:
                message_id = send_message(server, msg)
                result["sent"] += 1
                who = row.get("recruiter_name", "") or to
                short_id = str(message_id).strip("<>").split("@")[0]
                log("Gmail", f"[green]Sent to {who} | {to} | ID: {short_id}[/green]"
                    + ("" if live else " (test copy to operator)"))
                if live:
                    db.append_history({
                        "recruiter_name": row.get("recruiter_name", ""), "recruiter_email": to,
                        "role": row.get("role", ""), "post_url": row.get("post_url", ""),
                        "candidate": client["name"], "email_sent_status": db.STATUS_SENT,
                        "timestamp": db.now_str(), "subject": subject, "message_id": message_id,
                        "followup_count": 0, "last_followup_at": "", "replied": 0,
                    })
                    db.set_recruiter_status(to, row.get("role", ""), db.STATUS_SENT)
            except (smtplib.SMTPException, OSError) as e:
                result["failed"] += 1
                log("Gmail", f"[red]Failed: {str(e)[:120]}[/red]")
                if live:
                    db.append_history({
                        "recruiter_name": row.get("recruiter_name", ""), "recruiter_email": to,
                        "role": row.get("role", ""), "post_url": row.get("post_url", ""),
                        "candidate": client["name"], "email_sent_status": db.STATUS_FAILED,
                        "timestamp": db.now_str(), "subject": subject, "message_id": "",
                        "followup_count": 0, "last_followup_at": "", "replied": 0,
                    })
                    db.set_recruiter_status(to, row.get("role", ""), db.STATUS_FAILED)
                if isinstance(e, smtplib.SMTPServerDisconnected):
                    server = connect_smtp()
            if i < len(records):
                log("Gmail", f"Waiting {SEND_DELAY_SECONDS}s before next send...")
                time.sleep(SEND_DELAY_SECONDS)
    finally:
        try:
            server.quit()
        except Exception:
            pass
    log("Gmail", f"Done: sent {result['sent']}, failed {result['failed']}, over limit {result['skipped']}")
    return result
