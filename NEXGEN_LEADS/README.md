# Nexgentics Cold Outreach

Hormozi-style cold outreach automation using **Python**, **LangGraph**, **LangChain**, and a web frontend. **Full campaign from start to finish:** discover churches and schools via Google Places API, add them to your leads sheet, then send personalized emails. Free tier–friendly (Places API has a monthly credit).

## Features

- **Discover leads** – Find churches and schools via Google Places API with auto-deduplication
- **Website scraper** – Automatically scrapes business websites to find email addresses during discover
- **Lead scoring** – Automatic scoring based on engagement (email, phone, replies, calls)
- **Filter & qualify** – Filter leads by score, reply status, call outcome, and more
- **Email templates** – Create reusable templates with placeholders ({name}, {company}, etc.)
- **Multi-step sequences** – Build automated flows: email → wait → email → call
- **Inbox triage** – Read Gmail replies and mark leads as Interested/Not Interested
- **AI call center** – Qualify leads with AI outbound calls (Vapi); you call qualified leads (Interested/Callback) manually later
- **Campaign tracking** – Tag leads by campaign for reporting

## Stack

- **Backend:** Python, FastAPI, LangGraph, LangChain
- **Frontend:** Vanilla HTML/CSS/JS
- **Data:** Google Sheets (leads), Google Places API (discover)
- **Email:** Gmail SMTP

## Quick Start

### 1. Install dependencies

```bash
cd Nexgentics_LEADS
python -m venv .venv
.venv\Scripts\activate   # Windows
# source .venv/bin/activate  # macOS/Linux
pip install -r backend/requirements.txt
```

### 2. Configuration

**Option A (recommended for desktop):** Run the app and use the **Setup** page in the UI to configure everything—no manual .env editing.

**Option B:** Copy `.env.example` to `.env` and fill in your values:

```bash
copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
```

| Variable | Description |
|----------|-------------|
| `GOOGLE_SHEET_ID` | Document ID from the sheet URL: `.../d/{ID}/edit` |
| `GOOGLE_SHEET_NAME` | Sheet tab name (default: `Sheet1`) |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to service account JSON (e.g. `./secrets/google-service-account.json`) |
| `GMAIL_USER` | Your Gmail address |
| `GMAIL_APP_PASSWORD` | 16-char app password from [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) |
| `SENDER_NAME` | Display name (default: Nexgentics) |
| `SENDER_ADDRESS` | Physical address in signature |
| `BATCH_SIZE` | Max emails per run (default: 20) |
| `DELAY_MINUTES` | Minutes between sends (default: 2) |
| `SUBJECT_VARIANT` | `quick_tip`, `it_chaos`, or `downtime` |
| `GOOGLE_PLACES_API_KEY` | Optional: for **Discover** (churches/schools). Enable Places API in Cloud Console; free tier has monthly credit. |

### 3. Google setup

1. **Service account**  
   - [Google Cloud Console](https://console.cloud.google.com) → IAM & Admin → Service Accounts  
   - Create service account, download JSON  
   - Put it in `secrets/google-service-account.json`  
   - Enable **Google Sheets API** and **Google Drive API** (Drive is used for the Setup “Open” sheet picker)

2. **Share the sheet**  
   - Open your leads sheet  
   - Share → add the service account email (e.g. `xxx@project.iam.gserviceaccount.com`) as Editor  

3. **Gmail**  
   - Enable 2FA  
   - Create an app password for Mail  

### 4. Leads sheet

Use [templates/leads-sheet-template.csv](templates/leads-sheet-template.csv) or create a sheet with columns:

| Column       | Example                | Description |
|--------------|------------------------|-------------|
| Name         | John                   | Contact name |
| Company      | Acme Retail            | Company name (required for dedupe) |
| Address      | 123 Main St            | From Places API (used for dedupe) |
| Email        | john@acme.com          | Scraped from website (or manual entry) |
| Phone        | (614) 555-1234         | Phone number from Places API |
| Website      | https://acme.com       | Business website from Places API |
| PainPoint    | cyber threats          | Optional pain point for personalization |
| EmailSent    | No / Yes               | Set to Yes when email sent |
| SentOn       |                        | Timestamp when email sent |
| MessageId    |                        | Email Message-ID for reply matching |
| DiscoveryQuery | Ohio\|churches       | Discovery source for filtering |
| Score        | 2                      | Lead score (auto-computed) |
| CallStatus   | Completed              | Call status (for AI call center) |
| CallOutcome  | Interested             | Call outcome |
| LastCallAt   |                        | Last call timestamp |
| ReplyStatus  | Interested             | Reply triage status |
| ReplyAt      |                        | Reply timestamp |
| Campaign     | Ohio Q1                | Campaign name from run |
| OpenedAt     | 2026-02-05 14:30:00    | First open timestamp (when tracking enabled) |
| OpenCount    | 2                      | Number of times the email was opened |
| ClickedAt    | 2026-02-05 14:35:00    | First click timestamp |
| ClickCount   | 1                      | Number of link clicks |

**Open/click tracking (optional):** Set `TRACKING_BASE_URL` to your public app URL (e.g. `https://your-domain.com`) to enable open and click tracking. Emails are sent as multipart with a tracking pixel and wrapped links; opens and clicks update the sheet and affect lead score.

**AI call center (optional):** Set `VAPI_API_KEY`, `VAPI_PHONE_NUMBER_ID`, and `VAPI_WEBHOOK_URL` in `.env` to enable **Qualify with AI**. The AI calls the lead, qualifies them (interested/callback/not interested/no answer), and updates the sheet. You then call qualified leads manually. The webhook URL must be publicly reachable (e.g. use ngrok for local dev).

Discover adds leads with **Address**, **Phone**, and **Website** from Places API. **Email** is scraped from the website automatically (checks homepage and contact pages for mailto links and email text). We **dedupe by (Company, Address)**.

The system automatically creates additional sheets:
- **Templates** – Email templates with placeholders
- **Sequences** – Multi-step outreach sequences
- **SequenceProgress** – Per-lead sequence enrollment and progress

### 5. Run

**Option A – full Setup page (recommended on Windows):**

```bash
# From project root – no hot reload, but all routes (including Setup) work
python scripts/dev_server.py
```

**Option B – hot reload:**

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

On Windows, `--reload` can cause the Setup routes (`/api/setup`) to 404; use Option A if you need the Setup page.

Open **http://localhost:8000** in your browser.

### 6. Test (optional)

With the server running:

```bash
python scripts/test_app.py
```

**Test full flow (email + phone):** To verify every working part with your own contact (e.g. your email and phone), run:

```bash
python scripts/dev_server.py
# In another terminal:
python scripts/test_full_flow.py
```

This will: check config and diagnostics, send a test email to the configured test address, add a test lead to your sheet, and (if Vapi is configured) trigger an AI qualification call to the test phone. Default test contact: `michael.real.investments@gmail.com`, `513-628-4128`. Override with env vars: `TEST_FLOW_EMAIL`, `TEST_FLOW_PHONE`, `TEST_FLOW_NAME`, `TEST_FLOW_COMPANY`. Use `--no-email`, `--no-call`, or `--no-add-lead` to skip steps.

## Full campaign flow

1. **Discover** – Enter a location (e.g. Ohio, Columbus). Choose Churches, Schools, or Both. Click **Discover** to search Google Places. Results are **automatically added** to your leads sheet (deduped). Preview shows count and how many were added vs skipped as duplicates.
2. **Run outreach** – Use **Run campaign** to send personalized emails to unsent leads (with optional test-email override).

## Frontend

- **Setup page** – Configure all env vars in the UI (no manual .env editing). Upload service account JSON, then use **Open** to pick your leads sheet from a live list of spreadsheets in Drive (or paste a sheet ID). Gmail app password, **Places API key** (optional, for Discover), etc.
- **Diagnostics** – Funnel: config → service account → sheet access → worksheet → leads. Fix the first red step.
- **Discover leads** – Find churches/schools via Places API; results are auto-added to the leads sheet.
- **Run campaign** – Manual trigger (fetch unsent → send batch)
- **Leads** – Table of leads and sent status

## LangGraph workflow

```
get_leads → filter_unsent → limit_batch → send_batch
```

- **get_leads:** Read rows from Google Sheet  
- **filter_unsent:** Keep only `EmailSent != Yes`  
- **limit_batch:** Take first `BATCH_SIZE`  
- **send_batch:** For each: build email → send → update row → wait `DELAY_MINUTES`  

## API

- `GET /api/config` – Config status
- `POST /api/run` – Run outreach
- `GET /api/leads` – List leads
- `GET /docs` – Swagger UI

## File structure

```
Nexgentics_LEADS/
├── backend/
│   ├── main.py           # FastAPI app
│   ├── config.py         # Env vars
│   ├── graph.py          # LangGraph workflow
│   ├── services/
│   │   ├── sheets.py     # Google Sheets
│   │   └── email.py      # Gmail SMTP
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── templates/
│   └── leads-sheet-template.csv
├── workflows/            # Legacy n8n (optional)
│   └── nexgentics-cold-outreach.json
├── secrets/
│   └── .gitkeep
├── .env.example
└── README.md
```

## Scheduling

For daily runs (e.g. 9 AM), use cron (Linux/macOS) or Task Scheduler (Windows).

**Discover + add to sheet** (one request; requires server running and Places API key):

```bash
# Example: discover "Ohio" churches, auto-add to sheet, then run outreach
curl -X POST http://localhost:8000/api/discover -H "Content-Type: application/json" \
  -d '{"query":"Ohio","target":"churches","max_results":20,"add_to_sheet":true}'
```

**Run outreach only** (no UI; invoke graph directly):

```bash
# cron: 9 AM daily
0 9 * * * cd /path/to/Nexgentics_LEADS && .venv/bin/python -c "
from backend.graph import create_outreach_graph
create_outreach_graph().invoke({})
"
```
