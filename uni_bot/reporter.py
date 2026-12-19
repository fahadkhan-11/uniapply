"""Interactive 3-tab HTML Command Center (Scholarships + Professor Emails + Form Autofill) & Markdown Digest."""

from __future__ import annotations

from datetime import datetime, timezone
import html
import json
from pathlib import Path

from uni_bot.form_filler import build_bookmarklet_href, build_flat_profile_fields, generate_autofill_js
from uni_bot.models import ProfessorLead, Scholarship


def generate_markdown_report(
    scholarships: list[Scholarship],
    professors: list[ProfessorLead],
    *,
    stats: dict,
    output_path: Path,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    gen = stats.get("generated_at", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))

    lines = [
        "# Worldwide Engineering & Medical University Applications Report",
        "",
        f"**Generated:** {gen}  ",
        f"**Scholarships Found:** {len(scholarships)} | **Matched Professors & Custom Emails:** {len(professors)}",
        "",
        "## 1. Engineering & Medical Scholarships",
        "",
    ]

    for idx, s in enumerate(scholarships[:35], start=1):
        fields_str = ", ".join(f.title() for f in s.fields)
        degs_str = ", ".join(d.replace("_", " ").title() for d in s.degrees)
        live = f" | Live (HTTP {s.http_status})" if s.is_live else ""
        lines.append(f"### {idx}. [{s.title}]({s.url})")
        lines.append(
            f"- **Country / Region:** {s.country} ({s.region}) | **Fields:** {fields_str} | "
            f"**Degrees:** {degs_str} | **Status:** `{s.status}`{live}"
        )
        lines.append(f"- **Funding:** {s.funding_type} — {s.stipend_or_coverage}")
        lines.append(f"- **Deadlines:** {s.deadline_info}")
        lines.append("")

    lines.append("## 2. Matched Research Professors & Custom Emails")
    lines.append("")
    for idx, p in enumerate(professors[:30], start=1):
        paper = p.recent_papers[0] if p.recent_papers else {}
        lines.append(f"### {idx}. Prof. {p.name} — {p.institution} ({p.country_name})")
        lines.append(
            f"- **Topic:** {p.matched_topic} | **Field:** {p.field_tag.title()} | "
            f"**h-index:** {p.h_index} | **Citations:** {p.cited_by_count:,}"
        )
        if paper:
            lines.append(
                f"- **Recent Paper:** [{paper.get('title')}]({paper.get('doi_url') or p.openalex_id}) "
                f"({paper.get('venue')}, {paper.get('year')})"
            )
        lines.append(f"- **Find Official Email:** {p.faculty_search_url}")
        if p.eml_path:
            lines.append(f"- **Draft `.eml` File:** `{p.eml_path}`")
        lines.append(f"- **Subject:** {p.email_subject}")
        lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def generate_dashboard_html(
    scholarships: list[Scholarship],
    professors: list[ProfessorLead],
    profile: dict,
    *,
    stats: dict,
    output_path: Path,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    gen = stats.get("generated_at", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))

    sch_json = json.dumps([s.to_dict() for s in scholarships], ensure_ascii=False).replace("</", "<\\/")
    prof_json = json.dumps([p.to_dict() for p in professors], ensure_ascii=False).replace("</", "<\\/")
    flat_profile = build_flat_profile_fields(profile)
    profile_json = json.dumps(flat_profile, ensure_ascii=False).replace("</", "<\\/")
    autofill_js = generate_autofill_js(profile)
    autofill_js_json = json.dumps(autofill_js, ensure_ascii=False).replace("</", "<\\/")
    bookmarklet_href = build_bookmarklet_href(profile)

    eng_cnt = sum(1 for s in scholarships if "engineering" in [f.lower() for f in s.fields])
    med_cnt = sum(1 for s in scholarships if "medical" in [f.lower() for f in s.fields])
    regions = sorted({s.region for s in scholarships if s.region})
    region_btns = "".join(
        f'<button class="pill" data-region="{html.escape(r)}">{html.escape(r)}</button>'
        for r in regions
    )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Apply for Universities — Scholarship, Professor Email &amp; Autofill Hub</title>
<style>
  :root {{
    --bg: #090d16;
    --surface: #111827;
    --surface2: #182235;
    --border: #25344d;
    --text: #eef3fb;
    --muted: #93a4c2;
    --accent: #38bdf8;
    --accent-soft: rgba(56,189,248,0.15);
    --green: #22c55e;
    --green-soft: rgba(34,197,94,0.15);
    --purple: #a78bfa;
    --purple-soft: rgba(167,139,250,0.15);
    --amber: #f59e0b;
    --amber-soft: rgba(245,158,11,0.15);
    --rose: #fb7185;
    --rose-soft: rgba(251,113,133,0.15);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    background: radial-gradient(circle at top right, #16243d 0%, var(--bg) 52%);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1240px; margin: 0 auto; padding: 26px 20px 70px; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end;
    gap: 14px; border-bottom: 1px solid var(--border); padding-bottom: 18px; margin-bottom: 20px;
  }}
  h1 {{ margin: 0; font-size: 1.7rem; letter-spacing: -0.02em; }}
  h1 span {{ color: var(--accent); }}
  .sub {{ margin: 4px 0 0; color: var(--muted); font-size: 0.92rem; }}
  .stamp {{ background: var(--surface); border: 1px solid var(--border); padding: 8px 13px; border-radius: 10px; font-size: 0.84rem; color: var(--muted); }}

  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 20px; }}
  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px; }}
  .kpi .lbl {{ font-size: 0.76rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi .val {{ font-size: 1.8rem; font-weight: 700; margin-top: 3px; }}
  .kpi.eng .val {{ color: var(--accent); }}
  .kpi.med .val {{ color: var(--rose); }}
  .kpi.prof .val {{ color: var(--purple); }}
  .kpi.fill .val {{ color: var(--green); }}

  .tabs {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 20px; }}
  .tab-btn {{
    background: var(--surface); color: var(--muted); border: 1px solid var(--border);
    padding: 10px 18px; border-radius: 12px; font-size: 0.94rem; font-weight: 600; cursor: pointer;
  }}
  .tab-btn.active {{ background: var(--accent-soft); border-color: var(--accent); color: #e0f2fe; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}

  .controls {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 15px; margin-bottom: 16px; display: flex; flex-direction: column; gap: 10px;
  }}
  .controls input[type="search"] {{
    width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; padding: 10px 14px; font-size: 0.94rem;
  }}
  .frow {{ display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }}
  .flbl {{ font-size: 0.75rem; color: var(--muted); text-transform: uppercase; margin-right: 4px; }}
  .pill {{
    background: var(--surface2); color: var(--muted); border: 1px solid var(--border);
    border-radius: 999px; padding: 5px 11px; font-size: 0.81rem; cursor: pointer;
  }}
  .pill.active {{ background: var(--accent-soft); border-color: var(--accent); color: #bae6fd; font-weight: 600; }}

  .grid {{ display: grid; grid-template-columns: 1fr; gap: 13px; }}
  .card {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 15px; padding: 18px 20px;
  }}
  .card:hover {{ border-color: #3a5076; }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 7px; align-items: center; margin-bottom: 7px; }}
  .b {{ font-size: 0.74rem; font-weight: 600; padding: 3px 9px; border-radius: 999px; }}
  .b-eng {{ background: var(--accent-soft); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.35); }}
  .b-med {{ background: var(--rose-soft); color: #fda4af; border: 1px solid rgba(251,113,133,0.35); }}
  .b-bio {{ background: var(--purple-soft); color: #d8b4fe; border: 1px solid rgba(167,139,250,0.35); }}
  .b-fund {{ background: var(--green-soft); color: #86efac; border: 1px solid rgba(34,197,94,0.35); }}
  .b-deg {{ background: var(--surface2); color: #cbd5e1; border: 1px solid var(--border); }}
  .b-right {{ margin-left: auto; background: #0c1322; color: var(--text); border: 1px solid var(--border); }}

  .card h2 {{ margin: 4px 0 8px; font-size: 1.12rem; }}
  .card h2 a {{ color: var(--text); text-decoration: none; }}
  .card h2 a:hover {{ color: var(--accent); text-decoration: underline; }}
  .summary {{ margin: 0 0 11px; color: #c7d4e8; font-size: 0.92rem; }}

  .meta {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 9px; margin-bottom: 11px; }}
  .mbox {{ background: var(--bg); border: 1px solid var(--border); border-radius: 9px; padding: 9px 12px; font-size: 0.83rem; }}
  .mbox strong {{ display: block; color: var(--muted); font-size: 0.71rem; text-transform: uppercase; }}

  .email-preview {{
    background: var(--bg); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 14px; font-size: 0.85rem; white-space: pre-wrap; color: #dbe7f7;
    margin-top: 10px; max-height: 260px; overflow-y: auto;
  }}
  .actions {{
    margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border);
    display: flex; flex-wrap: wrap; gap: 9px; align-items: center;
  }}
  .btn {{
    display: inline-flex; align-items: center; gap: 6px; text-decoration: none;
    padding: 7px 14px; border-radius: 8px; font-size: 0.84rem; font-weight: 600; cursor: pointer; border: none;
  }}
  .btn-primary {{ background: var(--accent); color: #06131f; }}
  .btn-green {{ background: var(--green); color: #052010; }}
  .btn-ghost {{ background: var(--surface2); color: var(--text); border: 1px solid var(--border); }}
  .btn-ghost:hover {{ border-color: var(--accent); color: #bae6fd; }}

  .bookmarklet-box {{
    background: linear-gradient(135deg, rgba(34,197,94,0.12), rgba(56,189,248,0.10));
    border: 1px solid rgba(34,197,94,0.45); border-radius: 16px; padding: 20px; margin-bottom: 18px;
  }}
  .bookmarklet-drag {{
    display: inline-block; background: var(--green); color: #052010; font-weight: 700;
    padding: 11px 20px; border-radius: 10px; text-decoration: none; font-size: 0.96rem;
    margin: 10px 10px 10px 0; cursor: grab;
  }}
  .profile-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px; }}
  .pfield {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 11px;
    padding: 11px 13px; display: flex; justify-content: space-between; align-items: center; gap: 10px;
  }}
  .pfield .pf-k {{ font-size: 0.72rem; color: var(--muted); text-transform: uppercase; }}
  .pfield .pf-v {{ font-size: 0.88rem; word-break: break-word; margin-top: 2px; }}
  .empty {{ text-align: center; padding: 38px; color: var(--muted); background: var(--surface); border: 1px dashed var(--border); border-radius: 14px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1><span>Apply for Universities</span> — Global Scholarship &amp; Research Bot</h1>
      <p class="sub">Engineering &amp; Medical Scholarships Worldwide · OpenAlex Professor Email Matcher · Safe Form Auto-Filler</p>
    </div>
    <div class="stamp">Updated {html.escape(gen)}</div>
  </header>

  <section class="kpis">
    <div class="kpi eng"><div class="lbl">Engineering Scholarships</div><div class="val">{eng_cnt}</div></div>
    <div class="kpi med"><div class="lbl">Medical Scholarships</div><div class="val">{med_cnt}</div></div>
    <div class="kpi prof"><div class="lbl">Matched Professors &amp; Emails</div><div class="val">{len(professors)}</div></div>
    <div class="kpi fill"><div class="lbl">Profile Auto-Fill Fields</div><div class="val">{sum(1 for v in flat_profile.values() if v)}</div></div>
  </section>

  <nav class="tabs">
    <button class="tab-btn active" data-tab="scholarships">1. Scholarships ({len(scholarships)})</button>
    <button class="tab-btn" data-tab="professors">2. Professors &amp; Custom Emails ({len(professors)})</button>
    <button class="tab-btn" data-tab="autofill">3. Form Auto-Fill Assistant</button>
  </nav>

  <!-- TAB 1: SCHOLARSHIPS -->
  <section id="tab-scholarships" class="tab-panel active">
    <div class="controls">
      <input id="schSearch" type="search" placeholder="Search scholarships by country, university, program (e.g. DAAD, MEXT, medical, MBBS, PhD, Germany, Canada)...">
      <div class="frow" id="fieldFilters">
        <span class="flbl">University Type:</span>
        <button class="pill active" data-field="ALL">All</button>
        <button class="pill" data-field="engineering">Engineering</button>
        <button class="pill" data-field="medical">Medical</button>
      </div>
      <div class="frow" id="degreeFilters">
        <span class="flbl">Degree:</span>
        <button class="pill active" data-deg="ALL">All</button>
        <button class="pill" data-deg="bachelors">Bachelor's / MBBS</button>
        <button class="pill" data-deg="masters">Master's / MS</button>
        <button class="pill" data-deg="phd">PhD</button>
        <button class="pill" data-deg="medical_fellowship">Medical Fellowship</button>
      </div>
      <div class="frow" id="regionFilters">
        <span class="flbl">Region:</span>
        <button class="pill active" data-region="ALL">All Regions</button>
        {region_btns}
      </div>
    </div>
    <div class="grid" id="schGrid"></div>
  </section>

  <!-- TAB 2: PROFESSORS & CUSTOM EMAILS -->
  <section id="tab-professors" class="tab-panel">
    <div class="controls">
      <input id="profSearch" type="search" placeholder="Filter professors by name, university, country, research topic, or paper title...">
      <div class="frow" id="profFieldFilters">
        <span class="flbl">Research Track:</span>
        <button class="pill active" data-pfield="ALL">All</button>
        <button class="pill" data-pfield="engineering">Engineering</button>
        <button class="pill" data-pfield="medical">Medical</button>
        <button class="pill" data-pfield="biomedical">Biomedical / Interdisciplinary</button>
      </div>
    </div>
    <div class="grid" id="profGrid"></div>
  </section>

  <!-- TAB 3: FORM AUTO-FILL ASSISTANT -->
  <section id="tab-autofill" class="tab-panel">
    <div class="bookmarklet-box">
      <h2 style="margin-top:0;">One-Click Safe Application Form Auto-Filler</h2>
      <p style="margin:6px 0 12px;color:#d6e4f7;">
        Edit <code>profile.json</code> with your real details, re-run the bot, then <strong>drag the green button below to your Chrome/Edge bookmarks bar</strong>.
        Whenever you open ANY university or scholarship application portal (even after signing in), click the bookmark to auto-fill all matching inputs and highlight them in green.
        <strong>Safety rule:</strong> It never clicks Submit — you review every field, upload files, and submit yourself.
      </p>
      <a class="bookmarklet-drag" href="{html.escape(bookmarklet_href)}">Auto-Fill University Form</a>
      <button class="btn btn-ghost" onclick="copyAutofillScript(this)">Copy Console Auto-Fill Script</button>
      <p style="margin:10px 0 0;font-size:0.84rem;color:var(--muted);">
        Prefer automated Chromium launch? Run: <code>.\run_bot.ps1 -AutofillUrl "https://portal-url-here"</code>
      </p>
    </div>
    <h3 style="margin:16px 0 10px;">Quick-Copy Your Profile Fields (from <code>profile.json</code>)</h3>
    <div class="profile-grid" id="profileGrid"></div>
  </section>
</div>

<script>
const SCHOLARSHIPS = {sch_json};
const PROFESSORS = {prof_json};
const PROFILE = {profile_json};
const AUTOFILL_JS = {autofill_js_json};

let fField = "ALL", fDeg = "ALL", fRegion = "ALL", fProfField = "ALL";

function esc(s) {{
  return String(s || "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}})[c]);
}}

function copyText(txt, btn, label="Copied!") {{
  navigator.clipboard.writeText(txt || "").then(() => {{
    const old = btn.textContent;
    btn.textContent = label;
    setTimeout(() => btn.textContent = old, 1500);
  }});
}}

function copyAutofillScript(btn) {{ copyText(AUTOFILL_JS, btn, "Script Copied!"); }}

// Tab switching
document.querySelectorAll(".tab-btn").forEach(btn => {{
  btn.addEventListener("click", () => {{
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
  }});
}});

function renderScholarships() {{
  const q = document.getElementById("schSearch").value.trim().toLowerCase();
  const list = SCHOLARSHIPS.filter(s => {{
    if (fField !== "ALL" && !(s.fields || []).includes(fField)) return false;
    if (fDeg !== "ALL" && !(s.degrees || []).includes(fDeg)) return false;
    if (fRegion !== "ALL" && s.region !== fRegion) return false;
    if (q) {{
      const hay = [s.title, s.provider, s.country, s.region, s.stipend_or_coverage, s.summary, s.eligibility].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  const el = document.getElementById("schGrid");
  if (!list.length) {{
    el.innerHTML = '<div class="empty">No scholarships match your filter. Try selecting "All".</div>';
    return;
  }}

  el.innerHTML = list.map(s => {{
    const fieldBadges = (s.fields || []).map(f =>
      `<span class="b ${{f === 'medical' ? 'b-med' : 'b-eng'}}">${{f === 'medical' ? 'Medical' : 'Engineering'}}</span>`
    ).join("");
    const degBadges = (s.degrees || []).map(d =>
      `<span class="b b-deg">${{esc(d.replace("_", " ").toUpperCase())}}</span>`
    ).join("");
    const live = s.is_live === true ? `<span style="color:#86efac;font-size:0.76rem;">&#9679; Verified Live</span>` : "";
    return `
      <article class="card">
        <div class="badges">
          <span class="b b-fund">${{esc(s.funding_type)}}</span>
          ${{fieldBadges}}
          ${{degBadges}}
          ${{live}}
          <span class="b b-right">${{esc(s.country)}} · ${{esc(s.region)}}</span>
        </div>
        <h2><a href="${{esc(s.url)}}" target="_blank" rel="noopener noreferrer">${{esc(s.title)}}</a></h2>
        <p class="summary">${{esc(s.summary)}}</p>
        <div class="meta">
          <div class="mbox"><strong>Stipend &amp; Coverage</strong>${{esc(s.stipend_or_coverage)}}</div>
          <div class="mbox"><strong>Deadlines</strong>${{esc(s.deadline_info)}}</div>
          <div class="mbox"><strong>Eligibility</strong>${{esc(s.eligibility)}}</div>
        </div>
        <div class="actions">
          <a class="btn btn-primary" href="${{esc(s.url)}}" target="_blank" rel="noopener noreferrer">Open Official Portal &rarr;</a>
          <button class="btn btn-ghost" onclick='copyText("bot.py autofill \\"${{esc(s.url)}}\\"", this, "CLI Command Copied!")'>Copy Autofill Command</button>
          <span style="margin-left:auto;color:var(--muted);font-size:0.8rem;">${{esc(s.provider)}}</span>
        </div>
      </article>
    `;
  }}).join("");
}}

function renderProfessors() {{
  const q = document.getElementById("profSearch").value.trim().toLowerCase();
  const list = PROFESSORS.filter(p => {{
    if (fProfField !== "ALL" && p.field_tag !== fProfField) return false;
    if (q) {{
      const papersTxt = (p.recent_papers || []).map(x => x.title + " " + x.venue).join(" ");
      const hay = [p.name, p.institution, p.country_name, p.matched_topic, papersTxt].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  window._profs = list;
  const el = document.getElementById("profGrid");
  if (!list.length) {{
    el.innerHTML = '<div class="empty">No professors match your filter yet. Run <code>bot.py professors --topic "your research topic"</code>.</div>';
    return;
  }}

  el.innerHTML = list.map((p, idx) => {{
    const fCls = p.field_tag === "medical" ? "b-med" : (p.field_tag === "biomedical" ? "b-bio" : "b-eng");
    const papersHtml = (p.recent_papers || []).slice(0, 2).map(pp =>
      `<div>&bull; <a style="color:#bae6fd;" href="${{esc(pp.doi_url || p.openalex_id)}}" target="_blank" rel="noopener noreferrer">${{esc(pp.title)}}</a> (${{esc(pp.venue)}}, ${{pp.year}})</div>`
    ).join("");
    return `
      <article class="card">
        <div class="badges">
          <span class="b ${{fCls}}">${{esc(p.field_tag.toUpperCase())}}</span>
          <span class="b b-deg">Topic: ${{esc(p.matched_topic)}}</span>
          <span class="b b-deg">h-index: ${{p.h_index}} · Citations: ${{Number(p.cited_by_count).toLocaleString()}}</span>
          <span class="b b-right">${{esc(p.country_name)}}</span>
        </div>
        <h2>Prof. ${{esc(p.name)}} — ${{esc(p.institution)}}</h2>
        <div class="meta">
          <div class="mbox"><strong>Recent Matching Paper(s)</strong>${{papersHtml || "OpenAlex Research Profile"}}</div>
          <div class="mbox"><strong>Saved .eml Draft</strong>${{esc(p.eml_path || "Generated on scan")}}</div>
        </div>
        <details open>
          <summary style="cursor:pointer;color:var(--accent);font-size:0.86rem;font-weight:600;">Custom Research Email Draft (Subject: ${{esc(p.email_subject)}})</summary>
          <div class="email-preview">${{esc(p.email_body)}}</div>
        </details>
        <div class="actions">
          <a class="btn btn-primary" href="${{esc(p.gmail_compose_url)}}" target="_blank" rel="noopener noreferrer">Open Draft in Gmail &rarr;</a>
          <button class="btn btn-green" onclick="copyText('Subject: ' + window._profs[${{idx}}].email_subject + '\\n\\n' + window._profs[${{idx}}].email_body, this, 'Email Copied!')">Copy Custom Email</button>
          <a class="btn btn-ghost" href="${{esc(p.faculty_search_url)}}" target="_blank" rel="noopener noreferrer">Find Official Faculty Email</a>
          ${{p.orcid ? `<a class="btn btn-ghost" href="${{esc(p.orcid)}}" target="_blank" rel="noopener noreferrer">ORCID</a>` : ""}}
        </div>
      </article>
    `;
  }}).join("");
}}

function renderProfileGrid() {{
  const el = document.getElementById("profileGrid");
  el.innerHTML = Object.entries(PROFILE).filter(([_, v]) => v).map(([k, v]) => `
    <div class="pfield">
      <div>
        <div class="pf-k">${{esc(k.replace(/_/g, " "))}}</div>
        <div class="pf-v">${{esc(v.length > 120 ? v.slice(0, 120) + "..." : v)}}</div>
      </div>
      <button class="btn btn-ghost" onclick='copyText(${{JSON.stringify(v)}}, this, "Copied!")'>Copy</button>
    </div>
  `).join("");
}}

// Filter wiring
document.getElementById("schSearch").addEventListener("input", renderScholarships);
document.getElementById("profSearch").addEventListener("input", renderProfessors);

document.querySelectorAll("#fieldFilters .pill").forEach(b => b.addEventListener("click", () => {{
  document.querySelectorAll("#fieldFilters .pill").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); fField = b.dataset.field; renderScholarships();
}}));
document.querySelectorAll("#degreeFilters .pill").forEach(b => b.addEventListener("click", () => {{
  document.querySelectorAll("#degreeFilters .pill").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); fDeg = b.dataset.deg; renderScholarships();
}}));
document.querySelectorAll("#regionFilters .pill").forEach(b => b.addEventListener("click", () => {{
  document.querySelectorAll("#regionFilters .pill").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); fRegion = b.dataset.region; renderScholarships();
}}));
document.querySelectorAll("#profFieldFilters .pill").forEach(b => b.addEventListener("click", () => {{
  document.querySelectorAll("#profFieldFilters .pill").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); fProfField = b.dataset.pfield; renderProfessors();
}}));

renderScholarships();
renderProfessors();
renderProfileGrid();
</script>
</body>
</html>
"""
    output_path.write_text(page, encoding="utf-8")
    return output_path
