"""
analytics.py
Pipeline statistics in the terminal and a dark-themed HTML dashboard (analytics_report.html).
"""
import html
import os
from datetime import datetime, timedelta

from rich.table import Table

import db
from db import console, log

REPORT_PATH = os.path.join(db.BASE_DIR, "analytics_report.html")


def compute_stats(recruiters=None, history=None, today=None):
    recruiters = db.load_recruiters() if recruiters is None else recruiters
    history = db.load_history() if history is None else history
    today = today or datetime.now()
    sent = history[history["email_sent_status"] == db.STATUS_SENT]
    failed = history[history["email_sent_status"] == db.STATUS_FAILED]
    replied = sent[sent["replied"] == 1]
    status_counts = recruiters["email_sent_status"].value_counts().to_dict()

    def group(df_sent, key):
        rows = []
        for name, g in df_sent.groupby(key):
            n = len(g)
            r = int((g["replied"] == 1).sum())
            rows.append({"name": name or "-", "sent": n, "replied": r,
                         "rate": round(100 * r / n, 1) if n else 0.0,
                         "followups": int((g["followup_count"] > 0).sum())})
        return sorted(rows, key=lambda x: -x["sent"])

    days = []
    for d in range(13, -1, -1):
        day = (today - timedelta(days=d)).strftime("%Y-%m-%d")
        days.append({"day": day, "sent": int(sent["timestamp"].str.startswith(day).sum())})

    domains = sent["recruiter_email"].str.split("@").str[-1].value_counts().head(8)
    return {
        "generated": today.strftime(db.TIME_FMT),
        "scraped": len(recruiters),
        "pending": int(status_counts.get(db.STATUS_PENDING, 0)),
        "mismatched": int(status_counts.get(db.STATUS_MISMATCHED, 0)),
        "sent": len(sent),
        "failed": len(failed),
        "replied": len(replied),
        "reply_rate": round(100 * len(replied) / len(sent), 1) if len(sent) else 0.0,
        "followups": int(history["followup_count"].sum()) if not history.empty else 0,
        "by_candidate": group(sent, "candidate"),
        "by_role": group(sent, "role"),
        "days": days,
        "domains": [{"domain": k, "sent": int(v)} for k, v in domains.items()],
        "recent": history.sort_values("timestamp", ascending=False).head(25).to_dict("records"),
    }


def print_stats(s):
    t = Table(title="Outreach Analytics", header_style="bold cyan")
    t.add_column("Metric")
    t.add_column("Value", justify="right")
    for label, key in (("Posts saved", "scraped"), ("Pending", "pending"), ("Mismatched roles", "mismatched"),
                       ("Emails sent", "sent"), ("Failed", "failed"), ("Replies", "replied"),
                       ("Reply rate %", "reply_rate"), ("Follow-ups sent", "followups")):
        t.add_row(label, str(s[key]))
    console.print(t)


def _e(v):
    return html.escape(str(v if v is not None else ""))


def render_html(s):
    max_day = max([d["sent"] for d in s["days"]] + [1])
    kpis = [("Posts saved", s["scraped"]), ("Pending", s["pending"]), ("Emails sent", s["sent"]),
            ("Replies", s["replied"]), ("Reply rate", f"{s['reply_rate']}%"), ("Follow-ups", s["followups"]),
            ("Failed", s["failed"]), ("Mismatched", s["mismatched"])]
    kpi_html = "".join(f'<div class="kpi"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div></div>'
                       for k, v in kpis)
    bars = "".join(
        f'<div class="bar"><div class="fill" style="height:{int(100 * d["sent"] / max_day)}%"></div>'
        f'<span class="n">{d["sent"]}</span><span class="d">{_e(d["day"][5:])}</span></div>' for d in s["days"])

    def table(rows, cols):
        head = "".join(f"<th>{_e(c[0])}</th>" for c in cols)
        body = "".join("<tr>" + "".join(f"<td>{_e(r.get(c[1], ''))}</td>" for c in cols) + "</tr>" for r in rows)
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body or '<tr><td colspan=9>No data yet</td></tr>'}</tbody></table>"

    group_cols = [("Name", "name"), ("Sent", "sent"), ("Replied", "replied"), ("Reply %", "rate"),
                  ("Followed up", "followups")]
    recent_cols = [("Time", "timestamp"), ("Candidate", "candidate"), ("Recruiter", "recruiter_name"),
                   ("Email", "recruiter_email"), ("Subject", "subject"), ("Status", "email_sent_status"),
                   ("Follow-ups", "followup_count"), ("Replied", "replied")]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>C2C Outreach Analytics</title>
<style>
:root{{--bg:#0b0d12;--panel:#12151d;--line:#1f2430;--text:#e6e9ef;--mute:#8a93a6;--acc:#5b8cff;--ok:#3ccf91}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,Segoe UI,Inter,Roboto,sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:32px 24px 64px}}
h1{{font-size:22px;margin:0 0 4px;letter-spacing:-.01em}}.sub{{color:var(--mute);margin-bottom:24px}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:20px}}
.kpi{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}}
.k{{color:var(--mute);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}.v{{font-size:28px;font-weight:650;margin-top:4px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:16px}}
.card h2{{font-size:14px;margin:0 0 14px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.06em}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
.chart{{display:flex;align-items:flex-end;gap:8px;height:180px;padding-top:18px}}
.bar{{flex:1;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;position:relative}}
.fill{{width:100%;background:linear-gradient(180deg,var(--acc),#3a5fd0);border-radius:6px 6px 2px 2px;min-height:2px}}
.n{{position:absolute;top:0;font-size:11px;color:var(--text)}}.d{{font-size:10px;color:var(--mute);margin-top:6px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}}
th{{color:var(--mute);font-weight:600;font-size:12px}}td{{color:var(--text);max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
@media(max-width:800px){{.kpis{{grid-template-columns:repeat(2,1fr)}}.grid2{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>C2C Outreach Analytics</h1><div class="sub">Generated {_e(s['generated'])}</div>
<div class="kpis">{kpi_html}</div>
<div class="card"><h2>Emails sent, last 14 days</h2><div class="chart">{bars}</div></div>
<div class="grid2"><div class="card"><h2>By candidate</h2>{table(s['by_candidate'], group_cols)}</div>
<div class="card"><h2>By role</h2>{table(s['by_role'], group_cols)}</div></div>
<div class="card"><h2>Top recruiter domains</h2>{table(s['domains'], [('Domain', 'domain'), ('Sent', 'sent')])}</div>
<div class="card"><h2>Recent outreach</h2>{table(s['recent'], recent_cols)}</div>
</div></body></html>"""


def export_report(path=REPORT_PATH):
    s = compute_stats()
    print_stats(s)
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html(s))
    log("Analytics", f"Report saved: {os.path.basename(path)}")
    return path
