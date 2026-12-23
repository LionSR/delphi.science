// /responses: external responses (digestion talks, workshops, blog posts, follow-up papers,
// forum threads, and X posts), grouped into curated collections with quality signals and voting.
import type { Metadata } from 'next';
import type { IconName } from '#app/glyph.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { PageSide, SideList, type SideLink } from '#app/page-side.tsx';
import { ResponseVote } from '#app/response-vote.tsx';
import { Stance } from '#app/stance.tsx';
import { YouTubeEmbed } from '#app/youtube-embed.tsx';
import { me } from '#lib/accounts/session.ts';
import { db } from '#lib/db.ts';
import { Pager, pageParam } from '#lib/pager.ts';
import { publicResponseStream } from '#lib/records/public.ts';
import { RESPONSE_COLLECTIONS, responseCollectionBySlug } from '#lib/records/response-collections.ts';
import { myResponseVotes, responseVoteTallies } from '#lib/records/response-votes.ts';
import {
	formatCompactCount,
	RESPONSE_SORTS,
	RESPONSE_TYPE_META,
	resolveResponseTypeQuery,
	responseTypeInfo,
	youtubeStartSeconds,
	youtubeWatchUrl,
	type ResponseSort,
	type ResponseType,
} from '#lib/records/responses.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, excerpt, NAME, recordPath, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type Params = Promise<{ type?: string; stance?: string; collection?: string; sort?: string; scope?: string; page?: string }>;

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
	{ id: 'confirms', label: 'Confirms', icon: 'check' },
	{ id: 'simplifies', label: 'Simplifies', icon: 'star' },
	{ id: 'extends', label: 'Extends', icon: 'out' },
	{ id: 'reacts', label: 'Reacts', icon: 'response' },
];

const SORT_OPTIONS: readonly { id: ResponseSort; label: string; icon: IconName }[] = [
	{ id: 'newest', label: 'Newest', icon: 'feed' },
	{ id: 'top', label: 'Top rated', icon: 'star' },
	{ id: 'deep', label: 'Deep dives', icon: 'book' },
	{ id: 'viewed', label: 'Most viewed', icon: 'chart' },
];

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { type, stance, collection, sort, scope, page } = await searchParams;
	const col = responseCollectionBySlug(collection);
	const filtered = Boolean(type || stance || collection || (sort && sort !== 'newest') || scope || pageParam(page) > 1);
	return pageMetadata({
		title: col ? `${col.shortTitle} — Responses` : 'Responses',
		description: col
			? col.description
			: `Talks, workshops, blog posts, follow-up papers, and discussions linked to indexed research on ${NAME}.`,
		path: '/responses',
		alternates: {
			'application/json': '/api/v1/get/responses',
		},
		noIndex: filtered,
	});
}

export default async function ResponsesPage({ searchParams }: { searchParams: Params }) {
	const raw = await searchParams;
	const type: ResponseType | undefined = raw.type ? resolveResponseTypeQuery(raw.type) ?? undefined : undefined;
	const stance = STANCE_FILTERS.some((s) => s.id === raw.stance) ? (raw.stance ?? '') : '';
	const activeCollection = responseCollectionBySlug(raw.collection);
	const collection = activeCollection?.slug ?? '';
	const sort: ResponseSort = raw.sort && (RESPONSE_SORTS as readonly string[]).includes(raw.sort) ? (raw.sort as ResponseSort) : 'newest';
	const aiOnly = raw.scope === 'ai';
	const page = pageParam(raw.page);

	const [data, user] = await Promise.all([
		publicResponseStream({ type, stance: stance || undefined, collection: collection || undefined, sort, aiOnly, page, limit: 30 }),
		me(),
	]);
	const keys = data.items.map((i) => i.urlKey);
	const [liveVotes, mine] = keys.length
		? await Promise.all([
			responseVoteTallies(await db(), keys),
			user ? myResponseVotes(await db(), user.login, keys) : Promise.resolve(new Map<string, 1 | -1>()),
		])
		: [new Map(), new Map<string, 1 | -1>()];

	const activeType = responseTypeInfo(type);

	const hrefFor = (next: { type?: ResponseType | ''; stance?: string; collection?: string; sort?: ResponseSort; scope?: string; page?: number }) => {
		const p = new URLSearchParams();
		const t = next.type !== undefined ? next.type : (type ?? '');
		const s = next.stance !== undefined ? next.stance : stance;
		const c = next.collection !== undefined ? next.collection : collection;
		const so = next.sort !== undefined ? next.sort : sort;
		const sc = next.scope !== undefined ? next.scope : (aiOnly ? 'ai' : '');
		if (t) p.set('type', t);
		if (s) p.set('stance', s);
		if (c) p.set('collection', c);
		if (so && so !== 'newest') p.set('sort', so);
		if (sc) p.set('scope', sc);
		if (next.page && next.page > 1) p.set('page', String(next.page));
		const qs = p.toString();
		return `/responses${qs ? `?${qs}` : ''}`;
	};

	const currentUrl = hrefFor({ page });

	const pagerParams: Record<string, string> = {};
	if (type) pagerParams.type = type;
	if (stance) pagerParams.stance = stance;
	if (collection) pagerParams.collection = collection;
	if (sort !== 'newest') pagerParams.sort = sort;
	if (aiOnly) pagerParams.scope = 'ai';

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

	const hasFilters = Boolean(type || stance || collection || aiOnly || sort !== 'newest');

	return (
		<article className="page-grid responses-page">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Responses', path: '/responses' }])} />
			<header className="page-head">
				<h1>Responses</h1>
				<p className="count">
					{activeCollection
						? activeCollection.shortTitle
						: activeType
							? `${activeType.label}s`
							: 'Talks, workshops, blog posts, and follow-up papers on indexed research'}
					{' '}· {data.total.toLocaleString('en')} {data.total === 1 ? 'response' : 'responses'}
					{aiOnly ? ' on AI-generated papers' : ''}
					{stance ? ` (${STANCE_FILTERS.find((s) => s.id === stance)?.label.toLowerCase()})` : ''}
					{hasFilters && <> · <a href="/responses">Clear filters</a></>}
				</p>
			</header>

			<PageSide label="Filter responses" summary="Filter responses">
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
				<SideList
					title="CLI and API"
					links={[
						{ href: '/api/v1/get/responses/talks', label: 'Talks JSON', icon: 'video' },
						{ href: '/api/v1/get/responses/workshops', label: 'Workshops JSON', icon: 'people' },
						{ href: '/api/v1/get/responses/collections', label: 'Collections JSON', icon: 'list' },
						{ href: '/api/v1/get/responses/blogs', label: 'Blogs JSON', icon: 'pen' },
						{ href: '/?q=is%3Apaper&sort=responded', label: 'Grouped by paper', icon: 'paper' },
					]}
				/>
			</PageSide>

			<div className="page-main">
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
							return (
								<li key={item.urlKey} className="response-card">
									<div className="response-card-top">
										<div className="response-card-head">
											{typeLabel ? <span className="pill">{typeLabel}</span> : null}
											<Stance stance={item.stance} />
											{item.author ? <span className="response-card-author">{item.author}</span> : null}
											{item.site && item.site !== 'YouTube' ? <span className="response-card-site">{item.site}</span> : null}
											{item.date ? <time className="response-card-date" dateTime={item.date}>{date(item.date)}</time> : null}
											{viewsText ? <span className="response-card-signal">{viewsText} views</span> : null}
											{likesText ? <span className="response-card-signal">{likesText} likes</span> : null}
										</div>
										<ResponseVote
											urlKey={item.urlKey}
											tally={liveVotes.get(item.urlKey) ?? item.votes}
											mine={mine.get(item.urlKey)}
											back={currentUrl}
										/>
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
