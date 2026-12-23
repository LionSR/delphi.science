// /responses: chronological stream of real external responses (digestion talks, workshops, blog posts,
// follow-up papers, MathOverflow threads, and X posts), each anchored to the indexed paper(s) it evaluates.
import type { Metadata } from 'next';
import { JsonLd } from '#app/json-ld.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { Stance } from '#app/stance.tsx';
import { YouTubeEmbed } from '#app/youtube-embed.tsx';
import { Pager, pageParam } from '#lib/pager.ts';
import { publicResponseStream } from '#lib/records/public.ts';
import {
	RESPONSE_TYPE_META,
	resolveResponseTypeQuery,
	responseTypeInfo,
	youtubeStartSeconds,
	youtubeWatchUrl,
	type ResponseType,
} from '#lib/records/responses.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, excerpt, NAME, recordPath, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type Params = Promise<{ type?: string; stance?: string; scope?: string; page?: string }>;

const STANCE_FILTERS = [
	{ id: '', label: 'Any stance' },
	{ id: 'disputed', label: 'Debated (refutes / questions)' },
	{ id: 'confirms', label: 'Confirms' },
	{ id: 'simplifies', label: 'Simplifies' },
	{ id: 'extends', label: 'Extends' },
	{ id: 'reacts', label: 'Reacts' },
] as const;

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { type, stance, scope, page } = await searchParams;
	const filtered = Boolean(type || stance || scope || pageParam(page) > 1);
	return pageMetadata({
		title: 'Responses',
		description: `Chronological stream of proof-digestion talks, workshops, scholarly blog posts, follow-up papers, and discussions linked to indexed research on ${NAME}.`,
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
	const aiOnly = raw.scope === 'ai';
	const page = pageParam(raw.page);

	const data = await publicResponseStream({ type, stance: stance || undefined, aiOnly, page, limit: 30 });
	const activeType = responseTypeInfo(type);

	const hrefFor = (next: { type?: ResponseType | ''; stance?: string; scope?: string }) => {
		const p = new URLSearchParams();
		const t = next.type !== undefined ? next.type : (type ?? '');
		const s = next.stance !== undefined ? next.stance : stance;
		const sc = next.scope !== undefined ? next.scope : (aiOnly ? 'ai' : '');
		if (t) p.set('type', t);
		if (s) p.set('stance', s);
		if (sc) p.set('scope', sc);
		const qs = p.toString();
		return `/responses${qs ? `?${qs}` : ''}`;
	};

	const pagerParams: Record<string, string> = {};
	if (type) pagerParams.type = type;
	if (stance) pagerParams.stance = stance;
	if (aiOnly) pagerParams.scope = 'ai';

	return (
		<article className="page-grid responses-page">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Responses', path: '/responses' }])} />
			<header className="page-head">
				<h1>Response stream</h1>
				<p className="count">
					{activeType ? `${activeType.label}s` : 'Digestion talks, workshops, blog posts, papers, and discussions'}
					{' '}· {data.total.toLocaleString('en')} {data.total === 1 ? 'response' : 'responses'}
					{aiOnly ? ' on AI-generated papers' : ''}
					{stance ? ` (${STANCE_FILTERS.find((s) => s.id === stance)?.label.toLowerCase()})` : ''}
					{(type || stance || aiOnly) && <> · <a href="/responses">Clear filters</a></>}
				</p>
			</header>

			<PageSide label="Filter responses" summary="Filter responses">
				<SideList
					title="Format"
					links={[
						{ href: hrefFor({ type: '' }), label: 'All formats', n: data.counts.total, current: !type },
						...RESPONSE_TYPE_META.map((m) => ({
							href: hrefFor({ type: m.id }),
							label: m.id === 'post' ? 'Posts on X / social' : `${m.label}s`,
							n: data.counts[m.id],
							current: type === m.id,
						})),
					]}
				/>
				<SideList
					title="Stance"
					links={STANCE_FILTERS.map((s) => ({
						href: hrefFor({ stance: s.id }),
						label: s.label,
						current: stance === s.id,
					}))}
				/>
				<SideList
					title="Scope"
					links={[
						{ href: hrefFor({ scope: '' }), label: 'All indexed works', current: !aiOnly },
						{ href: hrefFor({ scope: 'ai' }), label: 'AI-generated papers', current: aiOnly },
					]}
				/>
				<SideList
					title="CLI and API"
					links={[
						{ href: '/api/v1/get/responses/talks', label: 'Talks JSON' },
						{ href: '/api/v1/get/responses/workshops', label: 'Workshops JSON' },
						{ href: '/api/v1/get/responses/blogs', label: 'Blogs JSON' },
						{ href: '/?q=is%3Apaper&sort=responded', label: 'Grouped by paper' },
					]}
				/>
			</PageSide>

			<div className="page-main">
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
							return (
								<li key={item.url} className="response-card">
									<div className="response-card-head">
										{typeLabel ? <span className="pill">{typeLabel}</span> : null}
										<Stance stance={item.stance} />
										{item.author ? <span className="response-card-author">{item.author}</span> : null}
										{item.site && item.site !== 'YouTube' ? <span className="response-card-site">{item.site}</span> : null}
										{item.date ? <time className="response-card-date" dateTime={item.date}>{date(item.date)}</time> : null}
									</div>

									{item.youtubeId ? (
										<div className="response-card-video">
											<YouTubeEmbed videoId={item.youtubeId} title={title} start={start} />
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
