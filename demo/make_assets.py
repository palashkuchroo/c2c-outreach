"""
Builds the still images for the demo (demo/out/assets): title card, end card, the test email that
really arrived (read from Gmail over IMAP), a before/after of the AI-tailored resume, and a full-page
shot of analytics_report.html. Run after record_session.py.
"""
import email, glob, html, imaplib, os, re, sys
from email.header import decode_header, make_header
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from gmail_sender import gmail_credentials  # noqa: E402
from resume_customizer import _iter_paragraphs  # noqa: E402
from docx import Document  # noqa: E402

A = os.path.join(HERE, "out", "assets")
os.makedirs(A, exist_ok=True)
esc = html.escape

CSS = """
*{box-sizing:border-box} html,body{margin:0;width:1920px;height:1080px;background:#0b0f14;color:#e6ebf1;
font-family:-apple-system,'SF Pro Display',Helvetica,Arial,sans-serif;overflow:hidden}
.k{color:#7ee787}.muted{color:#8b98a9}
.card{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:#11161d;border-radius:18px;
box-shadow:0 30px 80px rgba(0,0,0,.55),0 0 0 1px #232b36}
.tag{display:inline-block;padding:6px 14px;border-radius:99px;background:#16261b;color:#7ee787;font-size:20px;font-weight:600;letter-spacing:.04em}
"""


def page_html(body):
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"


title = page_html("""
<div style="position:absolute;left:160px;top:300px;width:1600px">
 <div class="tag">INTERNSHIP TASK · API C2C</div>
 <div style="font-size:104px;font-weight:800;line-height:1.02;margin-top:34px;letter-spacing:-.02em">C2C Recruiter<br>Outreach Automation</div>
 <div style="font-size:38px;margin-top:34px;color:#aab4c0;line-height:1.35">LinkedIn search &nbsp;→&nbsp; AI recruiter extraction &nbsp;→&nbsp; tailored resume &nbsp;→&nbsp; Gmail outreach</div>
 <div style="font-size:26px;margin-top:60px;color:#5c6773">Python · Playwright · Gmail SMTP/IMAP · Groq / Gemini AI</div>
</div>""")

end = page_html("""
<div style="position:absolute;left:160px;top:230px;width:1600px">
 <div class="tag">ALSO BUILT IN</div>
 <div style="font-size:84px;font-weight:800;margin-top:30px;letter-spacing:-.02em">Built for the whole workflow</div>
 <div style="display:grid;grid-template-columns:1fr 1fr;gap:26px 60px;margin-top:56px;font-size:36px;color:#c9d1db">
  <div><span class="k">✓</span> Threaded follow-ups after X days</div>
  <div><span class="k">✓</span> Reply detection over IMAP</div>
  <div><span class="k">✓</span> Batch mode for many candidates</div>
  <div><span class="k">✓</span> Daily send limit + duplicate guard</div>
  <div><span class="k">✓</span> AI extraction checked against the post</div>
  <div><span class="k">✓</span> Resume truth guard (no fake skills)</div>
  <div><span class="k">✓</span> Client-specific resume customizers</div>
  <div><span class="k">✓</span> Live mode only after typing SEND</div>
 </div>
</div>""")


def latest_test_mail():
    u, p = gmail_credentials()
    m = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    m.login(u, p)
    m.select("INBOX", readonly=True)
    ids = m.search(None, "SUBJECT", '"[TEST] Submission"')[1][0].split()
    msg = email.message_from_bytes(m.fetch(ids[-1], "(RFC822)")[1][0][1])
    m.logout()
    body = next(pt for pt in msg.walk() if pt.get_content_type() == "text/plain").get_payload(decode=True).decode()
    files = [pt.get_filename() for pt in msg.walk() if pt.get_filename()]
    return str(make_header(decode_header(msg["Subject"]))), body, files


subject, body, files = latest_test_mail()
lines = body.strip().splitlines()
note, rest = lines[0], "\n".join(lines[2:]) if len(lines) > 2 else ""
# mask the operator's own address; keep the content exactly as sent
u, _ = gmail_credentials()
rest = rest.replace(u, "your-gmail@gmail.com")
cut = rest.find("Role Reference")
cols = [rest[:cut].rstrip(), rest[cut:]] if cut > 0 else [rest]


def mark_up(txt):
    h = esc(txt)
    for head in ("Candidate Details", "Role Reference", "Best regards,"):
        h = h.replace(head, f"<b style='color:#fff'>{head}</b>")
    return re.sub(r"(The candidate is available[^\n]*)", r"<span style='color:#7ee787'>\1</span>", h)


PRE = "flex:1;font:22px/1.42 -apple-system,Helvetica,Arial;white-space:pre-wrap;margin:0;color:#c9d1db"
body_cols = "".join(f"<pre style='{PRE}'>{mark_up(c)}</pre>" for c in cols)
mail = page_html(f"""
<div class="card" style="width:1560px;top:40px;transform:translateX(-50%);padding:40px 56px 36px">
 <div style="display:flex;justify-content:space-between;align-items:center">
  <div class="tag">RECEIVED IN INBOX · TEST MODE</div><div class="muted" style="font-size:22px">read back from Gmail over IMAP</div></div>
 <div style="font-size:40px;font-weight:700;margin-top:26px">{esc(subject)}</div>
 <div class="muted" style="font-size:22px;margin-top:10px">{esc(note)}</div>
 <div style="display:flex;gap:44px;margin-top:22px">
  {body_cols}
 </div>
 <div style="margin-top:22px;display:flex;gap:16px">
  {''.join(f"<div style='padding:14px 22px;border-radius:12px;background:#1a222c;border:1px solid #2b3542;font-size:22px'>📎 {esc(f)}</div>" for f in files)}
 </div>
</div>""")

# resume before/after: latest tailored DOCX vs the original
orig = "clients/jane_doe_resume.docx"
latest = sorted(glob.glob("scratch/*.docx"), key=os.path.getmtime)[-1]
a = [p.text for p in _iter_paragraphs(Document(orig))]
b = [p.text for p in _iter_paragraphs(Document(latest))]
pairs = [(x, y) for x, y in zip(a, b) if x != y][:3]
rows = "".join(f"""<div style="display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:26px">
 <div style="background:#1d1416;border:1px solid #3a2328;border-radius:12px;padding:20px 24px;font-size:23px;line-height:1.45;color:#e7c3c3">{esc(x)}</div>
 <div style="background:#13201a;border:1px solid #24402f;border-radius:12px;padding:20px 24px;font-size:23px;line-height:1.45;color:#c9ecd3">{esc(y)}</div></div>"""
               for x, y in pairs)
resume = page_html(f"""
<div class="card" style="width:1640px;padding:44px 56px">
 <div class="tag">AI-TAILORED RESUME · GEMINI</div>
 <div style="display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:30px;font-size:24px;font-weight:700">
  <div style="color:#ff8b8b">Original</div><div style="color:#7ee787">Tailored for this job</div></div>
 {rows}
 <div class="muted" style="font-size:22px;margin-top:30px">Guard: rejected if it adds a skill, number or job title the resume does not already have.</div>
</div>""")

with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_page(viewport={"width": 1920, "height": 1080})
    for name, doc in (("title", title), ("end", end), ("email", mail), ("resume", resume)):
        pg.set_content(doc)
        pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(A, f"{name}.png"))
    # the report is a narrow page: shoot it at its own width, scaled up to fill 1920 px
    rp = br.new_page(viewport={"width": 1100, "height": 619}, device_scale_factor=1920 / 1100)
    rp.goto("file://" + os.path.join(ROOT, "analytics_report.html"))
    rp.wait_for_timeout(800)
    rp.screenshot(path=os.path.join(A, "analytics_full.png"), full_page=True)
    br.close()
print("assets:", sorted(os.listdir(A)), "| resume pairs:", len(pairs), "| attachments:", files)
