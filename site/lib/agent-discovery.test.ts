import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { AI_DISCOVERY, apiCatalog, apiSearchPath, DISCOVERY_QUERIES, feedPath, jsonLdText, llmsGuide, opensearchXml, searchPath, websiteJsonLd } from './agent-discovery.ts';
import { mcpServerCard } from './api/mcp-card.ts';
import { VERBS } from './api/openapi.ts';
import { aiPapersMarkdown, missionsMarkdown } from './records/discovery.ts';
import { problemSectionHref, problemsHub, problemsJsonLd, problemsMarkdown, selectProblemSection } from './records/problems.ts';
import { search } from './records/query.ts';
import { load } from './records/load.ts';
import { migratedDb } from './testing.ts';
import { SITE } from './view.ts';

test('discovery surfaces share valid web, API, and feed query URLs', () => {
	for (const definition of Object.values(DISCOVERY_QUERIES)) {
		for (const path of [searchPath(definition), apiSearchPath(definition), feedPath(definition)]) {
			const url = new URL(path, SITE);
			assert.equal(url.searchParams.get('q'), definition.query);
			assert.equal(url.searchParams.get('sort'), definition.sort);
		}
	}
	assert.equal(AI_DISCOVERY.example, `${SITE}${apiSearchPath(DISCOVERY_QUERIES.aiGenerated)}`);
});

test('website structured data exposes positioning, publisher, catalog, and search action', () => {
	const data = websiteJsonLd();
	assert.equal(data['@type'], 'WebSite');
	assert.equal(data.url, SITE);
	assert.match(String(data.description), /AI-generated, AI-assisted, and human–AI/);
	assert.match(JSON.stringify(data.potentialAction), /search_term_string/);
	assert.equal((data.publisher as Record<string, unknown>)['@type'], 'Organization');
	assert.equal((data.mainEntity as Record<string, unknown>)['@type'], 'DataCatalog');
	assert.equal(jsonLdText({ value: '</script><script>alert(1)</script>' }), '{"value":"\\u003c/script>\\u003cscript>alert(1)\\u003c/script>"}');
});

test('RFC 9727 api-catalog, OpenSearch XML, and MCP Server Card are well-formed and synced', () => {
	const catalog = apiCatalog('https://example.org');
	assert.equal(catalog.linkset.length, 2);
	assert.equal(catalog.linkset[0].anchor, 'https://example.org/api/v1');
	assert.equal(catalog.linkset[0]['service-desc']?.[0].href, 'https://example.org/api/v1/openapi.json');
	assert.equal(catalog.linkset[1].anchor, 'https://example.org/mcp');
	assert.equal(catalog.linkset[1].describedby?.[0].href, 'https://example.org/.well-known/mcp/server-card.json');

	const xml = opensearchXml('https://example.org');
	assert.match(xml, /<OpenSearchDescription /);
	assert.match(xml, /template="https:\/\/example\.org\/\?q=\{searchTerms\}&amp;sort=relevance"/);
	assert.match(xml, /template="https:\/\/example\.org\/api\/v1\/find\?q=\{searchTerms\}&amp;sort=relevance"/);

	const card = mcpServerCard('https://example.org');
	assert.equal(card.transport.type, 'streamable-http');
	assert.equal(card.transport.endpoint, 'https://example.org/mcp');
	assert.equal(card.authentication.required, false);
	assert.deepEqual(card.tools.map((t) => t.name), [...VERBS]);
	assert.equal(card.resources.length, 4);
	assert.equal(card.prompts.length, 3);
	assert.equal(card.discovery.collections.problems, 'https://example.org/problems');
	assert.equal(card.discovery.openApi, 'https://example.org/api/v1/openapi.json');
	assert.equal(card.discovery.apiCatalog, 'https://example.org/.well-known/api-catalog');
	assert.match(llmsGuide('https://example.org'), /delphi:\/\/problems/);
});

test('plain-text collection and mission mirrors include rich metadata for agents', () => {
	const md = aiPapersMarkdown([{
		...DISCOVERY_QUERIES.aiGenerated,
		total: 1,
		records: [{
			id: 'openai-math/Demo', source: 'openai-math', title: 'Demo Theorem',
			url: 'https://github.com/openai/math', published: '2026-10-10',
			authors: ['OpenAI'], origin: 'ai-generated', verified: true, discussed: 2, citations: 4,
			reception: { text: 'Verified independently in Lean.' },
		}],
	}]);
	assert.match(md, /Authors: OpenAI/);
	assert.match(md, /Status: AI-generated, machine-checked, 2 responses, 4 citations/);
	assert.match(md, /Reception: Verified independently in Lean\./);
	assert.match(md, /\/\.well-known\/mcp\/server-card\.json/);

	const missionsMd = missionsMarkdown({
		missions: [{
			id: 'github/org__repo', slug: 'repo', source: 'github', title: 'Spectral Gap Mission', authors: ['Org'],
			url: 'https://github.com/org/repo', repo: 'https://github.com/org/repo', published: '2026-12-01', citations: 3,
			mission: { kind: 'certification', title: 'Spectral Gap Mission', summary: 'Certify finite-volume gaps.', tasks: [{ id: 'task-1', title: 'Model A', paper: 'arxiv/2501.00001' }] },
			reproductions: { total: 1, reproduced: 0, partial: 0, discrepancy: 1, failed: 0, verified: 1 },
			forum_topics: [], task_claims: { 'task-1': [{ id: 9, title: 'Claim task-1', open: true, record_id: 'github/org__repo' }] }, handed_in: [],
		}],
		reproductions: [{
			id: 1, target_id: 'arxiv/2501.00001', target_title: 'Target Paper', library_id: 'github/org__repo', library_title: 'Repo',
			source_record_id: null, source_title: null, submitted_by: 'alice', outcome: 'discrepancy', verified: true,
			coverage: 'Table 2', discrepancy: 'Sign flip in Eq. 4', compute: '1x A100', runtime: '2m', artifact_url: 'https://example.org/pr/1',
			metrics: {}, updated_at: '2026-12-10T00:00:00Z',
		} as never, {
			id: 2, target_id: 'arxiv/1907.00847', target_title: 'Sensitivity Paper', library_id: null, library_title: null,
			source_record_id: null, source_title: null, submitted_by: '', outcome: 'discrepancy', verified: true,
			coverage: '1/1 goals disproved in Lean 4', discrepancy: 'Disproved in Lean 4: Lemma 2', compute: '', runtime: '',
			artifact_url: 'https://prove2.me/missions/m-1',
			metrics: {
				kind: 'formal', platform: 'prove2me', platform_label: 'Prove2me', mission_status: 'Disproved',
				toolchain: 'leanprover/lean4:v4.33.1',
				discrepancies: [{ id: 'disproved-t1', title: 'Disproved in Lean 4: Lemma 2', url: 'https://prove2.me/theorems/t1' }],
			},
			updated_at: '2026-12-11T00:00:00Z',
		} as never],
		counts: { missions: 1, open_tasks: 1, reproductions: 2, discrepancies: 2, formal: 1, experimental: 0, disproved: 1 },
	});
	assert.match(missionsMd, /### Spectral Gap Mission \(github\/org__repo\)/);
	assert.match(missionsMd, /`task-1` \(open problem\): Model A \[target: arxiv\/2501\.00001\] \(discussed in forum\/9\)/);
	assert.match(missionsMd, /discrepancy \(verified\)/);
	assert.match(missionsMd, /Sign flip in Eq\. 4/);
	assert.match(missionsMd, /disproved \(Lean-checked\) via Prove2me/);
	assert.match(missionsMd, /toolchain: leanprover\/lean4:v4\.33\.1/);
	assert.match(missionsMd, /\[Disproved in Lean 4: Lemma 2\]\(https:\/\/prove2\.me\/theorems\/t1\)/);
});

test('problemsHub aggregates problem catalogs and renders JSON-LD and Markdown', async () => {
	const db = await migratedDb();
	try {
		await load(db, [
			{
				id: 'iqoqi-oqp/demo-open', source: 'iqoqi-oqp', title: 'Open Quantum Problem',
				url: 'https://oqp.iqoqi.oeaw.ac.at/demo-open', division: 'physics', subject: 'quant-ph',
				problem: { status: 'open', collection: 'iqoqi-oqp', statement: 'Does the bound hold for all bipartite states?' },
			},
			{
				id: 'formal-conjectures/Demo', source: 'formal-conjectures', title: 'Formalized Open Conjecture',
				url: 'https://github.com/google-deepmind/formal-conjectures', division: 'math', subject: 'math.NT',
				formalized: true, problem: { status: 'open', collection: 'millennium', prize: '$1,000,000', statement: 'Every even n > 2...' },
			},
			{
				id: 'unsolvedmath/P-1', source: 'unsolvedmath', title: 'Partially Resolved Conjecture',
				url: 'https://huggingface.co/datasets/ulamai/UnsolvedMath?problem=P-1', division: 'cs', subject: 'cs.CC',
				problem: { status: 'partial', collection: 'kourovka', verification: 'checker', claimed_solved: true, statement: 'Known for k <= 3.' },
			},
		]);
		const data = await problemsHub(db, 10);
		assert.deepEqual(data.counts, {
			total: 3, open: 2, partial: 1, solved: 0, formalized: 1,
			checker: 1, claimed_solved: 1, disputed: 0, prize: 1, cited: 0, discussed: 0,
		});
		assert.equal(data.catalogs.length, 3);
		assert.deepEqual(data.collections.map((c) => c.slug), ['kourovka', 'millennium']);
		assert.equal(problemSectionHref('open'), '/problems');
		assert.equal(problemSectionHref('physics'), '/problems?tab=physics');
		assert.equal(selectProblemSection(data.sections).id, 'open');
		assert.equal(selectProblemSection(data.sections, 'physics').id, 'physics');
		assert.equal(selectProblemSection(data.sections, 'unknown').id, 'open');
		const md = problemsMarkdown(data);
		assert.match(md, /Total problems: 3 \| Open: 2 \| Partially solved: 1 \| Solved: 0 \| Lean-formalized: 1/);
		assert.match(md, /Millennium Prize Problems/);
		assert.match(md, /Does the bound hold for all bipartite states\?/);
		const ld = problemsJsonLd(data);
		assert.equal(ld['@type'], 'CollectionPage');
		assert.equal((ld.mainEntity as { numberOfItems: number }).numberOfItems, 3);
		assert.equal((await search(db, 'is:problem is:partial')).total, 1);
		assert.equal((await search(db, 'is:problem collection:millennium')).total, 1);
		assert.equal((await search(db, 'is:problem is:prize')).total, 1);
		assert.equal((await search(db, 'is:problem is:checker')).total, 1);
		assert.equal((await search(db, 'is:problem is:claimed-solved')).total, 1);
		const page = await problemsHub(db, 1);
		for (const section of page.sections) {
			const result = await search(db, section.query, { sort: section.sort, limit: 1 });
			assert.deepEqual([section.total, section.records], [result.total, result.results]);
		}
		await db.query(
			`UPDATE open_index.records SET record = jsonb_set(record, '{problem,status}', '"solved"') WHERE id = 'formal-conjectures/Demo'`,
		);
		await db.query("UPDATE open_index.records SET record = record - 'problem' WHERE id = 'iqoqi-oqp/demo-open'");
		// A response that questions a problem, and a citation of it, count without another write to the problem itself.
		await db.query(
			`UPDATE open_index.records SET citations_count = 2, record = record || '{"discussion": [{"url": "https://example.org/reply", "stance": "questions"}]}' WHERE id = 'unsolvedmath/P-1'`,
		);
		const answered = await problemsHub(db);
		assert.deepEqual(answered.sections.find((s) => s.id === 'cited')?.records.map((r) => r.id), ['unsolvedmath/P-1']);
		assert.deepEqual(answered.counts, {
			total: 2, open: 0, partial: 1, solved: 1, formalized: 1,
			checker: 1, claimed_solved: 1, disputed: 1, prize: 1, cited: 1, discussed: 1,
		});
		assert.equal((await search(db, 'is:open OR source:iqoqi-oqp')).total, 1);
		assert.equal((await search(db, 'NOT is:problem')).total, 1);
		await db.query("DELETE FROM open_index.records WHERE id IN ('formal-conjectures/Demo', 'unsolvedmath/P-1')");
		assert.equal((await search(db, 'is:problem')).total, 0);
	} finally {
		await db.close();
	}
});
