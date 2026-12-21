import { after } from 'next/server';
import { unstable_cache } from 'next/cache';
import { db } from '#lib/db.ts';
import { citationNetwork, directCounts, sourceHistory, submissions } from './activity.ts';
import {
	authorCitationSources,
	authorDirectory,
	authorProfile,
	authorProfileWithSources,
	recordAuthorLinks,
	type AuthorDirectoryOptions,
	type AuthorWorkScope,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
import { modelAnalytics, providerCounts, topModelCounts, type ModelAnalyticsOptions } from './ai-models.ts';
import { listMissions, missionIdsIn, reproductionSummaryByIds } from './missions.ts';
import { problemsHub } from './problems.ts';
import { divisionCounts, search, topMatches, type SearchOptions } from './query.ts';

const RECORDS = ['records'];
const AUTHORS = ['records', 'authors'];

function cachedPublic<Args extends unknown[], T>(key: string, revalidate: number, tags: string[], fn: (...args: Args) => Promise<T>) {
	const cached = unstable_cache(fn, [key], { revalidate, tags });
	return (...args: Args) => (process.env.NEXT_RUNTIME ? cached : fn)(...args);
}

const cachedSearch = cachedPublic('public-search-v1', 60, RECORDS, async (q: string, options: SearchOptions) => search(await db(), q, options));
const cachedMatches = cachedPublic('keyword-ranking-v1', 60, RECORDS, async (query: Parameters<typeof topMatches>[1]) =>
	topMatches(await db(), query),
);

export async function publicSearch(q: string, options: SearchOptions = {}) {
	if (options.embedding) return search(await db(), q, options);
	if (q.trim() && (options.sort ?? 'relevance') === 'relevance') return search(await db(), q, options, cachedMatches);
	return cachedSearch(q, options);
}

// Different filters can produce the same page. Cache by record IDs and store plain entries
// because the Next.js data cache serializes results as JSON. Votes stay request-local.
const cachedCards = cachedPublic('feed-cards-v1', 60, AUTHORS, async (ids: string[]) => {
	const d = await db();
	const [bylines, reproductions, missions] = await Promise.all([
		recordAuthorLinks(d, ids), reproductionSummaryByIds(d, ids), missionIdsIn(d, ids),
	]);
	return ids.map((id) => [id, {
		byline: bylines.get(id), repro: reproductions.get(id), isMission: missions.has(id),
	}] as const);
});

export async function publicFeedCards(ids: string[]) {
	return new Map(ids.length ? await cachedCards(ids) : []);
}

const today = () => new Date().toISOString().slice(0, 10);
// A backfill can change an older period while a reader is viewing it. Stamp each dataset when
// it is counted, inside the cache, and give the figures the same refresh interval as search.
const counted = async <T>(value: Promise<T>) => ({ at: Date.now(), value: await value });
const publicHistory = cachedPublic('source-history-v2', 60, RECORDS, async (until: string) => counted(sourceHistory(await db(), until)));
const publicFacets = cachedPublic('record-facets-v2', 300, RECORDS, async () => {
	const d = await db();
	const [divisions, providers, topModels] = await Promise.all([divisionCounts(d), providerCounts(d), topModelCounts(d, 10)]);
	return { divisions, providers, topModels };
});

export async function publicRecordFilters() {
	const [history, facets] = await Promise.all([publicHistory(today()), publicFacets()]);
	return { ...history.value, ...facets };
}

const cachedModelAnalytics = cachedPublic(
	'public-model-analytics-v8', 300, [...RECORDS, 'authors'],
	async (source: string, division: string) => modelAnalytics(await db(), { source, division }),
);
export const publicModelAnalytics = (opts: ModelAnalyticsOptions = {}) =>
	cachedModelAnalytics(opts.source || 'all', opts.division || 'all');

const cachedAiPaperSections = cachedPublic('public-discovery-sections-v2', 60, RECORDS, async (limit: number) => aiPaperSections(await db(), limit));
export const publicAiPaperSections = (limit = 12) => cachedAiPaperSections(limit);

const cachedMissions = cachedPublic('public-missions-v1', 60, RECORDS, async (limit: number) => listMissions(await db(), { limit }));
export const publicMissions = (limit = 80) => cachedMissions(limit);

const cachedProblems = cachedPublic('public-problems-v1', 60, RECORDS, async (limit: number) => problemsHub(await db(), limit));
export const publicProblems = (limit = 12) => cachedProblems(limit);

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

export async function publicAuthorDirectory(options: AuthorDirectoryOptions) {
	return authorDirectory(await db(), options, process.env.NEXT_RUNTIME ? after : undefined);
}

const cachedAuthorProfile = cachedPublic(
	'public-author-profile-v12', 300, AUTHORS,
	async (key: string, source: string, works: AuthorWorkScope, release: string, family: string, field: string) =>
		authorProfile(await db(), key, source, works, release, family, field),
);
export const publicAuthorProfile = (
	key: string, source = '', works: AuthorWorkScope = '', release = '', family = '', field = '',
) => cachedAuthorProfile(key, source, works, release, family, field);

const cachedAuthorProfileWithSources = cachedPublic(
	'public-author-profile-sources-v14', 300, AUTHORS,
	async (key: string, source: string, works: AuthorWorkScope, release: string, family: string, field: string) =>
		authorProfileWithSources(await db(), key, source, works, release, family, field),
);
export const publicAuthorProfileWithSources = (
	key: string, source = '', works: AuthorWorkScope = '', release = '', family = '', field = '',
) => cachedAuthorProfileWithSources(key, source, works, release, family, field);

export const publicAuthorSources = cachedPublic('public-author-sources-v2', 300, AUTHORS, async () => authorCitationSources(await db()));
