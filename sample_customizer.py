"""
sample_customizer.py
Template for a client-specific customizer (spec 8.2), for a resume whose layout the default
resume_customizer.py cannot read on its own.

How to use it for a new client:
  1. Copy this file to <client>_customizer.py (e.g. jane_customizer.py).
  2. Change SECTION_HEADINGS to the heading names that client's resume uses, or replace
     customize() with your own parse / write code for that document.
  3. In client_config.py set  "custom_customizer": "<client>_customizer"  for that client.
gmail_sender.customize_resume() then calls customize() below instead of the default customizer.

The contract: customize(resume_path, job_description, out_dir, candidate_name) returns the path of the
file to attach, or None to send the original resume.
"""
import re

import resume_customizer as rc

# This example client's resume says "CAREER SNAPSHOT", "ENGAGEMENTS" and "TOOLBOX" instead of
# "PROFESSIONAL SUMMARY", "EXPERIENCE" and "SKILLS". Anything else ends a section.
SECTION_HEADINGS = [
    ("summary", re.compile(r"^career\s+snapshot$", re.I)),
    ("experience", re.compile(r"^(client\s+)?engagements$", re.I)),
    ("skills", re.compile(r"^toolbox$", re.I)),
    ("other", re.compile(r"^(education|certifications?|awards)$", re.I)),
]


def customize(resume_path, job_description, out_dir, candidate_name="Candidate"):
    # Same AI tailoring, truth guard and style-preserving write as the default customizer,
    # only with this client's own section headings.
    return rc.customize_resume(resume_path, job_description, candidate_name, out_dir=out_dir,
                               section_res=SECTION_HEADINGS + rc.SECTION_RES)
