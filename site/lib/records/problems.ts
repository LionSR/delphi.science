// Open & solved research problems hub (/problems, /problems.txt, and MCP delphi://problems resource).
import type { Db } from '#lib/db.ts';
import { UNTRUSTED_DATA_NOTE } from '#lib/agent-discovery.ts';
import { pageLimit } from '#lib/paging.ts';
import { NAME, idPath, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { collectionPageJsonLd } from './json-ld.ts';
import { compact, COMPACT_SERVED, parse, ProblemCompiler, PROBLEM_FILTER, PROBLEMS, SEARCH_PAGE, type search } from './query.ts';
import { subjectTree, type SubjectCount, type SubjectNode } from './subjects.ts';

type ProblemSectionDef = {
	id: string;
	title: string;
	query: string;
	sort: 'newest';
	description: string;
};

const PROBLEM_SECTIONS: readonly ProblemSectionDef[] = [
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
		description: 'Problems settled in their original catalog or by an accepted answer in Delphi’s forum.',
	},
];

type Records = Awaited<ReturnType<typeof search>>['results'];
type ProblemCatalogCount = { source: string; total: number; open: number; solved: number };
type ProblemSection = ProblemSectionDef & { records: Records; total: number };
export type ProblemsHubData = {
	counts: { total: number; open: number; solved: number; formalized: number };
	catalogs: ProblemCatalogCount[];
	subjects: SubjectNode[];
	sections: ProblemSection[];
};

// Share a snapshot across the catalog counts and the four newest-first lists.
// Keep the statement and abstract out of the scan, then load the selected IDs.
export async function problemsHub(db: Db, limit = 12): Promise<ProblemsHubData> {
	const compiler = new ProblemCompiler();
	const size = compiler.p(pageLimit(limit, SEARCH_PAGE));
	const pages = PROBLEM_SECTIONS.map(
		({ query }, index) => `(
		SELECT ${index} AS section, r.id, r.published, count(*) OVER ()::int AS total
		FROM problems r WHERE ${compiler.tree(parse(query))}
		ORDER BY r.published DESC NULLS LAST, r.id LIMIT ${size}
	)`,
	).join(' UNION ALL ');
	type Catalog = ProblemCatalogCount & { formalized: number };
	type Entry = { section: number; total: number; record: Record<string, unknown> };
	const {
		rows: [{ counts, subjectRows, entries }],
	} = await db.query<{ counts: Catalog[]; subjectRows: SubjectCount[]; entries: Entry[] }>(
		`WITH problems AS MATERIALIZED (SELECT * FROM ${PROBLEMS} p),
		 catalogs AS (
		   SELECT source, count(*)::int AS total,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.open})::int AS open,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.solved})::int AS solved,
		          count(*) FILTER (WHERE formalized)::int AS formalized
		   FROM problems r WHERE NOT gone GROUP BY source
		 ),
		 subjects AS (
		   SELECT division, subject, count(*)::int AS n
		   FROM problems r WHERE NOT gone AND division <> '' GROUP BY 1, 2
		 ),
		 pages AS (${pages})
		 SELECT coalesce((SELECT json_agg(c ORDER BY c.total DESC, c.source) FROM catalogs c), '[]') AS counts,
		        coalesce((SELECT json_agg(s) FROM subjects s), '[]') AS "subjectRows",
		        coalesce((SELECT json_agg(json_build_object('section', p.section, 'total', p.total, 'record', ${COMPACT_SERVED})
		                   ORDER BY p.published DESC NULLS LAST, p.id)
		                  FROM pages p JOIN open_index.records r ON r.id = p.id), '[]') AS entries`,
		compiler.params,
	);
	const summary = { total: 0, open: 0, solved: 0, formalized: 0 };
	const catalogs = counts.map(({ formalized, ...catalog }) => {
		summary.total += catalog.total;
		summary.open += catalog.open;
		summary.solved += catalog.solved;
		summary.formalized += formalized;
		return catalog;
	});
	const subjects = subjectTree(subjectRows);
	const sections = PROBLEM_SECTIONS.map((def, index) => {
		const selected = entries.filter((row) => row.section === index);
		const records = selected.map(({ record }) => ({
			...compact(record),
			links: { self: `/api/v1/records/${idPath(record.id)}` },
		}));
		return { ...def, total: selected[0]?.total ?? 0, records };
	});
	return { counts: summary, catalogs, subjects, sections };
}

export function problemsJsonLd(data: ProblemsHubData) {
	const unique = new Map(data.sections.flatMap((s) => s.records.map((r) => [String(r.id), r] as const)));
	return collectionPageJsonLd({
		id: `${SITE}/problems#collection`,
		additionalType: 'https://schema.org/DataCatalog',
		name: `Open problems · ${NAME}`,
		description: `Open and solved problems across mathematics, quantum physics, and Lean formalization catalogs on ${NAME}.`,
		path: '/problems',
		items: [...unique.values()].map((r) => ({ name: r.title, path: recordPath(r.id) })),
	});
}

const oneLine = (v: unknown) => String(v ?? '').replace(/\s+/g, ' ').trim();

export function problemsMarkdown(data: ProblemsHubData): string {
	const subjectLines = data.subjects.map((div) => {
		const top = div.children.slice(0, 5).map((c) => `\`${c.key}\` (${c.n})`).join(', ');
		return `- **${div.name}** (\`cat:${div.key}\`): ${div.n} problems${top ? ` — ${top}` : ''} — ${SITE}/?q=${encodeURIComponent(`is:problem cat:${div.key}`)}`;
	}).join('\n');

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

	return `# Open problems · ${NAME}

> Searchable index of open conjectures, physics problems, and Lean-formalized problem catalogs on ${NAME}.

Total problems: ${data.counts.total} | Open: ${data.counts.open} | Solved: ${data.counts.solved} | Lean-formalized: ${data.counts.formalized}
Web view: ${SITE}/problems | JSON search: ${SITE}/api/v1/find?q=is%3Aproblem+is%3Aopen&sort=newest | Atom: ${SITE}/log.atom?q=is%3Aproblem | Agent guide: ${SITE}/llms.txt

## Subjects (arXiv categories)

${subjectLines || 'No categorized problems indexed yet.'}

## Problem catalogs

${catalogLines || 'No problem catalogs indexed yet.'}

${sectionBlocks}

${UNTRUSTED_DATA_NOTE}
`;
}
