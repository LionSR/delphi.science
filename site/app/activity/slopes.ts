import type { ActivitySeries } from '#lib/records/activity.ts';

type Point = { count: number; y: number; label: number };
type Line = { source: string; prior: Point; latest: Point; change: number };

// Keep the points on the same zero-based scale. Move only the labels when two counts are close.
export function placeLabels(points: Point[], max: number, gap = 22) {
	points.sort((a, b) => b.count - a.count);
	let bottom = 100;
	for (const point of [...points].reverse()) {
		point.y = (1 - point.count / max) * 100;
		point.label = Math.min(point.y, bottom);
		bottom = point.label - gap;
	}
	let top = 0;
	for (const [i, point] of points.entries()) {
		const limit = 100 - (points.length - 1 - i) * gap;
		point.label = Math.min(limit, Math.max(top, (point.y + point.label) / 2));
		top = point.label + gap;
	}
}

/** Compare the largest sources by volume in either week. Combine the tail so both sides still sum to the totals. */
export function weeklySlopes(rows: ActivitySeries[]): Line[] {
	const point = (count: number) => ({ count, label: 0, y: 0 });
	const line = (source: string, a: number, b: number) => ({ source, prior: point(a), latest: point(b), change: b - a });
	const peak = (row: Line) => Math.max(row.prior.count, row.latest.count);
	const lines = rows
		.filter((row) => row.source)
		.map(({ source, weeks }) => line(source, weeks.at(-2)!, weeks.at(-1)!))
		.filter(peak)
		.sort((a, b) => peak(b) - peak(a));
	if (lines.length > 4) {
		const rest = lines.splice(3);
		const sum = (side: 'prior' | 'latest') => rest.reduce((n, item) => n + item[side].count, 0);
		lines.push(line('', sum('prior'), sum('latest')));
	}
	// A single path (including identical pairs) is clearer as numbers in the table.
	if (!lines.some((item) => item.change) || new Set(lines.map((item) => `${item.prior.count}/${item.latest.count}`)).size < 2)
		return [];
	const max = Math.max(...lines.map(peak));
	placeLabels(
		lines.map((item) => item.prior),
		max,
	);
	placeLabels(
		lines.map((item) => item.latest),
		max,
	);
	return lines;
}
