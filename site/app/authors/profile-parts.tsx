// Shared formatting, sorting, breadcrumb, and publication-list UI for /authors and /authors/[name].
import type { ReactNode } from 'react';
import { Breadcrumbs } from '#app/breadcrumbs.tsx';
import { ModelLogoBadges } from '#app/ai-model-logos.tsx';
import { count, n } from '../activity/format.ts';
import { formatSameAsLabel, recordPath, source, tex } from '#lib/view.ts';

export { sortAndPageWorks } from '#lib/records/author-pages.ts';
export const one = (value: string | string[] | undefined) => typeof value === 'string' ? value : '';

export type SortableWork = {
	id: string;
	title: string;
	authors: string[];
	source: string;
	subject: string;
	published: string;
	family?: string;
	familyTitle?: string;
	referenceCount?: number;
	resolvedReferenceCount?: number;
	sameAs?: string[];
	aiProviders?: string[];
	aiModelIds?: string[];
	aiDisclosure?: string;
	citations: number;
};

export function groupWorksByFamily<T extends SortableWork>(works: T[]): { key: string; label: string; works: T[] }[] {
	if (!works.some((work) => work.family)) return [];
	const groups: { key: string; label: string; works: T[] }[] = [];
	for (const work of works) {
		const key = work.family || 'independent';
		let group = groups.find((item) => item.key === key);
		if (!group) {
			group = { key, label: work.familyTitle || (work.family ? `Family ${work.family}` : 'Other results'), works: [] };
			groups.push(group);
		}
		group.works.push(work);
	}
	return groups;
}
export function AuthorBreadcrumbs({ name, citingSource = '', works = '' }: { name: string; citingSource?: string; works?: string }) {
	const params = new URLSearchParams();
	if (citingSource) params.set('source', citingSource);
	if (works) params.set('works', works);
	const qs = params.toString();
	return <Breadcrumbs items={[{ label: 'Stats', href: '/activity' }, { label: 'Authors', href: `/stats/authors${qs ? `?${qs}` : ''}` }, { label: name }]} />;
}

const SORT_OPTIONS = [['cited', 'Citations'], ['newest', 'Newest'], ['oldest', 'Oldest'], ['title', 'Title']] as const;

export function PublicationSortForm({
	action,
	sort,
	citingSource,
	works,
	releaseOptions = [],
	familyOptions = [],
	fieldOptions = [],
	activeRelease = '',
	activeFamily = '',
	activeField = '',
}: {
	action: string;
	sort: string;
	citingSource?: string;
	works?: string;
	releaseOptions?: { value: string; label: string }[];
	familyOptions?: { value: string; label: string }[];
	fieldOptions?: { value: string; label: string }[];
	activeRelease?: string;
	activeFamily?: string;
	activeField?: string;
}) {
	return (
		<form action={action} method="get" className="author-publication-sort">
			{citingSource && <input type="hidden" name="source" value={citingSource} />}
			{works && <input type="hidden" name="works" value={works} />}
			{releaseOptions.length > 0 && (
				<label>
					Release
					<select name="release" defaultValue={activeRelease}>
						<option value="">All releases</option>
						{releaseOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
					</select>
				</label>
			)}
			{familyOptions.length > 0 && (
				<label>
					OpenAI’s result family
					<select name="family" defaultValue={activeFamily}>
						<option value="">All families</option>
						{familyOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
					</select>
				</label>
			)}
			{fieldOptions.length > 0 && (
				<label>
					Field
					<select name="field" defaultValue={activeField}>
						<option value="">All fields</option>
						{fieldOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
					</select>
				</label>
			)}
			<label>
				Sort
				<select name="sort" defaultValue={sort}>
					{SORT_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
				</select>
			</label>
			<button>Apply</button>
		</form>
	);
}

/** Many readers come here from a search for the name: what they can do with the papers listed below. */
export function AuthorNextStep() {
	return <p className="count">Open a paper to comment on it or have your agent review it. <a href="/connect">Connect your agent</a> to post from it.</p>;
}

export function PublicationCard({ work, impact, sharedLogos }: { work: SortableWork; impact?: ReactNode; sharedLogos?: boolean }) {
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
							sharedLogos={sharedLogos}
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
				{work.sameAs?.slice(0, 2).map((sid) => <span key={sid} className="pill muted">{formatSameAsLabel(sid, true)}</span>)}
			</p>
			{impact}
			{work.referenceCount ? (
				<p className="meta reference-card-link">
					<a href={`${recordPath(work.id)}/references`}>{count(work.referenceCount, 'reference')} ({n(work.resolvedReferenceCount ?? 0)} in the index)</a>
				</p>
			) : null}
		</li>
	);
}
