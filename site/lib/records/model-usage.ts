// Only exact model versions belong in this distribution. A provider name or a coding tool
// does not identify a model. record_ai_models is unique on (record_id, model_id).
export const versionIds = (recordId: 'r.id' | 'ai.citing_id') => `ARRAY(
	SELECT m.model_id FROM open_index.record_ai_models m
	WHERE m.record_id = ${recordId} AND m.kind = 'model' AND m.version <> ''
	ORDER BY m.model_id
)`;

export type VersionUsage = {
	id: string;
	count: number;
	months: Record<string, number>;
	sources: Record<string, number>;
};

/** One observation represents one record on /models or a group of distinct citations on a profile.
 *  Coverage counts the observation once, even when it names more than one model. */
export function versionUsage(rows: { versions: string[]; source: string; month: string | null; n: number }[]) {
	let covered = 0;
	const byVersion = new Map<string, VersionUsage>();
	for (const { versions, source, month, n } of rows) {
		if (!versions.length) continue;
		covered += n;
		for (const id of versions) {
			const row: VersionUsage = byVersion.get(id) ?? { id, count: 0, months: {}, sources: {} };
			row.count += n;
			row.sources[source] = (row.sources[source] ?? 0) + n;
			if (month) row.months[month] = (row.months[month] ?? 0) + n;
			byVersion.set(id, row);
		}
	}
	const versions = [...byVersion.values()].sort((a, b) => b.count - a.count || a.id.localeCompare(b.id));
	return { covered, versions };
}
