// Parameter defaults and pagination shared by author HTML and compact representations.
import { PAGE_SIZE } from '#lib/pager.ts';
import { parseAuthorWorkScope, type AuthorDirectoryKind, type AuthorWork } from './authors.ts';

const SORTS = ['citations', 'hindex', 'works', 'cited-works', 'name'];

export function directoryFilters(
	params: Partial<Record<'q' | 'source' | 'kind' | 'works' | 'sort', string | string[]>>,
	availableSources: string[],
) {
	const one = (value: string | string[] | undefined) => (typeof value === 'string' ? value : '');
	const q = one(params.q).trim();
	const requestedSource = one(params.source);
	const activeSource = availableSources.includes(requestedSource) ? requestedSource : '';
	const requestedKind = one(params.kind);
	const works = parseAuthorWorkScope(one(params.works));
	const kind: AuthorDirectoryKind =
		requestedKind === 'ai' || requestedKind === 'person' || requestedKind === 'organization' ? requestedKind : '';
	const requestedSort = one(params.sort);
	const sort = SORTS.includes(requestedSort) ? requestedSort : 'citations';
	return { q, source: activeSource, kind, works, sort };
}

type SortableWork = Pick<AuthorWork, 'citations' | 'published' | 'title'>;
const WORK_SORTS: Record<string, (a: SortableWork, b: SortableWork) => number> = {
	cited: (a, b) => b.citations - a.citations || b.published.localeCompare(a.published) || a.title.localeCompare(b.title),
	newest: (a, b) => b.published.localeCompare(a.published) || b.citations - a.citations || a.title.localeCompare(b.title),
	oldest: (a, b) => a.published.localeCompare(b.published) || b.citations - a.citations || a.title.localeCompare(b.title),
	title: (a, b) => a.title.localeCompare(b.title),
};

export function sortAndPageWorks<T extends SortableWork>(works: T[], requestedSort: string, requestedPage: number) {
	const sort = Object.hasOwn(WORK_SORTS, requestedSort) ? requestedSort : 'cited';
	const sorted = [...works].sort(WORK_SORTS[sort]);
	const pages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
	const page = Math.min(requestedPage, pages);
	const shown = sorted.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
	return { sort, page, pages, shown };
}
