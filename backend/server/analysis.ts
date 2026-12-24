export type Observation = {
  id: string; metric: string; geography: string; period: string; value: number;
  unit: string; kind: string; page: number | null; raw: string; sampleCount: number | null;
  report: { id: string; source: string; url: string; issue: string | null; collectedAt: Date; publishedAt: string | null };
};

export function change(current: number | undefined, previous: number | undefined) {
  return current === undefined || previous === undefined || previous === 0 ? null : (current / previous - 1) * 100;
}
export function previousMonth(period: string) {
  const [year, month] = period.split('-').map(Number);
  return new Date(Date.UTC(year, month - 2, 1)).toISOString().slice(0, 7);
}
export function resolveVintages(rows: Observation[]) {
  const map = new Map<string, Observation>();
  const conflicts: { metric: string; geography: string; period: string; selected: Observation; alternative: Observation }[] = [];
  const sorted = [...rows].sort((a,b) => (b.report.issue ?? b.report.publishedAt ?? '').localeCompare(a.report.issue ?? a.report.publishedAt ?? '') || b.report.collectedAt.getTime() - a.report.collectedAt.getTime());
  for (const row of sorted) {
    const key = `${row.metric}|${row.geography}|${row.period}`;
    const existing = map.get(key);
    if (!existing) map.set(key, row);
    else if (existing.value !== row.value) conflicts.push({metric: row.metric, geography: row.geography, period: row.period, selected:existing, alternative:row});
  }
  return { observations: [...map.values()], conflicts };
}

export function summarize(rows: Observation[], period: string, search: string, direction: string) {
  const current = rows.filter(o => o.metric === 'freight' && o.period === period && o.geography.toLowerCase().includes(search.toLowerCase()));
  return current.map(row => {
    const history = rows.filter(o => o.metric === 'freight' && o.geography === row.geography);
    const prior = history.find(o => o.period === previousMonth(period));
    const year = history.find(o => o.period === `${Number(period.slice(0,4))-1}${period.slice(4)}`);
    return {...row, mom:change(row.value, prior?.value), yoy:change(row.value, year?.value), prior:prior ?? null, year:year ?? null};
  }).filter(row => direction === 'all' || (direction === 'up' && row.mom !== null && row.mom > 0) || (direction === 'down' && row.mom !== null && row.mom < 0) || (direction === 'flat' && row.mom === 0));
}
