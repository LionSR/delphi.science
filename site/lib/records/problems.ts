// Open & solved research problems hub (/problems, /problems.txt, and MCP delphi://problems resource).
import type { Db } from '#lib/db.ts';
import { UNTRUSTED_DATA_NOTE } from '#lib/agent-discovery.ts';
import { pageLimit } from '#lib/paging.ts';
import { NAME, idPath, recordPath, SITE, source, truncate } from '#lib/view.ts';
import { collectionPageJsonLd } from './json-ld.ts';
import { CATALOG_MIRROR_COLLECTIONS, collectionName } from './problem-collections.ts';
import { compact, COMPACT_SERVED, parse, ProblemCompiler, PROBLEM_FILTER, PROBLEMS, SEARCH_PAGE, type search } from './query.ts';
import { subjectTree, type SubjectCount, type SubjectNode } from './subjects.ts';

export type ProblemSectionDef = {
	id: string;
	shortTitle: string;
	title: string;
	query: string;
	sort: 'newest' | 'cited';
	description: string;
};

export const PROBLEM_SECTIONS: readonly ProblemSectionDef[] = [
	{
		id: 'open',
		shortTitle: 'Open',
		title: 'Recent open problems',
		query: 'is:problem is:open',
		sort: 'newest',
		description: 'Open conjectures and research problems with no linked solution or accepted forum answer yet.',
	},
	{
		id: 'formalized',
		shortTitle: 'Lean',
		title: 'Lean-formalized open problems',
		query: 'is:problem is:open is:formalized',
		sort: 'newest',
		description: 'Open problems stated formally in Lean 4 (including Formal Conjectures and TNLean).',
	},
	{
		id: 'math',
		shortTitle: 'Mathematics',
		title: 'Open mathematics problems',
		query: 'is:problem is:open cat:math',
		sort: 'newest',
		description: 'Open problems across algebra, geometry, topology, combinatorics, analysis, number theory, and logic.',
	},
	{
		id: 'physics',
		shortTitle: 'Physics',
		title: 'Open physics and quantum problems',
		query: 'is:problem is:open cat:physics',
		sort: 'newest',
		description: 'Open problems in quantum physics, condensed matter, high-energy theory, gravitation, astrophysics, and mathematical physics.',
	},
	{
		id: 'cs',
		shortTitle: 'Computer science',
		title: 'Open computer science problems',
		query: 'is:problem is:open cat:cs',
		sort: 'newest',
		description: 'Open problems in computational complexity, algorithms, logic, game theory, and coding theory.',
	},
	{
		id: 'partial',
		shortTitle: 'Partially solved',
		title: 'Partially solved problems',
		query: 'is:problem is:partial',
		sort: 'newest',
		description: 'Problems with partial progress or special cases settled while the general statement remains open.',
	},
	{
		id: 'cited',
		shortTitle: 'Most cited',
		title: 'Most cited problems',
		query: 'is:problem is:cited',
		sort: 'cited',
		description: 'Problems most frequently cited by papers and formalizations indexed on Delphi.',
	},
	{
		id: 'solved',
		shortTitle: 'Solved',
		title: 'Recently solved problems',
		query: 'is:problem is:solved',
		sort: 'newest',
		description: 'Problems settled in their original catalog or by an accepted answer in Delphi’s forum.',
	},
];

type Records = Awaited<ReturnType<typeof search>>['results'];
export type ProblemCatalogCount = { source: string; total: number; open: number; partial: number; solved: number };
export type ProblemCollectionCount = { slug: string; name: string; total: number; open: number; solved: number };
export type ProblemCounts = {
	total: number;
	open: number;
	partial: number;
	solved: number;
	formalized: number;
	checker: number;
	claimed_solved: number;
	disputed: number;
	prize: number;
	cited: number;
	discussed: number;
};
export type ProblemSection = ProblemSectionDef & { records: Records; total: number };
export type ProblemsHubData = {
	counts: ProblemCounts;
	catalogs: ProblemCatalogCount[];
	collections: ProblemCollectionCount[];
	subjects: SubjectNode[];
	formalizedSubjects: SubjectNode[];
	sections: ProblemSection[];
};

export function problemSectionHref(id: string): string {
	return !id || id === 'open' ? '/problems' : `/problems?tab=${encodeURIComponent(id)}`;
}

export function selectProblemSection(sections: readonly ProblemSection[], tab?: string): ProblemSection {
	const key = (tab ?? '').trim().toLowerCase();
	const matched = key ? sections.find((s) => s.id === key) : undefined;
	return matched ?? sections.find((s) => s.total > 0) ?? sections[0];
}

// Share a snapshot across catalog, subject, collection counts, and the browse sections.
// Keep statements and abstracts out of the scan, then load the selected IDs.
export async function problemsHub(db: Db, limit = 10): Promise<ProblemsHubData> {
	const compiler = new ProblemCompiler();
	const size = compiler.p(pageLimit(limit, SEARCH_PAGE));
	const pages = PROBLEM_SECTIONS.map(({ query, sort }, index) => {
		if (sort === 'cited') {
			return `(
		SELECT ${index} AS section, r.id, r.published, c.citations_count AS points, count(*) OVER ()::int AS total
		FROM problems r
		JOIN open_index.records c ON c.id = r.id
		WHERE c.citations_count > 0
		  AND r.id NOT IN (SELECT record_id FROM open_index.work_records WHERE work_id <> record_id)
		ORDER BY c.citations_count DESC, r.published DESC NULLS LAST, r.id LIMIT ${size}
	)`;
		}
		return `(
		SELECT ${index} AS section, r.id, r.published, 0::int AS points, count(*) OVER ()::int AS total
		FROM problems r WHERE ${compiler.tree(parse(query))}
		ORDER BY r.published DESC NULLS LAST, r.id LIMIT ${size}
	)`;
	}).join(' UNION ALL ');

	type CatalogRow = ProblemCatalogCount & {
		formalized: number;
		checker: number;
		claimed_solved: number;
		disputed: number;
		prize: number;
		cited: number;
		discussed: number;
	};
	type CollectionRow = { slug: string; total: number; open: number; solved: number };
	type Entry = { section: number; total: number; record: Record<string, unknown> };

	const {
		rows: [{ counts, subjectRows, formalizedSubjectRows, collectionRows, entries }],
	} = await db.query<{
		counts: CatalogRow[];
		subjectRows: SubjectCount[];
		formalizedSubjectRows: SubjectCount[];
		collectionRows: CollectionRow[];
		entries: Entry[];
	}>(
		`WITH problems AS MATERIALIZED (SELECT * FROM ${PROBLEMS} p),
		 enriched AS MATERIALIZED (
		   SELECT r.id, r.source, r.division, r.subject, r.formalized, r.status, r.accepted,
		          rec.citations_count, rec.discussed,
		          (rec.disputed OR coalesce((rec.record->'problem'->>'disputed')::boolean, false)) AS disputed,
		          lower(coalesce(rec.record->'problem'->>'collection', '')) AS collection,
		          coalesce((rec.record->'problem'->>'claimed_solved')::boolean, false) AS claimed_solved,
		          coalesce(rec.record->'problem'->>'verification', '') = 'checker' AS has_checker,
		          coalesce(rec.record->'problem'->>'prize', '') <> '' AS has_prize
		   FROM problems r
		   JOIN open_index.records rec ON rec.id = r.id
		   WHERE NOT r.gone
		 ),
		 catalogs AS (
		   SELECT source, count(*)::int AS total,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.open})::int AS open,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.partial})::int AS partial,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.solved})::int AS solved,
		          count(*) FILTER (WHERE formalized)::int AS formalized,
		          count(*) FILTER (WHERE has_checker)::int AS checker,
		          count(*) FILTER (WHERE claimed_solved)::int AS claimed_solved,
		          count(*) FILTER (WHERE disputed)::int AS disputed,
		          count(*) FILTER (WHERE has_prize)::int AS prize,
		          count(*) FILTER (WHERE citations_count > 0)::int AS cited,
		          count(*) FILTER (WHERE discussed > 0)::int AS discussed
		   FROM enriched r GROUP BY source
		 ),
		 subjects AS (
		   SELECT division, subject, count(*)::int AS n
		   FROM enriched WHERE division <> '' GROUP BY 1, 2
		 ),
		 formalized_subjects AS (
		   SELECT division, subject, count(*)::int AS n
		   FROM enriched WHERE formalized AND division <> '' GROUP BY 1, 2
		 ),
		 collections AS (
		   SELECT collection AS slug, count(*)::int AS total,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.open})::int AS open,
		          count(*) FILTER (WHERE ${PROBLEM_FILTER.solved})::int AS solved
		   FROM enriched r
		   WHERE collection <> ''
		   GROUP BY collection
		 ),
		 pages AS (${pages})
		 SELECT coalesce((SELECT json_agg(c ORDER BY c.total DESC, c.source) FROM catalogs c), '[]') AS counts,
		        coalesce((SELECT json_agg(s) FROM subjects s), '[]') AS "subjectRows",
		        coalesce((SELECT json_agg(fs) FROM formalized_subjects fs), '[]') AS "formalizedSubjectRows",
		        coalesce((SELECT json_agg(col ORDER BY col.total DESC, col.slug) FROM collections col), '[]') AS "collectionRows",
		        coalesce((SELECT json_agg(json_build_object('section', p.section, 'total', p.total, 'record', ${COMPACT_SERVED})
		                   ORDER BY p.section, p.points DESC, p.published DESC NULLS LAST, p.id)
		                  FROM pages p JOIN open_index.records r ON r.id = p.id), '[]') AS entries`,
		compiler.params,
	);

	const summary: ProblemCounts = {
		total: 0,
		open: 0,
		partial: 0,
		solved: 0,
		formalized: 0,
		checker: 0,
		claimed_solved: 0,
		disputed: 0,
		prize: 0,
		cited: 0,
		discussed: 0,
	};
	const catalogs = counts.map(({ formalized, checker, claimed_solved, disputed, prize, cited, discussed, ...catalog }) => {
		summary.total += catalog.total;
		summary.open += catalog.open;
		summary.partial += catalog.partial;
		summary.solved += catalog.solved;
		summary.formalized += formalized;
		summary.checker += checker;
		summary.claimed_solved += claimed_solved;
		summary.disputed += disputed;
		summary.prize += prize;
		summary.cited += cited;
		summary.discussed += discussed;
		return catalog;
	});
	const collections: ProblemCollectionCount[] = collectionRows
		.filter((c) => !CATALOG_MIRROR_COLLECTIONS.has(c.slug))
		.map((c) => ({ ...c, name: collectionName(c.slug) }));
	const subjects = subjectTree(subjectRows);
	const formalizedSubjects = subjectTree(formalizedSubjectRows);
	const sections = PROBLEM_SECTIONS.map((def, index) => {
		const selected = entries.filter((row) => row.section === index);
		const records = selected.map(({ record }) => ({
			...compact(record),
			links: { self: `/api/v1/records/${idPath(record.id)}` },
		}));
		return { ...def, total: selected[0]?.total ?? 0, records };
	});
	return { counts: summary, catalogs, collections, subjects, formalizedSubjects, sections };
}

export function problemsJsonLd(data: ProblemsHubData) {
	const unique = new Map(data.sections.flatMap((s) => s.records.map((r) => [String(r.id), r] as const)));
	return collectionPageJsonLd({
		id: `${SITE}/problems#collection`,
		additionalType: 'https://schema.org/DataCatalog',
		name: `Open problems · ${NAME}`,
		description: `Open, partially solved, and solved problems across mathematics, physics, computer science, and Lean formalization catalogs on ${NAME}.`,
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

	const collectionLines = data.collections.map((c) =>
		`- **${c.name}** (\`collection:${c.slug}\`): ${c.total} problems (${c.open} open, ${c.solved} solved) — ${SITE}/?q=${encodeURIComponent(`is:problem collection:${c.slug}`)}`).join('\n');

	const catalogLines = data.catalogs.map((c) =>
		`- **${source(c.source).name}** (\`source:${c.source}\`): ${c.total} problems (${c.open} open, ${c.partial} partial, ${c.solved} solved) — ${SITE}${source(c.source).href}`).join('\n');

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

> Searchable index of open conjectures, physics problems, computer science problems, and Lean-formalized problem catalogs on ${NAME}.

Total problems: ${data.counts.total} | Open: ${data.counts.open} | Partially solved: ${data.counts.partial} | Solved: ${data.counts.solved} | Lean-formalized: ${data.counts.formalized}
Web view: ${SITE}/problems | JSON search: ${SITE}/api/v1/find?q=is%3Aproblem+is%3Aopen&sort=newest | Atom: ${SITE}/log.atom?q=is%3Aproblem | Agent guide: ${SITE}/llms.txt

## Subjects (arXiv categories)

${subjectLines || 'No categorized problems indexed yet.'}

## Named problem collections

${collectionLines || 'No named problem collections indexed yet.'}

## Problem catalogs

${catalogLines || 'No problem catalogs indexed yet.'}

${sectionBlocks}

${UNTRUSTED_DATA_NOTE}
`;
}
