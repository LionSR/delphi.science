import type { Metadata } from 'next';
import type { Item } from '#lib/api/schema.ts';
import { idPath, reception, recordPath, SITE } from '#lib/view.ts';
import type { RecordAuthorLink } from './authors.ts';

const description = (record: Item) => reception(record)?.text ?? (String(record.summary ?? '').slice(0, 300) || undefined);
const scholarly = (record: Item) => record.source !== 'github' && record.category !== 'library';

export function recordMetadata(record: Item, id: string): Metadata {
	const path = recordPath(id);
	const authors = Array.isArray(record.authors) ? record.authors.map(String) : [];
	const summary = description(record);
	const citation: Record<string, string | string[]> = {
		citation_title: String(record.title), citation_author: authors, citation_abstract_html_url: `${SITE}${path}`,
	};
	if (record.published) citation.citation_publication_date = String(record.published).replaceAll('-', '/');
	if (record.pdf) citation.citation_pdf_url = String(record.pdf);
	if (record.doi) citation.citation_doi = String(record.doi);
	return {
		title: String(record.title),
		description: summary,
		alternates: {
			canonical: path,
			types: {
				'application/json': `/api/v1/records/${idPath(id)}`,
				'text/plain': `${path}.txt`,
				'application/atom+xml': `/log.atom?path=${encodeURIComponent(id)}`,
			},
		},
		openGraph: {
			type: scholarly(record) ? 'article' : 'website', title: String(record.title), description: summary, url: path,
			...(authors.length ? { authors } : {}), ...(record.published ? { publishedTime: String(record.published) } : {}),
		},
		twitter: { card: 'summary', title: String(record.title), description: summary },
		robots: { index: true, follow: true },
		other: citation,
	};
}

export function recordJsonLd(record: Item, id: string, authorLinks: RecordAuthorLink[] = []) {
	const path = recordPath(id);
	const summary = description(record);
	const abstract = String(record.problem?.statement ?? record.summary ?? '') || summary;
	const authors = authorLinks.length
		? authorLinks.map((author) => ({ '@type': author.kind === 'organization' ? 'Organization' : 'Person', name: author.name }))
		: (Array.isArray(record.authors) ? record.authors.map((name) => ({ '@type': 'Person', name: String(name) })) : []);
	const keywords = new Set((Array.isArray(record.tags) ? record.tags : []).map(String));
	if (record.origin === 'ai-generated') keywords.add('AI-generated research');
	if (record.authorship) keywords.add(`Source-declared authorship: ${record.authorship}`);
	if (record.agent_ready) keywords.add('agent-ready research');
	const additionalProperty = [
		record.origin ? { name: 'Source-declared origin', value: record.origin } : null,
		record.authorship ? { name: 'Source-declared authorship', value: record.authorship } : null,
		record.human_understanding ? { name: 'Source-declared human understanding', value: record.human_understanding } : null,
		record.agent_ready ? { name: 'Agent-ready', value: true } : null,
		record.verified ? { name: 'Machine-verified', value: true } : null,
		record.withdrawn ? { name: 'Withdrawn at source', value: true } : null,
	].filter(Boolean).map((property) => ({ '@type': 'PropertyValue', ...property! }));
	return {
		'@context': 'https://schema.org',
		'@type': scholarly(record) ? 'ScholarlyArticle' : 'SoftwareSourceCode',
		'@id': `${SITE}${path}#work`,
		identifier: [
			{ '@type': 'PropertyValue', propertyID: 'Delphi record ID', value: id },
			...(record.doi ? [{ '@type': 'PropertyValue', propertyID: 'DOI', value: record.doi }] : []),
		],
		name: record.title,
		headline: record.title,
		description: summary,
		...(scholarly(record) ? { abstract } : { codeRepository: record.repo ?? record.url }),
		url: `${SITE}${path}`,
		mainEntityOfPage: `${SITE}${path}`,
		sameAs: record.url,
		datePublished: record.published,
		about: record.subject,
		keywords: [...keywords],
		author: authors,
		isAccessibleForFree: true,
		...(record.pdf ? { encoding: { '@type': 'MediaObject', contentUrl: record.pdf, encodingFormat: 'application/pdf' } } : {}),
		...(additionalProperty.length ? { additionalProperty } : {}),
		...(record.comments || record.reviews ? { commentCount: Number(record.comments ?? 0) + Number(record.reviews ?? 0) } : {}),
	};
}
