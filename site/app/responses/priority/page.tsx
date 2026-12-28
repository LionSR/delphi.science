// /responses/priority: archival tracker of records with linked prior-work, earlier-proof, or scooping claims.
import type { Metadata } from 'next';
import { count } from '#app/activity/format.ts';
import { Icon } from '#app/glyph.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { publicPriorityClaims } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { subjectLabel } from '#lib/records/taxonomy.ts';
import { date, excerpt, NAME, recordPath, source, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type Params = Promise<{ source?: string }>;

const INTRO =
	'Records where researchers have reported prior work, concurrent discovery, or scooping claims. Listings document primary claims, prior-work dates, and lab responses without adjudicating intent.';

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { source: src } = await searchParams;
	return pageMetadata({
		title: 'Priority claims — Responses',
		description: `Indexed works on ${NAME} with linked prior-work, earlier-proof, or scooping claims.`,
		path: '/responses/priority',
		alternates: {
			'application/json': '/api/v1/get/responses/priority',
		},
		noIndex: Boolean(src),
	});
}

export default async function PriorityClaimsPage({ searchParams }: { searchParams: Params }) {
	const raw = await searchParams;
	const activeSource = raw.source?.trim().toLowerCase() || '';
	const data = await publicPriorityClaims({ source: activeSource || undefined });
	const allCount = data.sources.reduce((sum, s) => sum + s.n, 0);

	const hrefFor = (src: string) => (src ? `/responses/priority?source=${encodeURIComponent(src)}` : '/responses/priority');

	return (
		<article className="page-grid responses-page">
			<JsonLd data={breadcrumbJsonLd([
				{ name: 'Home', path: '/' },
				{ name: 'Responses', path: '/responses' },
				{ name: 'Priority claims', path: '/responses/priority' },
			])} />
			<header className="page-head">
				<div className="with-place">
					<div>
						<h1>Priority claims</h1>
						<p className="intro">{INTRO}</p>
						<p className="count">
							{count(data.total, 'record')}
							{activeSource ? ` from ${source(activeSource).name}` : ''}
							{activeSource && <> · <a href="/responses/priority">Clear filter</a></>}
							{' · '}Filter search with <a href="/?q=is%3Apriority-disputed"><code>is:priority-disputed</code></a>
						</p>
					</div>
					<Place page="/responses" />
				</div>
			</header>

			<PageSide label="Filter priority claims" summary="Filter priority claims">
				<SideList
					title="Views"
					links={[
						{ href: '/responses', label: 'All responses', icon: 'response' },
						{ href: '/responses/priority', label: 'Priority claims', icon: 'flag', n: allCount, current: true },
					]}
				/>
				{data.sources.length > 0 && (
					<SideList
						title="Source / Lab"
						links={[
							{ href: hrefFor(''), label: 'All sources', icon: 'list', n: allCount, current: !activeSource },
							...data.sources.map((s) => ({
								href: hrefFor(s.source),
								label: source(s.source).name,
								icon: 'paper' as const,
								n: s.n,
								current: activeSource === s.source.toLowerCase(),
							})),
						]}
					/>
				)}
			</PageSide>

			<div className="page-main">
				{data.items.length === 0 ? (
					<p className="count">
						{activeSource
							? `No records from ${source(activeSource).name} currently carry a priority-claim stance.`
							: 'No records currently carry a priority-claim stance.'}
						{' '}You can also check <a href="/responses?stance=disputed">debated responses</a> or browse <a href="/responses">all responses</a>.
					</p>
				) : (
					<ol className="response-feed">
						{data.items.map((item) => {
							const tag = source(item.source);
							return (
								<li key={item.id} className="response-card">
									<div className="response-card-head">
										<a className="pill" href={tag.href} title={tag.title}>{tag.name}</a>
										<span className="pill priority"><Icon name="flag" />Priority claim</span>
										{item.subject && item.subject !== 'other' && (
											<a className="pill muted" href={`/?q=${encodeURIComponent(`cat:${item.subject}`)}`} title={subjectLabel(item.subject)}>{item.subject}</a>
										)}
										{item.origin === 'ai-generated' && <span className="pill muted"><Icon name="chip" />AI-generated</span>}
										{item.disputed && <span className="pill warn"><Icon name="question" />debated</span>}
										{item.withdrawn && <span className="pill warn"><Icon name="cross" />withdrawn</span>}
										{item.published ? <time className="response-card-date" dateTime={item.published}>{date(item.published)}</time> : null}
									</div>

									<div className="response-card-body">
										<a className="work-title" href={recordPath(item.id)}>{tex(item.title)}</a>
										{item.reception?.text ? (
											<section className="reception" aria-label="Reception summary">
												<p>{tex(item.reception.text)}</p>
												<p className="meta">
													{item.reception.written ? <span>{date(item.reception.written)}</span> : null}
													<span>{item.reception.reviewed_by ? `reviewed by @${item.reception.reviewed_by}` : 'AI-generated summary'}</span>
												</p>
											</section>
										) : null}
									</div>

									<ul className="works">
										{item.claims.map((c) => {
											const href = c.record ? recordPath(c.record) : c.url;
											return (
												<li key={c.url} className="work-row">
													<div>
														<p className="meta">
															<span><strong>Claimed by</strong> {c.author || c.site || 'linked response'}</span>
															{c.date ? <time dateTime={c.date}>{date(c.date)}</time> : c.added ? <time dateTime={c.added}>added {date(c.added)}</time> : null}
														</p>
														<a className="work-title" href={href} rel={c.record ? undefined : 'external'}>{tex(c.title || c.url)}</a>
														{c.text ? <p className="excerpt">{tex(excerpt(c.text))}</p> : null}
													</div>
													<p className="work-facts">
														<a href={c.url} rel="external">{c.site || 'Source'}</a>
													</p>
												</li>
											);
										})}
									</ul>
								</li>
							);
						})}
					</ol>
				)}
			</div>
		</article>
	);
}
