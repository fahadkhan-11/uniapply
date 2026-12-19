"""Safe, human-in-the-loop university & scholarship application form autofiller.

Provides two modes:
1. Universal Zero-Dependency Browser Autofill Bookmarklet + Console Snippet
   (works in ANY Chrome/Edge/Firefox portal tab behind login without installing extra packages).
2. Optional Visible-Browser Playwright Autofiller (`bot.py autofill <url>`) that
   opens a real Chromium window, fills matching fields, uploads CV/Transcript if present,
   and ALWAYS pauses before Submit so the student reviews, completes CAPTCHA/login, and submits.
"""

from __future__ import annotations

import json
from pathlib import Path
import urllib.parse
import webbrowser


def build_flat_profile_fields(profile: dict) -> dict[str, str]:
    """Flatten profile.json into clean key-value fields used by both bookmarklet & Playwright."""
    p = profile.get("personal", {})
    a = profile.get("academics", {})
    r = profile.get("research_profile", {})
    t = profile.get("targets", {})

    first = str(p.get("first_name", "")).strip()
    last = str(p.get("last_name", "")).strip()
    full_name = f"{first} {last}".strip()
    topics = ", ".join(t.get("research_topics") or [])

    return {
        "full_name": full_name,
        "first_name": first,
        "last_name": last,
        "email": str(p.get("email", "")).strip(),
        "phone": str(p.get("phone", "")).strip(),
        "date_of_birth": str(p.get("date_of_birth", "")).strip(),
        "gender": str(p.get("gender", "")).strip(),
        "nationality": str(p.get("nationality", "")).strip(),
        "country": str(p.get("country_of_residence", "")).strip(),
        "city": str(p.get("city", "")).strip(),
        "address": str(p.get("address", "")).strip(),
        "postal_code": str(p.get("postal_code", "")).strip(),
        "linkedin": str(p.get("linkedin", "")).strip(),
        "portfolio": str(p.get("github_or_portfolio", "")).strip(),
        "orcid": str(p.get("orcid", "")).strip(),
        "degree": str(a.get("current_degree", "")).strip(),
        "university": str(a.get("university", "")).strip(),
        "major": str(a.get("major", "")).strip(),
        "gpa": str(a.get("gpa", "")).strip(),
        "graduation_year": str(a.get("graduation_year", "")).strip(),
        "english_score": f"{a.get('english_test', 'IELTS')} {a.get('english_score', '')}".strip(),
        "gre_score": str(a.get("gre_score", "")).strip(),
        "mcat_score": str(a.get("mcat_or_medical_exam", "")).strip(),
        "research_interests": topics,
        "short_bio": str(r.get("short_bio", "")).strip(),
        "sop": str(r.get("statement_of_purpose", "")).strip(),
    }


def generate_autofill_js(profile: dict) -> str:
    """Build a smart, SPA-compatible JavaScript autofill script that NEVER clicks Submit."""
    fields = build_flat_profile_fields(profile)
    data_json = json.dumps(fields, ensure_ascii=False)

    return f"""(function(){{
  const D = {data_json};
  const RULES = [
    ["first_name", ["first name","firstname","given name","fname","forename"]],
    ["last_name", ["last name","lastname","surname","family name","lname"]],
    ["full_name", ["full name","fullname","applicant name","your name","candidate name"]],
    ["email", ["email","e-mail","mail address"]],
    ["phone", ["phone","mobile","telephone","tel","contact number","whatsapp"]],
    ["date_of_birth", ["date of birth","dob","birth date","birthdate"]],
    ["nationality", ["nationality","citizenship","citizen"]],
    ["country", ["country of residence","country","nation"]],
    ["city", ["city","town"]],
    ["postal_code", ["postal","zip","postcode"]],
    ["address", ["street address","mailing address","home address","address"]],
    ["linkedin", ["linkedin"]],
    ["portfolio", ["github","portfolio","website","personal url"]],
    ["orcid", ["orcid"]],
    ["university", ["current university","institution","college","alma mater","school name","university"]],
    ["major", ["major","field of study","discipline","department","program","specialization"]],
    ["degree", ["current degree","degree","qualification"]],
    ["gpa", ["gpa","cgpa","grade point","grades"]],
    ["graduation_year", ["graduation year","grad year","expected graduation","year of graduation"]],
    ["english_score", ["ielts","toefl","english proficiency","english score"]],
    ["gre_score", ["gre"]],
    ["mcat_score", ["mcat","usmle","medical exam"]],
    ["research_interests", ["research interest","research topic","research area","proposed research"]],
    ["sop", ["statement of purpose","motivation letter","personal statement","why do you want","cover letter","essay"]],
    ["short_bio", ["bio","about yourself","summary","background"]]
  ];

  function getLabel(el) {{
    let txt = [el.name, el.id, el.placeholder, el.getAttribute("aria-label"), el.getAttribute("autocomplete")].filter(Boolean).join(" ");
    if (el.id) {{
      const lbl = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (lbl) txt += " " + lbl.innerText;
    }}
    const parentLbl = el.closest("label");
    if (parentLbl) txt += " " + parentLbl.innerText;
    return txt.toLowerCase();
  }}

  function setNativeValue(el, val) {{
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, val); else el.value = val;
    el.dispatchEvent(new Event("input", {{ bubbles: true }}));
    el.dispatchEvent(new Event("change", {{ bubbles: true }}));
  }}

  let filled = 0;
  document.querySelectorAll("input, textarea, select").forEach(el => {{
    const type = (el.type || "").toLowerCase();
    if (["hidden","submit","button","reset","file","password","checkbox","radio"].includes(type)) return;
    if (el.disabled || el.readOnly || (el.value && el.value.trim().length > 0)) return;
    const hint = getLabel(el);
    if (!hint) return;
    for (const [key, patterns] of RULES) {{
      const val = D[key];
      if (!val) continue;
      if (patterns.some(p => hint.includes(p))) {{
        if (el.tagName === "SELECT") {{
          const opt = Array.from(el.options).find(o => o.text.toLowerCase().includes(val.toLowerCase()) || o.value.toLowerCase().includes(val.toLowerCase()));
          if (opt) {{ el.value = opt.value; el.dispatchEvent(new Event("change", {{ bubbles: true }})); filled++; }}
        }} else {{
          setNativeValue(el, val);
          filled++;
        }}
        el.style.outline = "2px solid #22c55e";
        el.style.backgroundColor = "rgba(34, 197, 94, 0.10)";
        break;
      }}
    }}
  }});
  alert("University Bot Auto-Filled " + filled + " field(s) from your profile.json!\\n\\nPlease review every field carefully, upload documents if needed, and click Submit yourself.");
}})();"""


def build_bookmarklet_href(profile: dict) -> str:
    js = generate_autofill_js(profile)
    # Compact single-line bookmarklet URI
    compact = " ".join(line.strip() for line in js.splitlines())
    return "javascript:" + urllib.parse.quote(compact, safe="();:,{}[]=+-*!?'\"/.")


def launch_assisted_autofill(url: str, profile: dict, output_script_path: Path) -> str:
    """Open target application URL and fill fields safely (Playwright if installed, else browser + JS snippet)."""
    js_code = generate_autofill_js(profile)
    output_script_path.parent.mkdir(parents=True, exist_ok=True)
    output_script_path.write_text(js_code, encoding="utf-8")

    # Try optional Playwright visible-browser autofill first
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        webbrowser.open(url)
        return (
            "Opened application URL in your default browser.\n"
            f"Autofill script saved to: {output_script_path}\n"
            "How to autofill immediately:\n"
            "  Option A: Click your dragged 'Auto-Fill Application' bookmarklet from reports/dashboard.html (Tab 3).\n"
            "  Option B: Press F12 -> Console in the application tab and paste the script from autofill_snippet.js.\n"
            "  Option C (Full automated visible browser): install Playwright once:\n"
            "    pip install playwright && python -m playwright install chromium"
        )

    # Playwright is available: launch visible Chromium, let user log in if needed, autofill, NEVER auto-submit
    docs = profile.get("documents", {})
    cv_path = (docs.get("cv_path") or "").strip()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        print("\nBrowser opened! If the portal requires login or CAPTCHA, complete that in the browser window first.")
        input("When the application form is visible on screen, press ENTER here to run safe Auto-Fill...")

        # Run our exact smart field mapper inside the live page (without the blocking alert)
        silent_js = js_code.replace("alert(", "console.log(")
        page.evaluate(silent_js)

        # If a CV file is configured and there's a file input on screen, offer/attempt upload
        if cv_path and Path(cv_path).is_file():
            file_inputs = page.locator('input[type="file"]')
            if file_inputs.count() > 0:
                try:
                    file_inputs.first.set_input_files(cv_path)
                    print(f"Attached CV file to first file upload field: {cv_path}")
                except Exception:
                    pass

        print("\nAuto-fill complete (filled fields are highlighted in green).")
        print("SAFETY PAUSE: Review every field carefully and click Submit yourself inside the browser.")
        input("Press ENTER here when you are finished to close the browser window...")
        browser.close()

    return "Assisted Playwright autofill session finished safely."
