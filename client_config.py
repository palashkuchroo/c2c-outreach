"""
client_config.py
Candidate profiles, C2C keyword exclusion lists, target role mappings and resume assets.

To add a new client candidate (spec 8.1):
  1. add a search config under CANDIDATE_ROLES
  2. add a profile under CLIENTS with the same key
  3. put the resume (DOCX or PDF) in clients/ and list it in resume_candidates
"""
import os

from dotenv import load_dotenv

load_dotenv()

# --- Outreach copies -------------------------------------------------------
# CC on every outreach / follow-up: the client candidate + the team lead.
# BCC: the admin. Leave empty to skip.
TEAM_LEAD_EMAIL = os.getenv("TEAM_LEAD_EMAIL", "").strip()
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip()

# --- Search ---------------------------------------------------------------
# Words removed from every LinkedIn search with "-word".
# "Java Developer C2C -bench -sales -hotlist -W2 -fulltime"
DEFAULT_EXCLUSION_KEYWORDS = ["bench", "sales", "hotlist", "W2", "fulltime", "available consultants"]

# Phrases that mark a bench marketer selling candidates, not a recruiter hiring.
BENCH_PHRASES = [
    # Only phrases a bench marketer uses about their own people. Hiring posts often say
    # "no bench sales" or "looking for new opportunities?", so those are NOT here.
    "on my bench", "on our bench", "bench consultant", "bench candidates", "bench resources",
    "candidate available", "candidates available", "consultant available", "consultants available",
    "available consultant", "available consultants", "marketing my consultant", "marketing our consultant",
    "top available consultants", "consultants are available", "consultant is available",
    "our consultants are actively", "my consultants are",
    "hotlist", "hot list", "please dont share resumes", "please don't share resumes",
    "do not share resumes", "actively seeking new opportunities",
]

# Job domains used by the domain-mismatch check. A post whose job title points at a
# domain the candidate does not target is saved as "mismatched_role" and never mailed.
DOMAIN_KEYWORDS = {
    "java": ["java", "j2ee", "spring boot", "springboot", "spring", "kotlin"],
    "python": ["python", "django", "flask", "fastapi"],
    "dotnet": [".net", "c#", "asp.net", "dotnet"],
    "frontend": ["react", "angular", "vue", "frontend", "front end", "front-end", "ui developer"],
    "fullstack": ["full stack", "fullstack", "full-stack", "mern", "mean"],
    "data": ["data engineer", "data scientist", "data analyst", "etl", "databricks", "snowflake",
             "machine learning", "ml engineer", "ai engineer", "power bi", "tableau"],
    "devops": ["devops", "sre", "site reliability", "kubernetes", "terraform", "cloud engineer",
               "platform engineer", "aws engineer", "azure engineer"],
    "qa": ["qa", "quality assurance", "sdet", "tester", "test engineer", "automation test",
           "selenium", "test lead"],
    "salesforce": ["salesforce", "sfdc", "apex", "lightning"],
    "sap": ["sap ", "sap-", "abap", "s/4hana", "hana"],
    "mobile": ["ios", "android", "swift", "flutter", "react native"],
    "business_analyst": ["business analyst", "product owner", "scrum master", "business systems analyst"],
    "network": ["network engineer", "cisco", "firewall"],
    "security": ["security engineer", "cyber", "soc analyst", "iam engineer"],
    "dba": ["dba", "database administrator"],
}

CANDIDATE_ROLES = {
    "sample_candidate": {
        "primary_role": "Java Developer",
        "search_roles": ["Java Developer", "Java Full Stack Developer", "Java Backend Developer"],
        "exclusion_keywords": DEFAULT_EXCLUSION_KEYWORDS,
        # domains this candidate may be sent to (keys of DOMAIN_KEYWORDS)
        "target_domains": ["java", "fullstack"],
    },
}

CLIENTS = {
    # SAMPLE PROFILE: replace with a real registered client before Live mode.
    "sample_candidate": {
        "name": "Jane Doe",
        "email": "janedoe@example.com",
        "phone": "555-019-2834",
        "linkedin": "https://www.linkedin.com/in/janedoe",
        "location": "Dallas, TX",
        "relocation": "Yes",
        "work_auth": "H1B",
        "availability": "Immediate",
        "experience": "5+ Years",
        "expected_rate": "C2C Only (discuss with employer)",
        "resume_candidates": [
            "clients/jane_doe_resume.docx",
        ],
        # optional: name of a module in this folder with customize(resume_path, jd, out_path)
        # for a resume layout the default customizer cannot parse (spec 8.2)
        "custom_customizer": None,
    },
}


def candidate_keys():
    return [k for k in CLIENTS if k in CANDIDATE_ROLES]
