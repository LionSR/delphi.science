const PURE_FILTER_RE =
	/^(?:(?:cat|category|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+))(?:\s+(?:(?:cat|category|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+)))*$/i;

/** The website and its machine-readable alternatives share one default order. */
export function homeSort(q: string) {
	const trimmed = q.trim();
	return !trimmed || PURE_FILTER_RE.test(trimmed) ? 'cited' : 'relevance';
}
