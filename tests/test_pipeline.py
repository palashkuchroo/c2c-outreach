"""Run:  python -m unittest discover -s tests -v"""
import os
import shutil
import sys
import tempfile
import unittest
import warnings
from datetime import datetime, timedelta
from email import message_from_bytes
from unittest import mock

warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import db  # noqa: E402
import linkedin_scraper as ls  # noqa: E402
import gmail_sender as gs  # noqa: E402
import resume_customizer as rc  # noqa: E402
import followup_sender as fs  # noqa: E402
import imap_reply_detector as imapd  # noqa: E402
import analytics  # noqa: E402
from client_config import CLIENTS  # noqa: E402

CAND = "sample_candidate"
CLIENT = CLIENTS[CAND]
JAVA_POST = """Hiring: Senior Java Developer
Location: Dallas, TX (Hybrid) | C2C
Must have Java 17, Spring Boot, Microservices, Kafka, AWS and PostgreSQL.
Share resumes to John.Smith@AcmeStaffing.com"""


class TempDB(unittest.TestCase):
    """Points every CSV at a temp folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patches = [
            mock.patch.object(db, "RECRUITERS_CSV", os.path.join(self.tmp, "recruiters.csv")),
            mock.patch.object(db, "HISTORY_CSV", os.path.join(self.tmp, "email_sent_history.csv")),
            mock.patch.object(db, "SCRATCH_DIR", os.path.join(self.tmp, "scratch")),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
class TestFilters(unittest.TestCase):
    def test_emails_mailto_first_and_junk(self):
        self.assertEqual(ls.extract_emails("x a.b@corp.io, logo@2x.png test@example.com", ["Hr@Firm.com"]),
                         ["hr@firm.com", "a.b@corp.io"])
        self.assertEqual(ls.pick_recruiter_email(["me@gmail.com", "rec@firm.com"]), "rec@firm.com")
        self.assertEqual(ls.pick_recruiter_email(["me@gmail.com", "rec@firm.com"], ["me@gmail.com"]), "me@gmail.com")

    def test_is_usa_job(self):
        self.assertTrue(ls.is_usa_job("Java Developer, Dallas, TX"))
        self.assertTrue(ls.is_usa_job("Remote USA, C2C"))
        self.assertTrue(ls.is_usa_job("Onsite in Indiana"))
        self.assertTrue(ls.is_usa_job("Need H1B or GC candidates"))
        self.assertFalse(ls.is_usa_job("Java Developer C2C, Pune"))
        self.assertFalse(ls.is_usa_job("Dallas, TX or Toronto, Canada"))
        self.assertFalse(ls.is_usa_job("12 LPA java role"))
        self.assertFalse(ls.is_usa_job("Java Developer C2C remote"))  # no US signal at all

    def test_detect_job_title(self):
        self.assertEqual(ls.detect_job_title(JAVA_POST), "Senior Java Developer")
        self.assertEqual(ls.detect_job_title("Job Description: we need a Java developer\nRole: Java Backend Engineer"),
                         "Java Backend Engineer")
        self.assertEqual(ls.detect_job_title("🚨 URGENT HIRING – Java Front-End Developer\nmore"),
                         "Java Front-End Developer")
        self.assertEqual(ls.detect_job_title("● Looking for Java Backend Developer with React."),
                         "Java Backend Developer with React.")
        self.assertEqual(ls.detect_job_title("Required skills: Java developer experience 5 years"),
                         "Required skills: Java developer experience 5 years")

    def test_strict_filter(self):
        self.assertEqual(ls.matches_strict_filter(JAVA_POST, CAND)[0], db.STATUS_PENDING)
        self.assertEqual(ls.matches_strict_filter("Role: QA Automation Engineer\nSelenium", CAND)[0],
                         db.STATUS_MISMATCHED)
        self.assertEqual(ls.matches_strict_filter("Role: Salesforce Developer\nApex", CAND)[0], db.STATUS_MISMATCHED)
        self.assertIsNone(ls.matches_strict_filter("We have Java consultants available on my bench", CAND)[0])
        hiring = "Role: Java Developer, Dallas, TX. No bench sales please. Looking for new opportunities? Apply."
        self.assertEqual(ls.matches_strict_filter(hiring, CAND)[0], db.STATUS_PENDING)
        self.assertEqual(ls.matches_strict_filter("Role: Java Developer with QA exposure", CAND)[0],
                         db.STATUS_PENDING)
        self.assertEqual(ls.matches_strict_filter("Role: JavaScript Developer", CAND)[0], db.STATUS_MISMATCHED)

    def test_query_and_urls(self):
        self.assertEqual(ls.build_query("Java Developer"),
                         'Java Developer C2C -bench -sales -hotlist -W2 -fulltime -"available consultants"')
        url = ls.search_url(ls.build_query("Java Developer"))
        for part in ("datePosted=%22past-24h%22", "sortBy=%22date_posted%22", "103644278", "/search/results/content/"):
            self.assertIn(part, url)
        self.assertEqual(ls.clean_post_url("https://www.linkedin.com/posts/jane_java-activity-1-abc?utm_source=share&x=1"),
                         "https://www.linkedin.com/posts/jane_java-activity-1-abc")
        self.assertEqual(ls.clean_post_url("not a link"), "")
        self.assertEqual(ls.clean_post_url("https://lnkd.in/p/gfADN9ua?trk=x"), "https://lnkd.in/p/gfADN9ua")
        self.assertEqual(ls.clean_post_url("https://evil.com/linkedin.com/x"), "")
        self.assertEqual(ls.name_from_profile("https://www.linkedin.com/in/neel-war-1a2b3c4d/"), "Neel War")


# ---------------------------------------------------------------------------
class TestEmailBuild(unittest.TestCase):
    def test_keywords_and_hook(self):
        self.assertEqual(gs.extract_jd_keywords("JavaScript and React, React, React"), ["React", "JavaScript"])
        self.assertNotIn("Java", gs.extract_jd_keywords("JavaScript only", top=5))
        kws = gs.extract_jd_keywords(JAVA_POST, top=3)
        self.assertEqual(len(kws), 3)
        self.assertEqual(gs.build_hook(["Java", "Spring Boot", "PostgreSQL"]),
                         "My hands-on experience with Java, Spring Boot, and PostgreSQL maps directly to what you are "
                         "looking for in this role.")
        self.assertIn("align well", gs.build_hook([]))
        self.assertGreaterEqual(len(gs.JD_KEYWORDS), 60)

    def test_clean_title(self):
        self.assertEqual(gs.clean_title("Java Backend Developer with React and Strong AI Tools and Agentic AI skills."),
                         "Java Backend Developer")
        self.assertEqual(gs.clean_title("Senior Java Developer - Commercial P&C / MGA"),
                         "Senior Java Developer - Commercial P&C / MGA")
        self.assertEqual(gs.clean_title("Java Lead | Dallas, TX"), "Java Lead")
        self.assertEqual(gs.clean_title("AGENTIC AI DEVELOPER"), "Agentic AI Developer")
        self.assertEqual(gs.clean_title("JAVA FULL STACK DEVELOPER"), "Java Full Stack Developer")
        self.assertEqual(gs.clean_title("the role Java FS developer With Mainframe"), "Java FS developer")
        self.assertEqual(ls.detect_job_title("We're Hiring: Developer – Platform/Product"), "Developer – Platform/Product")
        self.assertEqual(gs.clean_title("Java Developer / F2F Required"), "Java Developer / F2F")
        self.assertEqual(gs.job_title_for({"job_description": "nothing useful", "role": "Java Developer"}),
                         "Java Developer")

    def test_greeting(self):
        self.assertEqual(gs.greeting_name("JAN SHAREEF"), "Jan")
        self.assertEqual(gs.greeting_name("Neel war"), "Neel")
        self.assertEqual(gs.greeting_name("AMS Informatics (Klicksoft Technologies)"), "Hiring Manager")
        self.assertEqual(gs.greeting_name(""), "Hiring Manager")
        self.assertEqual(gs.greeting_name("McKenzie Doe"), "McKenzie")

    def test_subject_body_attachment(self):
        row = {"recruiter_name": "John Smith", "job_description": JAVA_POST, "role": "Java Developer",
               "post_url": "https://www.linkedin.com/posts/x"}
        title = gs.job_title_for(row)
        self.assertEqual(gs.build_subject(title, "Jane Doe"), "Submission: Senior Java Developer - Jane Doe")
        cv = gs.resume_text(os.path.join(ROOT, "clients", "jane_doe_resume.docx"))
        body = gs.build_body(row, CLIENT, title, cv)
        self.assertNotIn("Kafka", body)  # in the JD, not in the resume: never claimed
        self.assertIn("Spring Boot", body)
        self.assertIn("align well", gs.build_body(row, CLIENT, title, ""))  # no resume text: no claims
        for text in ("Dear John,", "Candidate Details", "Name: Jane Doe", "Work Authorization: H1B",
                     "Open to Relocate: Yes", "Total Experience: 5+ Years", "Role Reference",
                     "Job Title: Senior Java Developer", "LinkedIn Post URL: https://www.linkedin.com/posts/x",
                     "My hands-on experience with"):
            self.assertIn(text, body)
        name = gs.attachment_filename("Jöse Ñúñez", "/x/y.pdf")
        self.assertRegex(name, r"^JoseNunez_Resume_\d{10}\.pdf$")

    def test_message_headers(self):
        msg = gs.build_message("op@gmail.com", "rec@firm.com", "Subj", "Body",
                               os.path.join(ROOT, "clients", "jane_doe_resume.docx"), "JaneDoe_Resume_1.docx",
                               cc=["janedoe@example.com", "lead@team.com"], bcc=["admin@team.com"],
                               in_reply_to="<abc@gmail.com>", sender_name="Jane Doe")
        self.assertEqual(msg["Cc"], "janedoe@example.com, lead@team.com")
        self.assertEqual(msg["Bcc"], "admin@team.com")
        self.assertEqual(msg["In-Reply-To"], "<abc@gmail.com>")
        self.assertEqual(msg["References"], "<abc@gmail.com>")
        self.assertTrue(msg["Message-ID"].endswith("@gmail.com>"))
        self.assertEqual([a.get_filename() for a in msg.iter_attachments()], ["JaneDoe_Resume_1.docx"])


# ---------------------------------------------------------------------------
class TestDB(TempDB):
    def test_migration(self):
        with open(db.RECRUITERS_CSV, "w") as f:
            f.write("recruiter_email,junk,role\nA@x.com,1,Java Developer\n")
        df = db.load_recruiters()
        self.assertEqual(list(df.columns), db.RECRUITER_COLUMNS)
        self.assertEqual(df.iloc[0]["recruiter_email"], "A@x.com")
        with open(db.HISTORY_CSV, "w") as f:
            f.write("recruiter_email,candidate\nb@x.com,Jane Doe\n")
        h = db.load_history()
        self.assertEqual(list(h.columns), db.HISTORY_COLUMNS)
        self.assertEqual(int(h.iloc[0]["replied"]), 0)

    def test_add_dedupe_and_contacted(self):
        rec = {"recruiter_name": "J", "recruiter_email": "J@x.com", "role": "Java Developer", "post_url": "u",
               "job_description": "multi\nline, \"quoted\" text", "email_sent_status": "pending",
               "timestamp": db.now_str()}
        self.assertEqual(len(db.add_recruiters([rec, dict(rec, recruiter_email="j@x.com")])), 1)
        self.assertEqual(len(db.add_recruiters([rec])), 0)
        self.assertEqual(db.load_recruiters().iloc[0]["job_description"], "multi\nline, \"quoted\" text")
        db.add_recruiters([dict(rec, post_url="https://www.linkedin.com/in/j-1/")])
        self.assertEqual(db.load_recruiters().iloc[0]["post_url"], "u")  # profile link never replaces
        db.add_recruiters([dict(rec, post_url="https://lnkd.in/p/abc")])
        self.assertEqual(db.load_recruiters().iloc[0]["post_url"], "https://lnkd.in/p/abc")
        self.assertEqual(len(db.load_recruiters()), 1)
        db.append_history({"recruiter_email": "j@x.com", "candidate": "Jane Doe", "email_sent_status": "sent",
                           "timestamp": db.now_str()})
        h = db.load_history()
        self.assertTrue(db.already_contacted(h, "J@X.com", "Jane Doe"))
        self.assertFalse(db.already_contacted(h, "j@x.com", "Other Person"))
        self.assertEqual(db.sent_today_count(h), 1)


# ---------------------------------------------------------------------------
class TestResumeCustomizer(TempDB):
    def setUp(self):
        super().setUp()
        self.resume = os.path.join(ROOT, "clients", "jane_doe_resume.docx")

    def test_structure(self):
        from docx import Document
        s = rc.extract_structure(Document(self.resume))
        self.assertEqual(len(s["summary"]), 1)
        self.assertEqual(len(s["skills"]), 4)
        self.assertEqual(len(s["experience"]), 3)  # bullets only, not the company/date lines
        self.assertTrue(all("20" not in p.text for p in s["experience"]))

    def test_truth_guard(self):
        from docx import Document
        text = "\n".join(p.text for p in rc._iter_paragraphs(Document(self.resume)))
        techs = rc._techs(text)
        orig = "Built Spring Boot microservices exposing REST APIs for order processing, deployed with Docker on AWS."
        self.assertTrue(rc.accept_rewrite(orig, "Developed AWS-hosted Spring Boot microservices with REST APIs "
                                                "for order processing, shipped in Docker.", text, techs))
        self.assertFalse(rc.accept_rewrite(orig, "Built Spring Boot microservices with Kafka streaming on AWS "
                                                 "for order processing.", text, techs))  # Kafka not in resume
        self.assertFalse(rc.accept_rewrite(orig, "Built Spring Boot microservices serving 2 million users on AWS "
                                                 "with Docker.", text, techs))  # invented number
        self.assertFalse(rc.accept_rewrite(orig, "Short.", text, techs))
        summary = ("Java Developer with 5+ years of experience building backend services with Spring Boot, "
                   "Microservices and REST APIs on AWS, with strong SQL and PostgreSQL skills.")
        self.assertFalse(rc.accept_rewrite(summary, "Senior " + summary, text, techs, kind="summary"))
        bullet = "Developed Java backend modules with JPA and MySQL and maintained Jenkins CI pipelines with Maven builds."
        self.assertFalse(rc.accept_rewrite(bullet, "Developed Java backend modules and React components with JPA and "
                                                   "MySQL, maintaining Jenkins CI pipelines with Maven builds.",
                                           text, techs, kind="experience"))  # React never used at this job
        self.assertTrue(rc.accept_rewrite(orig, "Built Java Spring Boot microservices exposing REST APIs for order "
                                                "processing, deployed with Docker on AWS.", text, techs,
                                          kind="experience"))  # Java is implied by Spring Boot
        self.assertFalse(rc.accept_rewrite("Languages: Java, SQL, JavaScript", "Frameworks: Spring Boot, React, "
                                           "Hibernate, JPA", text, techs, kind="skills"))
        self.assertTrue(rc.accept_rewrite("Languages: Java, SQL, JavaScript", "Languages: Java, JavaScript, SQL",
                                          text, techs, kind="skills"))

    def test_stuffing_guard(self):
        orig = "Improved PostgreSQL query performance by tuning indexes and Hibernate mappings for reporting services."
        stuffed = "Improved PostgreSQL query performance for Java microservices by tuning indexes and Java Hibernate mappings for backend microservices."
        fine = "Tuned PostgreSQL indexes and Hibernate mappings to speed up queries for Java reporting services."
        techs = {"PostgreSQL", "Hibernate", "Java", "Microservices"}
        text = orig + " Java Microservices"
        self.assertFalse(rc.accept_rewrite(orig, stuffed, text, techs))
        self.assertTrue(rc.accept_rewrite(orig, fine, text, techs))

    def test_customize_end_to_end_with_stub_ai(self):
        from docx import Document
        doc = Document(self.resume)
        s = rc.extract_structure(doc)
        summary = [p.text for p in s["summary"]]
        paras = [p.text for p in s["experience"]]
        skills = [p.text for p in s["skills"]]
        new_paras = list(paras)
        new_paras[0] = ("Environment: Delivered AWS-hosted Spring Boot microservices exposing REST APIs for "
                        "order processing, packaged and deployed with Docker.")
        new_paras[1] = "Tuned PostgreSQL with Kafka and Hibernate mappings for faster reporting services."  # Kafka: rejected
        reply = {"rewritten_summary": [summary[0].replace("building", "delivering")],
                 "rewritten_paragraphs": new_paras,
                 "rewritten_skills": [skills[1], skills[0], skills[2], skills[3]]}
        import json
        with mock.patch.object(rc, "ai_available", return_value=True), \
                mock.patch.object(rc, "ai_complete", return_value=(json.dumps(reply), "stub")), \
                mock.patch.object(rc, "docx_to_pdf", return_value=None):
            out = rc.customize_resume(self.resume, JAVA_POST, "Jane Doe", out_dir=db.SCRATCH_DIR)
        self.assertTrue(out.endswith(".docx") and os.path.dirname(out) == db.SCRATCH_DIR)
        texts = [p.text for p in Document(out).paragraphs]
        self.assertIn(new_paras[0], texts)
        self.assertIn(paras[1], texts)  # Kafka rewrite was refused, original kept
        self.assertTrue(any("delivering backend services" in t for t in texts))
        bullet = next(p for p in Document(out).paragraphs if p.text.startswith("Environment:"))
        self.assertTrue(bullet.runs[0].bold)  # bold label run kept
        self.assertEqual(bullet.style.name, "List Bullet")

    def test_no_ai_returns_original(self):
        with mock.patch.object(rc, "ai_available", return_value=False):
            self.assertEqual(rc.customize_resume(self.resume, JAVA_POST, "Jane Doe"), self.resume)

    def test_bad_ai_reply_returns_original(self):
        with mock.patch.object(rc, "ai_available", return_value=True), \
                mock.patch.object(rc, "ai_complete", return_value=("not json", "stub")):
            self.assertEqual(rc.customize_resume(self.resume, JAVA_POST, "Jane Doe"), self.resume)

    def test_parse_json(self):
        self.assertEqual(rc.parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(rc.parse_json('Sure! {"a": [1]} done'), {"a": [1]})
        self.assertIsNone(rc.parse_json("nope"))


# ---------------------------------------------------------------------------
class FakeSMTP:
    def __init__(self):
        self.sent = []

    def send_message(self, msg):
        self.sent.append(msg)

    def quit(self):
        pass


class TestSendFlow(TempDB):
    def seed(self):
        db.add_recruiters([
            {"recruiter_name": "John Smith", "recruiter_email": "john.smith@acmestaffing.com", "role": "Java Developer",
             "post_url": "https://www.linkedin.com/posts/p1", "job_description": JAVA_POST,
             "email_sent_status": "pending", "timestamp": db.now_str()},
            {"recruiter_name": "QA Person", "recruiter_email": "qa@firm.com", "role": "Java Developer",
             "post_url": "u2", "job_description": "Role: QA Engineer", "email_sent_status": "mismatched_role",
             "timestamp": db.now_str()},
            {"recruiter_name": "Self", "recruiter_email": "janedoe@example.com", "role": "Java Developer",
             "post_url": "u3", "job_description": JAVA_POST, "email_sent_status": "pending",
             "timestamp": db.now_str()},
        ])

    def run_send(self, mode):
        fake = FakeSMTP()
        env = {"GMAIL_EMAIL": "operator@gmail.com", "GMAIL_APP_PASSWORD": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(gs, "connect_smtp", return_value=fake), \
                mock.patch.object(gs.time, "sleep"), \
                mock.patch("resume_customizer.ai_available", return_value=False), \
                mock.patch("client_config.TEAM_LEAD_EMAIL", "lead@team.com"), \
                mock.patch("client_config.ADMIN_EMAIL", "admin@team.com"):
            res = gs.send_outreach(CAND, mode=mode, daily_limit=10)
        return res, fake

    def test_test_mode_goes_to_operator_only(self):
        self.seed()
        res, fake = self.run_send("test")
        self.assertEqual(res["sent"], 1)  # mismatched + candidate's own address skipped
        msg = fake.sent[0]
        self.assertEqual(msg["To"], "operator@gmail.com")
        self.assertIsNone(msg["Cc"])
        self.assertTrue(msg["Subject"].startswith("[TEST] Submission: Senior Java Developer - Jane Doe"))
        self.assertTrue(db.load_history().empty)
        self.assertEqual(db.load_recruiters().iloc[0]["email_sent_status"], "pending")

    def test_live_mode_records_and_dedupes(self):
        self.seed()
        res, fake = self.run_send("live")
        self.assertEqual(res["sent"], 1)
        msg = fake.sent[0]
        self.assertEqual(msg["To"], "john.smith@acmestaffing.com")
        self.assertEqual(msg["Cc"], "janedoe@example.com, lead@team.com")
        self.assertEqual(msg["Bcc"], "admin@team.com")
        self.assertRegex([a.get_filename() for a in msg.iter_attachments()][0], r"^JaneDoe_Resume_\d+\.docx$")
        h = db.load_history()
        self.assertEqual(len(h), 1)
        self.assertEqual(h.iloc[0]["message_id"], msg["Message-ID"])
        self.assertEqual(h.iloc[0]["candidate"], "Jane Doe")
        self.assertEqual(db.load_recruiters().iloc[0]["email_sent_status"], "sent")
        res2, fake2 = self.run_send("live")
        self.assertEqual(res2["sent"], 0)
        self.assertEqual(fake2.sent, [])

    def test_followup_threading(self):
        self.seed()
        self.run_send("live")
        h = db.load_history()
        old = (datetime.now() - timedelta(days=8)).strftime(db.TIME_FMT)
        h.loc[0, "timestamp"] = old
        db.save_history(h)
        self.assertEqual(fs.eligible_followups(db.load_history(), 7), [0])
        self.assertEqual(fs.eligible_followups(db.load_history(), 9), [])
        fake = FakeSMTP()
        with mock.patch.dict(os.environ, {"GMAIL_EMAIL": "operator@gmail.com", "GMAIL_APP_PASSWORD": "x"}), \
                mock.patch.object(fs, "connect_smtp", return_value=fake), \
                mock.patch.object(fs, "ai_complete", return_value=(None, None)), \
                mock.patch.object(fs.time, "sleep"):
            res = fs.send_followups(days=7, mode="live")
        self.assertEqual(res["sent"], 1)
        msg = fake.sent[0]
        original_id = db.load_history().iloc[0]["message_id"]
        self.assertEqual(msg["In-Reply-To"], original_id)
        self.assertEqual(msg["References"], original_id)
        self.assertTrue(msg["Subject"].startswith("Re: Submission: "))
        self.assertEqual(int(db.load_history().iloc[0]["followup_count"]), 1)
        self.assertEqual(fs.eligible_followups(db.load_history(), 7), [])

    def test_value_prop_guard(self):
        resume = "Java Spring Boot AWS"
        with mock.patch.object(fs, "ai_complete", return_value=("I bring deep Kafka expertise.", "stub")):
            self.assertIn("My hands-on experience", fs.value_proposition(resume, JAVA_POST))
        with mock.patch.object(fs, "ai_complete", return_value=("My Java and Spring Boot work fits your AWS stack.",
                                                                "stub")):
            self.assertEqual(fs.value_proposition(resume, JAVA_POST), "My Java and Spring Boot work fits your AWS stack.")


# ---------------------------------------------------------------------------
class FakeIMAP:
    def __init__(self, senders):
        self.senders = senders
        self.searched = None

    def select(self, box, readonly=False):
        assert box == "INBOX" and readonly
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        self.searched = criteria
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.senders)))]

    def fetch(self, ids, what):
        out = []
        for i in ids.split(b","):
            out.append((b"%s (BODY[HEADER.FIELDS (FROM)] {40}" % i,
                        f"From: Someone <{self.senders[int(i) - 1]}>\r\n\r\n".encode()))
            out.append(b")")
        return "OK", out

    def logout(self):
        pass


class TestIMAP(TempDB):
    def test_date_and_window(self):
        self.assertEqual(imapd.imap_date(datetime(2026, 6, 12)), "12-Jun-2026")
        h = db.load_history()
        self.assertLess(imapd.search_since(h), datetime.now() - timedelta(days=29))

    def test_check_replies(self):
        for email, ts in (("a@firm.com", "2026-11-01 10:00:00"), ("b@firm.com", "2026-11-20 10:00:00")):
            db.append_history({"recruiter_email": email, "candidate": "Jane Doe", "email_sent_status": "sent",
                               "timestamp": ts})
        fake = FakeIMAP(["B@Firm.com", "other@x.com"])
        self.assertEqual(imapd.check_replies(imap_factory=lambda: fake), 1)
        self.assertEqual(fake.searched, ("SINCE", "01-Nov-2026"))
        h = db.load_history()
        self.assertEqual(list(h["replied"]), [0, 1])


# ---------------------------------------------------------------------------
class TestAnalytics(TempDB):
    def test_report_escapes(self):
        db.append_history({"recruiter_email": "a@firm.com", "candidate": "<script>x</script>",
                           "email_sent_status": "sent", "timestamp": db.now_str(), "replied": 1})
        s = analytics.compute_stats()
        self.assertEqual((s["sent"], s["replied"], s["reply_rate"]), (1, 1, 100.0))
        html = analytics.render_html(s)
        self.assertNotIn("<script>x", html)
        self.assertIn("&lt;script&gt;", html)


# ---------------------------------------------------------------------------
LIST_HTML = """<main><div role="list">
<div role="listitem"><div>Feed post</div>
  <a href="https://www.linkedin.com/groups/1/?highlightedUpdateUrn=urn%3Ali%3Aactivity%3A7534856438079389696">G</a>
  <div><a href="https://www.linkedin.com/in/test-rec/">Test Rec Premium</a></div><div>3h •</div>
  <p>Role: Java Developer, C2C, Austin, TX. Email <a href="mailto:rec@staffco.com">rec@staffco.com</a></p>
  <button aria-label="Open control menu for post by Test Rec"></button>
  <button aria-label="Reaction button state: no reaction"></button><button aria-label="Comment"></button>
</div>
<div role="listitem"><div><a href="https://www.linkedin.com/in/bench-guy/">Bench Guy</a></div>
  <p>Our consultants are available. Java C2C Dallas, TX. bench@firm.com</p>
  <button aria-label="Comment"></button></div>
<div role="listitem"><div><a href="https://www.linkedin.com/in/pune-rec/">Pune Rec</a></div>
  <p>Role: Java Developer C2C, Pune. hr@punefirm.test</p><button aria-label="Comment"></button></div>
</div></main>"""


class TestScraperDOM(TempDB):
    def test_read_and_process(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.set_content(LIST_HTML)
            posts = page.evaluate(ls.JS_READ_POSTS)
            self.assertEqual(len(posts), 3)
            self.assertEqual(posts[0]["author"], "Test Rec")
            self.assertEqual(posts[0]["urn"], "urn:li:activity:7534856438079389696")
            with mock.patch("resume_customizer.ai_available", return_value=False):
                records, stats = ls.process_posts(page, posts, "Java Developer", CAND, 1, 3, set())
            b.close()
        self.assertEqual(len(records), 1)
        r = records[0]
        self.assertEqual((r["recruiter_email"], r["email_sent_status"]), ("rec@staffco.com", "pending"))
        self.assertEqual(r["post_url"], "https://www.linkedin.com/feed/update/urn:li:activity:7534856438079389696/")
        self.assertEqual(stats["bench"], 1)
        self.assertEqual(stats["non_us"], 1)

    @unittest.skipUnless(os.path.exists(os.path.join(ROOT, "legacy-node", "out", "sample.html")),
                         "real saved page not present")
    def test_real_saved_page(self):
        from playwright.sync_api import sync_playwright
        with open(os.path.join(ROOT, "legacy-node", "out", "sample.html"), encoding="utf-8") as f:
            html = f.read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.set_content(html)
            posts = page.evaluate(ls.JS_READ_POSTS)
            b.close()
        self.assertEqual(len(posts), 12)
        self.assertGreaterEqual(sum(1 for x in posts if ls.extract_emails(x["text"], x["mailtos"])), 8)


class TestAIExtraction(unittest.TestCase):
    POST = {"author": "John Smith", "profileUrl": "https://www.linkedin.com/in/john-smith/", "text": JAVA_POST}

    def merge(self, ai):
        emails = ls.extract_emails(JAVA_POST)
        return ls.merge_ai_fields(self.POST, ai, emails, emails[0], "Java Developer", "Acmestaffing", ["java"])

    def test_ai_values_used_when_post_backs_them(self):
        info = self.merge({"name": "John Smith", "company": "Acme Staffing", "job_title": "Senior Java Developer",
                           "email": "John.Smith@AcmeStaffing.com", "skills": ["Spring Boot", "Kafka"]})
        self.assertEqual(info, {"name": "John Smith", "company": "Acme Staffing", "job_title": "Senior Java Developer",
                                "email": "john.smith@acmestaffing.com", "skills": ["Spring Boot", "Kafka"]})

    def test_invented_values_rejected(self):
        info = self.merge({"name": "Mary Jones", "company": "Globex Corp", "job_title": "Python Architect",
                           "email": "mary@globex.com", "skills": ["Rust", "Kafka"]})
        self.assertEqual(info["name"], "John Smith")
        self.assertEqual(info["company"], "Acmestaffing")
        self.assertEqual(info["job_title"], "Java Developer")
        self.assertEqual(info["email"], "john.smith@acmestaffing.com")
        self.assertEqual(info["skills"], ["Kafka"])

    def test_no_ai_reply_keeps_rules(self):
        self.assertEqual(self.merge(None)["email"], "john.smith@acmestaffing.com")
        with mock.patch("resume_customizer.ai_available", return_value=True), \
                mock.patch("resume_customizer.ai_complete", return_value=("not json", "groq")):
            fields, provider = ls.ai_extract_posts([self.POST])
        self.assertEqual((fields, provider), ({}, None))

    def test_batch_indexes(self):
        reply = '{"posts": [{"i": 4, "name": "John Smith", "email": "john.smith@acmestaffing.com"}]}'
        with mock.patch("resume_customizer.ai_available", return_value=True), \
                mock.patch("resume_customizer.ai_complete", return_value=(reply, "groq")) as call:
            fields, provider = ls.ai_extract_posts([self.POST], start_index=4)
        self.assertEqual(provider, "groq")
        self.assertEqual(fields[4]["name"], "John Smith")
        self.assertEqual(call.call_args.kwargs["order"][0], "groq")


class TestDemoParity(TempDB):
    def test_closing_line(self):
        self.assertIn("available for an immediate interview", gs.availability_line({"availability": "Immediate"}))
        self.assertIn("for interviews (2 weeks notice)", gs.availability_line({"availability": "2 weeks notice"}))
        body = gs.build_body({"recruiter_name": "John Smith", "job_description": JAVA_POST}, CLIENT, "Java Developer")
        self.assertIn("Expected Rate:", body)
        self.assertLess(body.index("The candidate is available"), body.index("Best regards,"))

    def test_already_applied_logged(self):
        db.add_recruiters([{"recruiter_name": "John Smith", "recruiter_email": "john.smith@acmestaffing.com",
                            "role": "Java Developer", "post_url": "u1", "job_description": JAVA_POST,
                            "email_sent_status": "pending", "timestamp": db.now_str()}])
        db.append_history({"recruiter_email": "john.smith@acmestaffing.com", "candidate": "Jane Doe",
                           "email_sent_status": "sent", "timestamp": db.now_str()})
        with mock.patch.dict(os.environ, {"GMAIL_EMAIL": "operator@gmail.com", "GMAIL_APP_PASSWORD": "x"}), \
                mock.patch.object(gs, "log") as log:
            rows = gs.eligible_records(CAND, CLIENT, verbose=True)
        self.assertEqual(rows, [])
        log.assert_any_call("Filter", "Already applied to john.smith@acmestaffing.com, skipping")

    def test_sample_customizer_headings(self):
        from docx import Document
        import sample_customizer as sc
        doc = Document()
        for t in ("CAREER SNAPSHOT", "Java developer with five years of Spring Boot and AWS work.",
                  "ENGAGEMENTS", "Built Spring Boot microservices on AWS for a claims platform team.",
                  "TOOLBOX", "Java, Spring Boot, AWS"):
            doc.add_paragraph(t)
        found = rc.extract_structure(doc, sc.SECTION_HEADINGS + rc.SECTION_RES)
        self.assertEqual({k: len(v) for k, v in found.items()}, {"summary": 1, "experience": 1, "skills": 1})
        self.assertEqual({k: len(v) for k, v in rc.extract_structure(doc).items()},
                         {"summary": 0, "experience": 0, "skills": 0})


if __name__ == "__main__":
    unittest.main()
