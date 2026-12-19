# Apply-for-Universities Bot

An all-in-one, **zero-dependency Python bot** for international **Engineering & Medical university** applicants that:
1. **Finds Worldwide Scholarships** across Europe, North America, Asia & Middle East, Australia & New Zealand, and Global Medical fellowships (DAAD, Erasmus Mundus, Chevening, Commonwealth, Stipendium Hungaricum MD/Engineering, Swiss Excellence, Swedish Institute, Fulbright, Knight-Hennessy, Vanier, CSC, MEXT, GKS, Türkiye Bursları, KAUST, MBZUAI, Australia Awards/RTP, Manaaki NZ, WHO/TDR, Wellcome Trust + live newly opened calls).
2. **Matches Active Professors Doing Similar Research** using the free **OpenAlex Academic API** (zero API key needed) — fetches real professors, universities, countries, h-index, and their latest 2024–2026 peer-reviewed papers.
3. **Writes Custom, Paper-Specific Emails to Professors** referencing each professor's actual recent paper title & venue, tailored to your `profile.json`, and exports:
   - One-click **Open Draft in Gmail** links inside the dashboard
   - Ready-to-open `.eml` draft files in `drafts/emails/` (auto-attaching your CV PDF if configured!)
   - Safe optional Gmail Drafts / SMTP sender (`bot.py send-email`) with mandatory dry-run preview + `--confirm`.
4. **Safely Auto-Fills University & Scholarship Application Forms** from your `profile.json` using:
   - **Zero-dependency Browser Autofill Bookmarklet** (Tab 3 of `reports/dashboard.html`) — drag once to your bookmarks bar, click on ANY university portal tab (even after logging in), and it fills matching fields, highlights them in green, and **never clicks Submit** so you always review & submit yourself.
   - **Optional Playwright Visible Browser Autofiller** (`bot.py autofill <url>`) for automated Chromium launch + file upload assistance + mandatory safety pause before Submit.

## Quick Start (Recommended: Visual Web App UI — No Terminal Needed!)
Simply **double-click `Launch_App.bat`** inside `apply-for-universities` (or run `.\apply-for-universities\Launch_App.ps1`).
Your browser opens **UniApply Studio** at `http://127.0.0.1:8765` with 5 clean visual tabs:
- **Home & Overview:** 4-step progress checklist + 1-click **Run Full Worldwide Scan**
- **Scholarships:** Filter Engineering & Medical scholarships by degree, region, or status (`Saved` / `In Progress` / `Applied`)
- **Professors & Emails:** Type any research topic, click country pills, edit custom paper-specific emails live, open in Gmail, or download `.eml` drafts with your CV attached
- **Form Auto-Filler:** Drag-and-drop **Auto-Fill University Form** bookmarklet + 1-click portal launcher + quick-copy profile cards
- **My Profile:** Visual form (no JSON editing!) — saves straight to `profile.json` and refreshes your emails & autofiller automatically

## Optional CLI Usage (Inside `apply-for-universities`)
1. **Fill in your details once:** Edit `profile.json` (or run `.\run_bot.ps1 -SetupProfile`).
2. **Run a full worldwide scan & open the 3-tab dashboard:**
   Double-click `run_bot.bat`, or in PowerShell (inside `apply-for-universities`):
   ```powershell
   .\run_bot.ps1 -OpenDashboard
   ```
3. **Search professors for a specific Engineering or Medical research topic:**
   ```powershell
   .\run_bot.ps1 -Topic "cancer genomics deep learning" -OpenDashboard
   ```
4. **Auto-fill an application portal form safely:**
   - Either click the **Auto-Fill University Form** bookmarklet (from Tab 3 of `reports/dashboard.html`) on any portal page, OR run:
   ```powershell
   .\run_bot.ps1 -AutofillUrl "https://portal.example.edu/apply"
   ```
5. **Save a custom professor email directly to Gmail Drafts (optional):**
   ```powershell
   $env:UNI_BOT_EMAIL_PASSWORD = "your-16-char-gmail-app-password"
   C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe .\bot.py send-email .\drafts\emails\email_name.eml --to "prof@uni.edu" --mode draft --confirm
   ```
