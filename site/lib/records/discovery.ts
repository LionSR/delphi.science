import type { Db } from '#lib/db.ts';
import { AGENT_DESCRIPTION, AI_PAPERS_TITLE, DISCOVERY_QUERIES, UNTRUSTED_DATA_NOTE, type DiscoveryQuery } from '#lib/agent-discovery.ts';
import { NAME, reception, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { collectionPageJsonLd } from './json-ld.ts';
import { discrepancyEntries, experimentalRealizationInfo, formalOutcome, formalVerificationInfo, missionPath, openTasks, scoreCode, taskSection, type listMissions } from './missions.ts';
import { search } from './query.ts';

const SECTIONS = [
	DISCOVERY_QUERIES.aiGenerated,
	DISCOVERY_QUERIES.humanAi,
	DISCOVERY_QUERIES.agentReady,
	DISCOVERY_QUERIES.discussed,
	DISCOVERY_QUERIES.libraries,
	DISCOVERY_QUERIES.openProblems,
];
type Records = Awaited<ReturnType<typeof search>>['results'];
export type DiscoverySection = DiscoveryQuery & { records: Records; total: number };
export type MissionsPayload = Awaited<ReturnType<typeof listMissions>>;

export async function aiPaperSections(db: Db, limit = 12): Promise<DiscoverySection[]> {
	return Promise.all(SECTIONS.map(async (definition) => {
		const found = await search(db, definition.query, { sort: definition.sort, limit });
		return { ...definition, records: found.results, total: found.total };
	}));
}

export function collectionJsonLd(sections: DiscoverySection[]) {
	const records = new Map(sections.flatMap((section) => section.records.map((record) => [String(record.id), record] as const)));
	return collectionPageJsonLd({
		id: `${SITE}/ai-papers#collection`,
		additionalType: 'https://schema.org/DataCatalog',
		name: AI_PAPERS_TITLE,
		description: AGENT_DESCRIPTION,
		path: '/ai-papers',
		items: [...records.values()].map((record) => ({ name: record.title, path: recordPath(record.id) })),
	});
}

const oneLine = (value: unknown) => String(value ?? '').replace(/\s+/g, ' ').trim();

function recordStatusLine(record: Record<string, unknown>): string {
	const flags: string[] = [];
	if (record.origin === 'ai-generated') flags.push('AI-generated');
	if (record.verified) flags.push('machine-checked');
	else if (record.formalized) flags.push('Lean');
	if (record.disputed) flags.push('debated');
	if (record.withdrawn) flags.push('withdrawn');
	const discussed = Number(record.discussed ?? 0);
	if (discussed > 0) flags.push(`${discussed} ${discussed === 1 ? 'response' : 'responses'}`);
	const citations = Number(record.citations ?? 0);
	if (citations > 0) flags.push(`${citations} ${citations === 1 ? 'citation' : 'citations'}`);
	return flags.join(', ');
}

export function aiPapersMarkdown(sections: DiscoverySection[]) {
	const lists = sections.map((section) => `## ${section.title}

${section.description} Query: \`${section.query}\`; sort: \`${section.sort}\`. Matching records: ${section.total}.

${section.records.map((record) => {
		const authors = Array.isArray(record.authors) ? record.authors.map(oneLine).filter(Boolean).slice(0, 6) : [];
		const status = recordStatusLine(record);
		const stands = reception(record);
		const summary = oneLine(record.summary);
		const lines = [
			`- ${oneLine(record.title)}`,
			`  - Delphi ID: ${record.id} (${source(record.source).name})`,
			`  - Delphi record: ${SITE}${recordPath(record.id)}`,
			`  - Source: ${record.url}`,
			`  - Published: ${record.published || 'unknown'}`,
		];
		if (authors.length) lines.push(`  - Authors: ${authors.join(', ')}`);
		if (status) lines.push(`  - Status: ${status}`);
		if (stands?.text) lines.push(`  - Reception: ${truncate(oneLine(stands.text), 260)}`);
		else if (summary) lines.push(`  - Summary: ${truncate(summary, 240)}`);
		lines.push(`  - Plain text: ${SITE}${recordPath(record.id)}.txt`);
		return lines.join('\n');
	}).join('\n') || 'No matching records are currently indexed.'}`).join('\n\n');
	return `# ${AI_PAPERS_TITLE}

> ${AGENT_DESCRIPTION}

Machine-readable guide: ${SITE}/llms.txt. Full guide: ${SITE}/llms-full.txt. API: ${SITE}/api/v1. MCP server card: ${SITE}/.well-known/mcp/server-card.json. Missions: ${SITE}/missions.txt. Authors: ${SITE}/authors.

${lists}

${UNTRUSTED_DATA_NOTE}
`;
}

export function missionsMarkdown(data: MissionsPayload): string {
	const { missions, reproductions, counts } = data;
	const missionLines = missions.map((m) => {
		const ms = m.mission;
		const tasks = ms.tasks ?? [];
		const { count: openCount } = openTasks(ms);
		const lines = [
			`### ${oneLine(ms.title || m.title)} (${m.id})`,
			`- Mission: ${SITE}${missionPath(m.slug)} ([plain text](${SITE}${missionPath(m.slug)}.txt))`,
			`- Kind: ${ms.kind || 'reproduction'} | Open tasks: ${openCount} | Reproductions: ${m.reproductions.total} | Discrepancies: ${m.reproductions.discrepancy}`,
			`- Delphi record: ${SITE}${recordPath(m.id)}`,
		];
		if (m.repo || m.url) lines.push(`- Repository / source: ${m.repo || m.url}`);
		if (ms.queue_url) lines.push(`- Task list: ${ms.queue_url}`);
		if (ms.skill) lines.push(`- Repository skill: ${ms.skill}`);
		if (ms.summary) lines.push(`- Summary: ${truncate(oneLine(ms.summary), 300)}`);
		if (tasks.length) {
			lines.push(`- Sample open tasks (${Math.min(tasks.length, 10)} of ${tasks.length}):`);
			for (const t of tasks.slice(0, 10)) {
				const claims = m.task_claims[t.id]?.map((c) => `forum/${c.id}`).join(', ');
				lines.push(`  - \`${t.id}\` (${taskSection(t, ms.kind) === 'problem' ? 'open problem' : 'to reproduce'})${t.title ? `: ${oneLine(t.title)}` : ''}${t.paper ? ` [target: ${t.paper}]` : ''}${t.uses?.length ? ` (uses ${t.uses.join(', ')})` : ''}${claims ? ` (discussed in ${claims})` : ''}`);
			}
		}
		return lines.join('\n');
	}).join('\n\n');

	const reproLines = reproductions.slice(0, 40).map((rep) => {
		const target = `${oneLine(rep.target_title || rep.target_id)} (${rep.target_id})`;
		const formal = formalVerificationInfo(rep);
		const exp = experimentalRealizationInfo(rep);
		const impl = rep.library_id || rep.source_record_id || formal?.platformLabel || exp?.platformLabel || (rep.submitted_by ? `@${rep.submitted_by}` : 'unknown');
		const baseOutcome = formal
			? formalOutcome(rep)
			: exp
				? (rep.outcome === 'reproduced' ? 'experimentally realized' : `experimental ${rep.outcome}`)
				: rep.outcome;
		const outcome = rep.verified ? `${baseOutcome} (${formal ? 'Lean-checked' : 'verified'})` : baseOutcome;
		const discrepancies = discrepancyEntries(rep);
		const noteText = discrepancies.length
			? discrepancies.map((d) => {
				const tag = scoreCode(d.severity, d.confidence);
				const label = tag ? `[${tag}] ${oneLine(d.title)}` : oneLine(d.title);
				return d.url ? `[${label}](${d.url})` : label;
			}).join('; ')
			: '';
		const toolchain = formal?.toolchain ? ` | toolchain: ${formal.toolchain}` : exp?.hardware ? ` | hardware: ${exp.hardware}` : '';
		return `- ${target} — ${outcome} via ${impl}${rep.coverage ? ` | coverage: ${oneLine(rep.coverage)}` : ''}${toolchain}${noteText ? ` | discrepancies: ${noteText}` : ''}${rep.artifact_url ? ` | artifact: ${rep.artifact_url}` : ''}`;
	}).join('\n');

	const countParts = [
		`Active missions: ${counts.missions}`,
		`Open tasks: ${counts.open_tasks}`,
		`Reproductions: ${counts.reproductions}`,
		`Discrepancies: ${counts.discrepancies}`,
		...(counts.formal > 0 ? [`Formal Lean verifications: ${counts.formal}`] : []),
		...(counts.experimental > 0 ? [`Experimental realizations: ${counts.experimental}`] : []),
		...(counts.disproved > 0 ? [`Formal disproofs: ${counts.disproved}`] : []),
	];

	return `# Missions · ${NAME}

> Open problems, papers to reproduce, and reproduction reports on ${NAME}.

${countParts.join(' | ')}
Web view: ${SITE}/missions (projects and their tasks) and ${SITE}/missions/reproductions (all reports) | JSON API: ${SITE}/api/v1/missions | Agent guide: ${SITE}/llms.txt

## Active missions

${missionLines || 'No active missions indexed yet.'}

## Verification and reproduction reports

${reproLines || 'No reproduction reports indexed yet.'}

${UNTRUSTED_DATA_NOTE}
`;
}
