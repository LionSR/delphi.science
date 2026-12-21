import { unstable_cache } from 'next/cache';
import { db } from '#lib/db.ts';
import {
	authorCitationSources, authorDirectory, authorProfile, authorProfileWithSources,
	type AuthorDirectoryOptions, type AuthorWorkScope,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
import { modelAnalytics, providerCounts, topModelCounts, type ModelAnalyticsOptions } from './ai-models.ts';
import { listMissions } from './missions.ts';
import { problemsHub } from './problems.ts';
import { divisionCounts, search, sourceCounts, type SearchOptions } from './query.ts';

const RECORDS = ['records'];
const AUTHORS = ['records', 'authors'];

function cachedPublic<Args extends unknown[], T>(key: string, revalidate: number, tags: string[], fn: (...args: Args) => Promise<T>) {
	const cached = unstable_cache(fn, [key], { revalidate, tags });
	return (...args: Args) => (process.env.NEXT_RUNTIME ? cached : fn)(...args);
}

const cachedSearch = cachedPublic('public-search-v1', 60, RECORDS, async (q: string, options: SearchOptions) => search(await db(), q, options));

export async function publicSearch(q: string, options: SearchOptions = {}) {
	return options.embedding ? search(await db(), q, options) : cachedSearch(q, options);
}

export const publicRecordFilters = cachedPublic('public-record-filters-v3', 300, RECORDS, async () => {
	const d = await db();
	const [sources, divisions, providers, topModels] = await Promise.all([
		sourceCounts(d), divisionCounts(d), providerCounts(d), topModelCounts(d, 10),
	]);
	return { sources, divisions, providers, topModels };
});

const cachedModelAnalytics = cachedPublic(
	'public-model-analytics-v4', 300, RECORDS,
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

export const publicAuthorDirectory = cachedPublic(
	'public-author-directory-v10', 300, AUTHORS,
	async (options: AuthorDirectoryOptions) => authorDirectory(await db(), options),
);

const cachedAuthorProfile = cachedPublic(
	'public-author-profile-v11', 300, AUTHORS,
	async (key: string, source: string, works: AuthorWorkScope) => authorProfile(await db(), key, source, works),
);
export const publicAuthorProfile = (key: string, source = '', works: AuthorWorkScope = '') => cachedAuthorProfile(key, source, works);

const cachedAuthorProfileWithSources = cachedPublic(
	'public-author-profile-sources-v11', 300, AUTHORS,
	async (key: string, source: string, works: AuthorWorkScope) => authorProfileWithSources(await db(), key, source, works),
);
export const publicAuthorProfileWithSources = (key: string, source = '', works: AuthorWorkScope = '') => cachedAuthorProfileWithSources(key, source, works);

export const publicAuthorSources = cachedPublic('public-author-sources-v2', 300, AUTHORS, async () => authorCitationSources(await db()));
