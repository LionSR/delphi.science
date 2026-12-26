// /responses: external responses (digestion talks, workshops, blog posts, science press,
// follow-up papers, forum threads, and X posts), grouped into curated collections and ranked by quality & relevance.
import type { Metadata } from 'next';
import { isIcon, type IconName } from '#app/glyph.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList, type SideLink } from '#app/page-side.tsx';
import { Stance } from '#app/stance.tsx';
import { YouTubeEmbed } from '#app/youtube-embed.tsx';
import { Pager, pageParam } from '#lib/pager.ts';
import { publicResponseStream, publicResponseViews } from '#lib/records/public.ts';
import { parseTimeSpan, TIME_SPANS, type TimeSpan } from '#lib/records/query.ts';
import { RESPONSE_COLLECTIONS, responseCollectionBySlug } from '#lib/records/response-collections.ts';
import { responseView } from '#lib/records/response-views.ts';
import {
	formatCompactCount,
	normalizeResponseCategory,
	RESPONSE_SORTS,
	RESPONSE_TYPE_META,
	resolveResponseTypeQuery,
	responseTypeInfo,
	youtubeStartSeconds,
	youtubeWatchUrl,
	type ResponseSort,
	type ResponseType,
} from '#lib/records/responses.ts';
import { pageImage } from '#lib/og-cards.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS, subjectLabel, subjectName } from '#lib/records/taxonomy.ts';
import { date, excerpt, NAME, recordPath, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type Params = Promise<{ type?: string; stance?: string; collection?: string; cat?: string; sort?: string; scope?: string; span?: string; page?: string }>;

const DIVISION_KEYS = new Set(DIVISIONS.map((d) => d.key));
const DIVISION_NAME = new Map(DIVISIONS.map((d) => [d.key, d.name]));
const TOP_CATEGORIES = 8;

const FORMAT_ICONS: Record<ResponseType, IconName> = {
	talk: 'video',
	workshop: 'people',
	blog: 'pen',
	paper: 'paper',
	forum: 'response',
	post: 'feed',
};

const STANCE_FILTERS: readonly { id: string; label: string; icon: IconName }[] = [
	{ id: '', label: 'Any stance', icon: 'list' },
	{ id: 'disputed', label: 'Debated (refutes / questions)', icon: 'alert' },
	{ id: 'priority', label: 'Priority claims', icon: 'flag' },
	{ id: 'confirms', label: 'Confirms', icon: 'check' },
	{ id: 'simplifies', label: 'Simplifies', icon: 'star' },
	{ id: 'extends', label: 'Extends', icon: 'out' },
	{ id: 'reacts', label: 'Reacts', icon: 'response' },
];

const SORT_OPTIONS: readonly { id: ResponseSort; label: string; icon: IconName }[] = [
	{ id: 'top', label: 'Top', icon: 'star' },
	{ id: 'newest', label: 'Newest', icon: 'feed' },
	{ id: 'deep', label: 'Deep dives', icon: 'book' },
	{ id: 'viewed', label: 'Most viewed', icon: 'chart' },
];

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { type, stance, collection, cat, sort, scope, span, page } = await searchParams;
	const reordered = Boolean((sort && sort !== 'top') || scope || parseTimeSpan(span) || pageParam(page) > 1);
	const filtered = Boolean(type || stance || collection || cat);
	const view = responseView({ type, stance, collection, cat });
	const indexed = view && !reordered && (await publicResponseViews()).some((v) => v.path === view.path);
	return pageMetadata({
		title: view?.title ?? 'Responses',
		description: view?.description ?? `Talks, workshops, blog posts, science press, and follow-up papers on indexed research at ${NAME}.`,
		path: indexed ? view.path : '/responses',
		image: pageImage('/responses'),
		alternates: {
			'application/json': '/api/v1/get/responses',
		},
		noIndex: reordered || (filtered && !indexed),
	});
}

export default async function ResponsesPage({ searchParams }: { searchParams: Params }) {
	const raw = await searchParams;
	const type: ResponseType | undefined = raw.type ? resolveResponseTypeQuery(raw.type) ?? undefined : undefined;
	const stance = STANCE_FILTERS.some((s) => s.id === raw.stance) ? (raw.stance ?? '') : '';
	const activeCollection = responseCollectionBySlug(raw.collection);
	const collection = activeCollection?.slug ?? '';
	const cat = normalizeResponseCategory(raw.cat);
	const sort: ResponseSort = raw.sort && (RESPONSE_SORTS as readonly string[]).includes(raw.sort) ? (raw.sort as ResponseSort) : 'top';
	const aiOnly = raw.scope === 'ai';
	const span = parseTimeSpan(raw.span);
	const page = pageParam(raw.page);

	const data = await publicResponseStream({
		type,
		stance: stance || undefined,
		collection: collection || undefined,
		cat: cat || undefined,
		sort,
		aiOnly,
		span,
		page,
		limit: 30,
	});
	const activeType = responseTypeInfo(type);

	const hrefFor = (next: { type?: ResponseType | ''; stance?: string; collection?: string; cat?: string; sort?: ResponseSort; scope?: string; span?: TimeSpan; page?: number }) => {
		const p = new URLSearchParams();
		const t = next.type !== undefined ? next.type : (type ?? '');
		const s = next.stance !== undefined ? next.stance : stance;
		const c = next.collection !== undefined ? next.collection : collection;
		const ca = next.cat !== undefined ? next.cat : cat;
		const so = next.sort !== undefined ? next.sort : sort;
		const sc = next.scope !== undefined ? next.scope : (aiOnly ? 'ai' : '');
		const sp = next.span !== undefined ? next.span : span;
		if (t) p.set('type', t);
		if (sp) p.set('span', sp);
		if (s) p.set('stance', s);
		if (c) p.set('collection', c);
		if (ca) p.set('cat', ca);
		if (so && so !== 'top') p.set('sort', so);
		if (sc) p.set('scope', sc);
		if (next.page && next.page > 1) p.set('page', String(next.page));
		const qs = p.toString();
		return `/responses${qs ? `?${qs}` : ''}`;
	};

	const pagerParams: Record<string, string> = {};
	if (type) pagerParams.type = type;
	if (stance) pagerParams.stance = stance;
	if (collection) pagerParams.collection = collection;
	if (cat) pagerParams.cat = cat;
	if (sort !== 'top') pagerParams.sort = sort;
	if (aiOnly) pagerParams.scope = 'ai';
	if (span) pagerParams.span = span;

	const visibleDivisions = DIVISIONS
		.filter((d) => (data.divisionCounts[d.key] ?? 0) > 0 || d.key === cat)
		.sort((a, b) => {
			if (a.key === 'other' && b.key !== 'other') return 1;
			if (b.key === 'other' && a.key !== 'other') return -1;
			return (data.divisionCounts[b.key] ?? 0) - (data.divisionCounts[a.key] ?? 0) || a.key.localeCompare(b.key);
		});
	const divisionLinks: SideLink[] = [
		{ href: hrefFor({ cat: '' }), label: 'All fields', icon: 'list', n: data.categoryTotal, current: !cat },
		...visibleDivisions.map((d) => ({
			href: hrefFor({ cat: d.key === cat ? '' : d.key }),
			label: d.name,
			icon: isIcon(d.key) ? d.key : ('paper' as IconName),
			n: data.divisionCounts[d.key] ?? 0,
			current: d.key === cat,
		})),
	];

	const categoryMap = new Map<string, number>();
	for (const [code, n] of Object.entries(data.subjectCounts)) {
		if (n > 0 && code !== 'other' && !DIVISION_KEYS.has(code)) categoryMap.set(code, n);
	}
	if (cat && cat !== 'other' && !DIVISION_KEYS.has(cat) && !categoryMap.has(cat)) {
		categoryMap.set(cat, 0);
	}
	const sortedCategories = [...categoryMap.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
	const topCategories = sortedCategories.slice(0, TOP_CATEGORIES);
	const extraCategories = sortedCategories.slice(TOP_CATEGORIES);
	const activeInExtra = extraCategories.some(([code]) => code === cat);

	const visibleCollections = RESPONSE_COLLECTIONS.filter(
		(c) => (data.collectionCounts[c.slug] ?? 0) > 0 || c.slug === collection,
	);
	const collectionLinks: SideLink[] = [
		...(collection ? [{ href: hrefFor({ collection: '' }), label: 'All collections', icon: 'list' as IconName, current: false }] : []),
		...visibleCollections.map((c) => ({
			href: hrefFor({ collection: c.slug === collection ? '' : c.slug }),
			label: c.shortTitle,
			icon: c.icon,
			n: data.collectionCounts[c.slug] ?? 0,
			current: c.slug === collection,
			title: c.title,
		})),
	];

	const hasFilters = Boolean(type || stance || collection || cat || aiOnly || span || sort !== 'top');

	return (
		<article className="page-grid responses-page">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Responses', path: '/responses' }])} />
			<header className="page-head">
				<div className="with-place">
					<div>
						<h1>Responses</h1>
						<p className="count">
							{activeCollection
								? activeCollection.shortTitle
								: activeType
									? `${activeType.label}s`
									: 'Talks, workshops, blog posts, science press, and follow-up papers'}
							{' '}· {data.total.toLocaleString('en')} {data.total === 1 ? 'response' : 'responses'}
							{cat ? <> · <span title={DIVISION_NAME.get(cat) ?? subjectLabel(cat)}>{DIVISION_NAME.get(cat) ?? cat}</span></> : null}
							{aiOnly ? ' on AI-generated papers' : ''}
							{stance ? ` (${STANCE_FILTERS.find((s) => s.id === stance)?.label.toLowerCase()})` : ''}
							{hasFilters && <> · <a href="/responses">Clear filters</a></>}
						</p>
					</div>
					<Place page="/responses" />
				</div>
			</header>

			<PageSide label="Filter responses" summary="Filter responses">
				<SideList
					title="Views"
					links={[
						{ href: '/responses', label: 'All responses', icon: 'response', current: true },
						{ href: '/responses/priority', label: 'Priority claims', icon: 'flag' },
					]}
				/>
				<SideList
					title="Format"
					links={[
						{ href: hrefFor({ type: '' }), label: 'All formats', icon: 'list', n: data.counts.total, current: !type },
						...RESPONSE_TYPE_META.map((m) => ({
							href: hrefFor({ type: m.id }),
							label: m.id === 'post' ? 'Posts on X / social' : `${m.label}s`,
							icon: FORMAT_ICONS[m.id],
							n: data.counts[m.id],
							current: type === m.id,
						})),
					]}
				/>
				<SideList
					title="Field / Category"
					links={divisionLinks}
				/>
				{sortedCategories.length > 0 && (
					<section className="sidebar-section" aria-label="arXiv categories">
						<h2 className="sidebar-heading">Categories</h2>
						<ul className="sidebar-list">
							{topCategories.map(([code, n]) => (
								<li key={code} className="subject">
									<a
										href={hrefFor({ cat: code === cat ? '' : code })}
										title={subjectLabel(code)}
										aria-current={cat === code ? 'page' : undefined}
									>
										<span className="subject-code">{code}</span>
										<span>{subjectName(code)}</span>
									</a>
									<span className="n">{n.toLocaleString('en')}</span>
								</li>
							))}
						</ul>
						{extraCategories.length > 0 && (
							<details className="sidebar-more" open={activeInExtra}>
								<summary>More categories ({extraCategories.length})</summary>
								<ul className="sidebar-list">
									{extraCategories.map(([code, n]) => (
										<li key={code} className="subject">
											<a
												href={hrefFor({ cat: code === cat ? '' : code })}
												title={subjectLabel(code)}
												aria-current={cat === code ? 'page' : undefined}
											>
												<span className="subject-code">{code}</span>
												<span>{subjectName(code)}</span>
											</a>
											<span className="n">{n.toLocaleString('en')}</span>
										</li>
									))}
								</ul>
							</details>
						)}
					</section>
				)}
				{collectionLinks.length > 0 && (
					<SideList title="Collections" links={collectionLinks} />
				)}
				<SideList
					title="Stance"
					links={STANCE_FILTERS.map((s) => ({
						href: hrefFor({ stance: s.id }),
						label: s.label,
						icon: s.icon,
						n: s.id ? (data.stanceCounts[s.id] ?? 0) : data.stanceCounts.total,
						current: stance === s.id,
					}))}
				/>
				<SideList
					title="Sort"
					links={SORT_OPTIONS.map((s) => ({
						href: hrefFor({ sort: s.id }),
						label: s.label,
						icon: s.icon,
						current: sort === s.id,
					}))}
				/>
				<SideList
					title="Scope"
					links={[
						{ href: hrefFor({ scope: '' }), label: 'All indexed works', icon: 'several', current: !aiOnly },
						{ href: hrefFor({ scope: 'ai' }), label: 'AI-generated papers', icon: 'chip', current: aiOnly },
					]}
				/>
			</PageSide>

			<div className="page-main">
				<nav className="tabs subtabs home-span" aria-label="Response time span">
					<span className="home-span-label">Posted</span>
					{TIME_SPANS.map((option) => (
						<a key={option.key || 'all'} href={hrefFor({ span: option.key })} aria-current={span === option.key ? 'page' : undefined}>{option.short}</a>
					))}
				</nav>
				{activeCollection && (
					<section className="collection-banner" aria-label={activeCollection.title}>
						<div className="collection-banner-head">
							<h2>{activeCollection.title}</h2>
							{activeCollection.url && (
								<a href={activeCollection.url} rel="external">Open series ↗</a>
							)}
						</div>
						<p>{activeCollection.description}</p>
					</section>
				)}

				{data.items.length === 0 ? (
					<p className="count">No linked responses match this filter.</p>
				) : (
					<ol className="response-feed">
						{data.items.map((item) => {
							const typeLabel = responseTypeInfo(item.type)?.label;
							const start = item.youtubeId ? youtubeStartSeconds(item.url) : undefined;
							const href = item.record
								? recordPath(item.record)
								: item.youtubeId
									? youtubeWatchUrl(item.youtubeId, start)
									: item.url;
							const title = item.title || (item.type === 'post' ? `Post by ${item.author || 'X'}` : item.url);
							const viewsText = formatCompactCount(item.views);
							const likesText = formatCompactCount(item.likes);
							const subjectFreq = new Map<string, number>();
							for (const t of item.targets) {
								if (t.subject && t.subject !== 'other') {
									subjectFreq.set(t.subject, (subjectFreq.get(t.subject) ?? 0) + 1);
								}
							}
							const cardSubjects = [...subjectFreq.entries()]
								.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
								.map(([s]) => s);
							const shownCardSubjects = cardSubjects.slice(0, 3);
							const extraCardSubjects = cardSubjects.length - shownCardSubjects.length;
							const multiSubject = cardSubjects.length > 1;
							return (
								<li key={item.urlKey} className="response-card">
									<div className="response-card-head">
										{typeLabel ? <span className="pill">{typeLabel}</span> : null}
										<Stance stance={item.stance} />
										{shownCardSubjects.map((s) => (
											<a key={s} className="pill muted" href={hrefFor({ cat: s })} title={subjectLabel(s)}>{s}</a>
										))}
										{extraCardSubjects > 0 && (
											<span className="pill muted" title={cardSubjects.slice(3).map(subjectLabel).join(', ')}>+{extraCardSubjects}</span>
										)}
										{item.author ? <span className="response-card-author">{item.author}</span> : null}
										{item.site && item.site !== 'YouTube' ? <span className="response-card-site">{item.site}</span> : null}
										{item.date ? <time className="response-card-date" dateTime={item.date}>{date(item.date)}</time> : null}
										{viewsText ? <span className="response-card-signal">{viewsText} views</span> : null}
										{likesText ? <span className="response-card-signal">{likesText} likes</span> : null}
									</div>

									{item.youtubeId ? (
										<div className="response-card-video">
											<YouTubeEmbed videoId={item.youtubeId} title={title} start={start} duration={item.duration} />
											<div className="response-card-video-info">
												<a className="work-title" href={href} rel="external">{tex(title)}</a>
												{item.quote ? <p className="excerpt">{tex(excerpt(item.quote))}</p> : null}
											</div>
										</div>
									) : (
										<div className="response-card-body">
											<a className="work-title" href={href} rel={item.record ? undefined : 'external'}>{tex(title)}</a>
											{item.quote ? <p className="excerpt">{tex(excerpt(item.quote))}</p> : null}
										</div>
									)}

									<div className="response-targets">
										{item.targets.map((t) => (
											<a key={t.id} className="response-target-link" href={`${recordPath(t.id)}#discussed`}>
												<span className="response-target-arrow" aria-hidden="true">↳</span>
												{!item.stance && t.stance ? <Stance stance={t.stance} /> : null}
												<span className="response-target-title">{tex(t.title)}</span>
												{multiSubject && t.subject && t.subject !== 'other' && (
													<span className="pill muted" title={subjectLabel(t.subject)}>{t.subject}</span>
												)}
												{t.origin === 'ai-generated' && <span className="pill">AI</span>}
												{t.disputed && <span className="pill warn">debated</span>}
												<span className="response-target-count">{t.discussed} {t.discussed === 1 ? 'response' : 'responses'}</span>
											</a>
										))}
									</div>
								</li>
							);
						})}
					</ol>
				)}

				<Pager page={data.page} pages={data.pages} path="/responses" params={pagerParams} />
			</div>
		</article>
	);
}
