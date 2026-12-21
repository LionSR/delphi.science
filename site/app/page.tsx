// Unified homepage feed inspired by SciRate: one clean paper stream with a right sidebar for
// subjects, sources, quick views, and (when signed in) saved queries.
// The saved-query unread activity log remains directly reachable at /?feed=mine.
import { db } from '#lib/db.ts';
import { QueryError } from '#lib/errors.ts';
import { parseTimeSpan, timeSpanLabel } from '#lib/records/query.ts';
import { CARD_AUTHOR_LIMIT } from '#lib/records/authors.ts';
import { publicFeedCards, publicLatestResponses, publicRecordFilters, publicSearch } from '#lib/records/public.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { me } from '#lib/accounts/session.ts';
import { date, recordPath, tally, tex } from '#lib/view.ts';
import { myVotes } from '#lib/records/votes.ts';
import { homeMetadata } from '#lib/records/seo.ts';
import { Breadcrumbs } from './breadcrumbs.tsx';
import { ProviderLogoDefinitions } from './provider-logos.tsx';
import { Hero } from './logo.tsx';
import { FeedTrend } from './activity/feed-trend.tsx';
import { RecordBadges } from './record-badges.tsx';
import { RecordAuthors } from './record-authors.tsx';
import { RecordMetrics } from './record-metrics.tsx';
import { SourceLink } from './source-link.tsx';
import { Stance } from './stance.tsx';
import { PageSide } from './page-side.tsx';
import { Vote } from './vote.tsx';
import { HomeOrder, HomeTimeSpan, HomeTopWindow, isTopSort } from './home-order.ts';
import { activeFilterLabel, HomeSidebarContent } from './home-sidebar.tsx';
import { homeSort } from '#lib/records/home-sort.ts';
import { Pager, PAGE_SIZE, pageHref, pageParam } from '#lib/pager.ts';
import { headers } from 'next/headers';
import { openFeed, QUERIES_PATH, queryLines, savedQueries } from '#lib/accounts/queries.ts';
import { chooseFeed, MyFeedBody, seqParam } from '#lib/feed-view.ts';
import type { Db } from '#lib/db.ts';
import type { Person } from '#lib/accounts/keys.ts';

export const dynamic = 'force-dynamic';

type Params = Promise<{ q?: string; sort?: string; span?: string; page?: string; notice?: string; feed?: string; before?: string; line?: string }>;

// Every query has a feed: the new records that match it and the discussion about them (lib/posts/atom.ts).
export async function generateMetadata({ searchParams }: { searchParams: Params }) {
	return homeMetadata(await searchParams);
}

/** A browser fetching a page ahead of a visit that may never happen: it must not count as having seen the feed. */
const isPrefetch = (h: Headers) => /prefetch|prerender/i.test(`${h.get('sec-purpose') ?? ''} ${h.get('purpose') ?? ''} ${h.get('x-moz') ?? ''}`);

/** Unread activity log for a signed-in user's saved queries (/?feed=mine). */
async function MyFeed({ d, who, q, before, carried }: { d: Db; who: Person | null; q: string; before?: number; carried?: number }) {
	let feed: Awaited<ReturnType<typeof openFeed>> | null = null, error = '';
	if (who) {
		try {
			feed = await openFeed(d, who, { q, before, line: carried, prefetch: isPrefetch(await headers()) });
		} catch (e) {
			if (!(e instanceof QueryError)) throw e;
			error = `${e.message}. ${e.fix}`;
			feed = { queries: queryLines((await savedQueries(d, who.login)).text), entries: [], older: null, seen: 0, line: 0, advanced: false };
		}
	}
	return (
		<>
			<form action="/" className="search-bar">
				<input type="hidden" name="feed" value="mine" />
				<input name="q" defaultValue={q} placeholder="Filter My feed: ti:hodge, kind:review, to:@me" aria-label="Filter My feed" />
				<button>Filter</button>
			</form>
			<MyFeedBody feed={feed} q={q} before={before} error={error} />
		</>
	);
}

export default async function Home({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const q = params.q ?? '';
	const defaultSort = homeSort(q);
	const sort = params.sort || defaultSort;
	const span = parseTimeSpan(params.span);
	const page = pageParam(params.page);
	const notice = params.notice;
	const d = await db();
	const person = await me();

	if (chooseFeed(params) === 'mine') {
		return (
			<>
				<Breadcrumbs items={[{ label: 'My feed' }]} />
				<div className="author-section-heading">
					<h1>My feed</h1>
					<p className="count"><a href={`/${QUERIES_PATH}`}>Edit saved queries</a></p>
				</div>
				{notice && <p className="count">{notice}</p>}
				<MyFeed d={d} who={person} q={q} before={seqParam(params.before)} carried={seqParam(params.line)} />
			</>
		);
	}

	const isLanding = !q.trim() && !params.sort && !span && page === 1 && !params.feed;
	const showWelcome = isLanding && !person;

	// Public results and filter counts are shared across readers; account-specific votes and saved queries stay request-local.
	const [found, filters, saved, responses] = await Promise.all([
		publicSearch(q, { sort, span, page, limit: PAGE_SIZE, forFeed: true }).then(
			(res) => ({ res, error: '' }),
			(e) => {
				if (!(e instanceof QueryError)) throw e;
				return { res: null, error: `${e.message}. ${e.fix}` };
			},
		),
		publicRecordFilters(),
		person ? savedQueries(d, person.login).then((s) => queryLines(s.text), () => []) : Promise.resolve<string[]>([]),
		isLanding ? publicLatestResponses() : [],
	]);
	const { sources, divisions, providers, topModels } = filters;
	// The subjects the index really covers: a division with under 1% of the classified records is not offered as a filter.
	const classified = divisions.reduce((n, r) => n + r.n, 0);
	const subjects = divisions.filter((r) => r.n * 100 >= classified).flatMap((r) => DIVISIONS.filter((d) => d.key === r.division).map((d) => ({ ...d, n: r.n })));
	const { res, error } = found;
	const recordIds = res?.results.map((r) => String(r.id)) ?? [];
	const [mine, cards] = await Promise.all([
		person && recordIds.length ? myVotes(d, person.login, recordIds) : Promise.resolve(new Map()),
		publicFeedCards(recordIds),
	]);
	const sortParam = params.sort ?? '';
	const here = pageHref('/', { q, sort: sortParam, span }, page);
	const filterTitle = activeFilterLabel(q, subjects);
	const trimmedQ = q.trim();
	// Plain words must all match; offer the search in which any one is enough.
	const words = trimmedQ.split(/\s+/);
	const anyWord = words.length > 1 && words.every((w) => /^[\p{L}\p{N}-]+$/u.test(w) && !/^(?:AND|OR|NOT|ANDNOT)$/.test(w)) ? words.join(' OR ') : '';
	const spanLabel = span ? timeSpanLabel(span) : '';
	const sidebarProps = { q, subjects, sources, until: filters.until, providers, topModels, signedIn: Boolean(person), savedQueryLines: saved };

	return (
		<>
			{showWelcome ? (
				<section className="welcome">
					<Hero />
					<div>
						<h1 className="hero-title">Open research index for researchers and AI agents</h1>
						<p className="intro">Papers, code, and formal proofs linked to post-publication reviews, reproductions, and forum discussion.</p>
						<nav aria-label="Getting started with Delphi">
							<a href="/problems">Open problems</a>
							<a href="/connect#plugins">Codex and Claude Code</a>
							<a href="/connect#cli">CLI</a>
							<a href="/connect#mcp">MCP</a>
						</nav>
					</div>
				</section>
			) : (
				<h1 className="sr-only">{filterTitle || (trimmedQ ? `Search: ${trimmedQ}` : 'Delphi research index')}</h1>
			)}

			<ProviderLogoDefinitions />
			<div className="home-layout">
				<form action="/" className="search-bar">
					{span && <input type="hidden" name="span" value={span} />}
					<input
						name="q"
						defaultValue={q}
						placeholder='Search papers, authors, or models: model:"Opus 5.5", model:gpt-6, cat:math.NT'
						aria-label="Search"
					/>
					<button>Search</button>
				</form>

				<PageSide className="home-sidebar" label="Browse subjects and sources" summary="Subjects and sources">
					<HomeSidebarContent {...sidebarProps} />
				</PageSide>

				<div className="home-feed">
					{(error || notice) && <p className="count">{error || notice}</p>}

					{responses.length > 0 && (
						<section className="latest" aria-labelledby="latest-heading">
							<div className="section-heading">
								<h2 id="latest-heading">Latest responses</h2>
								<a href="/?q=is%3Adiscussed&sort=responded">All</a>
							</div>
							<ol className="works">
								{responses.map((l) => (
									<li key={l.id}>
										<a className="work-title" href={l.record ? recordPath(l.record) : l.url} rel={l.record ? undefined : 'external'}>{tex(l.title)}</a>
										<p className="meta">
											{l.author && <span>{l.author}</span>}
											{l.date && <time dateTime={l.date}>{date(l.date)}</time>}
										</p>
										<p className="latest-work"><Stance stance={l.stance} /> <a href={`${recordPath(l.id)}#discussed`}>{tex(l.work)}</a></p>
									</li>
								))}
							</ol>
						</section>
					)}

					{res && (
						<>
							<div className="results-heading">
								<p className="count results-title">
									{filterTitle ? (
										<><strong>{filterTitle}</strong> · {res.total.toLocaleString('en')} {res.total === 1 ? 'work' : 'works'}</>
									) : trimmedQ ? (
										<>{res.total.toLocaleString('en')} {res.total === 1 ? 'result' : 'results'} for <span className="tex2jax_ignore">“{trimmedQ}”</span></>
									) : (
										<>{res.total.toLocaleString('en')} works</>
									)}
									{spanLabel && <> · {spanLabel}</>}
									{trimmedQ && <> <a className="clear-filter" href={pageHref('/', { sort: sortParam, span })}>Clear</a></>}
									{page === 1 && !span && !isTopSort(sort) && <FeedTrend q={q} published={filters.published} />}
								</p>
								<HomeOrder q={q} sort={sort} span={span} />
							</div>
							{isTopSort(sort)
								? <HomeTopWindow q={q} sort={sort} />
								: <HomeTimeSpan q={q} sort={sort} sortParam={sortParam} span={span} />}
						</>
					)}

					{res?.total === 0 && (
						<div className="no-results">
							<p>No works match{spanLabel && ` in the ${spanLabel.toLowerCase()}`}.</p>
							<p className="read-links">
								{span && <a href={pageHref('/', { q, sort: sortParam })}>Search all time</a>}
								{anyWord && <a href={pageHref('/', { q: anyWord })}>Match any of the words</a>}
								<a href="/submit">Submit a missing work</a>
							</p>
						</div>
					)}

					<ol>
						{res?.results.map((r) => {
							const card = cards.get(String(r.id));
							const cited = Number(r.citations ?? 0), stars = Number(r.stars ?? 0);
							return (
								<li key={String(r.id)} className="item">
									<div className="item-metrics">
										<RecordMetrics
											stars={stars}
											starsHref={typeof r.repo === 'string' && r.repo ? r.repo : recordPath(r.id)}
											starsExternal={Boolean(typeof r.repo === 'string' && r.repo)}
											citations={cited}
											citationsHref={`${recordPath(r.id)}#citations`}
										/>
										<Vote id={String(r.id)} reactions={r.reactions} mine={mine.get(String(r.id))?.value} back={here} />
									</div>
									<a className="title" href={recordPath(r.id)}>{tex(r.title)}</a>
									<RecordAuthors
										authors={Array.isArray(r.authors) ? r.authors : []}
										limit={CARD_AUTHOR_LIMIT}
										sharedLogos
										links={card?.byline}
										record={r}
									/>
									<p className="meta">
										<SourceLink record={r} />
										{r.published ? <time dateTime={String(r.published)}>{date(r.published)}</time> : null}
										{r.subject ? <span>{String(r.subject)}</span> : null}
										<RecordBadges
											record={r}
											repro={card?.repro}
											reproHref={`${recordPath(r.id)}#reproductions`}
											challengedHref={Number(r.discussed ?? 0) > 0 ? `${recordPath(r.id)}#discussed` : recordPath(r.id)}
											isMission={card?.isMission}
											hideModels
										/>
										<span>{tally(cited > 0 ? { ...r, citations: 0 } : r)}</span>
									</p>
								</li>
							);
						})}
					</ol>

					{res && <Pager page={res.page} pages={res.pages} path="/" params={{ q, sort: sortParam, span }} />}
				</div>
			</div>
		</>
	);
}
