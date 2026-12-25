# Freight Rate Tracker

Freight Rate Tracker is a dashboard for exploring published Indian
road-freight rental benchmarks. It helps shippers and freight
marketplace teams compare rates across lanes and view relevant fuel
and market indicators in one place.

The rates shown are monthly benchmarks for **18-ton round trips**.
They are not live truck quotes or forecasts.

## Links

- [Live Dashboard](https://india-freight-rate-intelligence-too.vercel.app/)
- [Backend API](https://freight-rate-tracker-api.onrender.com)
- [GitLab Repository](https://gitlab.com/shubham-chauhan1/india-freight-rate-intelligence-tool)
- [Submission Document](./SUBMISSION.md)

## Features

- Browse freight rates by lane and reporting month.
- Search lanes and filter them by rate movement.
- Compare month-on-month and year-on-year changes.
- Explore lane histories and compare routes.
- View diesel prices and national activity indicators.
- Inspect source evidence for reported and calculated values.
- Export the current freight table as CSV.

## Data Sources

### Shriram Finance

The [Mobility Bulletin archive](https://www.shriramfinance.in/corporate-stories)
publishes monthly PDF reports with truck-rental benchmarks and
national activity indicators.

The freight benchmarks represent 18-ton round trips. The published
table does not explain its sampling method or how representative
the selected lanes are.

### Petroleum Planning & Analysis Cell (PPAC)

[PPAC's metro retail-price page](https://ppac.gov.in/retail-selling-price-rsp-of-petrol-diesel-and-domestic-lpg/rsp-of-petrol-and-diesel-in-metro-cities-since-16-6-2017)
provides daily petrol and diesel price reports.

The dashboard uses diesel prices for Delhi, Mumbai, Chennai and
Kolkata as market context. These are metro retail prices, not the
total fuel cost of a freight route.

## How It Works

1. The Python collector retrieves public reports and validates the
   extracted data.
2. The data and its source details are stored in PostgreSQL.
3. The Express API reads the observations and calculates comparisons.
4. The React dashboard displays rates, trends and source evidence.

Every observation retains its source and reporting period.
Calculated values identify their inputs and method.

## Data Limitations

- Freight rates are reported round-trip benchmarks, not live quotes.
- Missing comparisons remain unavailable.
- Monthly diesel averages are calculated only when data is available
  for every day of the month.
- Fuel prices and national indicators provide context. They do not
  prove why a particular lane's rate changed.
- Public reuse permission for the source observations has not been
  confirmed. See [Shriram Finance's terms](https://www.shriramfinance.in/terms-and-conditions)
  and [PPAC's website policy](https://ppac.gov.in/website-policies).

## Project Structure

```text
frontend/src/       Dashboard, charts, filters and evidence views
backend/server/     Express API, calculations and tests
backend/prisma/     PostgreSQL schema
collector/          Source discovery, extraction and validation
.gitlab-ci.yml      Collector pipeline configuration
render.yaml         Render backend configuration
vercel.json         Vercel frontend configuration
SUBMISSION.md       Assignment write-up
```

## Technology Stack

| Component | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, Recharts |
| Backend | Node.js, Express, Zod, Prisma |
| Database | PostgreSQL on Supabase |
| Data collection | Python, Requests, BeautifulSoup, pdfplumber, Pandas |
| Hosting | Vercel and Render |

## Run Locally

### Requirements

- Node.js 22.13 or later
- Python 3.12
- PostgreSQL

### Install Dependencies

From the project root in PowerShell:

```powershell
npm ci --legacy-peer-deps
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r collector/requirements.txt
Copy-Item .env.example .env
```

Add your database settings to `.env`. Never commit real credentials.

### Environment Variables

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection used by the API |
| `DIRECT_URL` | Connection used for schema operations and data collection |
| `PORT` | API port |
| `FRONTEND_ORIGIN` | Frontend origin allowed by API CORS |
| `VITE_API_URL` | Backend API origin used by the frontend |

For Prisma schema operations, use a provider-compatible direct or
session connection.

### Start the Application

Generate the Prisma client, apply the schema and start the API:

```powershell
npm run db:generate
npm run db:push
npm run api:dev
```

In a separate terminal, start the frontend:

```powershell
npm run dev
```

The frontend uses port `5173` and the API uses port `3001`.

## API Endpoints

| Endpoint | Purpose |
|---|---|
| `/api/live` | Checks whether the API is running |
| `/api/health` | Checks database connectivity |
| `/api/dashboard` | Returns dashboard data and supports filters |
| `/api/observations/:id` | Returns source evidence and calculation inputs |

A successful health check confirms the database connection. It does
not confirm that the database contains observations.

## Build and Test

```powershell
npm run build
npm test
python -m unittest discover -s collector -p "test*.py"
```

## Data Collection

To fetch available reports from the publishers:

```powershell
python collector/collect.py --limit 12
```

The collector requires access to both publishers and a configured
database connection. If either source fails validation, the refresh
exits without changing the existing database or snapshot.

To import a previously collected snapshot:

```powershell
python collector/collect.py --import-snapshot data/latest.json
```

The snapshot must exist locally. It is ignored by Git and is not
included in the repository. Importing it does not fetch new reports.

The GitLab CI configuration defines a collector job for manual
pipelines and schedules. Automatic hosted refresh has not yet been
verified.

## Deployment

- **Frontend:** Vercel
- **Backend:** Render
- **Database:** Supabase