// Next.js Metadata builders (OpenGraph, Twitter cards, canonicals, Highwire Press & Dublin Core scholarly tags).
// Schema.org JSON-LD builders live in ./json-ld.ts and are re-exported here for callers.
import type { Metadata } from 'next';
import { DESCRIPTION } from '#lib/agent-discovery.ts';
import type { Item } from '#lib/api/schema.ts';
import { SECTIONS } from '#lib/posts/sections.ts';
import { idPath, NAME, recordPath, SITE, source } from '#lib/view.ts';
import {
	cleanSnippet, extractArxivId, isScholarlyRecord, recordDescription, type ForumTopicDetail,
} from './json-ld.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import { parseTimeSpan } from './query.ts';
import taxonomy from './taxonomy.json' with { type: 'json' };

export {
	authorDirectoryJsonLd, authorProfileJsonLd, breadcrumbJsonLd, cleanSnippet, collectionPageJsonLd, connectJsonLd,
	extractArxivId, forumIndexJsonLd, forumTopicJsonLd, missionsJsonLd, organizationProfileJsonLd,
	recordBreadcrumbsJsonLd, recordJsonLd, userProfileJsonLd,
	type ForumTopicDetail, type RecordJsonLdExtra,
} from './json-ld.ts';

type PrefixInfo = { name: string; home?: string; retired?: string };
const PREFIXES = prefixes.prefixes as Record<string, PrefixInfo>;
const DIVISIONS = new Map((taxonomy.divisions as { key: string; name: string }[]).map((d) => [d.key, d.name]));
const SUBJECT_NAMES = taxonomy.names as Record<string, string>;

const SCHOLARLY_INSTITUTION_SOURCES = new Set([
	'arxiv', 'openai-math', 'anthropic-science', 'cogentic', 'yang-mills-group', 'app', 'hexagon', 'aixiv-online', 'palomar', 'zenodo',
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
}): Metadata {
	const fullTitle = opts.absoluteTitle ? opts.title : `${opts.title} · ${NAME}`;
	return {
		title: opts.absoluteTitle ? { absolute: opts.title } : opts.title,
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
	'ai-generated': {
		title: 'AI-generated research papers',
		description: `Indexed papers and preprints whose upstream source explicitly declares AI authorship, with linked technical responses on ${NAME}.`,
	},
	'ai-acknowledged': {
		title: 'AI-acknowledged research papers',
		description: `Indexed papers and formalizations that disclose AI models or assistance in full-text acknowledgements or registry provenance on ${NAME}.`,
	},
	'ai-declared': {
		title: 'Papers with AI assistance declarations',
		description: `Indexed papers and formalizations that declare AI model or tool usage in full-text disclosures or deposit metadata on ${NAME}.`,
	},
	'no-ai-declared': {
		title: 'Papers explicitly declaring no AI use',
		description: `Indexed papers whose authors explicitly state in the manuscript that no generative AI or LLM tools were used, tracked on ${NAME}.`,
	},
	'no-ai-disclosure': {
		title: 'Checked papers with no AI disclosure found',
		description: `Indexed papers whose full text was inspected with no positive or negative AI disclosure statement found on ${NAME}.`,
	},
	'multi-model': {
		title: 'Multi-lab AI research papers',
		description: `Indexed papers and formalizations acknowledging models from two or more AI labs together on ${NAME}.`,
	},
	'agent-ready': {
		title: 'Agent-ready research repositories and papers',
		description: `Research papers and repositories shipping structured instructions for AI agents, indexed on ${NAME}.`,
	},
	discussed: {
		title: 'Discussed research papers with technical responses',
		description: `Papers, preprints, and formal proofs with linked post-publication technical responses, blog critiques, and expert reviews on ${NAME}.`,
	},
	disputed: {
		title: 'Debated research papers and preprints',
		description: `Indexed papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	challenged: {
		title: 'Debated research papers and preprints',
		description: `Indexed papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	debated: {
		title: 'Debated research papers and preprints',
		description: `Indexed papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	formalized: {
		title: 'Lean-formalized papers and proofs',
		description: `Papers and conjectures linked to Lean 4 formalizations and machine-checked proof repositories on ${NAME}.`,
	},
	verified: {
		title: 'Machine-verified proofs and research records',
		description: `Formalized results verified in Lean 4 on Prove2Me or Palomar, or passing automated source verification checks on ${NAME}.`,
	},
	prove2me: {
		title: 'Papers formally verified on Prove2Me',
		description: `Indexed research papers with machine-checked Lean 4 proofs linked from Prove2Me on ${NAME}.`,
	},
	problem: {
		title: 'Open and solved research problems',
		description: `Open and solved mathematics, quantum physics, and theoretical physics problems across ten catalogs on ${NAME}.`,
	},
	mission: {
		title: 'Active research missions',
		description: `Repositories and papers declaring open numerical reproduction, certification, or formalization missions on ${NAME}.`,
	},
	reproduced: {
		title: 'Reproduced papers with structured reports',
		description: `Indexed papers with structured numerical or formal reproduction reports on ${NAME}.`,
	},
	discrepancy: {
		title: 'Papers with reported numerical or formal discrepancies',
		description: `Indexed papers with reported numerical discrepancies or formalization gaps on ${NAME}.`,
	},
	disproved: {
		title: 'Papers with machine-checked Lean disproofs',
		description: `Indexed papers with machine-checked Lean 4 disproofs (counterexamples) via Prove2me on ${NAME}.`,
	},
};

function describeCleanFilter(q: string): { title: string; description: string; canonicalQ: string } | null {
	const srcMatch = q.match(/^source:([a-z0-9-]+)$/i);
	if (srcMatch) {
		const key = srcMatch[1].toLowerCase();
		const info = PREFIXES[key];
		if (info && !info.retired) {
			return {
				title: `${info.name} — Indexed research records`,
				description: `Browse indexed papers, formal proofs, and linked technical responses from ${info.name} on ${NAME}.`,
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
				description: `Indexed ${divName.toLowerCase()} papers, AI-assisted preprints, formal proofs, and technical responses on ${NAME}.`,
				canonicalQ: `cat:${raw.toLowerCase()}`,
			};
		}
		const subjName = SUBJECT_NAMES[raw];
		if (subjName) {
			return {
				title: `${subjName} (${raw}) papers`,
				description: `Indexed ${subjName} (${raw}) preprints, code, formal proofs, and post-publication responses on ${NAME}.`,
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
	return null;
}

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

	if (!q) {
		const title = `${NAME} — AI & human–AI paper discovery`;
		return {
			alternates: { canonical: '/', types: { 'application/atom+xml': atomHref } },
			openGraph: { type: 'website', siteName: NAME, title, description: DESCRIPTION, url: '/' },
			twitter: { card: 'summary_large_image', title, description: DESCRIPTION },
			robots: { index: !sort && !span && pageNum === 1, follow: true },
		};
	}

	const curated = describeCleanFilter(q);
	const canonicalPath = `/?${new URLSearchParams({ q: curated ? curated.canonicalQ : q })}`;
	return pageMetadata({
		title: curated ? curated.title : `${q.slice(0, 100)} — Research paper search`,
		description: curated ? curated.description : `Indexed AI, human–AI, and research papers matching ${q.slice(0, 180)}.`,
		path: canonicalPath,
		alternates: { 'application/atom+xml': atomHref },
		noIndex: !(curated && !sort && !span && pageNum === 1),
	});
}

export function recordMetadata(record: Item, id: string): Metadata {
	const path = recordPath(id);
	const authors = Array.isArray(record.authors) ? record.authors.map(String).filter(Boolean) : [];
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
		other.citation_title = String(record.title);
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
	other['DC.title'] = String(record.title);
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

	return {
		...pageMetadata({
			title: String(record.title),
			description: summary,
			path,
			type: scholarly ? 'article' : 'website',
			keywords,
			alternates: {
				'application/json': `/api/v1/records/${idPath(id)}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=${encodeURIComponent(id)}`,
			},
		}),
		openGraph: {
			type: scholarly ? 'article' : 'website',
			siteName: NAME,
			title: `${String(record.title)} · ${NAME}`,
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
	const snippet = cleanSnippet(t.question.body, 180);
	const status = t.accepted_id ? 'Answered' : `${t.answers.length} ${t.answers.length === 1 ? 'reply' : 'replies'}`;
	const description = snippet ? `${snippet} (${SECTIONS[t.section]} · ${status})` : `Research discussion in ${SECTIONS[t.section]} on ${NAME}: ${t.title}.`;
	const path = `/forum/${t.id}`;
	return {
		...pageMetadata({
			title: t.title,
			description,
			path,
			type: 'article',
			alternates: {
				'application/json': `/api/v1/forum/${t.id}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=forum/${t.id}`,
			},
		}),
		openGraph: {
			type: 'article',
			siteName: NAME,
			title: `${t.title} · ${NAME}`,
			description,
			url: path,
			publishedTime: t.at,
			modifiedTime: t.last_at,
		},
	};
}
