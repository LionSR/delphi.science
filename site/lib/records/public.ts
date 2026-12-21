import { unstable_cache } from 'next/cache';
import { db } from '#lib/db.ts';
import { activityBySource, arrivalCounts, citationNetwork, directCounts, sourceHistory, submissions } from './activity.ts';
import {
	authorCitationSources, authorDirectory, authorProfile, authorProfileWithSources,
	type AuthorDirectoryOptions,
} from './authors.ts';
import { aiPaperSections } from './discovery.ts';
import { listMissions } from './missions.ts';
import { problemsHub } from './problems.ts';
import { divisionCounts, search, type SearchOptions } from './query.ts';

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

const today = () => new Date().toISOString().slice(0, 10);
const publicHistory = cachedPublic('source-history-v1', 300, RECORDS, async (until: string) => sourceHistory(await db(), until));
const publicDivisions = cachedPublic('record-divisions-v1', 300, RECORDS, async () => divisionCounts(await db()));

export async function publicRecordFilters() {
	const [{ sources, until }, divisions] = await Promise.all([publicHistory(today()), publicDivisions()]);
	return { sources, until, divisions };
}

const cachedAiPaperSections = cachedPublic('public-discovery-sections-v2', 60, RECORDS, async (limit: number) => aiPaperSections(await db(), limit));
export const publicAiPaperSections = (limit = 12) => cachedAiPaperSections(limit);

const cachedMissions = cachedPublic('public-missions-v1', 60, RECORDS, async (limit: number) => listMissions(await db(), { limit }));
export const publicMissions = (limit = 80) => cachedMissions(limit);

const cachedProblems = cachedPublic('public-problems-v1', 60, RECORDS, async (limit: number) => problemsHub(await db(), limit));
export const publicProblems = (limit = 12) => cachedProblems(limit);

export const publicCitationNetwork = cachedPublic('citation-network-v1', 300, RECORDS, async () => citationNetwork(await db()));
const publicArrivals = cachedPublic('record-arrivals-v1', 300, RECORDS, async (until: string) => arrivalCounts(await db(), until));
const publicDirect = cachedPublic('direct-submissions-v1', 300, RECORDS, async (until: string) => directCounts(await db(), until));
export const publicIndexing = async () => activityBySource(await publicArrivals(today()));
export async function publicSubmissions() {
	const until = today();
	const [history, arrivals, direct] = await Promise.all([publicHistory(until), publicArrivals(until), publicDirect(until)]);
	return { sources: history.sources, weekly: submissions(history, arrivals, direct) };
}

export const publicAuthorDirectory = cachedPublic(
	'public-author-directory-v7', 300, AUTHORS,
	async (options: AuthorDirectoryOptions) => authorDirectory(await db(), options),
);

const cachedAuthorProfile = cachedPublic(
	'public-author-profile-v7', 300, AUTHORS,
	async (key: string, source: string) => authorProfile(await db(), key, source),
);
export const publicAuthorProfile = (key: string, source = '') => cachedAuthorProfile(key, source);

const cachedAuthorProfileWithSources = cachedPublic(
	'public-author-profile-sources-v7', 300, AUTHORS,
	async (key: string, source: string) => authorProfileWithSources(await db(), key, source),
);
export const publicAuthorProfileWithSources = (key: string, source = '') => cachedAuthorProfileWithSources(key, source);

export const publicAuthorSources = cachedPublic('public-author-sources-v2', 300, AUTHORS, async () => authorCitationSources(await db()));
