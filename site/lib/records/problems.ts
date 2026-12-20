// Open & solved research problems hub (/problems, /problems.txt, and MCP delphi://problems resource).
import type { Db } from '#lib/db.ts';
import { UNTRUSTED_DATA_NOTE } from '#lib/agent-discovery.ts';
import { NAME, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { collectionPageJsonLd } from './json-ld.ts';
import { search } from './query.ts';

export type ProblemSectionDef = {
	id: string;
	title: string;
	query: string;
	sort: 'newest' | 'cited' | 'responded';
	description: string;
};

export const PROBLEM_SECTIONS: readonly ProblemSectionDef[] = [
	{
		id: 'open',
		title: 'Recent open problems',
		query: 'is:problem is:open',
		sort: 'newest',
		description: 'Open conjectures and research problems with no linked solution or accepted forum answer yet.',
	},
	{
		id: 'formalized',
		title: 'Lean-formalized open problems',
		query: 'is:problem is:open is:formalized',
		sort: 'newest',
		description: 'Open problems stated formally in Lean 4 (including Formal Conjectures and TNLean).',
	},
	{
		id: 'physics',
		title: 'Open physics and quantum problems',
		query: 'is:problem is:open cat:physics',
		sort: 'newest',
		description: 'Open problems in quantum information, mathematical physics, and theoretical physics.',
	},
	{
		id: 'solved',
		title: 'Recently solved problems',
		query: 'is:problem is:solved',
		sort: 'newest',
		description: 'Problems settled at their upstream catalog or by an accepted answer in Delphi’s forum.',
	},
];

type Records = Awaited<ReturnType<typeof search>>['results'];
export type ProblemCatalogCount = { source: string; total: number; open: number; solved: number };
export type ProblemSection = ProblemSectionDef & { records: Records; total: number };
export type ProblemsHubData = {
	counts: { total: number; open: number; solved: number; formalized: number };
	catalogs: ProblemCatalogCount[];
	sections: ProblemSection[];
};

const SOLVED_EXPR = `(EXISTS (SELECT 1 FROM open_index.topics t JOIN open_index.mentions m ON m.comment_id = t.question_id
	WHERE t.space_id = 'forum' AND t.accepted_id IS NOT NULL AND m.record_id = r.id)
	OR r.record->'problem'->>'status' = 'solved')`;

export async function problemsHub(db: Db, limit = 12): Promise<ProblemsHubData> {
	const [catalogRows, summaryRow, sections] = await Promise.all([
		db.query<{ source: string; total: number; open: number; solved: number }>(
			`SELECT r.source,
			        count(*)::int AS total,
			        count(*) FILTER (WHERE NOT ${SOLVED_EXPR} AND r.record->'problem'->>'status' = 'open')::int AS open,
			        count(*) FILTER (WHERE ${SOLVED_EXPR})::int AS solved
			 FROM open_index.records r
			 WHERE NOT r.gone AND r.record ? 'problem'
			 GROUP BY r.source
			 ORDER BY total DESC, r.source`,
		).then((r) => r.rows),
		db.query<{ total: number; open: number; solved: number; formalized: number }>(
			`SELECT count(*)::int AS total,
			        count(*) FILTER (WHERE NOT ${SOLVED_EXPR} AND r.record->'problem'->>'status' = 'open')::int AS open,
			        count(*) FILTER (WHERE ${SOLVED_EXPR})::int AS solved,
			        count(*) FILTER (WHERE r.formalized)::int AS formalized
			 FROM open_index.records r
			 WHERE NOT r.gone AND r.record ? 'problem'`,
		).then((r) => r.rows[0] ?? { total: 0, open: 0, solved: 0, formalized: 0 }),
		Promise.all(PROBLEM_SECTIONS.map(async (def) => {
			const found = await search(db, def.query, { sort: def.sort, limit });
			return { ...def, records: found.results, total: found.total };
		})),
	]);

	return {
		counts: {
			total: Number(summaryRow.total),
			open: Number(summaryRow.open),
			solved: Number(summaryRow.solved),
			formalized: Number(summaryRow.formalized),
		},
		catalogs: catalogRows.map((c) => ({
			source: c.source,
			total: Number(c.total),
			open: Number(c.open),
			solved: Number(c.solved),
		})),
		sections,
	};
}

export function problemsJsonLd(data: ProblemsHubData) {
	const unique = new Map(data.sections.flatMap((s) => s.records.map((r) => [String(r.id), r] as const)));
	return collectionPageJsonLd({
		id: `${SITE}/problems#collection`,
		additionalType: 'https://schema.org/DataCatalog',
		name: `Open math and physics problems · ${NAME}`,
		description: `Curated open and solved problems across ${data.catalogs.length || 10} mathematics, quantum physics, and Lean formalization catalogs on ${NAME}.`,
		path: '/problems',
		items: [...unique.values()].map((r) => ({ name: r.title, path: recordPath(r.id) })),
	});
}

const oneLine = (v: unknown) => String(v ?? '').replace(/\s+/g, ' ').trim();

export function problemsMarkdown(data: ProblemsHubData): string {
	const catalogLines = data.catalogs.map((c) =>
		`- **${source(c.source).name}** (\`source:${c.source}\`): ${c.total} problems (${c.open} open, ${c.solved} solved) — ${SITE}${source(c.source).href}`).join('\n');

	const sectionBlocks = data.sections.map((section) => `## ${section.title}

${section.description} Query: \`${section.query}\`; sort: \`${section.sort}\`. Matching records: ${section.total}.

${section.records.map((r) => {
		const prob = r.problem as { statement?: string; status?: string } | undefined;
		const stmt = oneLine(prob?.statement ?? r.summary ?? '');
		const lines = [
			`- ${oneLine(r.title)}`,
			`  - Delphi ID: ${r.id} (${source(r.source).name})`,
			`  - Delphi record: ${SITE}${recordPath(r.id)}`,
			`  - Source: ${r.url}`,
		];
		if (prob?.status) lines.push(`  - Status: ${prob.status}${r.formalized ? ', Lean-formalized' : ''}${r.verified ? ', machine-checked' : ''}`);
		if (stmt) lines.push(`  - Statement: ${truncate(stmt, 260)}`);
		lines.push(`  - Plain text: ${SITE}${recordPath(r.id)}.txt`);
		return lines.join('\n');
	}).join('\n') || 'No matching problems are currently indexed.'}`).join('\n\n');

	return `# Open math and physics problems — ${NAME}

> Searchable index of open conjectures, physics problems, and Lean-formalized problem catalogs on ${NAME}.

Total problems: ${data.counts.total} | Open: ${data.counts.open} | Solved: ${data.counts.solved} | Lean-formalized: ${data.counts.formalized}
Web view: ${SITE}/problems | JSON search: ${SITE}/api/v1/find?q=is%3Aproblem+is%3Aopen&sort=newest | Atom: ${SITE}/log.atom?q=is%3Aproblem | Agent guide: ${SITE}/llms.txt

## Problem catalogs

${catalogLines || 'No problem catalogs indexed yet.'}

${sectionBlocks}

${UNTRUSTED_DATA_NOTE}
`;
}
