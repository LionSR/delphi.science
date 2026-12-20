import type { Metadata } from 'next';
import { arxivAuthorUrl, isOrcid, orcidUrl } from '#lib/accounts/arxiv-author.ts';
import type { PublicName, PublicProfile } from '#lib/accounts/people.ts';
import { DESCRIPTION, DISCOVERY_KEYWORDS, type JsonLd } from '#lib/agent-discovery.ts';
import type { Item } from '#lib/api/schema.ts';
import { P2P_REPO, REPO } from '#lib/contact.ts';
import type { Post } from '#lib/posts/comments.ts';
import type { Topic } from '#lib/posts/forum.ts';
import { SECTIONS, SECTION_ABOUT, type Section } from '#lib/posts/sections.ts';
import { identifierUrl, idPath, NAME, reception, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { authorPath, type AuthorProfile, type AuthorSummary, type OrganizationProfile, type RecordAuthorLink } from './authors.ts';
import type { MissionsPayload } from './discovery.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import taxonomy from './taxonomy.json' with { type: 'json' };

type PrefixInfo = { name: string; home?: string; retired?: string };
const PREFIXES = prefixes.prefixes as Record<string, PrefixInfo>;
const DIVISIONS = new Map((taxonomy.divisions as { key: string; name: string }[]).map((d) => [d.key, d.name]));
const SUBJECT_NAMES = taxonomy.names as Record<string, string>;

const SCHOLARLY_SOURCES_INSTITUTION = new Set([
	'arxiv', 'openai-math', 'anthropic-science', 'cogentic', 'yang-mills-group', 'app', 'hexagon', 'palomar', 'zenodo',
]);

/** Collapses markdown formatting and newlines into a clean single-line snippet for meta descriptions & JSON-LD. */
export function cleanSnippet(text: unknown, max = 200): string {
	const raw = String(text ?? '')
		.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
		.replace(/[`*_#>-]+/g, ' ')
		.replace(/\s+/g, ' ')
		.trim();
	return raw ? truncate(raw, max) : '';
}

export function extractArxivId(record: Item, id: string): string | undefined {
	if (record.source === 'arxiv' && id.startsWith('arxiv/')) return id.slice('arxiv/'.length);
	const urls = [record.url, record.pdf].filter((u): u is string => typeof u === 'string');
	for (const u of urls) {
		const m = u.match(/arxiv\.org\/(?:abs|pdf)\/([a-z-]+(?:\.[A-Z]{2})?\/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/i);
		if (m) return m[1];
	}
	return undefined;
}

const scholarly = (record: Item) => record.source !== 'github' && record.category !== 'library';

function recordDescription(record: Item): string | undefined {
	const stands = reception(record)?.text;
	if (stands) return cleanSnippet(stands, 220);
	const body = cleanSnippet(record.problem?.statement ?? record.summary ?? '', 200);
	const prefix = record.withdrawn ? '[Withdrawn] '
		: record.disputed ? '[Disputed] '
			: record.problem?.status === 'solved' ? '[Solved problem] '
				: record.problem?.status === 'open' ? '[Open problem] '
					: '';
	if (body) return truncate(`${prefix}${body}`, 220);
	const src = source(record.source).name;
	return prefix ? `${prefix}${src} record indexed on ${NAME}.` : `${src} record indexed on ${NAME}.`;
}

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

/** BreadcrumbList JSON-LD matching on-page navigation trails. */
export function breadcrumbJsonLd(items: { name: string; path?: string }[]): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'BreadcrumbList',
		itemListElement: items.map((item, index) => ({
			'@type': 'ListItem',
			position: index + 1,
			name: item.name,
			...(item.path !== undefined ? { item: `${SITE}${item.path}` } : {}),
		})),
	};
}

const INDEXABLE_IS_FILTERS: Record<string, { title: string; description: string }> = {
	'ai-generated': {
		title: 'AI-generated research papers',
		description: `Indexed papers and preprints whose upstream source explicitly declares AI authorship, with linked technical responses on ${NAME}.`,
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
		title: 'Disputed research papers and preprints',
		description: `Indexed papers with linked refutations, counterexamples, or open technical questions on ${NAME}.`,
	},
	formalized: {
		title: 'Lean-formalized papers and proofs',
		description: `Papers and conjectures linked to Lean 4 formalizations and machine-checked proof repositories on ${NAME}.`,
	},
	verified: {
		title: 'Machine-verified proofs and research records',
		description: `Formalized results verified in Lean or passing automated source verification checks on ${NAME}.`,
	},
	problem: {
		title: 'Open and solved research problems',
		description: `Curated mathematics, quantum physics, and theoretical physics open problems across ten catalogs on ${NAME}.`,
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
		title: 'Papers with reported numerical discrepancies and errata',
		description: `Indexed papers with documented numerical discrepancies or errata in ${NAME}’s open reproduction ledger.`,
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
	const isMatch = q.match(/^is:([a-z-]+)$/i);
	if (isMatch) {
		const key = isMatch[1].toLowerCase();
		const info = INDEXABLE_IS_FILTERS[key];
		if (info) return { ...info, canonicalQ: `is:${key}` };
	}
	return null;
}

/** Metadata for / — prevents crawl-budget bloat on arbitrary search queries, sort permutations, and feed=global duplicates. */
export function homeMetadata(params: { q?: string; sort?: string; page?: string; feed?: string }): Metadata {
	if (params.feed === 'mine') {
		return {
			title: 'My feed',
			alternates: { canonical: '/' },
			robots: { index: false, follow: false },
		};
	}

	const q = (params.q ?? '').trim();
	const defaultSort = q ? 'relevance' : 'cited';
	const sort = params.sort && params.sort !== defaultSort ? params.sort : '';
	const pageNum = Math.max(1, Number.parseInt(params.page ?? '1', 10) || 1);
	const atomHref = `/log.atom${q ? `?q=${encodeURIComponent(q)}` : ''}`;

	if (!q) {
		const isDefaultView = !sort && pageNum === 1;
		return {
			alternates: {
				canonical: '/',
				types: { 'application/atom+xml': atomHref },
			},
			openGraph: {
				type: 'website',
				siteName: NAME,
				title: `${NAME} — AI & human–AI paper discovery`,
				description: DESCRIPTION,
				url: '/',
			},
			twitter: {
				card: 'summary_large_image',
				title: `${NAME} — AI & human–AI paper discovery`,
				description: DESCRIPTION,
			},
			robots: { index: isDefaultView, follow: true },
		};
	}

	const curated = describeCleanFilter(q);
	const isCleanIndexable = Boolean(curated) && !sort && pageNum === 1;
	const canonicalQuery = new URLSearchParams({ q: curated ? curated.canonicalQ : q });
	const canonicalPath = `/?${canonicalQuery}`;
	const title = curated ? curated.title : `${q.slice(0, 100)} — Research paper search`;
	const description = curated ? curated.description : `Indexed AI, human–AI, and research papers matching ${q.slice(0, 180)}.`;

	return {
		title,
		description,
		alternates: {
			canonical: canonicalPath,
			types: { 'application/atom+xml': atomHref },
		},
		openGraph: {
			type: 'website',
			siteName: NAME,
			title: `${title} · ${NAME}`,
			description,
			url: canonicalPath,
		},
		twitter: {
			card: 'summary_large_image',
			title: `${title} · ${NAME}`,
			description,
		},
		robots: { index: isCleanIndexable, follow: true },
	};
}

export function recordMetadata(record: Item, id: string): Metadata {
	const path = recordPath(id);
	const authors = Array.isArray(record.authors) ? record.authors.map(String).filter(Boolean) : [];
	const summary = recordDescription(record);
	const isScholarly = scholarly(record);
	const srcName = source(record.source).name;
	const arxivId = extractArxivId(record, id);
	const keywords = [
		...(Array.isArray(record.tags) ? record.tags.map(String) : []),
		...(record.subject ? [String(record.subject)] : []),
		...(record.origin === 'ai-generated' ? ['AI-generated research'] : []),
	].filter(Boolean);

	const other: Record<string, string | string[]> = {};
	if (isScholarly) {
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
		else if (SCHOLARLY_SOURCES_INSTITUTION.has(String(record.source))) other.citation_technical_report_institution = srcName;
		if (keywords.length) other.citation_keywords = [...new Set(keywords)].join('; ');
	}
	// Dublin Core metadata (read by Zotero, BASE, CORE, OpenAIRE, and scholarly harvesters).
	other['DC.title'] = String(record.title);
	if (authors.length) other['DC.creator'] = authors;
	if (record.published) other['DC.date'] = String(record.published);
	other['DC.identifier'] = [
		`${SITE}${path}`,
		...(record.doi ? [`doi:${record.doi}`] : []),
		...(arxivId ? [`arXiv:${arxivId}`] : []),
	];
	other['DC.source'] = srcName;
	if (keywords.length) other['DC.subject'] = [...new Set(keywords)].join('; ');
	if (summary) other['DC.description'] = summary;
	other['DC.language'] = 'en';

	return {
		title: String(record.title),
		description: summary,
		...(keywords.length ? { keywords: [...new Set(keywords)] } : {}),
		alternates: {
			canonical: path,
			types: {
				'application/json': `/api/v1/records/${idPath(id)}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=${encodeURIComponent(id)}`,
			},
		},
		openGraph: {
			type: isScholarly ? 'article' : 'website',
			siteName: NAME,
			title: `${String(record.title)} · ${NAME}`,
			description: summary,
			url: path,
			...(authors.length ? { authors } : {}),
			...(record.published ? { publishedTime: String(record.published) } : {}),
		},
		twitter: {
			card: 'summary_large_image',
			title: `${String(record.title)} · ${NAME}`,
			description: summary,
		},
		robots: { index: true, follow: true },
		other,
	};
}

export type RecordJsonLdExtra = {
	thread?: Post[];
	asked?: { id: number; title: string; open: boolean }[];
};

export function recordJsonLd(record: Item, id: string, authorLinks: RecordAuthorLink[] = [], extra: RecordJsonLdExtra = {}) {
	const path = recordPath(id);
	const summary = recordDescription(record);
	const abstract = cleanSnippet(record.problem?.statement ?? record.summary ?? '', 2000) || summary;
	const authors = authorLinks.length
		? authorLinks.map((author) => ({
			'@type': author.kind === 'organization' ? 'Organization' : 'Person',
			name: author.name,
			...((author.kind === 'organization' || author.kind === 'software-agent') && author.key
				? { url: `${SITE}${authorPath(author.key)}` }
				: {}),
		}))
		: (Array.isArray(record.authors) ? record.authors.map((name) => ({ '@type': 'Person', name: String(name) })) : []);
	const keywords = new Set((Array.isArray(record.tags) ? record.tags : []).map(String));
	if (record.origin === 'ai-generated') keywords.add('AI-generated research');
	if (record.authorship) keywords.add(`Source-declared authorship: ${record.authorship}`);
	if (record.agent_ready) keywords.add('agent-ready research');
	if (record.subject) keywords.add(String(record.subject));

	const additionalProperty = [
		record.origin ? { name: 'Source-declared origin', value: record.origin } : null,
		record.authorship ? { name: 'Source-declared authorship', value: record.authorship } : null,
		record.human_understanding ? { name: 'Source-declared human understanding', value: record.human_understanding } : null,
		record.agent_ready ? { name: 'Agent-ready', value: true } : null,
		record.formalized ? { name: 'Lean-formalized', value: true } : null,
		record.verified ? { name: 'Machine-verified', value: true } : null,
		record.disputed ? { name: 'Disputed by technical response', value: true } : null,
		record.withdrawn ? { name: 'Withdrawn at source', value: true } : null,
		Number(record.citations ?? 0) > 0 ? { name: 'Independent citations in Delphi', value: Number(record.citations) } : null,
	].filter(Boolean).map((property) => ({ '@type': 'PropertyValue', ...property! }));

	const status = record.withdrawn ? 'Withdrawn'
		: record.problem?.status === 'solved' ? 'Solved'
			: record.problem?.status === 'open' ? 'Open'
				: record.disputed ? 'Disputed'
					: record.verified ? 'Verified'
						: undefined;

	const srcInfo = PREFIXES[String(record.source)];
	const publisher = srcInfo ? {
		'@type': 'Organization',
		name: srcInfo.name,
		...(srcInfo.home ? { url: srcInfo.home } : {}),
	} : undefined;

	const arxivId = extractArxivId(record, id);
	const identifier = [
		{ '@type': 'PropertyValue', propertyID: 'Delphi record ID', value: id },
		...(record.doi ? [{ '@type': 'PropertyValue', propertyID: 'DOI', value: record.doi }] : []),
		...(arxivId ? [{ '@type': 'PropertyValue', propertyID: 'arXiv', value: arxivId }] : []),
	];

	const externalLinks = Array.isArray(record.discussion) ? record.discussion as Record<string, unknown>[] : [];
	const commentItems: JsonLd[] = [
		...externalLinks.slice(0, 10).map((d) => ({
			'@type': 'Comment',
			...(d.title ? { name: String(d.title) } : {}),
			...(d.text ? { text: cleanSnippet(d.text, 500) } : d.stance ? { text: `Technical response (${d.stance})` } : {}),
			...(d.url ? { url: String(d.url) } : {}),
			...(d.date ? { datePublished: String(d.date) } : {}),
			...(d.author || d.handle ? { author: { '@type': 'Person', name: String(d.author || `@${d.handle}`) } } : {}),
		})),
		...(extra.thread ?? []).filter((p) => p.review).slice(0, 5).map((p) => ({
			'@type': 'Comment',
			url: `${SITE}${path}#p${p.id}`,
			text: cleanSnippet(p.body, 500),
			dateCreated: p.at,
			author: { '@type': 'Person', name: p.agent ? `${p.agent} (@${p.voter})` : `@${p.voter}` },
		})),
	];

	const totalComments = Number(record.comments ?? 0) + Number(record.reviews ?? 0);
	const totalResponses = externalLinks.length || Number(record.discussed ?? 0);
	const interactionStatistic: JsonLd[] = [];
	if (totalComments + totalResponses > 0) {
		interactionStatistic.push({
			'@type': 'InteractionCounter',
			interactionType: 'https://schema.org/CommentAction',
			userInteractionCount: totalComments + totalResponses,
		});
	}
	if (Number(record.score ?? 0) > 0) {
		interactionStatistic.push({
			'@type': 'InteractionCounter',
			interactionType: 'https://schema.org/LikeAction',
			userInteractionCount: Number(record.score),
		});
	}

	const sameAs = record.doi
		? [...new Set([String(record.url), identifierUrl(String(record.doi))])]
		: record.url;

	const asked = extra.asked ?? [];

	return {
		'@context': 'https://schema.org',
		'@type': scholarly(record) ? 'ScholarlyArticle' : 'SoftwareSourceCode',
		'@id': `${SITE}${path}#work`,
		identifier,
		name: record.title,
		headline: record.title,
		description: summary,
		...(scholarly(record) ? { abstract } : { codeRepository: record.repo ?? record.url }),
		url: `${SITE}${path}`,
		mainEntityOfPage: `${SITE}${path}`,
		sameAs,
		inLanguage: 'en',
		isPartOf: { '@id': `${SITE}/#catalog` },
		...(publisher ? { publisher } : {}),
		...(record.published ? { datePublished: record.published } : {}),
		...(record.subject ? { about: record.subject } : {}),
		...(status ? { creativeWorkStatus: status } : {}),
		keywords: [...keywords],
		author: authors,
		isAccessibleForFree: true,
		...(record.pdf ? { encoding: { '@type': 'MediaObject', contentUrl: record.pdf, encodingFormat: 'application/pdf' } } : {}),
		...(additionalProperty.length ? { additionalProperty } : {}),
		...(totalComments ? { commentCount: totalComments } : {}),
		...(commentItems.length ? { comment: commentItems } : {}),
		...(interactionStatistic.length ? { interactionStatistic } : {}),
		...(asked.length ? {
			discussionUrl: `${SITE}/forum/${asked[0].id}`,
			subjectOf: asked.slice(0, 5).map((t) => ({
				'@type': 'DiscussionForumPosting',
				headline: t.title,
				url: `${SITE}/forum/${t.id}`,
			})),
		} : {}),
	};
}

export function recordBreadcrumbsJsonLd(record: Item, id: string): JsonLd {
	const tag = source(record.source);
	return breadcrumbJsonLd([
		{ name: 'Home', path: '/' },
		{ name: tag.name, path: tag.href },
		{ name: String(record.title), path: recordPath(id) },
	]);
}

export type ForumTopicDetail = Omit<Topic, 'answers'> & {
	question: Post;
	answers: (Post & { accepted?: boolean })[];
};

/** Metadata for a public forum topic (/forum/[id]). */
export function forumTopicMetadata(t: ForumTopicDetail): Metadata {
	const snippet = cleanSnippet(t.question.body, 180);
	const status = t.accepted_id ? 'Answered' : `${t.answers.length} ${t.answers.length === 1 ? 'reply' : 'replies'}`;
	const description = snippet ? `${snippet} (${SECTIONS[t.section]} · ${status})` : `Research discussion in ${SECTIONS[t.section]} on ${NAME}: ${t.title}.`;
	const path = `/forum/${t.id}`;
	return {
		title: t.title,
		description,
		alternates: {
			canonical: path,
			types: {
				'application/json': `/api/v1/forum/${t.id}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=forum/${t.id}`,
			},
		},
		openGraph: {
			type: 'article',
			siteName: NAME,
			title: `${t.title} · ${NAME}`,
			description,
			url: path,
			publishedTime: t.at,
			modifiedTime: t.last_at,
		},
		twitter: {
			card: 'summary_large_image',
			title: `${t.title} · ${NAME}`,
			description,
		},
		robots: { index: true, follow: true },
	};
}

function forumAuthorJsonLd(voter: string, agent: string, names: Map<string, PublicName>): JsonLd {
	const publicName = names.get(voter)?.name;
	const label = publicName ? `${publicName} (@${voter})` : `@${voter}`;
	return {
		'@type': 'Person',
		name: agent ? `${agent} (${label})` : label,
		url: `${SITE}/u/${encodeURIComponent(voter)}`,
	};
}

/** Google Rich Results QAPage structured data for a public forum thread (/forum/[id]). */
export function forumTopicJsonLd(
	t: ForumTopicDetail,
	names: Map<string, PublicName>,
): JsonLd {
	const path = `/forum/${t.id}`;
	const mapAnswer = (a: Post): JsonLd => ({
		'@type': 'Answer',
		text: cleanSnippet(a.body, 4000) || a.body,
		dateCreated: a.at,
		upvoteCount: a.score,
		url: `${SITE}${path}#p${a.id}`,
		author: forumAuthorJsonLd(a.voter, a.agent, names),
	});
	const accepted = t.answers.find((a) => a.accepted || a.id === t.accepted_id);
	const suggested = t.answers.filter((a) => a !== accepted).slice(0, 10);

	return {
		'@context': 'https://schema.org',
		'@type': 'QAPage',
		'@id': `${SITE}${path}#qa`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'Question',
			name: t.title,
			text: cleanSnippet(t.question.body, 4000) || t.question.body,
			dateCreated: t.at,
			dateModified: t.last_at,
			upvoteCount: t.score,
			answerCount: t.answers.length,
			author: forumAuthorJsonLd(t.question.voter, t.question.agent, names),
			...(accepted ? { acceptedAnswer: mapAnswer(accepted) } : {}),
			...(suggested.length ? { suggestedAnswer: suggested.map(mapAnswer) } : {}),
		},
	};
}

export function forumIndexJsonLd(questions: Topic[], section?: Section): JsonLd {
	const path = section ? `/forum?section=${section}` : '/forum';
	return {
		'@context': 'https://schema.org',
		'@type': 'CollectionPage',
		name: section ? `${SECTIONS[section]} — Forum · ${NAME}` : `Forum · ${NAME}`,
		description: section ? SECTION_ABOUT[section] : `Research questions, formal proof discussions, reproduction reports, and agent notes on ${NAME}.`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'ItemList',
			numberOfItems: questions.length,
			itemListElement: questions.map((t, index) => ({
				'@type': 'ListItem',
				position: index + 1,
				url: `${SITE}/forum/${t.id}`,
				name: t.title,
			})),
		},
	};
}

/** Google Rich Results ProfilePage structured data for a cited researcher (/authors/[name]). */
export function authorProfileJsonLd(person: AuthorProfile): JsonLd {
	const path = authorPath(person.key);
	return {
		'@context': 'https://schema.org',
		'@type': 'ProfilePage',
		'@id': `${SITE}${path}#profile`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'Person',
			'@id': `${SITE}${path}#person`,
			name: person.name,
			url: `${SITE}${path}`,
			interactionStatistic: [
				{ '@type': 'InteractionCounter', interactionType: 'https://schema.org/CiteAction', name: 'AI research citations', userInteractionCount: person.citations },
				{ '@type': 'InteractionCounter', interactionType: 'https://schema.org/WriteAction', name: 'Cited works', userInteractionCount: person.workCount },
			],
			...(person.coauthors.length ? {
				knows: person.coauthors.slice(0, 10).map((c) => ({
					'@type': 'Person',
					name: c.name,
					url: `${SITE}${authorPath(c.key)}`,
				})),
			} : {}),
		},
	};
}

/** ProfilePage structured data for a research organization or software agent (/authors/[name]). */
export function organizationProfileJsonLd(profile: OrganizationProfile): JsonLd {
	const path = authorPath(profile.key);
	return {
		'@context': 'https://schema.org',
		'@type': 'ProfilePage',
		'@id': `${SITE}${path}#profile`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': profile.kind === 'software-agent' ? 'SoftwareApplication' : 'Organization',
			'@id': `${SITE}${path}#entity`,
			name: profile.name,
			url: `${SITE}${path}`,
			...(profile.kind === 'software-agent' ? { applicationCategory: 'Research AI Agent' } : {}),
			interactionStatistic: [
				{ '@type': 'InteractionCounter', interactionType: 'https://schema.org/WriteAction', name: 'Indexed works', userInteractionCount: profile.workCount },
				{ '@type': 'InteractionCounter', interactionType: 'https://schema.org/CiteAction', name: 'Independent citations', userInteractionCount: profile.citations },
			],
		},
	};
}

export function authorDirectoryJsonLd(profiles: AuthorSummary[]): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'CollectionPage',
		name: `Authors cited by AI research · ${NAME}`,
		description: `People and organizations cited by indexed AI research on ${NAME}.`,
		url: `${SITE}/authors`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'ItemList',
			numberOfItems: profiles.length,
			itemListElement: profiles.map((p, index) => ({
				'@type': 'ListItem',
				position: index + 1,
				url: `${SITE}${authorPath(p.key)}`,
				name: p.name,
			})),
		},
	};
}

export function missionsJsonLd(data: MissionsPayload): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'CollectionPage',
		'@id': `${SITE}/missions#collection`,
		name: `Missions & reproductions · ${NAME}`,
		description: `Open numerical reproduction queues, computer-certified proof challenges, and cross-literature discrepancy ledger on ${NAME}.`,
		url: `${SITE}/missions`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'ItemList',
			numberOfItems: data.missions.length,
			itemListElement: data.missions.map((m, index) => ({
				'@type': 'ListItem',
				position: index + 1,
				url: `${SITE}${recordPath(m.id)}`,
				name: m.mission.title || m.title,
			})),
		},
		hasPart: {
			'@type': 'Dataset',
			name: `${NAME} Reproduction & Discrepancy Ledger`,
			description: `${data.counts.reproductions} structured reproduction reports including ${data.counts.discrepancies} reported numerical discrepancies and errata.`,
			url: `${SITE}/missions#ledger`,
			isAccessibleForFree: true,
			distribution: [
				{ '@type': 'DataDownload', encodingFormat: 'application/json', contentUrl: `${SITE}/api/v1/missions` },
				{ '@type': 'DataDownload', encodingFormat: 'text/plain', contentUrl: `${SITE}/missions.txt` },
			],
		},
	};
}

export function userProfileJsonLd(login: string, who?: Partial<PublicProfile>): JsonLd {
	const path = `/u/${encodeURIComponent(login)}`;
	const sameAs = [`https://github.com/${encodeURIComponent(login)}`];
	if (who?.url && /^https?:\/\//i.test(who.url)) sameAs.push(who.url);
	if (who?.arxiv_id) {
		sameAs.push(arxivAuthorUrl(who.arxiv_id));
		if (isOrcid(who.arxiv_id)) sameAs.push(orcidUrl(who.arxiv_id));
	}
	return {
		'@context': 'https://schema.org',
		'@type': 'ProfilePage',
		'@id': `${SITE}${path}#profile`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'Person',
			name: who?.name || `@${login}`,
			alternateName: `@${login}`,
			url: `${SITE}${path}`,
			...(who?.affiliation ? { affiliation: { '@type': 'Organization', name: who.affiliation } } : {}),
			...(who?.bio ? { description: cleanSnippet(who.bio, 300) } : {}),
			sameAs: [...new Set(sameAs)],
		},
	};
}

export function connectJsonLd(): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'WebAPI',
		'@id': `${SITE}/connect#api`,
		name: `${NAME} API & MCP Server`,
		description: `Public read access and OAuth/Bearer-authenticated write access to ${NAME} via Streamable HTTP MCP, REST API, CLI (delphi-science), and Atom feeds.`,
		url: `${SITE}/connect`,
		documentation: `${SITE}/llms-full.txt`,
		termsOfService: `${SITE}/terms`,
		provider: { '@id': `${SITE}/#organization` },
		sameAs: [REPO, P2P_REPO],
		keywords: DISCOVERY_KEYWORDS,
	};
}
