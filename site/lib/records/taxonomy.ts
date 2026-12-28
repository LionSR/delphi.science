// The subject taxonomy: the rules of taxonomy.py (is_code, division_of), read from the JSON its build writes.
import taxonomy from './taxonomy.json' with { type: 'json' };

export const DIVISIONS = taxonomy.divisions;
export const DIVISION_NAMES = new Map<string, string>(DIVISIONS.map((d) => [d.key, d.name]));

/** The division a subject code falls under, by prefix; 'other' when none matches. */
export const divisionOf = (c: string) =>
	taxonomy.divisions.find((d) => d.prefixes.some((p) => c === p || c.startsWith(p + '.') || c.startsWith(p + '-')))?.key ?? 'other';

/** Whether a code is one the taxonomy names. */
export const isNamedSubject = (c: string) => c in taxonomy.names;

/** A subject's name, or its code when the taxonomy has no name for it. */
export const subjectName = (c: string): string => (taxonomy.names as Record<string, string>)[c] ?? c;

/** A subject as arXiv writes it: "Number Theory (math.NT)". */
export const subjectLabel = (c: string) => {
	const name = (taxonomy.names as Record<string, string>)[c];
	return name ? `${name} (${c})` : c;
};

/** Whether a string looks like a subject code and is one the taxonomy knows, by name or by division. */
export const isSubjectCode = (c: string) => /^[a-z]+(?:-[a-z]+)?(?:\.[A-Za-z-]+)?$/.test(c) && (isNamedSubject(c) || divisionOf(c) !== 'other');

const CANONICAL_BY_LOWER = new Map<string, string>([
	...taxonomy.divisions.map((d) => [d.key.toLowerCase(), d.key] as const),
	...Object.keys(taxonomy.names).map((k) => [k.toLowerCase(), k] as const),
]);

/** Canonical casing for a known division, archive prefix, or arXiv category (e.g. "cs.cr" -> "cs.CR"). */
export const canonicalSubjectCode = (c: string): string | undefined => {
	const low = c.trim().toLowerCase();
	if (!low) return undefined;
	if (DIVISION_NAMES.has(low)) return low;
	const named = CANONICAL_BY_LOWER.get(low);
	if (named) return named;
	return isSubjectCode(low) ? low : undefined;
};

/** The code for a subject's name, case-insensitively, if the taxonomy has it. */
export const subjectNamed = (name: string): string | undefined => {
	const map = taxonomy.from_name as Record<string, string>;
	const low = name.trim().toLowerCase();
	if (low in map) return map[low];
	const idx = low.indexOf('›');
	if (idx >= 0) {
		const tail = low.slice(idx + 1).trim();
		if (tail in map) return map[tail];
		const head = low.slice(0, idx).trim();
		if (head in map) return map[head];
	}
	return undefined;
};
