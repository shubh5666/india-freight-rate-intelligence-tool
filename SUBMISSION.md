# SUBMISSION — Freight Rate Tracker

## 1. What I Built and Why

Freight buyers often need to look through several reports to
understand how rates are changing. I built Freight Rate Tracker to
bring published truck-rental benchmarks and relevant market signals
together in one place.

The dashboard is designed for shippers and freight marketplace
teams. Users can search lanes, compare monthly and yearly changes,
explore rate history and inspect the source behind each observation.
Diesel prices and national activity indicators are shown as context
to support further investigation.

The application is available at:

- [Live Dashboard](https://india-freight-rate-intelligence-too.vercel.app/)
- [GitLab Repository](https://gitlab.com/shubham-chauhan1/india-freight-rate-intelligence-tool)

The hosted database contains an imported snapshot of 7 reports and
14,646 observations. Importing the snapshot did not fetch new data.
Automatic hosted refresh has not yet been verified.

## 2. The Sources I Found

### Shriram Finance Mobility Bulletin

The [Mobility Bulletin archive](https://www.shriramfinance.in/corporate-stories)
links to monthly PDF reports. I use these reports for truck-rental
benchmarks and national activity indicators.

The collector discovers bulletin links from the archive, downloads
the PDFs using Requests and extracts their tables with pdfplumber.
The December 2026 bulletin reports November rates for 11 lanes.

The freight figures represent 18-ton round trips. The bulletin does
not explain its sampling method or how representative each lane is.
Its PDF layout may also change.

### PPAC Metro Retail Prices

The [PPAC retail-price page](https://ppac.gov.in/retail-selling-price-rsp-of-petrol-diesel-and-domestic-lpg/rsp-of-petrol-and-diesel-in-metro-cities-since-16-6-2017)
links to daily price PDFs for Delhi, Mumbai, Chennai and Kolkata.
The collector retrieves the PDF and extracts the diesel-price table.

These are metro retail prices. They do not represent the total fuel
cost of a freight route.

### Other Sources Considered

I also reviewed [SuperProcure's Indian Freight Index](https://new.indianfreightindex.com/)
and a [data.gov.in Delhi diesel-price resource](https://data.gov.in/resource/year-wise-details-retail-sales-price-rsp-petrol-and-diesel-delhi-01-04-2005-01-08-2023).
The freight index uses different rate definitions, and its public
wording does not establish a bulk-data licence. The data.gov.in
resource ends in August 2023 and is quarterly, so neither was a
direct replacement for the selected sources.

### Source Reuse

The project links to the original sources and retains attribution.
Public reuse permission for the observations remains unconfirmed.
[Shriram Finance's terms](https://www.shriramfinance.in/terms-and-conditions)
and [PPAC's website policy](https://ppac.gov.in/website-policies)
contain conditions on reuse. The project does not contain a licence
or permission record covering these observations.

## 3. Assumptions and Judgment Calls

I used lane-level rental benchmarks as the main measure because they
directly address the freight-rate question. For example, the
December 2026 bulletin reports a Delhi–Mumbai–Delhi round-trip rental
of INR 179,000 for November 2026, with an 18-ton payload. This is a
published benchmark, not a live quote.

Month-on-month and year-on-year changes use:

```text
(current value / comparison value - 1) × 100