// Positions of dated events on the record page's timeline.
const DAY = 86_400_000;
const at = (day: string) => Date.parse(`${day}T00:00:00Z`);
const isDay = (day?: string | null): day is string => Boolean(day && /^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(at(day)));

type Dated = { date?: string | null };
type Placed<T> = { event: T; column: number; row: number };

/**
 * Where the axis starts: publication, or the first response if that came earlier (a preprint, an announcement).
 * When nothing happened for more than half of the time since, it starts at the first event instead.
 */
export function timelineStart(published: string | null | undefined, responses: Dated[], until: string, citing: Dated[] = []) {
	const days = (events: Dated[]) => events.map((e) => e.date).filter((d): d is string => isDay(d) && d <= until).sort();
	const start = days([{ date: published }, ...responses])[0];
	if (!start) return null;
	const first = days([...responses, ...citing]).find((d) => d > start);
	return first && 2 * (at(first) - at(start)) > at(until) - at(start) && !days(responses).includes(start) ? first : start;
}

/** Month starts between the two ends, as shares of the span; at most about six, and none close enough to collide with an end. */
export function monthTicks(start: string, until: string) {
	const span = Math.max(at(until) - at(start), DAY);
	const first = new Date(at(start)), step = Math.ceil(span / (31 * DAY) / 6);
	const ticks: { month: string; share: number }[] = [];
	for (let i = step; ; i += step) {
		const month = Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + i, 1);
		const share = (month - at(start)) / span;
		if (share > 0.8) return ticks;
		if (share > 0.2) ticks.push({ month: new Date(month).toISOString().slice(0, 7), share });
	}
}

/**
 * Puts each dated event in one of `columns` equal spans of time from `start` to `until`, stacked upwards in the
 * order given. A repository created before the work counts as there from the start, so one old date does not
 * squeeze the rest. Events without a full date, or after `until`, are left out.
 */
export function placeOnTimeline<T extends Dated>(events: T[], start: string, until: string, columns: number) {
	const span = Math.max(at(until) - at(start), DAY);
	const height = new Array<number>(columns).fill(0);
	const placed: Placed<T>[] = events.filter((e) => isDay(e.date) && e.date <= until).map((event) => {
		const share = Math.max(0, at(event.date as string) - at(start)) / span;
		const column = Math.min(columns - 1, Math.floor(share * columns));
		return { event, column, row: height[column]++ };
	});
	return { placed, rows: Math.max(0, ...height) };
}

/**
 * Where the label of the dot in `column` stands: it starts at the dot and runs to the right, or ends at it when the dot is
 * in the later half. Its width is the room on that side, since a long name would otherwise make a phone's page scroll sideways.
 */
export function noteBox(column: number, columns: number) {
	const before = (100 * (column + 0.5)) / columns, after = 100 - before;
	return column < columns / 2 ? { left: `${before}%`, maxWidth: `${after}%` } : { right: `${after}%`, maxWidth: `${before}%` };
}
