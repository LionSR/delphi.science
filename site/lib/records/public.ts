import { unstable_cache } from 'next/cache';
import { db } from '#lib/db.ts';
import {
	authorCitationSources, authorDirectory, authorProfile, authorProfileWithSources, organizationProfile,
	type AuthorDirectoryOptions,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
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

export const publicRecordFilters = cachedPublic('public-record-filters-v1', 300, RECORDS, async () => {
	const d = await db();
	const [sources, divisions] = await Promise.all([sourceCounts(d), divisionCounts(d)]);
	return { sources, divisions };
});

const cachedAiPaperSections = cachedPublic('public-discovery-sections-v2', 60, RECORDS, async (limit: number) => aiPaperSections(await db(), limit));
export const publicAiPaperSections = (limit = 12) => cachedAiPaperSections(limit);

const cachedMissions = cachedPublic('public-missions-v1', 60, RECORDS, async (limit: number) => listMissions(await db(), { limit }));
export const publicMissions = (limit = 80) => cachedMissions(limit);

const cachedProblems = cachedPublic('public-problems-v1', 60, RECORDS, async (limit: number) => problemsHub(await db(), limit));
export const publicProblems = (limit = 12) => cachedProblems(limit);

export const publicAuthorDirectory = cachedPublic(
	'public-author-directory-v3', 300, AUTHORS,
	async (options: AuthorDirectoryOptions) => authorDirectory(await db(), options),
);

const cachedAuthorProfile = cachedPublic(
	'public-author-profile-v3', 300, AUTHORS,
	async (key: string, source: string, includeSelf: boolean) => authorProfile(await db(), key, source, includeSelf),
);
export const publicAuthorProfile = (key: string, source = '', includeSelf = false) => cachedAuthorProfile(key, source, includeSelf);

const cachedAuthorProfileWithSources = cachedPublic(
	'public-author-profile-sources-v3', 300, AUTHORS,
	async (key: string, source: string, includeSelf: boolean) => authorProfileWithSources(await db(), key, source, includeSelf),
);
export const publicAuthorProfileWithSources = (key: string, source = '', includeSelf = false) => cachedAuthorProfileWithSources(key, source, includeSelf);

export const publicOrganizationProfile = cachedPublic(
	'public-organization-profile-v3', 300, AUTHORS,
	async (key: string) => organizationProfile(await db(), key),
);

export const publicAuthorSources = cachedPublic('public-author-sources-v2', 300, AUTHORS, async () => authorCitationSources(await db()));
