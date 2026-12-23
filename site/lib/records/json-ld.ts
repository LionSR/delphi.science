// Schema.org JSON-LD builders shared across pages (records, Q&A forum, authors, missions, profiles, API).
import { arxivAuthorUrl, isOrcid, orcidUrl } from '#lib/accounts/arxiv-author.ts';
import type { PublicName, PublicProfile } from '#lib/accounts/people.ts';
import { DISCOVERY_KEYWORDS, type JsonLd } from '#lib/agent-discovery.ts';
import type { Item } from '#lib/api/schema.ts';
import { P2P_REPO, REPO } from '#lib/contact.ts';
import type { Post } from '#lib/posts/comments.ts';
import type { Topic } from '#lib/posts/forum.ts';
import { SECTIONS, SECTION_ABOUT, type Section } from '#lib/posts/sections.ts';
import { identifierUrl, NAME, plainText, readableText, reception, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { authorPath, type AuthorKind, type AuthorProfile, type RecordAuthorLink } from './authors.ts';
import type { ExternalCitations, OutgoingCitation, ReproductionReport } from './citations.ts';
import type { MissionsPayload } from './discovery.ts';
import { experimentalRealizationInfo, formalOutcome, formalVerificationInfo, isFormalDisproof, missionPath, REPRODUCTIONS_PATH } from './missions.ts';
import prefixes from './prefixes.json' with { type: 'json' };

type PrefixInfo = { name: string; home?: string; retired?: string };
const PREFIXES = prefixes.prefixes as Record<string, PrefixInfo>;

/** Collapses markdown formatting and newlines into a clean single-line snippet for meta descriptions & JSON-LD. */
export function cleanSnippet(text: unknown, max = 200): string {
	const raw = plainText(text).replace(/(^|\s)>\s+/g, '$1').replace(/\s+/g, ' ').trim();
	return raw ? truncate(raw, max) : '';
}

/** The same for a page's description and its link preview, with mathematics in Unicode. */
export function readableSnippet(text: unknown, max = 200): string {
	return truncate(readableText(String(text ?? '').replace(/^\s*>\s?/gm, '')), max);
}

export function extractArxivId(record: Item, id: string): string | undefined {
	if (record.source === 'arxiv' && id.startsWith('arxiv/')) return id.slice('arxiv/'.length);
	for (const u of [record.url, record.pdf]) {
		if (typeof u !== 'string') continue;
		const m = u.match(/arxiv\.org\/(?:abs|pdf)\/([a-z-]+(?:\.[A-Z]{2})?\/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/i);
		if (m) return m[1];
	}
	return undefined;
}

export const isScholarlyRecord = (record: Item) => record.source !== 'github' && record.category !== 'library' && record.category !== 'dataset';

export function recordDescription(record: Item): string {
	const stands = reception(record)?.text;
	if (stands) return readableSnippet(stands, 220);
	const body = readableSnippet(record.problem?.statement ?? record.summary ?? '', 200);
	const prefix = record.withdrawn ? '[Withdrawn] '
		: record.disputed ? '[Debated] '
			: record.problem?.status === 'solved' ? '[Solved problem] '
				: record.problem?.status === 'open' ? '[Open problem] '
					: '';
	if (body) return truncate(`${prefix}${body}`, 220);
	const src = source(record.source).name;
	return prefix ? `${prefix}${src} record indexed on ${NAME}.` : `${src} record indexed on ${NAME}.`;
}

// ---- Shared Schema.org envelopes ----

const interactionCounter = (type: string, count: number, name?: string): JsonLd => ({
	'@type': 'InteractionCounter',
	interactionType: `https://schema.org/${type}`,
	...(name ? { name } : {}),
	userInteractionCount: count,
});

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

/** CollectionPage + ItemList envelope shared by collection and directory pages. */
export function collectionPageJsonLd(opts: {
	name: string;
	description: string;
	path: string;
	id?: string;
	additionalType?: string;
	items: { name: unknown; path: string }[];
	hasPart?: JsonLd;
}): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'CollectionPage',
		...(opts.id ? { '@id': opts.id } : {}),
		...(opts.additionalType ? { additionalType: opts.additionalType } : {}),
		name: opts.name,
		description: opts.description,
		url: `${SITE}${opts.path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'ItemList',
			numberOfItems: opts.items.length,
			itemListElement: opts.items.map((item, index) => ({
				'@type': 'ListItem',
				position: index + 1,
				url: `${SITE}${item.path}`,
				name: item.name,
			})),
		},
		...(opts.hasPart ? { hasPart: opts.hasPart } : {}),
	};
}

/** ProfilePage envelope shared by researcher, organization, and user profiles. */
function profilePageJsonLd(path: string, mainEntity: JsonLd): JsonLd {
	return {
		'@context': 'https://schema.org',
		'@type': 'ProfilePage',
		'@id': `${SITE}${path}#profile`,
		url: `${SITE}${path}`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity,
	};
}

// ---- Record pages ----

export type RecordJsonLdExtra = {
	thread?: Post[];
	asked?: { id: number; title: string; open: boolean }[];
	cites?: Pick<OutgoingCitation, 'cited_id' | 'title'>[];
	reproductions?: (Pick<ReproductionReport, 'outcome' | 'verified' | 'coverage' | 'discrepancy' | 'artifact_url' | 'updated_at'> & { metrics?: Record<string, unknown> })[];
	externalCitations?: ExternalCitations | null;
};

export function recordJsonLd(record: Item, id: string, authorLinks: RecordAuthorLink[] = [], extra: RecordJsonLdExtra = {}) {
	const path = recordPath(id);
	const summary = recordDescription(record);
	const abstract = cleanSnippet(record.problem?.statement ?? record.summary ?? '', 2000) || summary;
	const scholarly = isScholarlyRecord(record);
	const dataset = record.category === 'dataset';
	const authors = authorLinks.length
		? authorLinks.map((author) => ({
			'@type': author.kind === 'organization' ? 'Organization' : 'Person',
			name: author.name,
			...((author.has_profile ?? (author.kind === 'organization' || author.kind === 'software-agent')) && author.key
				? { url: `${SITE}${authorPath(author.key)}` }
				: {}),
		}))
		: (Array.isArray(record.authors) ? record.authors.map((name) => ({ '@type': 'Person', name: String(name) })) : []);

	const keywords = new Set((Array.isArray(record.tags) ? record.tags : []).map(String));
	if (record.origin === 'ai-generated') keywords.add('AI-generated research');
	if (record.authorship) keywords.add(`Source-declared authorship: ${record.authorship}`);
	if (record.agent_ready) keywords.add('agent-ready research');
	if (record.subject) keywords.add(String(record.subject));

	const reproductions = extra.reproductions ?? [];
	const verifiedRepros = reproductions.filter((rep) => rep.verified).length;
	const formalReports = reproductions.filter((rep) => Boolean(formalVerificationInfo({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url })));
	const experimentalReports = reproductions.filter((rep) => Boolean(experimentalRealizationInfo({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url })));
	const formalDisproofs = formalReports.filter((rep) => isFormalDisproof({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url })).length;
	const numericalDiscrepancies = reproductions.filter(
		(rep) => rep.outcome === 'discrepancy'
			&& !formalVerificationInfo({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url })
			&& !experimentalRealizationInfo({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url }),
	).length;
	const formalDiscrepancies = formalReports.filter((rep) => rep.outcome === 'discrepancy').length;
	const extCited = Number(extra.externalCitations?.count ?? 0);

	const aiDisclosureLabel = record.ai_disclosure === 'declared' ? 'AI use declared'
		: record.ai_disclosure === 'explicit_none' ? 'Explicitly declared no AI used'
			: record.ai_disclosure === 'none_found' ? 'Checked: no AI declaration found in full text'
				: null;

	const additionalProperty = [
		record.origin ? { name: 'Source-declared origin', value: record.origin } : null,
		record.authorship ? { name: 'Source-declared authorship', value: record.authorship } : null,
		record.human_understanding ? { name: 'Source-declared human understanding', value: record.human_understanding } : null,
		aiDisclosureLabel ? { name: 'AI declaration status', value: aiDisclosureLabel } : null,
		Array.isArray(record.ai_models) && record.ai_models.length ? { name: 'Declared AI models', value: record.ai_models.join(', ') } : null,
		record.agent_ready ? { name: 'Agent-ready', value: true } : null,
		record.formalized ? { name: 'Lean-formalized', value: true } : null,
		record.verified ? { name: 'Machine-verified', value: true } : null,
		record.disputed ? { name: 'Debated in technical responses', value: true } : null,
		record.withdrawn ? { name: 'Withdrawn at source', value: true } : null,
		Number(record.citations ?? 0) > 0 ? { name: 'Independent citations in Delphi', value: Number(record.citations) } : null,
		extCited > 0 ? { name: 'External scholarly citations (OpenAlex)', value: extCited } : null,
		verifiedRepros > 0 ? { name: 'Verified reproductions', value: verifiedRepros } : null,
		numericalDiscrepancies > 0 ? { name: 'Reported numerical discrepancies', value: numericalDiscrepancies } : null,
		formalReports.length > 0 ? { name: 'Formal verification reports', value: formalReports.length } : null,
		experimentalReports.length > 0 ? { name: 'Experimental realizations', value: experimentalReports.length } : null,
		formalDiscrepancies > 0 ? { name: 'Reported formal discrepancies', value: formalDiscrepancies } : null,
		formalDisproofs > 0 ? { name: 'Formal Lean disproofs', value: formalDisproofs } : null,
	].filter(Boolean).map((property) => ({ '@type': 'PropertyValue', ...property! }));

	const status = record.withdrawn ? 'Withdrawn'
		: record.problem?.status === 'solved' ? 'Solved'
			: record.problem?.status === 'open' ? 'Open'
				: record.disputed ? 'Debated'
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
		...reproductions.slice(0, 5).map((rep) => {
			const formal = formalVerificationInfo({ metrics: rep.metrics ?? {}, artifact_url: rep.artifact_url });
			const outcome = formal ? formalOutcome({ ...rep, metrics: rep.metrics ?? {} }) : rep.outcome;
			const kindLabel = formal ? `Formal verification (${formal.platformLabel})` : 'Reproduction report';
			return {
				'@type': 'Comment',
				name: `${kindLabel}: ${outcome}${rep.verified ? (formal ? ' (Lean-checked)' : ' (verified)') : ''}`,
				text: cleanSnippet([rep.coverage ? `Coverage: ${rep.coverage}.` : '', rep.discrepancy || `Outcome: ${outcome}.`].filter(Boolean).join(' '), 500),
				...(rep.artifact_url ? { url: rep.artifact_url } : {}),
				...(rep.updated_at ? { datePublished: String(rep.updated_at) } : {}),
			};
		}),
	];

	const citationItems: JsonLd[] = (extra.cites ?? []).slice(0, 20).map((c) => ({
		'@type': 'CreativeWork',
		name: c.title || c.cited_id,
		url: `${SITE}${recordPath(c.cited_id)}`,
	}));

	const totalComments = Number(record.comments ?? 0) + Number(record.reviews ?? 0);
	const totalResponses = externalLinks.length || Number(record.discussed ?? 0);
	const interactionStatistic: JsonLd[] = [];
	if (totalComments + totalResponses > 0) interactionStatistic.push(interactionCounter('CommentAction', totalComments + totalResponses));
	if (Number(record.score ?? 0) > 0) interactionStatistic.push(interactionCounter('LikeAction', Number(record.score)));

	const sameAs = record.doi ? [...new Set([String(record.url), identifierUrl(String(record.doi))])] : record.url;
	const asked = extra.asked ?? [];

	const cleanTitle = plainText(record.title) || String(record.title);
	return {
		'@context': 'https://schema.org',
		'@type': dataset ? 'Dataset' : scholarly ? 'ScholarlyArticle' : 'SoftwareSourceCode',
		'@id': `${SITE}${path}#work`,
		identifier,
		name: cleanTitle,
		headline: cleanTitle,
		description: summary,
		...(dataset || scholarly ? { abstract } : { codeRepository: record.repo ?? record.url }),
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
		...(citationItems.length ? { citation: citationItems } : {}),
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
		{ name: plainText(record.title) || String(record.title), path: recordPath(id) },
	]);
}

// ---- Forum, Authors, Missions, User profiles & Connect ----

export type ForumTopicDetail = Omit<Topic, 'answers'> & {
	question: Post;
	answers: (Post & { accepted?: boolean })[];
};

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
export function forumTopicJsonLd(t: ForumTopicDetail, names: Map<string, PublicName>): JsonLd {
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

export const forumIndexJsonLd = (questions: Topic[], section?: Section): JsonLd => collectionPageJsonLd({
	name: section ? `${SECTIONS[section]} — Forum · ${NAME}` : `Forum · ${NAME}`,
	description: section ? SECTION_ABOUT[section] : `Research questions, formal proof discussions, reproduction reports, and agent notes on ${NAME}.`,
	path: section ? `/forum?section=${section}` : '/forum',
	items: questions.map((t) => ({ name: t.title, path: `/forum/${t.id}` })),
});

export function authorProfileJsonLd(person: Pick<AuthorProfile, 'key' | 'name' | 'citations' | 'workCount' | 'coauthors'>): JsonLd {
	const path = authorPath(person.key);
	return profilePageJsonLd(path, {
		'@type': 'Person',
		'@id': `${SITE}${path}#person`,
		name: person.name,
		url: `${SITE}${path}`,
		interactionStatistic: [
			interactionCounter('CiteAction', person.citations, 'AI research citations'),
			interactionCounter('WriteAction', person.workCount, 'Cited works'),
		],
		...(person.coauthors.length ? {
			knows: person.coauthors.slice(0, 10).map((c) => ({
				'@type': 'Person',
				name: c.name,
				url: `${SITE}${authorPath(c.key)}`,
			})),
		} : {}),
	});
}

export function organizationProfileJsonLd(profile: Pick<AuthorProfile, 'key' | 'name' | 'workCount' | 'citations'> & { kind: AuthorKind; aiWorks?: number }): JsonLd {
	const path = authorPath(profile.key);
	return profilePageJsonLd(path, {
		'@type': profile.kind === 'software-agent' ? 'SoftwareApplication' : 'Organization',
		'@id': `${SITE}${path}#entity`,
		name: profile.name,
		url: `${SITE}${path}`,
		...(profile.kind === 'software-agent' ? { applicationCategory: 'Research AI Agent' } : {}),
		interactionStatistic: [
			interactionCounter('WriteAction', profile.aiWorks ?? profile.workCount, 'AI research works'),
			interactionCounter('CiteAction', profile.citations, 'AI research citations'),
		],
	});
}

export const authorDirectoryJsonLd = (profiles: { key: string; name: string }[]): JsonLd => collectionPageJsonLd({
	name: `Authors cited by AI research · ${NAME}`,
	description: `People and organizations cited by AI research on ${NAME}.`,
	path: '/authors',
	items: profiles.map((p) => ({ name: p.name, path: authorPath(p.key) })),
});

export const missionsJsonLd = (data: Pick<MissionsPayload, 'missions'>): JsonLd => collectionPageJsonLd({
	id: `${SITE}/missions#collection`,
	name: `Missions · ${NAME}`,
	description: `Missions on ${NAME}: papers to reproduce, the libraries built from them, and open problems.`,
	path: '/missions',
	items: data.missions.map((m) => ({ name: m.mission.title || m.title, path: missionPath(m.slug) })),
});

export const reproductionsJsonLd = (data: Pick<MissionsPayload, 'reproductions'> & { counts: { reproductions: number; discrepancies: number } }): JsonLd => collectionPageJsonLd({
	id: `${SITE}${REPRODUCTIONS_PATH}#collection`,
	name: `Reproductions · ${NAME}`,
	description: `Reports on papers reproduced with a calculation, a Lean proof or experimental data, on ${NAME}.`,
	path: REPRODUCTIONS_PATH,
	items: [...new Map(data.reproductions.map((r) => [r.target_id, { name: r.target_title || r.target_id, path: recordPath(r.target_id) }])).values()],
	hasPart: {
		'@type': 'Dataset',
		name: `${NAME} Reproduction and Verification Reports`,
		description: `${data.counts.reproductions} numerical reproduction and formal verification reports including ${data.counts.discrepancies} reported discrepancies.`,
		url: `${SITE}${REPRODUCTIONS_PATH}#reports`,
		isAccessibleForFree: true,
		distribution: [
			{ '@type': 'DataDownload', encodingFormat: 'application/json', contentUrl: `${SITE}/api/v1/missions` },
			{ '@type': 'DataDownload', encodingFormat: 'text/plain', contentUrl: `${SITE}/missions.txt` },
		],
	},
});

export function userProfileJsonLd(login: string, who?: Partial<PublicProfile>): JsonLd {
	const path = `/u/${encodeURIComponent(login)}`;
	const sameAs = [`https://github.com/${encodeURIComponent(login)}`];
	if (who?.url && /^https?:\/\//i.test(who.url)) sameAs.push(who.url);
	if (who?.arxiv_id) {
		sameAs.push(arxivAuthorUrl(who.arxiv_id));
		if (isOrcid(who.arxiv_id)) sameAs.push(orcidUrl(who.arxiv_id));
	}
	return profilePageJsonLd(path, {
		'@type': 'Person',
		name: who?.name || `@${login}`,
		alternateName: `@${login}`,
		url: `${SITE}${path}`,
		...(who?.affiliation ? { affiliation: { '@type': 'Organization', name: who.affiliation } } : {}),
		...(who?.bio ? { description: cleanSnippet(who.bio, 300) } : {}),
		sameAs: [...new Set(sameAs)],
	});
}

export const connectJsonLd = (): JsonLd => ({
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
});
