// Shared formatting, sorting, breadcrumb, and publication-list UI for /authors and /authors/[name].
import type { ReactNode } from 'react';
import { ModelLogoBadges } from '#app/ai-model-logos.tsx';
import { PAGE_SIZE } from '#lib/pager.ts';
import { recordPath, source, tex } from '#lib/view.ts';

export const one = (value: string | string[] | undefined) => typeof value === 'string' ? value : '';
export const n = (value: number) => value.toLocaleString('en');

export type SortableWork = {
	id: string;
	title: string;
	authors: string[];
	source: string;
	subject: string;
	published: string;
	sameAs?: string[];
	aiProviders?: string[];
	aiModelIds?: string[];
	aiDisclosure?: string;
	citations: number;
};

export const WORK_SORTS: Record<string, (a: SortableWork, b: SortableWork) => number> = {
	cited: (a, b) => b.citations - a.citations || b.published.localeCompare(a.published) || a.title.localeCompare(b.title),
	newest: (a, b) => b.published.localeCompare(a.published) || b.citations - a.citations || a.title.localeCompare(b.title),
	oldest: (a, b) => a.published.localeCompare(b.published) || b.citations - a.citations || a.title.localeCompare(b.title),
	title: (a, b) => a.title.localeCompare(b.title),
};

export function sortAndPageWorks<T extends SortableWork>(works: T[], requestedSort: string, requestedPage: number) {
	const sort = requestedSort in WORK_SORTS ? requestedSort : 'cited';
	const sorted = [...works].sort(WORK_SORTS[sort]);
	const pages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
	const page = Math.min(requestedPage, pages);
	const shown = sorted.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
	return { sort, page, pages, shown };
}

export function AuthorBreadcrumbs({ name, citingSource = '', works = '' }: { name: string; citingSource?: string; works?: string }) {
	const params = new URLSearchParams();
	if (citingSource) params.set('source', citingSource);
	if (works) params.set('works', works);
	const qs = params.toString();
	return (
		<nav className="breadcrumbs" aria-label="Breadcrumb">
			<a href="/">Home</a>
			<span aria-hidden="true">/</span>
			<a href={`/authors${qs ? `?${qs}` : ''}`}>Authors</a>
			<span aria-hidden="true">/</span>
			<span aria-current="page">{name}</span>
		</nav>
	);
}

const SORT_OPTIONS = [['cited', 'Citations'], ['newest', 'Newest'], ['oldest', 'Oldest'], ['title', 'Title']] as const;

export function PublicationSortForm({
	action,
	id,
	sort,
	citingSource,
	works,
}: {
	action: string;
	id: string;
	sort: string;
	citingSource?: string;
	works?: string;
}) {
	return (
		<form action={action} method="get" className="author-publication-sort">
			{citingSource && <input type="hidden" name="source" value={citingSource} />}
			{works && <input type="hidden" name="works" value={works} />}
			<label htmlFor={id}>Sort</label>
			<select id={id} name="sort" defaultValue={sort}>
				{SORT_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
			</select>
			<button>Apply</button>
		</form>
	);
}

function shortSameAs(sid: string): string {
	if (sid.startsWith('arxiv/')) return `arXiv:${sid.slice(6)}`;
	if (sid.startsWith('hexagon/')) return `Hexagon ${sid.slice(8)}`;
	if (sid.startsWith('aixiv-online/')) return `aiXiv.online ${sid.slice(13)}`;
	if (sid.startsWith('palomar/')) return 'Palomar';
	if (sid.startsWith('zenodo/')) return `Zenodo ${sid.slice(7)}`;
	if (sid.startsWith('github/')) return `GitHub: ${sid.slice(7).replace('__', '/')}`;
	if (sid.startsWith('lean/')) return `Lean: ${sid.slice(5).replaceAll('__', '/')}`;
	return sid;
}

export function PublicationCard({ work, impact }: { work: SortableWork; impact?: ReactNode }) {
	const tag = source(work.source);
	const hasAi = Boolean(work.aiProviders?.length || work.aiDisclosure === 'explicit_none' || work.aiDisclosure === 'declared');
	return (
		<li>
			<a className="title" href={recordPath(work.id)}>{tex(work.title)}</a>
			{(work.authors.length > 0 || hasAi) && (
				<p className="authors">
					{work.authors.length > 0 && <span className="authors-names">{work.authors.join(', ')}</span>}
					{hasAi && (
						<ModelLogoBadges
							record={{
								ai_providers: work.aiProviders,
								ai_model_ids: work.aiModelIds,
								ai_disclosure: work.aiDisclosure,
							}}
						/>
					)}
				</p>
			)}
			<p className="meta">
				<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
				{work.published ? <time dateTime={work.published}>{work.published.slice(0, 4)}</time> : <span>Undated</span>}
				{work.subject && <code>{work.subject}</code>}
				{work.sameAs?.slice(0, 2).map((sid) => <span key={sid} className="pill muted">{shortSameAs(sid)}</span>)}
			</p>
			{impact}
		</li>
	);
}
