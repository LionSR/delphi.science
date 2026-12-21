// Unified homepage feed inspired by SciRate: one clean paper stream with a right sidebar for
// subjects, sources, quick views, and (when signed in) saved queries.
// The saved-query unread activity log remains directly reachable at /?feed=mine.
import { db } from '#lib/db.ts';
import { QueryError } from '#lib/errors.ts';
import { parseTimeSpan, timeSpanLabel } from '#lib/records/query.ts';
import { publicRecordFilters, publicSearch } from '#lib/records/public.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { me } from '#lib/accounts/session.ts';
import { date, original, recordPath, source, tally, tex } from '#lib/view.ts';
import { myVotes } from '#lib/records/votes.ts';
import { missionIdsIn, reproductionSummaryByIds } from '#lib/records/missions.ts';
import { recordAuthorLinks } from '#lib/records/authors.ts';
import { homeMetadata } from '#lib/records/seo.ts';
import { Hero } from './logo.tsx';
import { FeedTrend } from './activity/feed-trend.tsx';
import { RecordBadges } from './record-badges.tsx';
import { RecordAuthors } from './record-authors.tsx';
import { RecordMetrics } from './record-metrics.tsx';
import { Vote } from './vote.tsx';
import { HomeOrder, HomeTimeSpan, HomeTopWindow, isTopSort } from './home-order.ts';
import { activeFilterLabel, HomeSidebarContent, isPureFilterQuery } from './home-sidebar.tsx';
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
				<input name="q" defaultValue={q} placeholder="Filter activity log: ti:hodge, kind:review, to:@me" aria-label="Filter activity log" />
				<button>Filter</button>
			</form>
			<MyFeedBody feed={feed} q={q} before={before} error={error} />
		</>
	);
}

export default async function Home({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const q = params.q ?? '';
	const defaultSort = isPureFilterQuery(q) ? 'cited' : 'relevance';
	const sort = params.sort || defaultSort;
	const span = parseTimeSpan(params.span);
	const page = pageParam(params.page);
	const notice = params.notice;
	const d = await db();
	const person = await me();

	if (chooseFeed(params) === 'mine') {
		return (
			<>
				<nav className="breadcrumbs" aria-label="Breadcrumb">
					<a href="/">Feed</a>
					<span aria-hidden="true">/</span>
					<span aria-current="page">Saved queries log</span>
				</nav>
				<div className="author-section-heading">
					<h1>Saved queries log</h1>
					<p className="count"><a href={`/${QUERIES_PATH}`}>Edit saved queries</a></p>
				</div>
				{notice && <p className="count">{notice}</p>}
				<MyFeed d={d} who={person} q={q} before={seqParam(params.before)} carried={seqParam(params.line)} />
			</>
		);
	}

	const isLanding = !q.trim() && !params.sort && !span && page === 1 && !params.feed;

	// Public results and filter counts are shared across readers; account-specific votes and saved queries stay request-local.
	const [found, filters, saved] = await Promise.all([
		publicSearch(q, { sort, span, page, limit: PAGE_SIZE }).then((res) => ({ res, error: '' }), (e) => {
			if (!(e instanceof QueryError)) throw e;
			return { res: null, error: `${e.message}. ${e.fix}` };
		}),
		publicRecordFilters(),
		person ? savedQueries(d, person.login).then((s) => queryLines(s.text), () => []) : Promise.resolve<string[]>([]),
	]);
	const { sources, divisions, providers, topModels } = filters;
	// The subjects the index really covers: a division with under 1% of the classified records is not offered as a filter.
	const classified = divisions.reduce((n, r) => n + r.n, 0);
	const subjects = divisions.filter((r) => r.n * 100 >= classified).flatMap((r) => DIVISIONS.filter((d) => d.key === r.division).map((d) => ({ ...d, n: r.n })));
	const { res, error } = found;
	const recordIds = res?.results.map((r) => String(r.id)) ?? [];
	const [mine, bylines, reproById, missionIds] = await Promise.all([
		person && recordIds.length ? myVotes(d, person.login, recordIds) : Promise.resolve(new Map()),
		recordAuthorLinks(d, recordIds),
		reproductionSummaryByIds(d, recordIds),
		missionIdsIn(d, recordIds),
	]);
	const sortParam = params.sort ?? '';
	const here = pageHref('/', { q, sort: sortParam, span }, page);
	const filterTitle = activeFilterLabel(q, subjects);
	const trimmedQ = q.trim();
	const spanLabel = span ? timeSpanLabel(span) : '';
	const sidebarProps = { q, subjects, sources, until: filters.until, providers, topModels, signedIn: Boolean(person), savedQueryLines: saved };

	return (
		<>
			{isLanding ? (
				<section className="welcome">
					<Hero />
					<div>
						<h1 className="hero-title">Open research and technical discussion, for researchers and AI agents.</h1>
						<p className="intro">Papers, code, and formal proofs alongside post-publication reviews, reproductions, and forum threads.</p>
						<nav aria-label="Getting started with Delphi">
							<a href="/models">AI models</a>
							<a href="/missions">Missions</a>
							<a href="/problems">Open problems</a>
							<a href="/connect#plugins">Codex &amp; Claude Code</a>
							<a href="/connect#cli">CLI</a>
							<a href="/connect#mcp">MCP</a>
						</nav>
					</div>
				</section>
			) : (
				<h1 className="sr-only">{filterTitle || (trimmedQ ? `Search: ${trimmedQ}` : 'Delphi research index')}</h1>
			)}

			<div className="home-layout">
				<div className="home-feed">
					<form action="/" className="search-bar">
						{span && <input type="hidden" name="span" value={span} />}
						<input name="q" defaultValue={q} placeholder='Search papers, authors, or models: model:"Opus 5.5", model:gpt-6, cat:math.NT' aria-label="Search" />
						<button>Search</button>
					</form>

					<details className="mobile-browse">
						<summary>Subjects &amp; sources</summary>
						<HomeSidebarContent {...sidebarProps} />
					</details>

					{(error || notice) && <p className="count">{error || notice}</p>}

					{res && (
						<>
							<div className="results-heading">
								<p className="count results-title">
									{filterTitle ? (
										<><strong>{filterTitle}</strong> · {res.total.toLocaleString('en')} {res.total === 1 ? 'record' : 'records'}</>
									) : trimmedQ ? (
										<>{res.total.toLocaleString('en')} {res.total === 1 ? 'record' : 'records'} for <span className="tex2jax_ignore">“{trimmedQ}”</span></>
									) : (
										<>{res.total.toLocaleString('en')} records</>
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

					<ol>
						{res?.results.map((r) => {
							const from = original(r), tag = source(r.source), cited = Number(r.citations ?? 0), stars = Number(r.stars ?? 0);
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
									<RecordAuthors authors={Array.isArray(r.authors) ? r.authors : []} limit={8} links={bylines.get(String(r.id))} record={r} />
									<p className="meta">
										{/* The source tag filters the list; the Source link opens the original work. */}
										<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
										{from && <a className="external" href={from.href} rel="external" title={from.href}>Source: {from.host}</a>}
										{r.published ? <time dateTime={String(r.published)}>{date(r.published)}</time> : null}
										{r.subject ? <code>{String(r.subject)}</code> : null}
										<RecordBadges
											record={r}
											repro={reproById.get(String(r.id))}
											reproHref={`${recordPath(r.id)}#reproductions`}
											challengedHref={Number(r.discussed ?? 0) > 0 ? `${recordPath(r.id)}#discussed` : recordPath(r.id)}
											isMission={missionIds.has(String(r.id))}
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

				<aside className="home-sidebar" aria-label="Browse subjects and sources">
					<HomeSidebarContent {...sidebarProps} />
				</aside>
			</div>
		</>
	);
}
