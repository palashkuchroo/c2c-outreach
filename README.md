# Recruitment and Outreach Automation System

LinkedIn C2C post scraper + Gmail outreach, built to `C2C_project_documentation.pdf`.

## Setup (Windows, Python 3.10+; also runs on macOS)

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS: source .venv/bin/activate
pip install -r requirements.txt
playwright install
copy .env.example .env            # fill Gmail App Password, AI keys, LinkedIn
python main.py                    # macOS shortcut: ./run.sh
```

First run: option **2** (log in once in the browser window; session.json is saved).

## Menu

| # | Action |
|---|---|
| 1 | Run Pipeline for a Client Candidate (Scrape -> Review -> type SEND) |
| 2 | Setup/Test LinkedIn Login Session |
| 3 | Scrape LinkedIn Only |
| 4 | View Pending Recruiters |
| 5 | Send Outreach to Pending Recruiters |
| 6 | Send Follow-Ups (threaded, no reply after X days) |
| 7 | Check Replies (IMAP) |
| 8 | Run Full Pipeline for ALL Candidates (Batch) |
| 9 | Export Analytics Report (analytics_report.html) |
| 10 | Validate Setup |

**Test mode** sends every mail to your own GMAIL_EMAIL only and records nothing.
**Live mode** sends to recruiters (CC candidate + team lead, BCC admin) after you type `SEND`.

## Files

`main.py` menu · `client_config.py` candidates/roles/exclusions · `linkedin_login.py` · `linkedin_scraper.py` ·
`gmail_sender.py` · `resume_customizer.py` · `followup_sender.py` · `imap_reply_detector.py` · `analytics.py` ·
`lock_util.py` · `db.py` (CSV schemas + migration) · `recruiters.csv` · `email_sent_history.csv` ·
`clients/` resumes · `scratch/` customized resumes. · `sample_customizer.py` template for a client-specific
resume customizer (copy it, set `custom_customizer` in `client_config.py`).

## Pipeline log (same steps as the team demo)

`[1]` database → `[2]` Gmail login check → `[Resume] Found resume` → `[3]` LinkedIn search per keyword
(`Found N posts`) → `[4]` recruiter extraction with AI (Groq first, then Gemini, then OpenRouter; every value the
AI gives is checked against the post text, and rules fill in when no key is set or the AI fails) →
`[Filter]` totals → `[5]` sending (`Already applied … skipping`, `[CC]`, `Sent to Name | email | ID`,
`Waiting Ns before next send`).

## Notes

- Spec choices kept where the demo video differs: Gmail SMTP + App Password (not the Gmail API),
  3 s between sends, attachment name `Name_Resume_<timestamp>`.
- Resume truth guard: AI rewrites may not add a technology or number that is not already in the resume.
- Follow-ups go to outreach with no reply after **X or more** days (so a missed day is not skipped forever).
- `clients/jane_doe_resume.docx` is a SAMPLE. Replace the sample candidate before Live mode.
- Tests: `python -m unittest discover -s tests -v`
