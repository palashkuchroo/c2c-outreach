"""
resume_customizer.py
Reads a client resume (DOCX or PDF), aligns the summary, project/experience paragraphs and
skills to a job description with an LLM (Gemini first, then Groq, then OpenRouter), writes
the text back run-by-run so fonts and styles stay, and converts the result to PDF (spec 5.3).

Truth guard: the AI may rephrase, reorder and stress what the candidate already has.
A rewritten line is rejected (original kept) if it adds a technology from JD_KEYWORDS that is
not in the original resume, or any number that is not in the original resume.
"""
import json
import os
import platform
import re
import shutil
import subprocess
import time
import unicodedata

import requests
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from dotenv import load_dotenv

import db
from db import log
from lock_util import word_lock

load_dotenv()

# ---------------------------------------------------------------------------
# LLM chain
# ---------------------------------------------------------------------------
AI_TIMEOUT = 60


def _env(name, default=""):
    return os.getenv(name, default).strip()


GEMINI_DEFAULT_MODEL = "gemini-3.5-flash"
GEMINI_FALLBACKS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = (2, 5, 10)


def _post_with_retry(url, headers, body):
    """Free tiers often answer 429/503 when busy: wait and try again, up to 3 more times."""
    import time
    for wait in RETRY_WAITS[:1] + (None,):
        try:
            r = requests.post(url, headers=headers, json=body, timeout=AI_TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as e:
            if wait is None:
                raise
            log("AI", f"no answer ({type(e).__name__}), retrying in {wait}s...")
            time.sleep(wait)
            continue
        if r.status_code not in RETRY_STATUS or wait is None:
            return r
        log("AI", f"busy ({r.status_code}), retrying in {wait}s...")
        time.sleep(wait)


def _call_gemini(prompt, json_mode):
    key = _env("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("no GEMINI_API_KEY")
    model = _env("GEMINI_MODEL", GEMINI_DEFAULT_MODEL)
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"

    def post(name):
        return _post_with_retry(f"https://generativelanguage.googleapis.com/v1beta/models/{name}:generateContent",
                                {"x-goog-api-key": key, "Content-Type": "application/json"}, body)
    # Google retires model names (404) and busy models time out or 503: try the aliases next.
    names = list(dict.fromkeys([model] + GEMINI_FALLBACKS))
    for i, name in enumerate(names):
        last = i == len(names) - 1
        try:
            r = post(name)
        except (requests.Timeout, requests.ConnectionError):
            if last:
                raise
            log("AI", f"{name} not answering, trying {names[i + 1]}")
            continue
        if r.ok or last or r.status_code not in RETRY_STATUS | {404}:
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        log("AI", f"{name} gave {r.status_code}, trying {names[i + 1]}")


def _call_openai_style(url, key_name, model_name, default_model, prompt, json_mode, extra_headers=None):
    key = _env(key_name)
    if not key:
        raise RuntimeError(f"no {key_name}")
    body = {
        "model": _env(model_name, default_model),
        "messages": [
            {"role": "system", "content": "Return only valid JSON." if json_mode else "Reply with plain text only."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    headers.update(extra_headers or {})
    r = _post_with_retry(url, headers, body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _call_groq(prompt, json_mode):
    return _call_openai_style("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", "GROQ_MODEL",
                              "llama-3.3-70b-versatile", prompt, json_mode)


def _call_openrouter(prompt, json_mode):
    return _call_openai_style("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY",
                              "OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free", prompt, json_mode,
                              {"X-Title": "C2C Outreach"})


PROVIDERS = {"gemini": _call_gemini, "groq": _call_groq, "openrouter": _call_openrouter}


def ai_available():
    return any(_env(k) for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"))


def ai_complete(prompt, json_mode=True, order=("gemini", "groq", "openrouter")):
    """Tries each provider in order. Returns (text, provider) or (None, None) when all fail."""
    for name in order:
        try:
            text = PROVIDERS[name](prompt, json_mode)
            if text and text.strip():
                return text.strip(), name
        except Exception as e:  # noqa: BLE001 - every provider error means "try the next one"
            msg = str(e)
            if "no " in msg and "_API_KEY" in msg:
                continue
            log("AI", f"{name} failed: {msg[:160]}")
    return None, None


def parse_json(text):
    """JSON from a model reply, tolerating ``` fences or text around the object."""
    if not text:
        return None
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except ValueError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except ValueError:
                return None
    return None


# ---------------------------------------------------------------------------
# Structure extraction
# ---------------------------------------------------------------------------
SECTION_RES = [
    ("summary", re.compile(r"^(professional\s+|career\s+|executive\s+)?(summary|profile|objective|overview)"
                           r"(\s+of\s+qualifications)?$|^about\s+me$", re.I)),
    ("skills", re.compile(r"^(technical\s+|core\s+|key\s+|it\s+)?(skills|skill\s*set|competencies|technologies|"
                          r"tech(nical)?\s+stack|tools(\s+&\s+technologies)?|skills\s*(&|and)\s*tools)$", re.I)),
    ("experience", re.compile(r"^(professional\s+|work\s+|relevant\s+|employment\s+)?(experience|history|projects?|"
                              r"project\s+experience|employment(\s+history)?|work\s+history|professional\s+projects)$",
                              re.I)),
    ("other", re.compile(r"^(education(al)?(\s+(details|qualifications?|background))?|certifications?|achievements|"
                         r"awards|languages|publications|personal\s+(details|information)|references|interests|"
                         r"hobbies|declaration|trainings?|courses|volunteer(ing)?|activities)$", re.I)),
]
BULLET_RE = re.compile(r"^\s*([•●▪◦‣\-–\*·➢➤►]\s*)")
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
# company / title / date lines inside the experience section are never rewritten
HEADER_LINE_RE = re.compile(r"\b(19|20)\d{2}\b|\bpresent\b|\bcurrent\b", re.I)


def _section_of(text, section_res=None):
    t = re.sub(r"[:\-–|]+$", "", text.strip()).strip()
    if not t or len(t) > 50:
        return None
    for name, rx in (section_res or SECTION_RES):
        if rx.match(t):
            return name
    return None


def _iter_paragraphs(doc):
    """Every paragraph in body order, including those inside tables (merged cells once)."""
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            yield Paragraph(child, doc)
        elif tag == "tbl":
            seen = set()
            for row in Table(child, doc).rows:
                for cell in row.cells:
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    for p in cell.paragraphs:
                        yield p


def _unsafe(p):
    """Paragraphs with links, fields or pictures are left untouched."""
    return bool(p._p.xpath(".//w:hyperlink | .//w:drawing | .//w:fldSimple | .//w:instrText | .//w:pict"))


def extract_structure(doc, section_res=None):
    """section_res: optional [(section, regex)] list for a resume with its own heading names
    (used by client-specific customizers, spec 8.2)."""
    sections = {"summary": [], "experience": [], "skills": []}
    current = None
    for p in _iter_paragraphs(doc):
        text = p.text.strip()
        sec = _section_of(text, section_res)
        if sec:
            current = sec
            continue
        if current not in sections or not text or _unsafe(p):
            continue
        if current == "summary" and len(text) >= 20:
            sections["summary"].append(p)
        elif current == "experience" and len(text) >= 40 and not HEADER_LINE_RE.search(text):
            sections["experience"].append(p)
        elif current == "skills" and len(text) >= 3:
            sections["skills"].append(p)
    return sections


# ---------------------------------------------------------------------------
# Truth guard
# ---------------------------------------------------------------------------
def _techs(text):
    from gmail_sender import jd_keyword_hits
    return set(jd_keyword_hits(text))


STOP_WORDS = {"the", "and", "for", "with", "using", "from", "into", "across", "that", "this", "built", "services",
              "service", "development", "developed", "experience", "years"}


def _stuffed(original, new):
    """Keyword stuffing: a technology named more often than in the original (and more than once),
    or any longer word used 3+ times in one item."""
    from gmail_sender import jd_keyword_hits
    before = jd_keyword_hits(original)
    for kw, (n_new, _) in jd_keyword_hits(new).items():
        if n_new > 1 and n_new > before.get(kw, (0, 0))[0]:
            return True
    words = [w for w in re.findall(r"[a-z][a-z0-9+#.]{2,}", new.lower()) if w not in STOP_WORDS]
    orig_words = re.findall(r"[a-z][a-z0-9+#.]{2,}", original.lower())
    return any(words.count(w) >= 3 and words.count(w) > orig_words.count(w) for w in set(words))


# A bullet that names the left side really used the right side, so naming it adds no new claim.
IMPLIED_TECHS = {"Spring Boot": {"Java", "Spring"}, "Spring": {"Java"}, "Hibernate": {"Java"}, "JPA": {"Java"},
                 "Maven": {"Java"}, "Gradle": {"Java"}, "J2EE": {"Java"}, "Kotlin": {"Java"},
                 "React": {"JavaScript"}, "Angular": {"TypeScript", "JavaScript"}, "Node.js": {"JavaScript"},
                 "Django": {"Python"}, "Flask": {"Python"}, "FastAPI": {"Python"}}
LABEL_RE = re.compile(r"^\s*([^:]{1,40}):")


RANK_RE = re.compile(r"\b(senior|sr\.?|lead|principal|staff|architect|manager|head|chief|director|expert|"
                     r"specialist|vp)\b", re.I)


def _rank_words(text):
    return {m.group(1).lower().rstrip(".") for m in RANK_RE.finditer(text or "")}


def accept_rewrite(original, new, resume_text, resume_techs, kind=None):
    """True when `new` is safe to use instead of `original`.
    kind="experience": the bullet may not name a technology it did not already name (or imply),
    so the AI cannot claim React work at a job that never used React.
    kind="skills": a "Label: a, b, c" line must keep its label, so lines are not swapped."""
    if not isinstance(new, str):
        return False
    new = new.strip()
    if not new:
        return False
    if not (0.5 * len(original) <= len(new) <= max(1.8 * len(original), len(original) + 120)):
        return False
    if _techs(new) - resume_techs:  # a technology the candidate never listed
        return False
    if _stuffed(original, new):
        return False
    if _rank_words(new) - _rank_words(resume_text):  # "Senior", "Lead"... the resume never claims
        return False
    if kind == "experience":
        had = _techs(original)
        allowed = had | {t for k in had for t in IMPLIED_TECHS.get(k, ())}
        if _techs(new) - allowed:
            return False
    if kind == "skills":
        m = LABEL_RE.match(original)
        if m and not new.strip().lower().startswith(m.group(1).strip().lower() + ":"):
            return False
    resume_numbers = set(NUM_RE.findall(resume_text))
    if any(n not in resume_numbers for n in NUM_RE.findall(new)):  # invented metric, year or count
        return False
    return True


# ---------------------------------------------------------------------------
# Style-preserving write
# ---------------------------------------------------------------------------
def set_paragraph_text(p, new_text):
    """Leading runs whose text the new text still starts with (e.g. a bold 'Environment:' label)
    are kept as they are; the rest of the text goes into the next run, which keeps its own font,
    size, bold/italic, underline and colour. Later runs are emptied, not deleted."""
    runs = p.runs
    if not runs:
        p.add_run(new_text)
        return
    rest = new_text
    i = 0
    while i < len(runs) - 1 and runs[i].text and rest.startswith(runs[i].text):
        rest = rest[len(runs[i].text):]
        i += 1
    runs[i].text = rest
    for r in runs[i + 1:]:
        r.text = ""


def clean_blank_paragraphs(doc):
    """Removes a blank body paragraph that follows another blank one (no pictures or section breaks)."""
    prev_blank = False
    for p in list(doc.paragraphs):
        blank = not p.text.strip() and not p._p.xpath(".//w:drawing | .//w:pict | .//w:sectPr | .//w:br[@w:type='page']")
        if blank and prev_blank:
            p._p.getparent().remove(p._p)
            continue
        prev_blank = blank


# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------
def pdf_to_docx(pdf_path, docx_path):
    from pdf2docx import Converter
    cv = Converter(pdf_path)
    try:
        cv.convert(docx_path)
    finally:
        cv.close()
    return docx_path


def _word_installed():
    if platform.system() == "Windows":
        return True  # docx2pdf reports a clear error if Word is missing
    return platform.system() == "Darwin" and os.path.exists("/Applications/Microsoft Word.app")


def docx_to_pdf(docx_path):
    """Word COM (docx2pdf) under the lock; LibreOffice when Word is not there. None if neither works."""
    pdf_path = os.path.splitext(docx_path)[0] + ".pdf"
    if _word_installed():
        from docx2pdf import convert
        for attempt in (1, 2):
            try:
                with word_lock():
                    convert(docx_path, pdf_path)
                if os.path.exists(pdf_path):
                    return pdf_path
            except Exception as e:  # noqa: BLE001
                log("Resume", f"Word conversion failed (attempt {attempt}): {str(e)[:120]}")
                if platform.system() == "Windows":
                    subprocess.run(["taskkill", "/f", "/im", "winword.exe"], capture_output=True)
                    time.sleep(2)
    soffice = shutil.which("soffice") or shutil.which("libreoffice") or \
        ("/Applications/LibreOffice.app/Contents/MacOS/soffice"
         if os.path.exists("/Applications/LibreOffice.app/Contents/MacOS/soffice") else None)
    if soffice:
        try:
            with word_lock():
                subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir",
                                os.path.dirname(docx_path), docx_path], capture_output=True, timeout=180)
            if os.path.exists(pdf_path):
                return pdf_path
        except Exception as e:  # noqa: BLE001
            log("Resume", f"LibreOffice conversion failed: {str(e)[:120]}")
    return None


def safe_name(name):
    ascii_name = unicodedata.normalize("NFKD", name or "Candidate").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_") or "Candidate"


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------
PROMPT = """You are tailoring a candidate's resume to a job description for a US C2C contract role.

Rewrite the resume text below so it lines up with the job description.
Rules (all must be followed):
1. Return exactly the same number of items in each list, in the same order.
2. Keep every fact true. Do NOT add employers, job titles, dates, years, numbers, metrics,
   certifications, or any technology that is not already in the ORIGINAL resume.
3. You may rephrase, reorder words, and stress the parts that match the job.
   Where a technology from the job description is already in the resume
   (see allowed_technologies), weave it in naturally 2 to 3 times across the whole
   experience section, never more than once in the same item, and only where that
   item's work really used it. Never repeat a word or technology inside one item.
   It must read like a person wrote it, not a keyword list.
4. Keep each item about the same length as the original. Keep any leading bullet symbol.
5. Skills items: keep the same items, you may reorder so job-relevant ones come first.

Return JSON: {{"rewritten_summary": [...], "rewritten_paragraphs": [...], "rewritten_skills": [...]}}

INPUT:
{payload}
"""


def customize_resume(resume_path, job_description, candidate_name, out_dir=None, section_res=None):
    """Returns the path of the file to attach (PDF when conversion works, else DOCX)."""
    out_dir = out_dir or db.SCRATCH_DIR
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.join(out_dir, f"{safe_name(candidate_name)}_{stamp}")
    src_is_pdf = resume_path.lower().endswith(".pdf")

    if not ai_available():
        log("Resume", "No AI key in .env: sending the original resume.")
        return resume_path

    if src_is_pdf:
        log("Resume", "Converting PDF to DOCX (pdf2docx)...")
        docx_path = pdf_to_docx(resume_path, base + "_src.docx")
    else:
        docx_path = resume_path

    doc = Document(docx_path)
    sections = extract_structure(doc, section_res)
    resume_text = "\n".join(p.text for p in _iter_paragraphs(doc))
    resume_techs = _techs(resume_text)
    jd_techs = _techs(job_description)
    counts = {k: len(v) for k, v in sections.items()}
    log("Resume", f"Found summary={counts['summary']} project paragraphs={counts['experience']} skills={counts['skills']}")
    if not any(counts.values()):
        log("Resume", "No known sections found: sending the original resume.")
        return resume_path

    payload = {
        "job_description": (job_description or "")[:6000],
        "allowed_technologies": sorted(resume_techs & jd_techs),
        "summary": [p.text for p in sections["summary"]],
        "paragraphs": [p.text for p in sections["experience"]],
        "skills": [p.text for p in sections["skills"]],
    }
    reply, provider = ai_complete(PROMPT.format(payload=json.dumps(payload, ensure_ascii=False)), json_mode=True)
    data = parse_json(reply)
    if not isinstance(data, dict):
        log("Resume", "AI gave no usable answer: sending the original resume.")
        return resume_path
    log("AI", f"Tailored with {provider}")

    changed = rejected = 0
    for key, out_key in (("summary", "rewritten_summary"), ("experience", "rewritten_paragraphs"),
                         ("skills", "rewritten_skills")):
        paras = sections[key]
        new_list = data.get(out_key)
        if not paras:
            continue
        if not isinstance(new_list, list) or len(new_list) != len(paras):
            log("Resume", f"{out_key}: wrong item count, section kept as is.")
            continue
        for p, new in zip(paras, new_list):
            original = p.text
            if not accept_rewrite(original, new, resume_text, resume_techs, kind=key):
                rejected += 1
                continue
            new = new.strip()
            m = BULLET_RE.match(original)
            if m and not BULLET_RE.match(new):
                new = m.group(1) + new
            if new != original:
                set_paragraph_text(p, new)
                changed += 1
    log("Resume", f"Rewrote {changed} paragraphs, kept {rejected} originals (truth guard / length).")
    if changed == 0:
        return resume_path

    clean_blank_paragraphs(doc)
    out_docx = base + ".docx"
    doc.save(out_docx)
    pdf = docx_to_pdf(out_docx)
    if pdf:
        log("Resume", f"Customized PDF ready: {os.path.basename(pdf)}")
        return pdf
    log("Resume", "[yellow]No Word or LibreOffice for PDF: attaching the customized DOCX.[/yellow]")
    return out_docx
