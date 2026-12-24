import { parseTimeSpan, type TimeSpan } from './query.ts';

const PURE_FILTER_RE =
	/^(?:(?:cat|category|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+))(?:\s+(?:(?:cat|category|source|is|author|cites|cited_by|family|re|kind|by|to|model|ai):(?:"[^"]+"|\S+)))*$/i;

export const DEFAULT_HOME_QUERY = 'is:paper';
export const DEFAULT_HOME_SORT = 'cited';
export const DEFAULT_HOME_SPAN: TimeSpan = '30d';

export type ResolvedHomeParams = {
	isDefault: boolean;
	q: string;
	sort: string;
	sortParam: string;
	span: TimeSpan;
};

/** The website and its machine-readable alternatives share one default order. */
export function homeSort(q: string) {
	const trimmed = q.trim();
	return !trimmed || PURE_FILTER_RE.test(trimmed) ? 'cited' : 'relevance';
}

/** Resolves `/` query parameters; bare `/` (including pagination) defaults to papers sorted by citations in the last 30 days. */
export function resolveHomeParams(params: { q?: string; sort?: string; span?: string }): ResolvedHomeParams {
	if (params.q === undefined && params.sort === undefined && params.span === undefined) {
		return {
			isDefault: true,
			q: DEFAULT_HOME_QUERY,
			sort: DEFAULT_HOME_SORT,
			sortParam: DEFAULT_HOME_SORT,
			span: DEFAULT_HOME_SPAN,
		};
	}
	const q = params.q ?? '';
	const sort = params.sort || homeSort(q);
	return {
		isDefault: false,
		q,
		sort,
		sortParam: params.sort ?? '',
		span: parseTimeSpan(params.span),
	};
}

/** Query params for pagination and vote return links so non-default empty searches (`/?q=`) never collapse back to `/`. */
export function homePagerParams(resolved: ResolvedHomeParams): Record<string, string> {
	if (resolved.isDefault) return {};
	const sort = resolved.sortParam || (!resolved.q && !resolved.span ? resolved.sort : '');
	return { q: resolved.q, sort, span: resolved.span };
}

/** The first page of the landing view or of the unfiltered list, which many readers open in the same minute. */
export const isFrontView = (q: string, page = 1) => page <= 1 && ['', DEFAULT_HOME_QUERY].includes(q.trim());
