// Next.js Metadata builders (OpenGraph, Twitter cards, canonicals, Highwire Press & Dublin Core scholarly tags).
// Schema.org JSON-LD builders live in ./json-ld.ts and are re-exported here for callers.
import type { Metadata } from 'next';
import { DESCRIPTION, SITE_TITLE } from '#lib/agent-discovery.ts';
import type { Item } from '#lib/api/schema.ts';
import { pageImage } from '#lib/og-cards.ts';
import { SECTIONS } from '#lib/posts/sections.ts';
import { idPath, NAME, plainText, readableText, recordPath, SITE, source } from '#lib/view.ts';
import { aiUseInfo, resolveAiUseQuery } from './ai-uses.ts';
import { resolveCodeLanguageQuery, resolveCodeToolQuery } from './code-languages.ts';
import {
	extractArxivId, isScholarlyRecord, readableSnippet, recordDescription, type ForumTopicDetail,
} from './json-ld.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import { COLLECTION_NAMES, collectionName } from './problem-collections.ts';
import { parseTimeSpan } from './query.ts';
import { DEFAULT_HOME_QUERY, DEFAULT_HOME_SORT, DEFAULT_HOME_SPAN } from './home-sort.ts';
import taxonomy from './taxonomy.json' with { type: 'json' };

export {
	authorDirectoryJsonLd, authorProfileJsonLd, breadcrumbJsonLd, cleanSnippet, connectJsonLd,
	forumIndexJsonLd, forumTopicJsonLd, missionsJsonLd, organizationProfileJsonLd, reproductionsJsonLd,
	readableSnippet, recordBreadcrumbsJsonLd, recordJsonLd, userProfileJsonLd,
	type ForumTopicDetail,
} from './json-ld.ts';

type PrefixInfo = { name: string; home?: string; retired?: string };
const PREFIXES = prefixes.prefixes as Record<string, PrefixInfo>;
const DIVISIONS = new Map((taxonomy.divisions as { key: string; name: string }[]).map((d) => [d.key, d.name]));
const SUBJECT_NAMES = taxonomy.names as Record<string, string>;

const SCHOLARLY_INSTITUTION_SOURCES = new Set([
	'arxiv', 'iacr', 'openai-math', 'anthropic-science', 'anthropic-crypto-notes', 'cogentic', 'yang-mills-group', 'app', 'hexagon', 'aixiv-online', 'palomar', 'zenodo',
]);

/** Shared Metadata builder for standard public pages (consistent canonicals, OpenGraph, Twitter cards, robots). */
export function pageMetadata(opts: {
	title: string;
	absoluteTitle?: boolean;
	description: string;
	path: string;
	type?: 'website' | 'article' | 'profile';
	alternates?: Record<string, string>;
	noIndex?: boolean;
	noFollow?: boolean;
	keywords?: string[];
	/** The page has an opengraph-image.tsx beside it, which Next.js adds. */
	ownImage?: boolean;
	/** The picture of a page whose address alone does not say which it is. */
	image?: ReturnType<typeof pageImage>;
}): Metadata {
	const fullTitle = opts.absoluteTitle ? opts.title : `${opts.title} · ${NAME}`;
	// Next.js title.template uses String.replace('%s', title), which interprets $` / $& / $' / $$ as special patterns.
	const title = opts.absoluteTitle || opts.title.includes('$') ? { absolute: fullTitle } : opts.title;
	return {
		title,
		description: opts.description,
		...(opts.keywords?.length ? { keywords: opts.keywords } : {}),
		alternates: {
			canonical: opts.path,
			...(opts.alternates ? { types: opts.alternates } : {}),
		},
		openGraph: {
			type: opts.type ?? 'website',
			siteName: NAME,
			title: fullTitle,
			description: opts.description,
			url: opts.path,
			// Without a picture here the page has none: its openGraph replaces the layout's, picture included. X's card copies it.
			...(opts.ownImage ? {} : { images: [opts.image ?? pageImage(opts.path)] }),
		},
		twitter: {
			card: 'summary_large_image',
			title: fullTitle,
			description: opts.description,
		},
		robots: {
			index: !opts.noIndex,
			follow: !opts.noFollow,
		},
	};
}

const INDEXABLE_IS_FILTERS: Record<string, { title: string; description: string }> = {
	paper: {
		title: 'Research papers',
		description: `Human, AI-assisted and AI-generated papers, with the citations, checks and technical responses that followed them, on ${NAME}.`,
	},
	'ai-generated': {
		title: 'AI-generated research papers',
		description: `Papers and preprints whose source lists AI authorship, with linked technical responses on ${NAME}.`,
	},
	'ai-acknowledged': {
		title: 'Papers with AI declarations',
		description: `Papers and formalizations that declare AI use, on ${NAME}.`,
	},
	'ai-declared': {
		title: 'Papers with AI declarations',
		description: `Papers and formalizations that declare AI use, on ${NAME}.`,
	},
	'no-ai-declared': {
		title: 'Papers declaring no AI use',
		description: `Papers whose authors state that no AI was used, on ${NAME}.`,
	},
	'no-ai-disclosure': {
		title: 'Papers with no AI declaration found',
		description: `Papers whose full text was checked and no AI declaration was found, on ${NAME}.`,
	},
	'multi-model': {
		title: 'Works naming two or more AI providers',
		description: `Papers and formalizations that name two or more AI providers, on ${NAME}.`,
	},
	'agent-ready': {
		title: 'Agent-ready research repositories and papers',
		description: `Papers and repositories with instructions for AI agents on ${NAME}.`,
	},
	discussed: {
		title: 'Papers with technical responses',
		description: `Papers and formal proofs with linked technical responses, on ${NAME}.`,
	},
	disputed: {
		title: 'Debated research papers and preprints',
		description: `Papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	challenged: {
		title: 'Debated research papers and preprints',
		description: `Papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	debated: {
		title: 'Debated research papers and preprints',
		description: `Papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	'priority-disputed': {
		title: 'Papers with priority claims',
		description: `Indexed works where researchers have reported prior work, concurrent discovery, or scooping claims on ${NAME}.`,
	},
	priority: {
		title: 'Papers with priority claims',
		description: `Indexed works where researchers have reported prior work, concurrent discovery, or scooping claims on ${NAME}.`,
	},
	formalized: {
		title: 'Lean-formalized papers and proofs',
		description: `Papers and conjectures linked to Lean 4 formalizations and machine-checked proof repositories on ${NAME}.`,
	},
	experimental: {
		title: 'Experimentally realized theory proposals',
		description: `Theoretical proposals and quantum algorithms with linked experimental realizations on physical hardware on ${NAME}.`,
	},
	verified: {
		title: 'Machine-checked proofs and verified works',
		description: `Formalized results checked in Lean 4 on Prove2Me or Palomar, or verified by APP on ${NAME}.`,
	},
	prove2me: {
		title: 'Papers formally verified on Prove2Me',
		description: `Research papers with Lean 4 proofs linked from Prove2Me on ${NAME}.`,
	},
	problem: {
		title: 'Open and solved research problems',
		description: `Open and solved mathematics, quantum physics, and theoretical physics problems across problem catalogs on ${NAME}.`,
	},
	partial: {
		title: 'Partially solved research problems',
		description: `Open research problems with partial progress or special cases settled across indexed catalogs on ${NAME}.`,
	},
	'claimed-solved': {
		title: 'Problems with claimed solutions pending review',
		description: `Research problems with announced or claimed resolutions pending independent verification on ${NAME}.`,
	},
	checker: {
		title: 'Research problems with automated checkers',
		description: `Open research problems paired with computable checkers or verification scripts on ${NAME}.`,
	},
	prize: {
		title: 'Prize research problems',
		description: `Open research problems with listed prizes or bounties across indexed catalogs on ${NAME}.`,
	},
	mission: {
		title: 'Research missions',
		description: `Repositories and papers with open reproduction, certification, or formalization tasks on ${NAME}.`,
	},
	reproduced: {
		title: 'Reproduced papers',
		description: `Papers with numerical reproduction or formal verification reports on ${NAME}.`,
	},
	discrepancy: {
		title: 'Papers with reported numerical or formal discrepancies',
		description: `Papers with reported numerical discrepancies or formalization gaps on ${NAME}.`,
	},
	disproved: {
		title: 'Papers with Lean disproofs',
		description: `Papers with Lean 4 disproofs (counterexamples) via Prove2Me on ${NAME}.`,
	},
};

function describeCleanFilter(q: string): { title: string; description: string; canonicalQ: string } | null {
	const srcMatch = q.match(/^source:([a-z0-9-]+)$/i);
	if (srcMatch) {
		const key = srcMatch[1].toLowerCase();
		const info = PREFIXES[key];
		if (info && !info.retired) {
			return {
				title: `${info.name} · Works`,
				description: `Papers, formal proofs, and linked technical responses from ${info.name} on ${NAME}.`,
				canonicalQ: `source:${key}`,
			};
		}
	}
	const catMatch = q.match(/^cat:([A-Za-z0-9.-]+)$/i);
	if (catMatch) {
		const raw = catMatch[1];
		const divName = DIVISIONS.get(raw.toLowerCase());
		if (divName) {
			return {
				title: `${divName} research papers`,
				description: `${divName} papers, AI-assisted preprints, formal proofs, and technical responses on ${NAME}.`,
				canonicalQ: `cat:${raw.toLowerCase()}`,
			};
		}
		const subjName = SUBJECT_NAMES[raw];
		if (subjName) {
			return {
				title: `${subjName} (${raw}) papers`,
				description: `${subjName} (${raw}) preprints, code, formal proofs, and post-publication responses on ${NAME}.`,
				canonicalQ: `cat:${raw}`,
			};
		}
	}
	const isMatch = q.match(/^is:([a-z0-9-]+)$/i);
	if (isMatch) {
		const key = isMatch[1].toLowerCase();
		const info = INDEXABLE_IS_FILTERS[key];
		if (info) return { ...info, canonicalQ: `is:${key}` };
	}
	const useMatch = q.match(/^use:([a-z0-9_-]+)$/i);
	if (useMatch) {
		const id = resolveAiUseQuery(useMatch[1]);
		if (id) {
			const info = aiUseInfo(id)!;
			return {
				title: `Works using AI for ${info.label.toLowerCase()}`,
				description: `Research papers, formal proofs, and code whose AI declarations report ${info.label.toLowerCase()} on ${NAME}.`,
				canonicalQ: `use:${id}`,
			};
		}
	}
	const langMatch = q.match(/^(?:lang|language):([a-z0-9_+#.-]+)$/i);
	if (langMatch) {
		const resolved = resolveCodeLanguageQuery(langMatch[1]);
		if (resolved) {
			const label = resolved.meta.label;
			return {
				title: `${label} research works and code`,
				description: `Research papers, libraries, and formal proofs using ${label} on ${NAME}.`,
				canonicalQ: resolved.kind === 'language' ? `lang:${resolved.meta.id}` : `tool:${resolved.meta.id}`,
			};
		}
	}
	const toolMatch = q.match(/^(?:tool|framework):([a-z0-9_+#.-]+)$/i);
	if (toolMatch) {
		const tool = resolveCodeToolQuery(toolMatch[1]);
		if (tool) {
			return {
				title: `${tool.label} research works and code`,
				description: `Research papers, libraries, and experiments using ${tool.label} on ${NAME}.`,
				canonicalQ: `tool:${tool.id}`,
			};
		}
	}
	const colMatch = q.match(/^(?:is:problem\s+)?collection:([a-z0-9_-]+)$/i);
	if (colMatch) {
		const slug = colMatch[1].toLowerCase();
		if (slug in COLLECTION_NAMES) {
			const label = collectionName(slug);
			return {
				title: `${label} · Research problems`,
				description: `Open, partially solved, and solved problems from ${label} indexed on ${NAME}.`,
				canonicalQ: `collection:${slug}`,
			};
		}
	}
	return null;
}

/** The words on the link preview of the list that one known filter makes (app/og/list). */
export function filterCard(q: string): { q: string; title: string; line: string } | null {
	const filter = describeCleanFilter(q);
	return filter && { q: filter.canonicalQ, title: filter.title.replace(/ · (?:Works|Research problems)$/, ''), line: filter.description.replace(`, on ${NAME}`, '').replace(` indexed on ${NAME}`, '').replace(` on ${NAME}`, '') };
}

/** Proves to Google Search Console that the site is ours. It is public, and Google checks that it stays on the homepage. */
const GOOGLE_SITE_VERIFICATION = '4lSVem8uvjv6YXu4vnTNAosaCAKgll31-C9nk-OikOU';

/** Metadata for / — deduplicates feed=global, default sorts, time spans, and pagination while indexing curated filters. */
export function homeMetadata(params: { q?: string; sort?: string; span?: string; page?: string; feed?: string }): Metadata {
	if (params.feed === 'mine') {
		return { title: 'My feed', alternates: { canonical: '/' }, robots: { index: false, follow: false } };
	}

	const q = (params.q ?? '').trim();
	const defaultSort = q ? 'relevance' : 'cited';
	const sort = params.sort && params.sort !== defaultSort ? params.sort : '';
	const span = parseTimeSpan(params.span);
	const pageNum = Math.max(1, Number.parseInt(params.page ?? '1', 10) || 1);
	const atomHref = `/log.atom${q ? `?q=${encodeURIComponent(q)}` : ''}`;

	if (!q || (q.toLowerCase() === DEFAULT_HOME_QUERY && (!params.sort || params.sort === DEFAULT_HOME_SORT) && span === DEFAULT_HOME_SPAN)) {
		const isExplicitDefault = Boolean(q);
		return {
			alternates: { canonical: '/', types: { 'application/atom+xml': atomHref } },
			openGraph: { type: 'website', siteName: NAME, title: SITE_TITLE, description: DESCRIPTION, url: '/' },
			twitter: { card: 'summary_large_image', title: SITE_TITLE, description: DESCRIPTION },
			robots: { index: !isExplicitDefault && !sort && !span && pageNum === 1, follow: true },
			verification: { google: GOOGLE_SITE_VERIFICATION },
		};
	}

	const curated = describeCleanFilter(q);
	const canonicalPath = `/?${new URLSearchParams({ q: curated ? curated.canonicalQ : q })}`;
	return pageMetadata({
		title: curated ? curated.title : `${q.slice(0, 100)} · Search`,
		description: curated ? curated.description : `AI, human–AI, and research papers matching ${q.slice(0, 180)}.`,
		path: canonicalPath,
		...(curated && curated.canonicalQ !== 'is:paper' ? { image: { ...pageImage('/'), url: `/og/list/${encodeURIComponent(curated.canonicalQ)}`, alt: curated.description } } : {}),
		alternates: { 'application/atom+xml': atomHref },
		noIndex: !(curated && !sort && !span && pageNum === 1),
	});
}

export function recordMetadata(record: Item, id: string, opts?: { canonicalId?: string }): Metadata {
	const path = recordPath(id);
	const canonicalPath = opts?.canonicalId && opts.canonicalId !== id ? recordPath(opts.canonicalId) : path;
	const title = plainText(record.title) || String(record.title);
	const authors = Array.isArray(record.authors) ? record.authors.map(String).filter(Boolean) : [];
	// Citation managers read the title as published; a browser tab, a search result and a link preview cannot typeset TeX.
	const heading = readableText(record.title) || title;
	const summary = recordDescription(record);
	const scholarly = isScholarlyRecord(record);
	const srcName = source(record.source).name;
	const arxivId = extractArxivId(record, id);
	const keywords = [...new Set([
		...(Array.isArray(record.tags) ? record.tags.map(String) : []),
		...(record.subject ? [String(record.subject)] : []),
		...(record.origin === 'ai-generated' ? ['AI-generated research'] : []),
	].filter(Boolean))];

	const other: Record<string, string | string[]> = {};
	if (scholarly) {
		other.citation_title = title;
		other.citation_author = authors;
		other.citation_abstract_html_url = `${SITE}${path}`;
		other.citation_public_url = `${SITE}${path}`;
		other.citation_language = 'en';
		if (record.published) {
			other.citation_publication_date = String(record.published).replaceAll('-', '/');
			other.citation_date = String(record.published);
		}
		if (record.pdf) other.citation_pdf_url = String(record.pdf);
		if (record.doi) other.citation_doi = String(record.doi);
		if (arxivId) other.citation_arxiv_id = arxivId;
		if (record.journal_ref) other.citation_journal_title = String(record.journal_ref);
		else if (SCHOLARLY_INSTITUTION_SOURCES.has(String(record.source))) other.citation_technical_report_institution = srcName;
		if (keywords.length) other.citation_keywords = keywords.join('; ');
	}
	// Dublin Core metadata for scholarly harvesters (Zotero, BASE, CORE, OpenAIRE).
	other['DC.title'] = title;
	if (authors.length) other['DC.creator'] = authors;
	if (record.published) other['DC.date'] = String(record.published);
	other['DC.identifier'] = [
		`${SITE}${path}`,
		...(record.doi ? [`doi:${record.doi}`] : []),
		...(arxivId ? [`arXiv:${arxivId}`] : []),
	];
	other['DC.source'] = srcName;
	if (keywords.length) other['DC.subject'] = keywords.join('; ');
	other['DC.description'] = summary;
	other['DC.language'] = 'en';

	const baseMeta = pageMetadata({
		title: heading,
		description: summary,
		path,
		type: scholarly ? 'article' : 'website',
		ownImage: true,
		keywords,
		alternates: {
			'application/json': `/api/v1/records/${idPath(id)}`,
			'text/plain': `${path}.txt`,
			'application/atom+xml': `/log.atom?path=${encodeURIComponent(id)}`,
		},
	});
	return {
		...baseMeta,
		alternates: {
			...baseMeta.alternates,
			canonical: canonicalPath,
		},
		openGraph: {
			type: scholarly ? 'article' : 'website',
			siteName: NAME,
			title: `${heading} · ${NAME}`,
			description: summary,
			url: path,
			...(authors.length ? { authors } : {}),
			...(record.published ? { publishedTime: String(record.published) } : {}),
		},
		other,
	};
}

/** Metadata for a public forum topic (/forum/[id]). */
export function forumTopicMetadata(t: ForumTopicDetail): Metadata {
	const title = readableText(t.title) || t.title;
	const snippet = readableSnippet(t.question.body, 180);
	const status = t.accepted_id ? 'Answered' : `${t.answers.length} ${t.answers.length === 1 ? 'reply' : 'replies'}`;
	const description = snippet ? `${snippet} (${SECTIONS[t.section]} · ${status})` : `Research discussion in ${SECTIONS[t.section]} on ${NAME}: ${title}.`;
	const path = `/forum/${t.id}`;
	return {
		...pageMetadata({
			title,
			description,
			path,
			type: 'article',
			ownImage: true,
			alternates: {
				'application/json': `/api/v1/forum/${t.id}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=forum/${t.id}`,
			},
		}),
		openGraph: {
			type: 'article',
			siteName: NAME,
			title: `${title} · ${NAME}`,
			description,
			url: path,
			publishedTime: t.at,
			modifiedTime: t.last_at,
		},
	};
}
