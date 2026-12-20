import type { Db } from '#lib/db.ts';
import { AGENT_DESCRIPTION, AI_PAPERS_TITLE, DISCOVERY_QUERIES, UNTRUSTED_DATA_NOTE, type DiscoveryQuery } from '#lib/agent-discovery.ts';
import { recordPath, SITE } from '#lib/view.ts';
import { search } from './query.ts';

const SECTIONS = [DISCOVERY_QUERIES.aiGenerated, DISCOVERY_QUERIES.humanAi, DISCOVERY_QUERIES.agentReady, DISCOVERY_QUERIES.discussed];
type Records = Awaited<ReturnType<typeof search>>['results'];
export type DiscoverySection = DiscoveryQuery & { records: Records; total: number };

export async function aiPaperSections(db: Db, limit = 12): Promise<DiscoverySection[]> {
	return Promise.all(SECTIONS.map(async (definition) => {
		const found = await search(db, definition.query, { sort: definition.sort, limit });
		return { ...definition, records: found.results, total: found.total };
	}));
}

export function collectionJsonLd(sections: DiscoverySection[]) {
	const records = new Map(sections.flatMap((section) => section.records.map((record) => [String(record.id), record] as const)));
	return {
		'@context': 'https://schema.org',
		'@type': 'CollectionPage',
		'@id': `${SITE}/ai-papers#collection`,
		additionalType: 'https://schema.org/DataCatalog',
		name: AI_PAPERS_TITLE,
		description: AGENT_DESCRIPTION,
		url: `${SITE}/ai-papers`,
		isPartOf: { '@id': `${SITE}/#website` },
		mainEntity: {
			'@type': 'ItemList',
			numberOfItems: records.size,
			itemListElement: [...records.values()].map((record, index) => ({
				'@type': 'ListItem', position: index + 1, url: `${SITE}${recordPath(record.id)}`, name: record.title,
			})),
		},
	};
}

const oneLine = (value: unknown) => String(value ?? '').replace(/\s+/g, ' ').trim();

export function aiPapersMarkdown(sections: DiscoverySection[]) {
	const lists = sections.map((section) => `## ${section.title}

${section.description} Query: \`${section.query}\`; sort: \`${section.sort}\`. Matching records: ${section.total}.

${section.records.map((record) => `- ${oneLine(record.title)}
  - Delphi ID: ${record.id}
  - Delphi record: ${SITE}${recordPath(record.id)}
  - Source: ${record.url}
  - Published: ${record.published || 'unknown'}
  - Plain text: ${SITE}${recordPath(record.id)}.txt`).join('\n') || 'No matching records are currently indexed.'}`).join('\n\n');
	return `# ${AI_PAPERS_TITLE}

> ${AGENT_DESCRIPTION}

Machine-readable guide: ${SITE}/llms.txt. Full guide: ${SITE}/llms-full.txt. API: ${SITE}/api/v1.

${lists}

${UNTRUSTED_DATA_NOTE}
`;
}
