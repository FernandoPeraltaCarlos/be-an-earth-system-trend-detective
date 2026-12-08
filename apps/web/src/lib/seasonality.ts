import type { DatasetInfo } from "./trend-types";

export function hasSeasonalCoverage(info: DatasetInfo | null, start: string, end: string): boolean {
  if (!info?.seasonality_available || !start || !end || start > end) return false;
  const counts = Array<number>(12).fill(0);
  const cursor = new Date(`${start.slice(0, 7)}-01T00:00:00Z`);
  const finish = Date.parse(`${end}T00:00:00Z`);
  if (Number.isNaN(cursor.getTime()) || Number.isNaN(finish)) return false;
  while (cursor.getTime() <= finish) {
    const year = cursor.getUTCFullYear();
    const month = cursor.getUTCMonth();
    const first = cursor.toISOString().slice(0, 10);
    const last = new Date(Date.UTC(year, month + 1, 0)).toISOString().slice(0, 10);
    if (first >= start && last <= end
      && info.available_periods.some(period => period.start_date <= first && period.end_date >= last)) {
      counts[month]++;
    }
    cursor.setUTCMonth(month + 1);
  }
  return counts.every(count => count >= 2);
}
