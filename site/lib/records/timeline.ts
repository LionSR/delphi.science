// Positions of dated events on the record page's timeline.
const DAY = 86_400_000;
const at = (day: string) => Date.parse(`${day}T00:00:00Z`);
const isDay = (day?: string | null): day is string => Boolean(day && /^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(at(day)));

export type Placed<T> = { event: T; column: number; row: number };

/**
 * Puts each dated event in one of `columns` equal spans of time from `from` (or the first event, if earlier) to
 * `until`, stacked upwards in the order given. Events without a full date, or after `until`, are left out.
 */
export function placeOnTimeline<T extends { date?: string | null }>(events: T[], from: string | null | undefined, until: string, columns: number) {
	const dated = events.filter((e) => isDay(e.date) && e.date <= until);
	const days = dated.map((e) => e.date as string).sort();
	const start = [isDay(from) && from <= until ? from : null, days[0]].filter(isDay).sort()[0] ?? until;
	const span = Math.max(at(until) - at(start), DAY);
	const height = new Array<number>(columns).fill(0);
	const placed: Placed<T>[] = dated.map((event) => {
		const column = Math.min(columns - 1, Math.floor(((at(event.date as string) - at(start)) / span) * columns));
		return { event, column, row: height[column]++ };
	});
	return { start, placed, rows: Math.max(0, ...height) };
}
