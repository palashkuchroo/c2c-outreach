# c2c-outreach

Finds LinkedIn posts for US Java C2C / W2 / Full-Time / Bench Sales / Hotlist roles
from the last 24 hours, pulls recruiter details, and mails them with your template.

## Flow

```
login (once) → search keywords (past 24h) → read posts → filter (Java + US + has email)
            → data/leads.csv → render template → dry run previews → --send
```

## Setup

```bash
npm install
npx playwright install chromium
cp .env.example .env        # fill LinkedIn + SMTP
npm run login               # browser opens; finish 2FA by hand if asked
```

## Daily use

```bash
npm run scrape              # → data/leads.csv, data/leads.json
npm run mail                # dry run → out/previews/*.txt   (read these!)
npm run mail -- --send      # send for real
```

## Files you edit

| File | What |
|---|---|
| `keywords.json` | search phrases |
| `templates/email.txt` | mail from the team. First line `Subject: ...`. Fields: `{{first_name}} {{name}} {{role}} {{tags}} {{post_url}} {{profile_url}} {{from_name}} {{from_email}}` |
| `data/suppress.txt` | one email per line, never mailed (people who said "remove") |
| `.env` | logins, caps, delays |

## Filters

- **Last 24h**: LinkedIn search filter `datePosted=past-24h`, sorted by date.
- **US only**: LinkedIn has no location filter for posts, so text is scored:
  US states / `City, TX` / USA / Remote-US / USC-GC-H1B / C2C-W2 / US phone = plus;
  India/UK/Canada cities, LPA, INR = minus. Score ≥ 2 passes. Rules in `src/extract.js`.
- **Java**: post must say Java / Spring Boot / J2EE / microservices.

## Safety rails

- Mail is dry run unless `--send`.
- One mail per address ever (`data/sent.json`), cap per run (`MAIL_CAP`), random delay between mails.
- Every mail has a "reply remove" line; add those to `suppress.txt`.
- No captcha / check bypass: if LinkedIn asks, you solve it in the window.
- Keep it to one or two runs a day. LinkedIn limits automated use of accounts.

## When LinkedIn changes its page

If a keyword prints `no posts read`, the page was saved to `out/debug-*.html/.png`.
Fix the selectors in `readPostsInPage()` in `src/linkedin.js`, then `npm test`.
