"""Degree-aware, citation-grounded professor email generator, follow-up cadences, .eml exporter & SMTP helper."""

from __future__ import annotations

from email.message import EmailMessage
import imaplib
import mimetypes
import os
from pathlib import Path
import re
import smtplib
import time
import urllib.parse

from uni_bot.models import ProfessorLead

EMAIL_TEMPLATES: dict[str, dict[str, str]] = {
    "phd": {
        "label": "PhD / Doctoral Cold Email",
        "subject_prefix": "Prospective PhD Applicant",
        "role_phrase": "PhD / Doctoral researcher",
        "cta": "If you anticipate openings for funded PhD students in the upcoming admissions cycle, I would be grateful for a brief 10–15 minute conversation or guidance on applying to your group.",
    },
    "masters": {
        "label": "Master's Thesis / Funded MS Inquiry",
        "subject_prefix": "Prospective Master's Thesis Student",
        "role_phrase": "Master's (MS/MSc) thesis student",
        "cta": "I am applying to funded graduate tracks at your institution and would be very grateful to know whether your lab welcomes Master's thesis students in this research area.",
    },
    "postdoc_ra": {
        "label": "Postdoc / Research Assistant Pitch",
        "subject_prefix": "Prospective Postdoc / Research Assistant",
        "role_phrase": "Postdoctoral Fellow / Research Assistant",
        "cta": "I am exploring funded Postdoc/RA roles and independent fellowships (such as MSCA/Humboldt/JSPS) and would love to discuss potential collaboration or host-lab sponsorship with your group.",
    },
    "visiting": {
        "label": "Visiting Researcher / Exchange Request",
        "subject_prefix": "Visiting Researcher Inquiry",
        "role_phrase": "Visiting Researcher (3–6 month funded stay)",
        "cta": "I am applying for external mobility funding for a short-term visiting research stay and would be honored if your group might consider hosting a focused joint project.",
    },
}


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")[:50]


def _pick_template_key(profile: dict, requested: str = "") -> str:
    req = (requested or "").strip().lower()
    if req in EMAIL_TEMPLATES:
        return req
    degs = [d.lower() for d in (profile.get("targets", {}).get("degrees") or [])]
    if "postdoc" in degs or "fellowship" in degs or "medical_fellowship" in degs:
        return "postdoc_ra"
    if "phd" in degs:
        return "phd"
    if "masters" in degs:
        return "masters"
    return "phd"


def verify_email_citations(email_body: str, recent_papers: list[dict]) -> tuple[bool, list[str]]:
    """Ground-truth check ensuring every quoted paper title in the email matches verified OpenAlex papers."""
    known_titles = {(p.get("title") or "").strip().lower() for p in (recent_papers or []) if p.get("title")}
    quoted = re.findall(r'"([^"]{12,240})"', email_body or "")
    unverified: list[str] = []
    for q in quoted:
        q_low = q.strip().lower()
        if not known_titles:
            unverified.append(q)
        elif not any(q_low in kt or kt in q_low for kt in known_titles):
            unverified.append(q)
    return (len(unverified) == 0), unverified


def generate_followup_cadence(prof: ProfessorLead, profile: dict, original_subject: str) -> tuple[str, str]:
    """Generate polite Day-7 and Day-14 academic follow-up drafts."""
    personal = profile.get("personal", {})
    full_name = f"{personal.get('first_name', 'Applicant')} {personal.get('last_name', '')}".strip()
    prof_last = prof.name.split()[-1] if prof.name else "Professor"

    day7 = (
        f"Subject: Re: {original_subject}\n\n"
        f"Dear Professor {prof_last},\n\n"
        f"I hope you are having a productive week. I am briefly following up on my note from last week regarding prospective funded research opportunities in your group at {prof.institution} on {prof.matched_topic}.\n\n"
        f"I know faculty schedules are very busy — even a quick note letting me know whether you expect openings in the next cycle would be deeply appreciated.\n\n"
        f"Warm regards,\n{full_name}"
    )

    day14 = (
        f"Subject: Re: {original_subject}\n\n"
        f"Dear Professor {prof_last},\n\n"
        f"Just sending one final polite follow-up in case my earlier email was buried. If your group is not taking new students this cycle, no worries at all — thank you for your inspiring work in {prof.matched_topic} and best wishes to your lab at {prof.institution}.\n\n"
        f"Best regards,\n{full_name}"
    )
    return day7, day14


def draft_custom_professor_email(
    prof: ProfessorLead,
    profile: dict,
    *,
    template: str = "",
) -> tuple[str, str, str]:
    """Generate a degree-aware, citation-grounded email referencing ONLY verified OpenAlex papers."""
    personal = profile.get("personal", {})
    academics = profile.get("academics", {})
    research = profile.get("research_profile", {})

    first = personal.get("first_name", "Applicant")
    last = personal.get("last_name", "")
    full_name = f"{first} {last}".strip()
    sender_email = personal.get("email", "")
    portfolio = personal.get("github_or_portfolio") or personal.get("linkedin") or ""

    curr_deg = academics.get("current_degree", "University Graduate")
    curr_uni = academics.get("university", "my university")
    gpa = academics.get("gpa", "")
    gpa_scale = academics.get("gpa_scale", "4.0")
    eng_test = academics.get("english_test", "")
    eng_score = academics.get("english_score", "")

    key_skills = research.get("key_skills", "research, analytical methods, and academic writing")
    notable_proj = research.get("notable_project", "an applied research project in this area")

    tpl_key = _pick_template_key(profile, template)
    tpl = EMAIL_TEMPLATES[tpl_key]
    prof_last = prof.name.split()[-1] if prof.name else "Professor"

    # Grounding guarantee: ONLY quote a paper title when verified in prof.recent_papers
    top_paper = prof.recent_papers[0] if prof.recent_papers and prof.recent_papers[0].get("title") else None
    if top_paper:
        paper_title = top_paper["title"].strip()
        paper_year = top_paper.get("year", "")
        paper_venue = top_paper.get("venue", "")
        paper_cite = f'"{paper_title}"'
        if paper_venue and paper_year:
            paper_cite += f" ({paper_venue}, {paper_year})"
        elif paper_year:
            paper_cite += f" ({paper_year})"
        opening_line = (
            f"I hope this message finds you well. I recently read your paper {paper_cite} "
            f"from your group at {prof.institution}, and I was particularly impressed by its contribution to {prof.matched_topic}."
        )
    else:
        opening_line = (
            f"I hope this message finds you well. I have been following your research group's work on "
            f"{prof.matched_topic} at {prof.institution} and am deeply interested in your research direction."
        )

    subject = f"{tpl['subject_prefix']} — Interest in Your {prof.matched_topic.title()} Research"

    cred_bits: list[str] = [f"{curr_deg} from {curr_uni}"]
    if gpa:
        cred_bits.append(f"GPA {gpa}/{gpa_scale}")
    if eng_test and eng_score:
        cred_bits.append(f"{eng_test} {eng_score}")
    cred_line = ", ".join(cred_bits)

    body_lines = [
        f"Dear Professor {prof_last},",
        "",
        opening_line,
        "",
        f"I am reaching out to express my strong interest in joining your group as a prospective {tpl['role_phrase']} (applying through international scholarship / funded university tracks). I hold a {cred_line}, with hands-on skills in {key_skills}.",
        "",
        f"Most recently, I worked on a closely aligned project: {notable_proj} I would be eager to contribute these skills to your ongoing research at {prof.institution}.",
        "",
        f"I have attached my CV for your convenience. {tpl['cta']}",
        "",
        "Thank you very much for your time and consideration.",
        "",
        "Sincerely,",
        full_name,
    ]
    if sender_email:
        body_lines.append(sender_email)
    if portfolio:
        body_lines.append(portfolio)

    body = "\n".join(body_lines)

    # Populate enriched grounding & follow-up cadence fields directly on the ProfessorLead
    ok_cite, _ = verify_email_citations(body, prof.recent_papers)
    prof.email_template = tpl_key
    prof.citation_verified = ok_cite
    prof.followup_day7, prof.followup_day14 = generate_followup_cadence(prof, profile, subject)

    gmail_params = urllib.parse.urlencode(
        {
            "view": "cm",
            "fs": "1",
            "su": subject,
            "body": body,
        }
    )
    gmail_url = f"https://mail.google.com/mail/?{gmail_params}"
    return subject, body, gmail_url


def export_eml_draft(
    prof: ProfessorLead,
    profile: dict,
    drafts_dir: Path,
    *,
    recipient_email: str = "",
) -> Path:
    """Save a ready-to-open .eml draft file (with CV PDF attached automatically if configured)."""
    drafts_dir.mkdir(parents=True, exist_ok=True)
    msg = EmailMessage()
    sender = profile.get("email_settings", {}).get("sender_email") or profile.get("personal", {}).get("email", "")
    if sender:
        msg["From"] = sender
    if recipient_email:
        msg["To"] = recipient_email
    msg["Subject"] = prof.email_subject
    msg["X-Unsent"] = "1"
    msg.set_content(prof.email_body)

    cv_path_str = (profile.get("documents", {}).get("cv_path") or "").strip()
    if cv_path_str:
        cv_file = Path(cv_path_str)
        if cv_file.is_file():
            ctype, _ = mimetypes.guess_type(str(cv_file))
            maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
            msg.add_attachment(
                cv_file.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=cv_file.name,
            )

    filename = f"email_{_slugify(prof.name)}_{_slugify(prof.institution)}.eml"
    out_path = drafts_dir / filename
    out_path.write_bytes(msg.as_bytes())
    return out_path


def send_or_save_eml_safe(
    eml_path: Path,
    recipient_email: str,
    profile: dict,
    *,
    mode: str = "draft",
) -> str:
    """Safely save an .eml file to Gmail Drafts OR send via SMTP (requires App Password env var)."""
    email_cfg = profile.get("email_settings", {})
    sender = (email_cfg.get("sender_email") or profile.get("personal", {}).get("email") or "").strip()
    env_var = email_cfg.get("app_password_env") or "UNI_BOT_EMAIL_PASSWORD"
    password = os.environ.get(env_var, "").strip()

    if not sender:
        raise ValueError("Set email_settings.sender_email (or personal.email) in profile.json first.")
    if not password:
        raise ValueError(
            f"Environment variable {env_var} is not set. Create a Gmail App Password and set:\n"
            f'  $env:{env_var} = "your-16-char-app-password"'
        )

    raw_bytes = eml_path.read_bytes()
    from email import policy
    from email.parser import BytesParser

    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    if recipient_email:
        if "To" in msg:
            msg.replace_header("To", recipient_email)
        else:
            msg["To"] = recipient_email
    if "From" in msg:
        msg.replace_header("From", sender)
    else:
        msg["From"] = sender

    if mode == "draft":
        imap_host = email_cfg.get("imap_host") or "imap.gmail.com"
        with imaplib.IMAP4_SSL(imap_host) as imap:
            imap.login(sender, password)
            imap.append("[Gmail]/Drafts", "\\Draft", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        return f"Saved to {imap_host} Drafts folder for {recipient_email or '(no recipient yet)'}."

    if mode == "send":
        if not recipient_email or "@" not in recipient_email:
            raise ValueError("A valid --to professor@university.edu email address is required to send.")
        smtp_host = email_cfg.get("smtp_host") or "smtp.gmail.com"
        smtp_port = int(email_cfg.get("smtp_port") or 587)
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(msg)
        return f"Sent email via {smtp_host} to {recipient_email}."

    raise ValueError(f"Unsupported mode: {mode}")
