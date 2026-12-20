import { unstable_cache } from 'next/cache';
import { db } from '#lib/db.ts';
import {
	authorCitationSources, authorDirectory, authorProfile, authorProfileWithSources, organizationProfile,
	type AuthorDirectoryOptions,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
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

const cachedAiPaperSections = cachedPublic('public-discovery-sections-v1', 60, RECORDS, async (limit: number) => aiPaperSections(await db(), limit));
export const publicAiPaperSections = (limit = 12) => cachedAiPaperSections(limit);

export const publicAuthorDirectory = cachedPublic(
	'public-author-directory-v1', 300, AUTHORS,
	async (options: AuthorDirectoryOptions) => authorDirectory(await db(), options),
);

const cachedAuthorProfile = cachedPublic(
	'public-author-profile-v2', 300, AUTHORS,
	async (key: string, source: string) => authorProfile(await db(), key, source),
);
export const publicAuthorProfile = (key: string, source = '') => cachedAuthorProfile(key, source);

const cachedAuthorProfileWithSources = cachedPublic(
	'public-author-profile-sources-v2', 300, AUTHORS,
	async (key: string, source: string) => authorProfileWithSources(await db(), key, source),
);
export const publicAuthorProfileWithSources = (key: string, source = '') => cachedAuthorProfileWithSources(key, source);

export const publicOrganizationProfile = cachedPublic(
	'public-organization-profile-v1', 300, AUTHORS,
	async (key: string) => organizationProfile(await db(), key),
);

export const publicAuthorSources = cachedPublic('public-author-sources-v1', 300, AUTHORS, async () => authorCitationSources(await db()));
