import type { TimeSpan } from './time-spans.ts';
import { cache } from 'react';
import { after } from 'next/server';
import { unstable_cache } from 'next/cache';
import { backgroundDb, db } from '#lib/db.ts';
import { rebuildAuthorDirectory } from './author-refresh.ts';
import { citationNetwork, directCounts, sourceHistory, submissions } from './activity.ts';
import {
	authorCitationSources,
	authorDirectory,
	authorProfileWithSources,
	cacheAuthorProfileByScope,
	type AuthorDirectoryOptions,
	type AuthorProfileScopeArgs,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
import { languageCounts, modelAnalytics, providerCounts, topModelCounts, useCounts, type ModelAnalyticsOptions } from './ai-models.ts';
import { feedCards } from './cards.ts';
import { leaderboard, type LeaderboardSort } from './leaderboard.ts';
import { citedLabs, labRanking } from './lab-ranking.ts';
import { listMissions } from './missions.ts';
import { feedResponses, priorityClaims, responseStream, type ResponseSort, type ResponseType } from './responses.ts';
import { problemsHub } from './problems.ts';
import { FILTER_GROUPS } from './filters.ts';
import { isFrontView } from './home-sort.ts';
import { subjectTree } from './subjects.ts';
import { flagCounts, search, subjectCounts, topMatches, type SearchOptions } from './query.ts';

const RECORDS = ['records'];
const AUTHORS = ['records', 'authors'];

function cachedPublic<Args extends unknown[], T>(key: string, revalidate: number, tags: string[], fn: (...args: Args) => Promise<T>) {
	const cached = unstable_cache(fn, [key], { revalidate, tags });
	return (...args: Args) => (process.env.NEXT_RUNTIME ? cached : fn)(...args);
}

// A stored result helps only when another reader opens the same view before it expires. Crawlers open every filter and
// page about once: on 23 December 2026, 21,057 lookups on /responses led to 20,560 writes. An expired result is also
// served once more, however old it is. So only the front views are stored, and the others are read from the database.
const cachedSearch = cachedPublic('public-search-v1', 60, RECORDS, async (q: string, options: SearchOptions) => search(await db(), q, options));
const cachedMatches = cachedPublic('keyword-ranking-v2', 60, RECORDS, async (query: Parameters<typeof topMatches>[1]) =>
	topMatches(await db(), query),
);

export async function publicSearch(q: string, options: SearchOptions = {}) {
	if (options.embedding) return search(await db(), q, options);
	if (q.trim() && (options.sort ?? 'relevance') === 'relevance') return search(await db(), q, options, cachedMatches);
	return isFrontView(q, options.page) && !options.cursor ? cachedSearch(q, options) : search(await db(), q, options);
}

// Store plain entries because the Next.js data cache serializes results as JSON. Votes stay request-local.
const cachedCards = cachedPublic('feed-cards-v3', 60, AUTHORS, async (ids: string[]) => feedCards(await db(), ids));

/** `shared` is for the records of a front view (isFrontView), which many readers ask for in the same minute. */
export async function publicFeedCards(ids: string[], shared = false) {
	return new Map(!ids.length ? [] : shared ? await cachedCards(ids) : await feedCards(await db(), ids));
}

export async function publicFeedResponses(ids: string[], preferredType?: ResponseType) {
	return new Map(ids.length ? await feedResponses(await db(), ids, preferredType) : []);
}

const cachedResponseStream = cachedPublic(
	'response-stream-v5', 60, RECORDS, async (sort: ResponseSort, limit: number) => responseStream(await db(), { sort, limit }),
);

export async function publicResponseStream(
	opts: { type?: ResponseType; stance?: string; collection?: string; cat?: string; sort?: ResponseSort; aiOnly?: boolean; span?: TimeSpan; page?: number; limit?: number } = {},
) {
	const { sort = 'newest', limit = 30, page = 1 } = opts;
	const front = page <= 1 && !opts.type && !opts.stance && !opts.collection && !opts.cat && !opts.aiOnly && !opts.span;
	return front ? cachedResponseStream(sort, limit) : responseStream(await db(), { ...opts, sort, limit, page });
}

const cachedPriorityClaims = cachedPublic('priority-claims-v2', 60, RECORDS, async (limit: number) => priorityClaims(await db(), { limit }));

export async function publicPriorityClaims(opts: { source?: string; limit?: number } = {}) {
	const limit = opts.limit ?? 100;
	return opts.source ? priorityClaims(await db(), { source: opts.source, limit }) : cachedPriorityClaims(limit);
}

const today = () => new Date().toISOString().slice(0, 10);
// A backfill can change an older period while a reader is viewing it. Stamp each dataset when
// it is counted, inside the cache, and give the figures the same refresh interval as search.
const counted = async <T>(value: Promise<T>) => ({ at: Date.now(), value: await value });
const publicHistory = cachedPublic('source-history-v2', 60, RECORDS, async (until: string) => counted(sourceHistory(await db(), until)));
const publicFacets = cachedPublic('record-facets-v5', 300, RECORDS, async () => {
	const d = await db();
	const [subjects, flags, providers, topModels, aiUses, languages] = await Promise.all([
		subjectCounts(d),
		flagCounts(d, FILTER_GROUPS.flatMap((g) => g.filters.map((f) => f.flag))),
		providerCounts(d),
		topModelCounts(d, 10),
		useCounts(d),
		languageCounts(d, 12),
	]);
	return { subjects: subjectTree(subjects), flags, providers, topModels, aiUses, languages };
});

export async function publicRecordFilters() {
	const [history, facets] = await Promise.all([publicHistory(today()), publicFacets()]);
	return { ...history.value, ...facets };
}

const cachedModelAnalytics = cachedPublic(
	'public-model-analytics-v15', 300, [...RECORDS, 'authors'],
	async (source: string, division: string) => modelAnalytics(await db(), { source, division }),
);
export const publicModelAnalytics = (opts: ModelAnalyticsOptions = {}) =>
	cachedModelAnalytics(opts.source || 'all', opts.division || 'all');

const cachedAiPaperSections = cachedPublic('public-discovery-sections-v2', 60, RECORDS, async (limit: number) => aiPaperSections(await db(), limit));
export const publicAiPaperSections = (limit = 12) => cachedAiPaperSections(limit);

const cachedMissions = cachedPublic('public-missions-v1', 60, RECORDS, async (limit: number) => listMissions(await db(), { limit }));
export const publicMissions = (limit = 80) => cachedMissions(limit);

const cachedProblems = cachedPublic('public-problems-v3', 60, RECORDS, async (limit: number) => problemsHub(await db(), limit));
export const publicProblems = (limit = 10) => cachedProblems(limit);

const publicCitationNetwork = cachedPublic('citation-network-v3', 60, RECORDS, async () => counted(citationNetwork(await db())));
const publicDirect = cachedPublic('direct-submissions-v2', 60, RECORDS, async (until: string) => counted(directCounts(await db(), until)));
export async function publicActivity() {
	const until = today();
	const [citations, history, direct] = await Promise.all([publicCitationNetwork(), publicHistory(until), publicDirect(until)]);
	return {
		network: citations.value,
		sources: history.value.sources,
		weekly: submissions(history.value, direct.value),
		countedAt: [citations.at, history.at, direct.at],
	};
}

export const publicLeaderboard = cachedPublic('public-leaderboard-v1', 300, RECORDS, async (sort: LeaderboardSort) => counted(leaderboard(await db(), sort)));

export const publicLabRanking = cachedPublic('public-lab-ranking-v2', 300, RECORDS, async () => {
	const d = await db();
	const [ranking, cited] = await Promise.all([labRanking(d), citedLabs(d)]);
	return { at: Date.now(), value: { ranking, cited } };
});

// Many pages can ask while a rebuild runs. One per process is enough, and the database lets one process start.
let rebuilding = false;
/** Rebuild the author directory after the response, on a connection that no page waits for. */
export function rebuildAuthorsLater() {
	if (rebuilding) return;
	rebuilding = true;
	after(async () => {
		try {
			await rebuildAuthorDirectory(await backgroundDb());
		} catch (error) {
			console.error('The author directory was not rebuilt:', error instanceof Error ? error.message : error);
		} finally {
			rebuilding = false;
		}
	});
}

export async function publicAuthorDirectory(options: AuthorDirectoryOptions) {
	return authorDirectory(await db(), options, process.env.NEXT_RUNTIME ? rebuildAuthorsLater : undefined);
}

// Crawlers read the same author pages several times a day. The database notes every change to authors, bylines, works
// and citations, and the author directory is then rebuilt, so a profile counted since the last rebuild is still right.
// Six hours is the limit for a change that is not noted, such as a new title.
const authorGeneration = cachedPublic('author-directory-generation-v1', 60, AUTHORS, async () => {
	const { rows } = await (await db()).query<{ at: string }>('SELECT extract(epoch FROM refreshed_at)::text AS at FROM open_index.author_directory_state');
	return rows[0]?.at ?? '';
});

function untilDirectoryRebuild<T>(fn: (...args: AuthorProfileScopeArgs) => Promise<T>) {
	const cached = cachedPublic('public-author-profile-sources-v17', 6 * 3600, AUTHORS, (_generation: string, ...args: AuthorProfileScopeArgs) => fn(...args));
	return async (...args: AuthorProfileScopeArgs) => cached(await authorGeneration(), ...args);
}

// The page and generateMetadata need the same graph. Share the in-flight read
// as well as the persistent result used by subsequent visits and share images.
// Unpack scope fields into primitive arguments so React.cache deduplicates
// distinct scope objects with identical values.
export const publicAuthorProfileWithSources = cacheAuthorProfileByScope(
	async (key, scope) => authorProfileWithSources(await db(), key, scope),
	(fn) => cache(untilDirectoryRebuild(fn)),
);

export const publicAuthorProfile = async (...args: Parameters<typeof publicAuthorProfileWithSources>) =>
	(await publicAuthorProfileWithSources(...args))?.profile ?? null;

export const publicAuthorSources = cachedPublic('public-author-sources-v3', 300, AUTHORS, async () => authorCitationSources(await db()));
