/** Small number helpers for the report. Pure functions, no I/O. */

/** Nearest-rank percentile (p from 0 to 100) of a list of numbers, or null when the list is empty. */
export function percentile(values: readonly number[], p: number): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const rank = Math.max(1, Math.ceil((p / 100) * sorted.length));
  return sorted[Math.min(rank, sorted.length) - 1] ?? null;
}

export function mean(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

/** "3.5", or "n/a" when there is no value. */
export function formatNumber(value: number | null, digits = 1): string {
  return value === null ? "n/a" : value.toFixed(digits);
}

/** "40%", or "n/a" when the denominator is 0. */
export function formatPercent(part: number, whole: number): string {
  return whole === 0 ? "n/a" : `${Math.round((part / whole) * 100)}%`;
}

/** Milliseconds as seconds: "2.4 s". */
export function formatMs(value: number | null): string {
  return value === null ? "n/a" : `${(value / 1000).toFixed(1)} s`;
}

/** Count values, keeping the order in which each value first appears. */
export function countBy<T>(items: readonly T[], key: (item: T) => string): Map<string, number> {
  const counts = new Map<string, number>();
  for (const item of items) {
    const name = key(item);
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return counts;
}

/** A Markdown table. Pipes and line breaks inside cells are escaped so the table stays intact. */
export function table(header: readonly string[], rows: readonly (readonly (string | number)[])[]): string {
  const cell = (value: string | number) => String(value).replace(/\|/g, "\\|").replace(/\r?\n/g, " ");
  const lines = [
    `| ${header.map(cell).join(" | ")} |`,
    `| ${header.map(() => "---").join(" | ")} |`,
    ...rows.map((row) => `| ${row.map(cell).join(" | ")} |`),
  ];
  return lines.join("\n");
}
