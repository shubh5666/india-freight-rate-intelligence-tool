"""Public PDF ingestion. Run from the repository root; never bypass access controls."""
from __future__ import annotations
import argparse
import calendar
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from dotenv import load_dotenv
import pandas as pd
import pdfplumber
import requests

ARCHIVE = 'https://www.shriramfinance.in/corporate-stories'
PPAC = 'https://ppac.gov.in/retail-selling-price-rsp-of-petrol-diesel-and-domestic-lpg/rsp-of-petrol-and-diesel-in-metro-cities-since-16-6-2017'
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
MONTH_RE = r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[- ]\d{2}(?!\d)'
NUMBER = r'-?\d[\d,]*(?:\.\d+)?'

def month(value):
    name, year = re.split('[- ]', value.strip())
    return f'20{year}-{MONTHS[name.lower()]:02}'

def number(value):
    return float(value.replace(',', ''))

def fetch(url):
    if urlparse(url).hostname not in {'www.shriramfinance.in', 'cdn.shriramfinance.in', 'ppac.gov.in'}:
        raise ValueError('Source host is not allowlisted')
    response = requests.get(url, timeout=(10, 45), headers={'User-Agent': 'FreightRateTracker/1.0 (educational public-data research)'})
    response.raise_for_status()  # No retries around denied access, no proxy or CAPTCHA bypass.
    if len(response.content) > 20_000_000:
        raise ValueError('Source exceeds 20 MB limit')
    return response

def psycopg_compatible_url(url):
    """Remove Prisma-only URL options before giving the DSN to psycopg."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key.lower() != 'pgbouncer']
    return urlunsplit(parts._replace(query=urlencode(query, doseq=True)))

def discover_bulletins(html):
    links = {urljoin(ARCHIVE, a['href']) for a in BeautifulSoup(html, 'html.parser').select('a[href]')
             if '.pdf' in a['href'].lower() and re.search(r'mobility|bulletin', a['href'], re.I)}
    return sorted((u for u in links if urlparse(u).hostname == 'cdn.shriramfinance.in'), reverse=True)

def pdf_pages(content):
    with pdfplumber.open(BytesIO(content)) as pdf:
        return [page.extract_text(x_tolerance=2, y_tolerance=3) or '' for page in pdf.pages]

def record(metric, geo, period, value, unit, page, raw):
    if not pd.notna(value) or value < 0:
        raise ValueError('Invalid non-negative observation')
    return dict(metric=metric, geography=geo, period=period, value=value, unit=unit,
                kind='reported', page=page, raw=raw.strip())

def parse_bulletin(pages):
    observations = []
    for page_no, text in enumerate(pages, 1):
        header = None
        scope = None
        for line in text.splitlines():
            line = line.replace('\u2013', '-').replace('\u2212', '-')
            dates = re.findall(MONTH_RE, line, re.I)
            if len(dates) == 3 and re.search(r'MoM', line, re.I):
                header = [month(d) for d in dates]
            if re.search(r'intra[ -]?state', line, re.I): scope = 'Intra-state'
            if re.search(r'inter[ -]?state', line, re.I): scope = 'Inter-state'
            lane = re.match(r'^([A-Za-z]+\s*-\s*[A-Za-z]+\s*-\s*[A-Za-z]+)\s+(.+)$', line)
            metric, geo, unit, values = None, None, None, None
            if lane:
                metric, geo, unit, values = 'freight', re.sub(r'\s*-\s*', '-', lane[1]), 'INR / round trip · 18 t payload', lane[2]
                if '18' not in text or not re.search(r'round\s*trip', text, re.I):
                    raise ValueError('Freight rate definition changed')
            else:
                patterns = [
                    (r'^Goods Carrier\s+(.+)', 'goods_sales', 'India', 'vehicles'),
                    (r'^Volume\s*\(\s*in\s*Mn\s*\)\s+(.+)', 'fastag_volume', 'India', 'million transactions'),
                    (r'^Values\s*\(\s*Cr\s*\)\s+(.+)', 'fastag_value', 'India', 'INR crore'),
                    (r'^E-way bill generations\s+(.+)', 'eway_bills', scope, 'bills'),
                ]
                for pattern, met, geography, units in patterns:
                    match = re.match(pattern, line, re.I)
                    if match:
                        metric, geo, unit, values = met, geography, units, match[1]
                        break
            if metric and header and geo:
                tokens = re.findall(NUMBER + r'%?', values)
                if len(tokens) != 5 or not tokens[2].endswith('%') or not tokens[4].endswith('%'):
                    raise ValueError(f'Unexpected table row on page {page_no}: {line}')
                for date, index in zip(header, [0, 1, 3]):
                    observations.append(record(metric, geo, date, number(tokens[index]), unit, page_no, line))
    freight = [o for o in observations if o['metric'] == 'freight']
    if len(freight) != 33 or len({o['geography'] for o in freight}) != 11:
        raise ValueError(f'Expected 11 freight lanes with 3 periods, found {len(freight)} observations')
    return observations

def parse_diesel(pages):
    observations = []
    date_re = r'\d{1,2}[-/](?:[A-Za-z]{3}|\d{1,2})[-/]\d{2,4}'
    for page_no, text in enumerate(pages, 1):
        for line in text.splitlines():
            # PPAC's text layer sometimes inserts a space inside 102.12 / 95.20.
            clean = re.sub(r'(\d)\s+(\d{1,2}\.\d{2})', r'\1\2', line)
            dates = list(re.finditer(date_re, clean))
            if len(dates) < 2 or not re.match(r'^\s*\d{1,2}[-/]', clean): continue
            date_text = dates[1].group()
            price_tokens = re.findall(r'(?<!\d)\d{2,3}\.\d{2}(?!\d)', clean[dates[1].end():])
            if len(price_tokens) < 4: continue
            date = pd.to_datetime(date_text, dayfirst=True).strftime('%Y-%m-%d')
            for city, value in zip(['Delhi', 'Mumbai', 'Chennai', 'Kolkata'], price_tokens[:4]):
                price = number(value)
                if not 20 <= price <= 300: raise ValueError('Diesel price outside validation bounds')
                observations.append(record('diesel', city, date, price, 'INR / litre', page_no, line))
    if not observations: raise ValueError('No daily diesel observations parsed')
    # A complete calendar month is required for monthly means; never forward-fill gaps.
    df = pd.DataFrame(observations).drop_duplicates(['geography', 'period'])
    df['month'] = df['period'].str[:7]
    monthly = []
    for (city, period), group in df.groupby(['geography', 'month']):
        year, mo = map(int, period.split('-'))
        if len(group) == calendar.monthrange(year, mo)[1]:
            obs = record('diesel_monthly', city, period, float(group.value.mean()), 'INR / litre · monthly mean', None, 'Arithmetic mean of all daily observations in this calendar month')
            obs.update(kind='calculated', sampleCount=len(group))
            monthly.append(obs)
    return df.drop(columns=['month']).to_dict('records') + monthly

def make_report(source, url, content, observations, issue=None, published=None):
    digest = sha256(content).hexdigest()
    return dict(id=sha256((url + digest).encode()).hexdigest()[:24], source=source, url=url,
                checksum=digest, collectedAt=datetime.now(timezone.utc).isoformat(),
                issue=issue, publishedAt=published, observations=observations)

def execute_batched_insert(cur, statement_prefix, statement_suffix, rows, column_count, batch_size=500):
    """Insert rows in bounded multi-value statements without changing their keys."""
    if not rows:
        return
    row_placeholder = '(' + ','.join(['%s'] * column_count) + ')'
    for offset in range(0, len(rows), batch_size):
        batch = rows[offset:offset + batch_size]
        placeholders = ','.join([row_placeholder] * len(batch))
        parameters = [value for row in batch for value in row]
        cur.execute(f'{statement_prefix}{placeholders}{statement_suffix}', parameters)

def store_database(reports, statuses):
    import psycopg
    url = os.environ.get('DIRECT_URL') or os.environ.get('DATABASE_URL')
    if not url: raise RuntimeError('Set DIRECT_URL or DATABASE_URL to persist observations')
    # Supabase's shared transaction pooler does not support named prepared
    # statements. Keep Psycopg's automatic preparation disabled for these
    # parameterized multi-row INSERT batches.
    report_rows = [tuple(report[k] for k in ['id','source','url','checksum','collectedAt','issue','publishedAt'])
                   for report in reports]
    observation_rows = []
    for report in reports:
        for obs in report['observations']:
            key = sha256(f"{report['id']}|{obs['metric']}|{obs['geography']}|{obs['period']}".encode()).hexdigest()[:32]
            observation_rows.append((key, report['id'], obs['metric'], obs['geography'], obs['period'],
                                     obs['value'], obs['unit'], obs['kind'], obs.get('page'), obs['raw'],
                                     obs.get('sampleCount')))
    status_rows = [(status['source'], status['checkedAt'], status['ok'], status['message'])
                   for status in statuses]

    with psycopg.connect(psycopg_compatible_url(url), prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            execute_batched_insert(
                cur,
                'INSERT INTO "Report" (id, source, url, checksum, "collectedAt", issue, "publishedAt") VALUES ',
                ' ON CONFLICT (id) DO NOTHING', report_rows, 7)
            execute_batched_insert(
                cur,
                'INSERT INTO "Observation" (id,"reportId",metric,geography,period,value,unit,kind,page,raw,"sampleCount") VALUES ',
                ' ON CONFLICT (id) DO NOTHING', observation_rows, 11)
            execute_batched_insert(
                cur,
                'INSERT INTO "SourceStatus" (source,"checkedAt",ok,message) VALUES ',
                ' ON CONFLICT (source) DO UPDATE SET "checkedAt"=EXCLUDED."checkedAt",ok=EXCLUDED.ok,message=EXCLUDED.message',
                status_rows, 4)

class SnapshotValidationError(ValueError):
    pass

class SnapshotVerificationError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code

def verify_snapshot_rows(report_ids, sources):
    import psycopg
    url = os.environ.get('DIRECT_URL') or os.environ.get('DATABASE_URL')
    if not url: raise RuntimeError('Set DIRECT_URL or DATABASE_URL to verify the import')
    report_placeholders = ','.join(['%s'] * len(report_ids))
    source_placeholders = ','.join(['%s'] * len(sources))
    with psycopg.connect(psycopg_compatible_url(url), prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'SELECT (SELECT COUNT(*) FROM "Report" WHERE id IN ({report_placeholders})), '
                f'(SELECT COUNT(*) FROM "Observation" WHERE "reportId" IN ({report_placeholders})), '
                f'(SELECT COUNT(*) FROM "SourceStatus" WHERE source IN ({source_placeholders}))',
                [*report_ids, *report_ids, *sources],
            )
            reports, observations, source_statuses = cur.fetchone()
    return {'reports': reports, 'observations': observations, 'source_statuses': source_statuses}

def import_snapshot(snapshot_path):
    """Seed an empty/new database from the last complete local snapshot.

    This does not fetch sources or rewrite the snapshot. Inserts are
    idempotent, and the database transaction rolls back on any failure.
    """
    try:
        snapshot = json.loads(Path(snapshot_path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotValidationError('Could not read a valid snapshot') from exc
    if not isinstance(snapshot, dict):
        raise SnapshotValidationError('Snapshot root must be an object')
    reports = snapshot.get('reports')
    statuses = snapshot.get('statuses')
    required_sources = {'Shriram Finance', 'PPAC'}
    if not isinstance(reports, list) or not reports or not isinstance(statuses, list):
        raise SnapshotValidationError('Snapshot is missing reports or source statuses')
    status_by_source = {s.get('source'): s for s in statuses if isinstance(s, dict)}
    if any(source not in status_by_source or status_by_source[source].get('ok') is not True
           for source in required_sources):
        raise SnapshotValidationError('Snapshot does not contain successful checks for both sources')
    report_sources = set()
    observation_count = 0
    required_report_fields = {'id', 'source', 'url', 'checksum', 'collectedAt', 'observations'}
    for report in reports:
        if not isinstance(report, dict) or not required_report_fields.issubset(report):
            raise SnapshotValidationError('Snapshot contains an incomplete report')
        if report['source'] not in required_sources or not isinstance(report['observations'], list):
            raise SnapshotValidationError('Snapshot contains an unsupported report')
        report_sources.add(report['source'])
        observation_count += len(report['observations'])
        for observation in report['observations']:
            if not isinstance(observation, dict) or not {
                'metric', 'geography', 'period', 'value', 'unit', 'kind', 'raw'
            }.issubset(observation):
                raise SnapshotValidationError('Snapshot contains an incomplete observation')
    if not required_sources.issubset(report_sources) or observation_count == 0:
        raise SnapshotValidationError('Snapshot does not contain data from both sources')

    store_database(reports, statuses)
    expected = {'reports': len(reports), 'observations': observation_count,
                'source_statuses': len(required_sources)}
    try:
        database = verify_snapshot_rows([report['id'] for report in reports], sorted(required_sources))
    except Exception as exc:
        raise SnapshotVerificationError(safe_sqlstate(exc)) from exc
    if database != expected:
        raise SnapshotVerificationError('COUNT_MISMATCH')
    collected_at = [r['collectedAt'] for r in reports]
    checked_at = [status_by_source[s]['checkedAt'] for s in required_sources]
    return {
        'status': 'success',
        'mode': 'snapshot_import',
        'source_fetch_performed': False,
        'reports': len(reports),
        'observations': observation_count,
        'source_statuses': len(required_sources),
        'database_verified': True,
        'report_collected_at': {'earliest': min(collected_at), 'latest': max(collected_at)},
        'source_checked_at': {source: status_by_source[source]['checkedAt'] for source in sorted(required_sources)},
    }

def safe_sqlstate(error):
    for attribute in ('sqlstate', 'pgcode'):
        code = getattr(error, attribute, None)
        if isinstance(code, str) and re.fullmatch(r'[0-9A-Z]{5}', code):
            return code
    return 'UNCLASSIFIED'

def run(limit, write_db=True, output_dir=Path('data')):
    reports, statuses = [], []
    for source in ['Shriram Finance', 'PPAC']:
        errors = []
        try:
            if source == 'Shriram Finance':
                links = discover_bulletins(fetch(ARCHIVE).text)[:limit]
                if not links: raise ValueError('No bulletin links found')
                for url in links:
                    try:
                        content = fetch(url).content
                        observations = parse_bulletin(pdf_pages(content))
                        issue = re.search(r'/files/(\d{4}-\d{2})/', url)[1]
                        reports.append(make_report(source, url, content, observations, issue=issue))
                    except Exception as exc: errors.append(f'{url}: {exc}')
                    time.sleep(0.5)
            else:
                html = fetch(PPAC).text
                soup = BeautifulSoup(html, 'html.parser')
                links = [urljoin(PPAC, a['href']) for a in soup.select('a[href]') if 'DailyPriceMSHSD' in a['href']]
                if not links: raise ValueError('Public current-price PDF link missing')
                content = fetch(links[0]).content
                pages = pdf_pages(content)
                published = re.search(r'Table Posted:\s*(\d{1,2}-[A-Za-z]{3}-\d{2,4})', pages[0])
                date = pd.to_datetime(published[1], dayfirst=True).strftime('%Y-%m-%d') if published else None
                reports.append(make_report(source, links[0], content, parse_diesel(pages), published=date))
        except Exception as exc: errors.append(str(exc))
        statuses.append(dict(source=source, checkedAt=datetime.now(timezone.utc).isoformat(), ok=not errors,
                             message='Retrieved and validated public data' if not errors else '; '.join(errors)))
    result = dict(reports=reports, statuses=statuses)
    print(json.dumps({'reports':len(reports), 'observations':sum(len(r['observations']) for r in reports), 'statuses':statuses}, indent=2))
    # Keep the last complete snapshot and database state when any source fails.
    if any(not s['ok'] for s in statuses): raise SystemExit(1)

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    snapshot = output / 'latest.json'
    temporary = output / f'.latest-{os.getpid()}-{time.time_ns()}.tmp'
    try:
        temporary.write_text(json.dumps(result, indent=2), encoding='utf8')
        if write_db: store_database(reports, statuses)
        os.replace(temporary, snapshot)
    finally:
        temporary.unlink(missing_ok=True)

if __name__ == '__main__':
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=6)
    parser.add_argument('--no-db', action='store_true', help='Validate extraction without database writes')
    parser.add_argument('--output-dir', type=Path, default=Path('data'), help='Snapshot directory (default: data)')
    parser.add_argument('--import-snapshot', type=Path, metavar='PATH',
                        help='Import a validated snapshot into PostgreSQL without fetching sources')
    args = parser.parse_args()
    if not 1 <= args.limit <= 24: parser.error('--limit must be between 1 and 24')
    if args.import_snapshot:
        try:
            print(json.dumps(import_snapshot(args.import_snapshot), indent=2))
        except SnapshotValidationError:
            print(json.dumps({'status': 'failed', 'category': 'snapshot_validation', 'code': 'INVALID_SNAPSHOT'}))
            raise SystemExit(1)
        except SnapshotVerificationError as exc:
            print(json.dumps({'status': 'failed', 'category': 'database_verify', 'code': exc.code}))
            raise SystemExit(1)
        except Exception as exc:
            print(json.dumps({'status': 'failed', 'category': 'database_write', 'code': safe_sqlstate(exc)}))
            raise SystemExit(1)
    else:
        run(args.limit, not args.no_db, args.output_dir)
