import type { SourceHistory } from '#lib/records/activity.ts';

/** Calendar months are ISO keys so they sort chronologically across year boundaries. */
export function yearEnding(end: string) {
	const date = new Date(end + '-01T00:00:00Z');
	return Array.from({ length: 12 }, (_, i) =>
		new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + i - 11, 1)).toISOString().slice(0, 7),
	);
}

/** The months that citation trends show, ending this month. */
export const recentMonths = () => yearEnding(new Date().toISOString().slice(0, 7)).slice(-6);

export function monthlyValues(row: SourceHistory, months: string[], cumulative = false) {
	let total = 0;
	if (cumulative) {
		for (const [month, n] of Object.entries(row.months)) if (month < months[0]) total += n;
	}
	return months.map((month) => {
		const n = row.months[month] ?? 0;
		total += n;
		return cumulative ? total : n;
	});
}

const MONTH = new Intl.DateTimeFormat('en', { month: 'short', timeZone: 'UTC' });
export function monthLabel(key: string, year = false) {
	const name = MONTH.format(new Date(key + '-01T00:00:00Z'));
	return year ? name + ' ' + key.slice(0, 4) : name;
}
