// The views of /responses that search engines index: one filter, and enough responses to be worth a page.
// The filters also combine, into about three million addresses. robots.txt keeps crawlers out of those.
import { RESPONSE_COLLECTIONS, responseCollectionBySlug } from './response-collections.ts';
import { normalizeResponseCategory, resolveResponseTypeQuery, cachedResponsePage, responsePage, type ResponseEntries, type ResponseType } from './responses.ts';
import { DIVISIONS, subjectLabel } from './taxonomy.ts';

export type ResponseView = { path: string; title: string; description: string };
export type ResponseFilters = { type?: string; stance?: string; collection?: string; cat?: string };

/** A view with fewer responses than this is left out of search engines. */
export const LEAST_RESPONSES = 5;

const DIVISION_NAME = new Map(DIVISIONS.map((d) => [d.key, d.name]));
const TYPES: Record<ResponseType, [title: string, description: string]> = {
	talk: ['Talks on research papers', 'Recorded talks, seminars and live readings about recent papers and proofs, each linked to the paper it discusses.'],
	workshop: ['Workshops on research papers', 'Workshops and conference sessions about recent papers and proofs, each linked to the paper it discusses.'],
	blog: ['Blog posts and science press on research papers', 'Blog posts, essays and press articles about recent papers and proofs, each linked to the paper it discusses.'],
	paper: ['Follow-up papers', 'Papers that answer, check, simplify or extend another paper, each linked to the paper it responds to.'],
	forum: ['Forum threads on research papers', 'Threads on MathOverflow and other forums about recent papers and proofs, each linked to the paper it discusses.'],
	post: ['Social media posts on research papers', 'Posts by researchers about recent papers and proofs, each linked to the paper it discusses.'],
};
// Priority claims have a page of their own, /responses/priority.
const STANCES: Record<string, [title: string, description: string]> = {
	disputed: ['Debated papers: refutations and questions', 'Responses that refute or question a paper, with the author, the date and an excerpt.'],
	confirms: ['Responses that confirm a paper', 'Independent checks and confirmations of recent papers and proofs, with the author, the date and an excerpt.'],
	simplifies: ['Responses that simplify a proof', 'Shorter or simpler arguments for recent results, with the author, the date and an excerpt.'],
	extends: ['Responses that extend a paper', 'Generalizations and next steps that build on recent papers, with the author, the date and an excerpt.'],
	reacts: ['Reactions to research papers', 'What researchers said about recent papers and proofs, with the author, the date and an excerpt.'],
};

/** The view with exactly this one filter, or undefined for none, several or an unknown one. */
export function responseView(filters: ResponseFilters): ResponseView | undefined {
	const given = Object.entries(filters).filter(([, value]) => value) as [keyof ResponseFilters, string][];
	if (given.length !== 1) return undefined;
	const [[key, value]] = given;
	const view = (id: string, [title, description]: [string, string]) => ({ path: `/responses?${new URLSearchParams({ [key]: id })}`, title, description });
	if (key === 'type') {
		const type = resolveResponseTypeQuery(value);
		return type ? view(type, TYPES[type]) : undefined;
	}
	if (key === 'stance') return Object.hasOwn(STANCES, value) ? view(value, STANCES[value]) : undefined;
	if (key === 'collection') {
		const collection = responseCollectionBySlug(value);
		return collection && view(collection.slug, [collection.title, collection.description]);
	}
	const cat = normalizeResponseCategory(value);
	const name = DIVISION_NAME.get(cat) ?? subjectLabel(cat);
	return cat ? view(cat, [`Responses to ${name} papers`, `Talks, blog posts, follow-up papers and forum threads about ${name} papers, with the author, the date and an excerpt.`]) : undefined;
}

/** Every view that search engines index, for the sitemap and the robots tag of each view. */
export function indexedResponseViews(entries: ResponseEntries): ResponseView[] {
	return viewsWithEnoughResponses(responsePage(entries, { limit: 1 }));
}

// Public metadata reuses the indexed view list for the lifetime of its response snapshot.
const indexedViewsBySnapshot = new WeakMap<ResponseEntries, ResponseView[]>();
export function cachedIndexedResponseViews(entries: ResponseEntries): ResponseView[] {
	let views = indexedViewsBySnapshot.get(entries);
	if (!views) {
		views = viewsWithEnoughResponses(cachedResponsePage(entries, { limit: 1 }));
		indexedViewsBySnapshot.set(entries, views);
	}
	return views.map((view) => ({ ...view }));
}

function viewsWithEnoughResponses({ counts, stanceCounts, collectionCounts, divisionCounts, subjectCounts }: ReturnType<typeof responsePage>): ResponseView[] {
	const from = (key: keyof ResponseFilters, numbers: Record<string, number>, values = Object.keys(numbers)) =>
		values.filter((value) => (numbers[value] ?? 0) >= LEAST_RESPONSES).sort().map((value) => responseView({ [key]: value }));
	return [
		...from('type', counts, Object.keys(TYPES)),
		...from('stance', stanceCounts, Object.keys(STANCES)),
		...from('collection', collectionCounts, RESPONSE_COLLECTIONS.map((c) => c.slug)),
		...from('cat', { ...subjectCounts, ...divisionCounts, other: 0 }),
	].filter((view) => view !== undefined);
}
