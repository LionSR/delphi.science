// Counts are keyed by the exact record filter values and updated with each change.
export const FILTER_COUNTS = '(SELECT (facets).*, n FROM open_index.record_filter_counts)';

// Work membership can change independently of the records. Subtract the matching
// secondary representations from the same snapshot, only in the collapsed view.
export function groupedCount(where: string, collapse: boolean) {
	const secondary = collapse
		? `- (SELECT count(*) FROM open_index.work_records w
		       JOIN open_index.records r ON r.id = w.record_id
		       WHERE w.work_id <> w.record_id AND (${where}))`
		: '';
	return `SELECT (coalesce(sum(r.n), 0) ${secondary})::int AS n FROM ${FILTER_COUNTS} r WHERE ${where}`;
}
