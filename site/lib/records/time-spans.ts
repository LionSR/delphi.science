// The publication and response time spans that lists offer. It imports nothing, so that any module can use it.
export const TIME_SPANS = [
	{ key: '', days: 0, label: 'All time', short: 'All time' },
	{ key: '1d', days: 1, label: 'Past 24h', short: '24h' },
	{ key: '7d', days: 7, label: 'Past 7 days', short: '7 days' },
	{ key: '30d', days: 30, label: 'Past 30 days', short: '30 days' },
	{ key: '90d', days: 90, label: 'Past 90 days', short: '90 days' },
	{ key: '1y', days: 365, label: 'Past year', short: '1 year' },
] as const;
export type TimeSpan = (typeof TIME_SPANS)[number]['key'];
export const TIME_SPAN_BY_KEY = new Map<string, (typeof TIME_SPANS)[number]>(TIME_SPANS.map((s) => [s.key, s]));

/** Normalizes a ?span= parameter into a known publication time span, defaulting to all time (''). */
export function parseTimeSpan(value: string | string[] | undefined): TimeSpan {
	const raw = (Array.isArray(value) ? value[0] : value ?? '').trim().toLowerCase();
	if (!raw || raw === 'all') return '';
	return TIME_SPAN_BY_KEY.has(raw) ? raw as TimeSpan : '';
}

export function timeSpanLabel(span: TimeSpan): string {
	return TIME_SPAN_BY_KEY.get(span)?.label ?? 'All time';
}

/** Inclusive UTC YYYY-MM-DD lower bound for r.published, or null for all time. */
export function spanCutoffDate(span: TimeSpan, now = new Date()): string | null {
	const meta = TIME_SPAN_BY_KEY.get(span);
	if (!meta || meta.days <= 0) return null;
	const cutoff = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - meta.days));
	return cutoff.toISOString().slice(0, 10);
}
