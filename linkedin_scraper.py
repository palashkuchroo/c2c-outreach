"""
linkedin_scraper.py
Playwright scraper (spec 5.1): searches LinkedIn posts for each target role, scrolls,
expands "see more", extracts recruiter emails, applies the strict filters, copies the
real post link through the three-dots menu, and saves rows to recruiters.csv.
"""
import json
import os
import random
import re
import time
import unicodedata
from urllib.parse import quote, urlsplit, urlunsplit

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

import db
from db import log
from client_config import CANDIDATE_ROLES, DOMAIN_KEYWORDS, BENCH_PHRASES, DEFAULT_EXCLUSION_KEYWORDS
from gmail_sender import extract_jd_keywords
from linkedin_login import browser_channel, NAV_JS

US_GEO_URN = "103644278"
SCROLLS = 6

# ---------------------------------------------------------------------------
# Text filters (pure functions, unit tested)
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
JUNK_EMAIL_RE = re.compile(r"(example\.(com|org)|domain\.com|email\.com|yourcompany|\.(png|jpe?g|gif|webp|svg)$|"
                           r"^no-?reply@|linkedin\.com$)", re.I)
FREE_MAIL_RE = re.compile(r"@(gmail|yahoo|outlook|hotmail|icloud|aol|proton(mail)?|live|msn|rediffmail)\.", re.I)

NON_USA_INDICATORS = [
    "india", "pune", "noida", "bangalore", "bengaluru", "hyderabad", "chennai", "mumbai", "gurgaon",
    "gurugram", "kolkata", "new delhi", "delhi ncr", "ahmedabad", "kochi", "coimbatore", "chandigarh",
    "indore", "jaipur", "lpa", "inr", "lakhs", "lakh", "ctc", "canada", "toronto", "vancouver", "ontario",
    "mississauga", "calgary", "montreal", "united kingdom", "london", "dubai", "uae", "singapore",
    "australia", "sydney", "melbourne", "germany", "ireland", "netherlands", "philippines", "malaysia",
    "saudi", "qatar", "europe",
]
NON_USA_SYMBOLS = ["₹"]

US_STATES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
    "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
    "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri",
    "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York",
    "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
    "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
    "West Virginia", "Wisconsin", "Wyoming",
]
STATE_CODES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|"
               "NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
US_CITIES = [
    "Dallas", "Austin", "Houston", "San Antonio", "Irving", "Plano", "Frisco", "Chicago", "New York City",
    "NYC", "Jersey City", "Newark", "Boston", "Atlanta", "Charlotte", "Raleigh", "Seattle", "Redmond",
    "Bellevue", "San Francisco", "San Jose", "Sunnyvale", "Los Angeles", "San Diego", "Phoenix", "Denver",
    "Miami", "Tampa", "Orlando", "Jacksonville", "Detroit", "Minneapolis", "Columbus", "Cincinnati",
    "Cleveland", "Pittsburgh", "Philadelphia", "Baltimore", "Richmond", "Reston", "McLean", "Herndon",
    "Nashville", "St. Louis", "Kansas City", "Salt Lake City", "Portland", "Las Vegas", "Indianapolis",
    "Milwaukee", "Hartford", "Princeton", "Wilmington", "Durham", "Alpharetta", "Washington DC",
]
US_TERMS_RE = re.compile(
    r"\b(USA|U\.S\.A?\.?|United States|Remote\s*[-(]?\s*(US|USA)\b|US[- ]based|anywhere in (the )?US|"
    r"USC|US Citizens?|Green Card|GC[- ]?EAD|H-?1B|H1-B|EAD|OPT|CPT|TN visa|W-?2|1099|EST|CST|PST|MST)\b")
US_STATE_RE = re.compile(r"\b(" + "|".join(US_STATES) + r")\b")
US_CODE_RE = re.compile(r"[,(/-]\s*(" + STATE_CODES + r")\b(?!\s*[a-z])")
US_CITY_RE = re.compile(r"\b(" + "|".join(re.escape(c) for c in US_CITIES) + r")\b")
SPACE_RE = re.compile(r"\s+")


def _kw_regex(word):
    """Match a keyword only as a whole token (so 'java' does not hit 'javascript', 'qa' not 'aqa')."""
    return re.compile(r"(?<![a-z0-9])" + re.escape(word.lower().strip()) + r"(?![a-z0-9])")


_NON_USA_RES = [_kw_regex(w) for w in NON_USA_INDICATORS]
_DOMAIN_RES = {d: [_kw_regex(k) for k in kws] for d, kws in DOMAIN_KEYWORDS.items()}


def extract_emails(text, mailtos=None):
    """mailto: links first, then a strict regex over whitespace-separated tokens. Lowercased, unique."""
    out = []
    for raw in list(mailtos or []) + (text or "").split():
        for m in EMAIL_RE.findall(str(raw)):
            email = m.strip(".,;:()[]<>\"'").lower()
            if email and not JUNK_EMAIL_RE.search(email) and email not in out:
                out.append(email)
    return out


def pick_recruiter_email(emails, mailtos=None):
    """One address per post: a mailto address first, then a company domain, then any."""
    mailset = {m.lower() for m in (mailtos or [])}
    for e in emails:
        if e in mailset:
            return e
    for e in emails:
        if not FREE_MAIL_RE.search(e):
            return e
    return emails[0] if emails else ""


def is_usa_job(text):
    """Reject any non-USA indicator; otherwise allow when a US city, state, state code or US term shows."""
    t = text or ""
    low = t.lower()
    if any(sym in t for sym in NON_USA_SYMBOLS) or any(r.search(low) for r in _NON_USA_RES):
        return False
    return bool(US_STATE_RE.search(t) or US_CODE_RE.search(t) or US_CITY_RE.search(t) or US_TERMS_RE.search(t))


TITLE_LABEL_RE = re.compile(
    r"^(?:job\s*title|title|position|role|requirement|req|opening|(?:now\s+)?hiring(?:\s+for)?|we(?:\s+a|')re\s+hiring"
    r"(?:\s+for)?|urgent(?:ly)?\s+(?:hiring|requirement|need)(?:\s+for)?|looking\s+for(?:\s+an?)?)\b\s*[:\-–—!]*\s*(.+)$",
    re.I)
ROLE_NOUN_RE = re.compile(
    r"\b(developer|engineer|analyst|architect|administrator|admin|tester|sdet|lead|manager|scientist|"
    r"consultant|specialist|owner|master|programmer|dba|designer)\b", re.I)
CLEAN_TITLE_RE = re.compile(r"[#*•|📌🚀✅🔥⭐️✨💼🎯👉➡️]+")


def _clean_line(line):
    """Drops emoji, bullets and other symbols, then trims separators at both ends."""
    kept = "".join(ch for ch in line if not unicodedata.category(ch).startswith(("So", "Sk", "Cs", "Co"))
                   and ch not in "\ufe0f\u200d")
    kept = CLEAN_TITLE_RE.sub(" ", kept)
    kept = re.sub(r"^[^\w(]+", "", kept)
    return SPACE_RE.sub(" ", kept).strip(" -:–—|")


def detect_job_title(text):
    """The declared job title: a labelled line ('Role: ...') first, then the first short line with a role noun."""
    lines = [_clean_line(ln) for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    for ln in lines[:40]:
        m = TITLE_LABEL_RE.match(ln)
        if m and ROLE_NOUN_RE.search(m.group(1)) and len(m.group(1)) <= 120:
            return m.group(1).strip(" -:–")
    for ln in lines[:40]:
        if ROLE_NOUN_RE.search(ln) and len(ln) <= 100 and "@" not in ln:
            return ln
    return ""


def domains_in(text):
    low = (text or "").lower()
    return {d for d, regs in _DOMAIN_RES.items() if any(r.search(low) for r in regs)}


def bench_phrase(text):
    """The bench-marketing phrase found in the post, or ''."""
    low = SPACE_RE.sub(" ", (text or "").lower().replace("’", "'"))
    return next((p for p in BENCH_PHRASES if p in low), "")


def is_bench_post(text):
    return bool(bench_phrase(text))


def matches_strict_filter(text, candidate_key):
    """Returns (status, reason). status is None to drop the post, 'pending' to keep,
    or 'mismatched_role' to store it but never mail it."""
    phrase = bench_phrase(text)
    if phrase:
        return None, f'bench marketing post: "{phrase}"'
    targets = set(CANDIDATE_ROLES[candidate_key].get("target_domains", []))
    title = detect_job_title(text)
    title_domains = domains_in(title)
    if title_domains:
        if title_domains & targets:
            return db.STATUS_PENDING, "title matches"
        return db.STATUS_MISMATCHED, f"title domain {sorted(title_domains)}"
    if domains_in(text) & targets:
        return db.STATUS_PENDING, "text matches"
    return db.STATUS_MISMATCHED, "no target domain in post"


def build_query(role, exclusions=None):
    """'<Role> C2C -bench -sales -hotlist -W2 -fulltime -"available consultants"'"""
    parts = [f"{role} C2C"]
    for word in exclusions or DEFAULT_EXCLUSION_KEYWORDS:
        word = word.strip()
        parts.append(f'-"{word}"' if " " in word else f"-{word}")
    return " ".join(parts)


def search_url(query):
    return ("https://www.linkedin.com/search/results/content/?keywords=" + quote(query) +
            "&datePosted=%22past-24h%22&sortBy=%22date_posted%22"
            "&geoUrn=%5B%22" + US_GEO_URN + "%22%5D&origin=FACETED_SEARCH")


def clean_post_url(url):
    """Drops query parameters and fragments from a copied LinkedIn link."""
    url = (url or "").strip()
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if not (host.endswith("linkedin.com") or host == "lnkd.in"):  # "Copy link" gives lnkd.in short links
        return ""
    return urlunsplit((parts.scheme or "https", parts.netloc, parts.path, "", ""))


def company_from(email, headline=""):
    if email and not FREE_MAIL_RE.search(email):
        sld = email.split("@", 1)[1].split(".")[0]
        return sld.replace("-", " ").title()
    m = re.search(r"\bat\s+([A-Z][\w&.,' -]{1,60})", headline or "")
    return m.group(1).strip() if m else ""


def name_from_profile(profile_url):
    m = re.search(r"/in/([^/?#]+)", profile_url or "")
    if not m:
        return ""
    slug = re.sub(r"-[0-9a-f]{5,}$|-\d+$", "", m.group(1))
    return " ".join(w.capitalize() for w in slug.split("-") if w)


# ---------------------------------------------------------------------------
# In-page JavaScript
# ---------------------------------------------------------------------------
JS_SEE_MORE = r"""() => {
  let n = 0;
  for (const b of document.querySelectorAll('button, span[role="button"]')) {
    const t = (b.innerText || '').replace(/[.…\s]/g, '').toLowerCase();
    const label = (b.getAttribute('aria-label') || '').toLowerCase();
    if (t === 'more' || t === 'seemore' || label.includes('see more') ||
        b.matches('.feed-shared-inline-show-more-text__see-more-less-toggle')) {
      try { b.click(); n++; } catch (e) {}
    }
  }
  return n;
}"""

JS_READ_POSTS = r"""() => {
  const KNOWN = '[data-urn*="urn:li:activity"], [data-id*="urn:li:activity"], div.feed-shared-update-v2, [data-view-name="feed-full-update"]';
  const URN_RE = /urn(?:%3A|:)li(?:%3A|:)(activity|ugcPost|share)(?:%3A|:)(\d+)/;
  let cards = [...new Set(document.querySelectorAll(KNOWN))].filter((c) => !c.parentElement?.closest(KNOWN));
  if (!cards.length) {
    cards = [...document.querySelectorAll('[role="listitem"]')]
      .filter((li) => li.querySelector('button[aria-label="Comment"], button[aria-label="Repost"]'))
      .filter((li) => !li.parentElement?.closest('[role="listitem"]'));
  }
  if (!cards.length) {
    const likes = new Set([...document.querySelectorAll('button')].filter((b) => {
      const label = (b.getAttribute('aria-label') || '').trim();
      return /^((react )?like\b|reaction button state)/i.test(label) || /^like$/i.test((b.innerText || '').trim());
    }));
    const found = new Set();
    for (const b of likes) {
      let el = b;
      while (el.parentElement && el.parentElement !== document.body) {
        const n = [...el.parentElement.querySelectorAll('button')].filter((x) => likes.has(x)).length;
        if (n > 1) break;
        el = el.parentElement;
      }
      found.add(el);
    }
    cards = [...found];
  }
  const posts = [];
  cards.forEach((card, i) => {
    card.setAttribute('data-c2c-idx', String(i));
    const um = card.outerHTML.match(URN_RE);
    const urn = um ? `urn:li:${um[1]}:${um[2]}` : '';
    const menu = card.querySelector('button[aria-label^="Open control menu for post by "]');
    const menuName = menu ? menu.getAttribute('aria-label').replace('Open control menu for post by ', '').trim() : '';
    const actor = card.querySelector('a[href*="/in/"], a[href*="/company/"]');
    const nameEl = card.querySelector('.update-components-actor__title span[aria-hidden="true"], .update-components-actor__name span[aria-hidden="true"], .feed-shared-actor__name');
    const headEl = card.querySelector('.update-components-actor__description, .feed-shared-actor__description');
    const textEl = card.querySelector('.update-components-text, .feed-shared-update-v2__description, .feed-shared-text, [data-view-name="feed-commentary"]');
    const mailtos = [...card.querySelectorAll('a[href^="mailto:"]')].map((a) => a.href.replace(/^mailto:/, '').split('?')[0]);
    const lines = (card.innerText || '').split('\n').map((l) => l.trim()).filter(Boolean);
    posts.push({
      idx: i,
      urn,
      author: (menuName || nameEl?.innerText || actor?.innerText || lines[0] || '').split('\n').map((l) => l.trim()).filter(Boolean)[0] || '',
      headline: (headEl?.innerText || '').split('\n')[0].trim(),
      profileUrl: actor ? actor.href.split('?')[0] : '',
      text: (textEl || card).innerText || '',
      mailtos,
    });
  });
  return posts;
}"""


def _post_key(post):
    return post.get("urn") or SPACE_RE.sub(" ", post.get("text", ""))[:160]


def copy_post_link(page, idx):
    """The three-dots clipboard interceptor: control menu -> 'Copy link' -> read the clipboard."""
    card = page.locator(f'[data-c2c-idx="{idx}"]')
    if card.count() == 0:
        return ""
    try:
        card.first.evaluate("el => el.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(500)
        button = card.first.locator("button[aria-label*='control menu for post' i]").first
        if button.count() == 0:
            return ""
        page.evaluate("() => navigator.clipboard.writeText('')")
        button.click(timeout=4000)
        item = page.get_by_text(re.compile(r"^\s*copy link", re.I)).locator("visible=true").first
        item.wait_for(state="visible", timeout=4000)
        item.click(timeout=4000)
        page.wait_for_timeout(700)
        url = page.evaluate("() => navigator.clipboard.readText()")
        return clean_post_url(url)
    except Exception:  # menu layout changed or clipboard blocked: caller falls back
        return ""
    finally:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Recruiter extraction with an AI API (as in the team demo: Groq first), checked against the post
# ---------------------------------------------------------------------------
AI_BATCH = 8
EXTRACT_PROMPT = """You read LinkedIn posts written by US IT recruiters hiring for contract (C2C) roles.
For every post return the recruiter details that are WRITTEN in that post. Never guess: unknown -> "" (or []).
Fields:
- name: the person posting / the recruiter to contact
- company: the hiring or staffing company
- job_title: the role being hired, short, as written in the post
- email: the email address the post asks candidates to write to
- skills: up to 5 key technologies or skills the post asks for
Return JSON only: {"posts": [{"i": <number>, "name": "", "company": "", "job_title": "", "email": "", "skills": []}]}

POSTS:
"""
WORD_RE = re.compile(r"[a-z0-9+#.]{2,}")


def ai_extract_posts(posts, start_index=0):
    """{post index: fields} from the AI, or {} when no AI key is set or every provider fails
    (then the rule-based extractor does the whole job). Returns (fields, provider)."""
    from resume_customizer import ai_available, ai_complete, parse_json
    if not posts or not ai_available():
        return {}, None
    out, used = {}, None
    for at in range(0, len(posts), AI_BATCH):
        chunk = [{"i": start_index + at + k, "author": p.get("author", ""), "text": (p.get("text") or "")[:2500]}
                 for k, p in enumerate(posts[at:at + AI_BATCH])]
        text, provider = ai_complete(EXTRACT_PROMPT + json.dumps(chunk, ensure_ascii=False), json_mode=True,
                                     order=("groq", "gemini", "openrouter"))
        data = parse_json(text)
        items = data.get("posts") if isinstance(data, dict) else None
        if not isinstance(items, list):
            log("Extractor", f"⚠️ Invalid JSON for posts {chunk[0]['i'] + 1}-{chunk[-1]['i'] + 1}, using defaults")
            continue
        used = used or provider
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("i"), int):
                out[it["i"]] = it
    return out, used


def _in_text(value, text, share=1.0):
    """True when (a share of) the value's words are really written in the post."""
    words = WORD_RE.findall(str(value or "").lower())
    if not words:
        return False
    low = (text or "").lower()
    return sum(w in low for w in words) >= share * len(words)


def merge_ai_fields(post, ai, emails, rule_email, rule_title, rule_company, rule_skills):
    """AI fields are used only when the post backs them up; otherwise the rule-based value stays.
    So the AI can tidy up a title or find the name, but never invent an email, company or skill."""
    text = post.get("text", "")
    ai = ai or {}
    s = lambda k: (ai.get(k) or "").strip() if isinstance(ai.get(k), str) else ""
    email = s("email").lower()
    email = email if email in emails else rule_email
    author = post.get("author") or name_from_profile(post.get("profileUrl", ""))
    name = s("name")
    if not (name and len(name) <= 60 and (_in_text(name, text) or _in_text(name, author))):
        name = author
    company = s("company")
    if not (company and len(company) <= 80 and _in_text(company, text + " " + (email or ""), 0.6)):
        company = rule_company
    title = s("job_title")
    if not (title and len(title) <= 120 and _in_text(title, text, 0.7)):
        title = rule_title
    skills = [k.strip() for k in ai.get("skills", []) if isinstance(k, str) and k.strip() and len(k) <= 40
              and _in_text(k, text)][:5] if isinstance(ai.get("skills"), list) else []
    return {"name": name, "company": company, "job_title": title, "email": email, "skills": skills or rule_skills}


def scrape_role(page, role, exclusions, scrolls=SCROLLS):
    query = build_query(role, exclusions)
    log("Scraper", f"Searching for: '{query}'")
    log("Scraper", "Opening search URL...")
    page.goto(search_url(query), wait_until="domcontentloaded", timeout=60000)
    if re.search(r"/(login|checkpoint|authwall|signup|uas/login)", page.url):
        raise RuntimeError("LinkedIn session expired. Run option 2 (Setup/Test LinkedIn Login Session).")
    page.wait_for_timeout(4000)
    posts = {}
    for i in range(1, scrolls + 1):
        log("Scraper", f"Scroll {i}/{scrolls}...")
        page.evaluate(JS_SEE_MORE)
        page.wait_for_timeout(800)
        for p in page.evaluate(JS_READ_POSTS):
            key = _post_key(p)
            if key not in posts or len(p["text"]) >= len(posts[key]["text"]):
                posts[key] = p
        page.mouse.wheel(0, 2400)
        page.wait_for_timeout(random.randint(2000, 3500))
    page.evaluate(JS_SEE_MORE)
    page.wait_for_timeout(800)
    for p in page.evaluate(JS_READ_POSTS):  # final pass gives fresh data-c2c-idx handles
        posts[_post_key(p)] = p
    unique = list(posts.values())
    log("Scraper", f"After dedup: {len(unique)} unique posts")
    log("Scraper", f"Found {len(unique)} posts")
    return unique


def process_posts(page, posts, role, candidate_key, start_no, total, seen_emails):
    """Extract + filter. Returns (records, counters)."""
    records = []
    stats = {"with_email": 0, "excluded": 0, "mismatched": 0, "non_us": 0, "bench": 0, "dups": 0}
    from resume_customizer import ai_available
    if start_no == 1:
        log("Extractor", "[4] Extracting recruiter info with AI..." if ai_available()
            else "[4] Extracting recruiter info (no AI key in .env: rule-based)...")
    ai_fields, provider = ai_extract_posts(posts, start_index=start_no - 1)
    log("Extractor", f"Processing {len(posts)} posts" + (f" with {provider.title()} AI" if provider else "") + "...")
    for n, post in enumerate(posts, start=start_no):
        text = post.get("text", "")
        emails = extract_emails(text, post.get("mailtos"))
        rule_email = pick_recruiter_email(emails, post.get("mailtos"))
        info = merge_ai_fields(post, ai_fields.get(n - 1), emails, rule_email, detect_job_title(text),
                               company_from(rule_email, post.get("headline", "")), extract_jd_keywords(text, top=5))
        email, title = info["email"], info["job_title"]
        us = is_usa_job(text)
        log("Extractor", f"Post {n}/{total}")
        log("Extractor", f"Name: {info['name'] or '-'}")
        log("Extractor", f"Company: {info['company'] or '-'}")
        log("Extractor", f"Job: {title or '-'}")
        log("Extractor", f"Email: {email or '-'}")
        log("Extractor", f"Skills: {info['skills']}")
        log("Extractor", f"US-based: {us}")
        if not email:
            stats["excluded"] += 1
            continue
        stats["with_email"] += 1
        if email in seen_emails:
            stats["dups"] += 1
            stats["excluded"] += 1
            continue
        if not us:
            stats["non_us"] += 1
            stats["excluded"] += 1
            continue
        status, reason = matches_strict_filter(text, candidate_key)
        if status is None:
            stats["bench"] += 1
            stats["excluded"] += 1
            log("Filter", f"Skipped ({reason})")
            continue
        post_url = ""
        if status == db.STATUS_PENDING:
            post_url = copy_post_link(page, post.get("idx", -1))
        real = bool(post_url)
        if not post_url and post.get("urn"):
            post_url = f"https://www.linkedin.com/feed/update/{post['urn']}/"
            real = True
        if not post_url:
            post_url = post.get("profileUrl", "")
        log("Extractor", f"Real URL: {real}")
        if status == db.STATUS_MISMATCHED:
            stats["mismatched"] += 1
            log("Filter", f"Mismatched role ({reason})")
        seen_emails.add(email)
        records.append({
            "recruiter_name": info["name"],
            "recruiter_email": email,
            "role": role,
            "post_url": post_url,
            "job_description": text.strip(),
            "email_sent_status": status,
            "timestamp": db.now_str(),
        })
    return records, stats


def scrape_for_candidate(candidate_key, headless=True, page=None):
    """Runs every search role of one candidate. Opens its own browser unless a page is passed in.
    Returns a summary dict."""
    if page is None:
        with open_session(headless=headless) as pg:
            return scrape_for_candidate(candidate_key, page=pg)

    cfg = CANDIDATE_ROLES[candidate_key]
    exclusions = cfg.get("exclusion_keywords") or DEFAULT_EXCLUSION_KEYWORDS
    seen_emails = set()
    all_records = []
    totals = {"posts": 0, "with_email": 0, "excluded": 0, "mismatched": 0}
    for role in cfg["search_roles"]:
        posts = scrape_role(page, role, exclusions)
        records, stats = process_posts(page, posts, role, candidate_key, totals["posts"] + 1,
                                       totals["posts"] + len(posts), seen_emails)
        totals["posts"] += len(posts)
        for k in ("with_email", "excluded", "mismatched"):
            totals[k] += stats[k]
        all_records.extend(records)
        time.sleep(random.uniform(4, 8))
    log("Scraper", f"Total posts scraped: {totals['posts']}")
    log("Extractor", f"Done processing {totals['posts']} posts")
    added_rows = db.add_recruiters(all_records)
    already = len(all_records) - len(added_rows)
    targets = sum(1 for r in added_rows if r["email_sent_status"] == db.STATUS_PENDING)
    log("Filter", f"Total posts with email: {totals['with_email']}/{totals['posts']}")
    log("Filter", f"❌ Excluded {totals['excluded'] + already} dups/incomplete posts")
    log("Filter", f"Mismatched roles stored (not mailed): {totals['mismatched']}")
    log("Filter", f"🎯 Final targets to email: {targets}")
    return {"posts": totals["posts"], "records": len(all_records), "added": len(added_rows), "targets": targets}


class open_session:
    """Context manager: a logged-in LinkedIn page from session.json (headless by default)."""

    def __init__(self, headless=True):
        self.headless = headless

    def __enter__(self):
        if not os.path.exists(db.SESSION_FILE):
            raise RuntimeError("session.json not found. Run option 2 (Setup/Test LinkedIn Login Session) first.")
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=self.headless, channel=browser_channel())
        except Exception:
            self._pw.stop()
            raise
        opts = {"storage_state": db.SESSION_FILE, "viewport": {"width": 1280, "height": 1000}}
        demo_dir = os.getenv("DEMO_VIDEO_DIR", "").strip()  # optional: record the browser for a demo video
        if demo_dir:
            os.makedirs(demo_dir, exist_ok=True)
            opts.update(viewport={"width": 1280, "height": 720}, record_video_dir=demo_dir,
                        record_video_size={"width": 1280, "height": 720})
        self._ctx = self._browser.new_context(**opts)
        if demo_dir:
            with open(os.path.join(demo_dir, "browser_start.txt"), "a") as f:
                f.write(f"{time.time()}\n")
        self._ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://www.linkedin.com")
        page = self._ctx.new_page()
        page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_function(NAV_JS, timeout=20000)
        except PWTimeout:
            self.__exit__(None, None, None)
            raise RuntimeError("LinkedIn session expired. Run option 2 (Setup/Test LinkedIn Login Session).")
        self._ctx.storage_state(path=db.SESSION_FILE)  # keep cookies fresh
        return page

    def __exit__(self, *exc):
        try:
            self._ctx.close()  # finishes the demo video file, if one is being recorded
        except Exception:
            pass
        try:
            self._browser.close()
        except Exception:
            pass
        try:
            self._pw.stop()
        except Exception:
            pass
        return False
