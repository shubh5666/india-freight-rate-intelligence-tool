# Freight Rate Tracker

Freight Rate Tracker lets a shipper explore published Indian road freight rental benchmarks by lane and reporting month. It puts the rates beside public fuel and activity signals while preserving each signal's source, geography and period. A published benchmark is not a live quote.

## Code map

```text
frontend/   React + TypeScript + Vite dashboard, chart and source UI
backend/    Express API, calculation helpers, Prisma schema
collector/  Python public PDF discovery, extraction and validation
```

The root `package.json` and lockfile provide one reproducible Node environment for both TypeScript applications. `.gitlab-ci.yml` runs the collector when a GitLab schedule or manual pipeline starts it. `.env.example` lists runtime settings; put real secrets in local ignored `.env` and hosting settings.

## Data flow

1. `collector/collect.py` reads the public Shriram Finance bulletin archive, discovers PDF links, checks allowed publisher hosts, downloads reports, and extracts the lane and contextual tables. It gets PPAC's current daily diesel PDF from the official metro RSP page.
2. Pandas normalizes periods and numbers. The collector validates all 11 lane rows and expected definitions. It preserves source page, raw line, source URL and content hash. Diesel monthly means require all calendar days.
3. A refresh is committed only when both source checks succeed. The collector writes a temporary snapshot, stores observations in PostgreSQL, then atomically replaces `data/latest.json`. Any source failure exits nonzero before database or snapshot writes, preserving the last complete data.
4. `backend/server/app.ts` reads observations with Prisma. `analysis.ts` chooses the newest report vintage, flags disagreements, and calculates transparent month/year changes.
5. `frontend/src/App.tsx` queries the Express API, filters lanes, compares trends, exports CSV, and opens evidence for each displayed observation.

## Stack actually used

React 19, TypeScript, Vite 8, Tailwind CSS 4, Recharts and a local shadcn-style button pattern; Node 22, Express 5, Zod, Helmet, CORS and express-rate-limit; PostgreSQL through Prisma 6 and psycopg; Python 3.12 with Requests, BeautifulSoup, pdfplumber and Pandas. Next.js and Drizzle were template remnants and are not part of the active application.

## Local setup

Requirements: Node 22+, Python 3.12+, and a PostgreSQL database.

```powershell
npm install
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r collector/requirements.txt
Copy-Item .env.example .env
```

Set `DATABASE_URL` and `DIRECT_URL` in `.env`, then create schema and generated Prisma client:

```powershell
npm run db:generate
npm run db:push
python collector/collect.py --limit 6
```

Run API and frontend in separate terminals:

```powershell
npm run api:dev
npm run dev
```

Vite listens on port 5173 and Express on port 3001. Set `VITE_API_URL` and `FRONTEND_ORIGIN` for other local or hosted URLs. `/api/health` checks database access. `/api/dashboard` accepts optional `period`, `search`, and `direction=all|up|down|flat`. `/api/observations/:id` returns a value's original evidence and, for a monthly diesel mean, its daily inputs.

| Variable | Used by | Purpose |
|---|---|---|
| `DATABASE_URL` | Express/Prisma | PostgreSQL URL; use Supabase transaction pooler in production. |
| `DIRECT_URL` | Prisma migrations and Python collector | Direct/session PostgreSQL URL; keep as a masked secret. |
| `PORT` | Render API | HTTP port; Render supplies this automatically. |
| `FRONTEND_ORIGIN` | Express CORS | Exact Vercel site origin, without a trailing slash. |
| `VITE_API_URL` | Vite build | Public Render API origin; injected at frontend build time. |

## Hosted bootstrap (manual provider setup)

The repository contains deployment settings, but creating provider resources and entering their environment variables requires the owner's accounts. Do not put real connection strings in the repository. Use the provider dashboards' secret/environment-variable fields.

1. Create the Supabase PostgreSQL project. Use its transaction pooler URL as `DATABASE_URL` and its direct or session connection URL as `DIRECT_URL`; include the provider-required TLS parameters. These values are entered only in Render, GitLab CI variables, and your local ignored `.env` when needed.
2. Connect the repository to Render and apply `render.yaml` on the Free plan. The build generates the Prisma client and compiles the API. Render checks `/api/live`, which confirms the process is listening without requiring a database schema. After the first successful deploy, `initialDeployHook` runs `npm run db:push` with `DIRECT_URL` to create the schema. `/api/health` separately checks PostgreSQL readiness. The one-time hook runs only for that first successful deployment; later schema changes need an explicitly reviewed schema update. This ordering is covered by a local test but has not been exercised on Render.
3. Set Render's `FRONTEND_ORIGIN` to the Vercel production origin. Set Vercel's `VITE_API_URL` to the Render API origin. Vercel builds the Vite app from `frontend/dist`; the API must be reachable before testing the dashboard.
4. Add `DIRECT_URL` as a masked/protected GitLab CI variable and run the existing manual `refresh_public_data` pipeline after the schema hook succeeds. This first collection populates the empty database. Create the scheduled pipeline in GitLab after verifying the manual run.
5. Verify Render `/api/live` and `/api/health`, then the Vercel dashboard and its source-status timestamps. A new schema alone does not contain observations, and a successful frontend deployment does not prove the API or refresh job works.

Render's current Blueprint specification makes `preDeployCommand` available only for paid web services; this project uses the one-time `initialDeployHook` for first-schema creation. No provider resource, secret, deployment URL, CI variable or schedule is configured from this workspace.

For GitLab scheduled collection, add `DIRECT_URL` as a protected/masked CI variable. A GitLab schedule must be created in the GitLab UI; `.gitlab-ci.yml` only defines the job and its schedule/manual rules.

Requests uses its default environment-aware proxy handling (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and `NO_PROXY`). The project does not configure a proxy. A runner must provide a reachable, permitted proxy if its network requires one. The collector does not disable proxy discovery or retry through a direct route. To test without touching the database or project snapshot, run from the project root:

```powershell
$collectorCheck = Join-Path $env:TEMP ('freight-check-' + [guid]::NewGuid().ToString('N'))
python collector/collect.py --limit 6 --no-db --output-dir $collectorCheck
Get-Content (Join-Path $collectorCheck 'latest.json')
```

The isolated snapshot is written only if both publishers validate. A source-validation failure exits nonzero; the existing database and `data/latest.json` remain untouched. After reviewing a successful isolated result, run `python collector/collect.py --limit 6` from the project root to persist the complete refresh. Reports are content-addressed by source URL and checksum: when a source returns the identical file again, the report row keeps its original `collectedAt`. `SourceStatus.checkedAt` records the latest successful refresh. The evidence panel labels both times separately.

Build checks:

```powershell
npm run build:frontend
npm run build:backend
npm test
```

The local verification used a project-local PostgreSQL 18 cluster on port 55432 with trust authentication, for development only. It is excluded from Git. Recreate a local database or use a Supabase connection for your own setup; never deploy the local trust configuration.

## Sources and limits

- [Shriram Finance Mobility Bulletin archive](https://www.shriramfinance.in/corporate-stories): monthly PDFs. The route table is round-trip rental for 18-ton payloads. Its fleet-owner sampling method is not provided with the table.
- [PPAC metro retail prices](https://ppac.gov.in/retail-selling-price-rsp-of-petrol-diesel-and-domestic-lpg/rsp-of-petrol-and-diesel-in-metro-cities-since-16-6-2017): daily diesel prices for four metros, not prices along a full route.
- Shriram goods-carrier sales, e-way bills and FASTag totals are national activity context. None directly establishes lane demand or available trucks. Association does not prove causation.

Public access does not by itself grant permission to republish source material. Shriram Finance's [website terms](https://www.shriramfinance.in/terms-and-conditions) prohibit copying, reproduction, transmission, distribution or derivative works of website content without express written authorization from Shriram Finance or the applicable third party. PPAC's [website policy](https://ppac.gov.in/website-policies) says portal material may be reproduced free of charge after proper permission, must be accurate and not misleading or derogatory, and must prominently acknowledge the source; third-party material requires permission from its rights holder. This project contains no licence or permission record covering these collected observations. Whether the terms apply to the published bulletin and price facts as used in this dashboard, and the permitted public hosting and reuse scope, remain unconfirmed. Obtain written permission where required before public hosting.

Alternatives were checked but do not support an equivalent, verified automated replacement. The [Indian Freight Index by SuperProcure](https://new.indianfreightindex.com/) publishes monthly spot and contract benchmarks from auctions and active contracts, by lane/pincode and truck-size group; it says the site is free to read and quote with a link. The full rate card, extended history and API are paid, and the public statement does not establish a bulk-data licence. Its spot rates and truck groups also differ from Shriram's reported 18-ton round-trip rentals. The [data.gov.in Delhi retail-price resource](https://data.gov.in/resource/year-wise-details-retail-sales-price-rsp-petrol-and-diesel-delhi-01-04-2005-01-08-2023) covers Delhi through August 2023 at quarterly granularity; it is not a current four-metro daily replacement. The OGD platform describes the Government Open Data License-India and requires attribution, but third-party material is excluded; confirm resource-specific rights with its provider before relying on it. Neither alternative has been integrated.

See [SUBMISSION.md](SUBMISSION.md) for assignment decisions. Public hosting and GitLab access depend on external provider accounts and remain outstanding until verified.

## Local verification

On 24 December 2026, Prisma applied the schema to a project-local PostgreSQL 18 cluster on port 55432. The latest Windows CMD collector run (reported successful by the project owner and confirmed against the snapshot and database) returned six Shriram PDFs and one PPAC PDF, with seven reports / 14,646 observations and both source statuses successful. Snapshot report collection times are 04:09:20–04:09:54 UTC; database source checks are 04:09:29 UTC for Shriram and 04:09:54 UTC for PPAC. All seven file checksums match the stored report versions, so their database `Report.collectedAt` values remain the original first-collection times around 00:37–00:38 UTC. The dashboard's evidence panel now distinguishes first collection from latest successful source check. The API returns health `ok`, Delhi–Mumbai–Delhi at ₹179,000 for November 2026, and four PPAC diesel prices for 23 December 2026. A separate managed-session collector retry still fails because its injected proxy at `127.0.0.1:9` refuses connections; it did not modify the snapshot or database. A mocked collector test confirms a one-source failure writes neither destination. Both collector tests passed. The four existing analysis tests and frontend/backend builds passed; the frontend build reports a 584.87 kB minified JavaScript chunk against Vite's 500 kB warning threshold. GitLab execution and hosting remain unverified.
