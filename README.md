# AI JobPilot

AI JobPilot is a single-user job search and application workspace for Windows 11. It uses a React dashboard, a FastAPI API, and a local SQLite database. Manual imports, matching, resume processing, and application tracking work offline after installation.

## Start on Windows 11

Install Python 3.12 and Node.js 22 or 24, with both on PATH. Run these commands in PowerShell from the project directory.

```powershell
Copy-Item .env.example .env
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Setup
```

Open **http://127.0.0.1:8000**. Stop the server with Ctrl+C. On subsequent starts, run the same command without `-Setup`. Startup applies Alembic migrations and will create `data/jobpilot.db` on first run.

For a credentials-free demo, select **Load demo jobs** on Overview. The example organizations and URLs are synthetic. On a real job, use **View job** to open the posting. Submit through the employer and then explicitly confirm **Applied** in JobPilot.

### Typical workflow

1. Upload a text-based PDF or DOCX under Resumes. Review extracted text and skill suggestions. Save corrections as a new version if needed.
2. Confirm your profile and choose a default resume in Settings. The initial profile uses the supplied four years, skills, Pune and India preferences. Salary, notice period and employment history start blank.
3. Import a job URL and any known details, or import a saved alert on Sources. Use **Edit details** to add information to sparse listings. JobPilot recalculates the score automatically.
4. Shortlist the job and prepare an application. Review the editable cover letter, screening answers, checklist and any relevant resume lines. You can create a tailored resume version and explicitly select it for an application or as your new default.
5. Submit through the original posting. Confirm submission and update the application status with the board or status selector. The dashboard includes reminders for deadlines, interviews and follow-ups.

## Configure authorized sources

### Email alerts

LinkedIn, Naukri and Indeed ingestion works on direct job links in saved `.eml` alerts or messages in a selected Gmail label. HTML and plain-text digests can contain multiple postings. Fields absent from the alert stay unknown. Tracking redirects, unsupported URL formats and links to search results are skipped. Real email templates vary, so use manual job import for alerts that only expose indirect links. Sample alerts are in `tests/fixtures`.

For scheduled Gmail ingestion, create a dedicated label such as **JobPilot** and filter the relevant alerts into it. In your Google Cloud project, enable Gmail API, configure the consent screen and create a Desktop OAuth client. If the consent configuration requires test users, add your Google account. Download the desktop client JSON to a private folder and authorize using the command below. JobPilot requests Gmail read-only access and restricts collection to the selected label. [Google desktop OAuth documentation](https://developers.google.com/identity/protocols/oauth2/native-app)

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\connect-gmail.ps1 -ClientJson C:\Private\client.json -Label JobPilot
```

Restart JobPilot as the same Windows user. The refresh token is stored under `data/gmail.dpapi` using Windows DPAPI. Revoke access from your Google Account and remove that file if you want to disconnect. For a container or custom supervisor, inject the four documented `JOBPILOT_GMAIL_*` settings through its secret environment.

### Employer feeds

Set `JOBPILOT_EMPLOYER_FEEDS` in `.env` to a semicolon-delimited list of permitted boards using `vendor:board-token:company`. Supported vendors are `greenhouse`, `lever`, and `lever-eu`. Example configuration below uses placeholder tokens. [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html), [Lever Postings API](https://github.com/lever/postings-api)

```dotenv
JOBPILOT_EMPLOYER_FEEDS=greenhouse:your-board-token:Employer One;lever:your-site-slug:Employer Two
```

Restart and use **Sources / Collect now** to check the run history. The scheduler starts with the application and collects every six hours by default. Available intervals are 30 minutes, one hour, six hours and daily. Run one application process per database. Each connector keeps source provenance and records sanitized failures. Temporary server failures retry. A provider rate limit ends the run for that source so the next collection can try again.

Automatic application submission and direct job-board search require separate, verified account-level access. This release supports manual submission and provides no automated application adapter.

## Matching and notifications

The default six matching weights are 35/25/15/10/10/5 for skills, experience, title, location, salary and domain. They are editable and must total 100. Unknown criteria receive zero points and appear in the explanation. Known conflicts with work arrangement, location, experience, salary, or employment type prevent a recommendation. The score estimates fit using these rules and does not estimate hiring probability. Jobs with a matching title, employer and location can share a cross-platform record. Check source links when employers advertise multiple similar positions.

For local semantic matching, install and start Ollama, run `ollama pull embeddinggemma`, then choose **Local Ollama** in Settings. Semantic matching augments the domain criterion. The **OpenAI-compatible cloud** option needs an HTTPS API base URL, model and credential, and can incur usage charges. It sends skills and domains plus the listing title and description to the configured provider. The offline option is the default. Unavailable models and malformed embedding responses fall back to deterministic matching. Cover letters and screening drafts use profile-based templates. [Ollama embeddings documentation](https://docs.ollama.com/api/embed)

Dashboard notices cover matches, reminders, manual status changes, daily summaries and connector failures. To opt in to emailed daily summaries, inject the TLS SMTP settings in `.env.example` through your process environment. The daily summary runs after 08:00 in the configured time zone while the application is open. Historical employer response updates are manual.

## Docker Compose

Start Docker Desktop in Linux container mode, then run the following from the project root.

```powershell
docker compose up --build
```

Open **http://127.0.0.1:8000**. Stop the Windows process first if it already owns port 8000. The named volume `jobpilot_data` persists records across restarts. To use host Ollama from Docker, set `JOBPILOT_OLLAMA_URL=http://host.docker.internal:11434` and ensure the host service accepts the container connection.

## Architecture

The dashboard uses React, TypeScript, Vite and plain responsive CSS. FastAPI serves the built dashboard on the same local origin as the API. SQLAlchemy and Alembic handle storage and schema changes. The single-process scheduler shares the application lifecycle, and SQLite transactions serialize record updates. PostgreSQL deployment would require a database driver and separate validation.

Gmail and employer adapters are tested with simulated responses. The supplied alert fixtures cover all three job boards. Live Gmail authorization, employer access, SMTP delivery and model endpoints depend on your configuration. No live job source or model credential is required for the local workflow.

## Tests and development

Run `start.ps1 -Setup` once, then stop the server before switching to developer mode if needed.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
$env:PLAYWRIGHT_CHANNEL = "msedge"
npm.cmd --prefix frontend run test:e2e
```

The Edge browser test launches an isolated local server and SQLite database on port 8011. For bundled Chromium, run `npm.cmd --prefix frontend exec playwright install chromium` and omit `PLAYWRIGHT_CHANNEL`. Tests use synthetic jobs, a generated resume, synthetic emails or mocked network responses. Running backend tests uses a temporary database. Browser tests leave their isolated files under `data/browser-test-*.db`.

For frontend development, use `npm.cmd --prefix frontend run dev` while the API runs on port 8000. The Vite dev server proxies the API.

## Privacy and troubleshooting

- Keep the API bound to loopback. This single-user application relies on access to the local machine. SQLite and exported resumes contain readable personal data, so keep your profile directory private. Tokens and passwords never belong in the database, committed files or shared logs.
- Use **Settings / Local data** to export records as JSON or confirm deletion. Deletion applies to the app database. Manage downloaded exports, backup copies and OAuth connections separately.
- If a resume shows no text, export a text-based PDF or DOCX from its original editor. Scanned PDFs require OCR before uploading. The 5 MB limit applies to PDF and DOCX uploads.
- If Gmail returns an authorization error, confirm the Gmail API, client type, consent configuration and label. Reauthorize after token expiration or revocation.
- If source import reports **no direct links**, the alert uses unsupported links or contains no postings. Paste a supported HTTPS job link into **Import job**.
- If the dashboard does not load, rebuild the frontend with `npm.cmd --prefix frontend run build` and restart the server. Check whether another service owns port 8000.
- If Docker cannot find the Linux engine pipe, start Docker Desktop and wait for its engine to become ready.
