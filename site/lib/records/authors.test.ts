import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import {
	authorCitationSources, authorDirectory, authorKey, authorPath, authorProfile, authorProfileWithSources,
	cacheAuthorProfileByScope, hIndex, parseAuthorNames, parseAuthorWorkScope, recordAuthorLinks,
} from './authors.ts';
import { rebuildAuthorDirectory, refreshAuthorDirectory } from './author-refresh.ts';
import { authorWorkScopeLinks } from './author-pages.ts';
import { referencePage } from './references.ts';
import { sitemapAuthors } from './sitemap.ts';
import { load, type Item } from './load.ts';
import { allowRouteImports, migratedDb, useDb } from '#lib/testing.ts';
import { resolvePublicRoute } from '#lib/content-negotiation.ts';

const FIXTURE: Item[] = [
	{ id: 'arxiv/2001.00001', source: 'arxiv', title: 'First cited human paper', authors: ['Lovelace, Ada', 'OpenAI', 'The Formal Conjectures Authors'], url: 'https://arxiv.org/abs/2001.00001', published: '2020-01-01', category: 'research' },
	{ id: 'arxiv/2001.00002', source: 'arxiv', title: 'Second cited human paper', authors: ['Ada Lovelace', 'Alan Turing'], url: 'https://arxiv.org/abs/2001.00002', published: '2020-02-01', category: 'research' },
	{ id: 'arxiv/2001.00003', source: 'arxiv', title: 'Uncited human paper', authors: ['Grace Hopper'], url: 'https://arxiv.org/abs/2001.00003', published: '2020-03-01', category: 'research' },
	{ id: 'arxiv/2612.00099', source: 'arxiv', title: 'Uncited bulk arXiv homonym paper', authors: ['Ada Lovelace'], url: 'https://arxiv.org/abs/2612.00099', published: '2026-12-10', category: 'research' },
	{
		id: 'openai-math/First-Result',
		source: 'openai-math',
		title: 'First OpenAI result',
		authors: ['OpenAI'],
		url: 'https://github.com/openai/math/tree/main/preprints/First-Result',
		published: '2026-10-01',
		category: 'research',
		origin: 'ai-generated',
		family: '001',
		family_title: 'First result family',
		subject: 'math.NT',
		ai_providers: ['anthropic', 'openai'],
		ai_model_ids: ['claude-opus-5.5', 'gpt-6.3-astra', 'codex'],
	},
	{ id: 'openai-math/Second-Result', source: 'openai-math', title: 'Second OpenAI result', authors: ['OpenAI'], url: 'https://github.com/openai/math/tree/main/preprints/Second-Result', published: '2026-11-01', category: 'research', origin: 'ai-generated', family: '002', family_title: 'Second result family', subject: 'cs.CC' },
	{ id: 'hexagon/2612.00001', source: 'hexagon', title: 'Hexagon result', authors: ['Hexagon'], url: 'https://hexagonmath.org/abs/2612.00001', published: '2026-12-01', category: 'research', origin: 'ai-generated' },
	{ id: 'github/turing__lean-notes', source: 'github', title: 'Turing Lean Notes', authors: ['Alan Turing'], url: 'https://github.com/turing/lean-notes', published: '2026-12-05', category: 'research' },
];

test('inserting records fills the author relation', async () => {
	const db = await migratedDb();
	for (const item of FIXTURE) await db.query(
		`INSERT INTO open_index.records (id, source, url, title, authors, record, content_hash)
		 VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7)`,
		[item.id, item.source, item.url, item.title, item.authors?.join('; ') ?? '', JSON.stringify(item), item.id],
	);
	const counts = (await db.query<{ authors: number; authorships: number }>(
		'SELECT (SELECT count(*)::int FROM open_index.authors) AS authors, (SELECT count(*)::int FROM open_index.record_authors) AS authorships',
	)).rows[0];
	assert.deepEqual(counts, { authors: 6, authorships: 11 });
	await db.close();
});

describe('author citation profiles', () => {
	let db: PGlite;
	before(async () => {
		db = await migratedDb();
		await load(db, FIXTURE);
		await db.query(
			`INSERT INTO open_index.citations
			   (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at)
			 VALUES
			   ('openai-math/First-Result', 'openai-math/First-Result', 'openai-math', 'arxiv/2001.00001', 'cites', false, true, 'bibtex', '2026-10-01'),
			   ('openai-math/First-Result', 'openai-math/First-Result', 'openai-math', 'arxiv/2001.00001', 'background', false, true, 'bibtex', '2026-10-01'),
			   ('openai-math/Second-Result', 'openai-math/Second-Result', 'openai-math', 'arxiv/2001.00001', 'cites', false, true, 'bibtex', '2026-11-01'),
			   ('openai-math/Second-Result', 'openai-math/Second-Result', 'openai-math', 'openai-math/First-Result', 'cites', true, true, 'bibtex', '2026-11-01'),
			   ('openai-math/First-Result', 'openai-math/First-Result', 'openai-math', 'arxiv/2001.00002', 'cites', false, true, 'bibtex', '2026-10-01'),
			   ('hexagon/2612.00001', 'hexagon/2612.00001', 'hexagon', 'arxiv/2001.00001', 'cites', false, true, 'hexagon_api', '2026-12-01'),
			   ('arxiv/2612.99999', NULL, 'arxiv', 'arxiv/2001.00001', 'cites', false, true, 'arxiv_html', '2026-12-02')`,
		);
		await db.query(
			`INSERT INTO open_index.record_references
			   (citing_id, ref_index, raw_text, parsed, target_id, target_url, resolved_id, relation, extractor, match_method, confidence)
			 VALUES
			   ('openai-math/First-Result', 0, 'Ada Lovelace, first cited paper', '{"title":"First cited human paper"}', 'arxiv/2001.00001', 'https://arxiv.org/abs/2001.00001', 'arxiv/2001.00001', 'cites', 'bibtex', 'id', 1),
			   ('openai-math/First-Result', 1, 'Ada Lovelace and Alan Turing, second paper', '{"title":"Second cited human paper"}', 'arxiv/2001.00002', 'https://arxiv.org/abs/2001.00002', 'arxiv/2001.00002', 'cites', 'bibtex', 'id', 1),
			   ('openai-math/Second-Result', 0, 'Ada Lovelace, first cited paper', '{"title":"First cited human paper"}', 'arxiv/2001.00001', 'https://arxiv.org/abs/2001.00001', 'arxiv/2001.00001', 'cites', 'bibtex', 'id', 1),
			   ('openai-math/Second-Result', 1, 'OpenAI, first result', '{"title":"First OpenAI result"}', 'openai-math/First-Result', NULL, 'openai-math/First-Result', 'cites', 'bibtex', 'id', 1),
			   ('openai-math/Second-Result', 2, 'A work not yet indexed', '{}', NULL, NULL, NULL, 'cites', 'bibtex', NULL, 1)`,
		);
	});

	test('a citing work naming two versions counts once per distinct citation in version coverage', async () => {
		const profile = await authorProfileWithSources(db, 'ada-lovelace');
		assert.ok(profile);
		assert.equal(profile.citingModels.covered, 2);
		assert.deepEqual(
			profile.citingModels.versions,
			['claude-opus-5.5', 'gpt-6.3-astra'].map((id) => ({
				id,
				count: 2,
				sources: { 'openai-math': 2 },
				months: { '2026-10': 2 },
			})),
		);
		const hexagon = await authorProfileWithSources(db, 'ada-lovelace', { source: 'hexagon' });
		assert.deepEqual(hexagon?.citingModels, { covered: 0, versions: [] });
	});

	test('compact public pages follow the same author scope, work order and reference status as HTML', async () => {
		allowRouteImports();
		const { GET } = await import('#app/read/route.ts');
		useDb(db);
		try {
			const read = async (path: string, search: string) => {
				const { json } = resolvePublicRoute(path, search);
				const response = await GET(new Request(new URL(json!, 'https://example.org')));
				assert.equal(response.status, 200);
				return response.json();
			};
			const directory = await read('/authors', '?kind=person&source=hexagon');
			assert.deepEqual(
				directory.results.map((r: { name: string }) => r.name),
				['Ada Lovelace'],
			);
			const url = new URL(directory.results[0].url);
			const ada = await read(url.pathname, url.search);
			assert.equal(ada.author.citations, 1);
			const lab = await read('/authors/openai', '?works=ai-generated&sort=newest');
			assert.deepEqual(
				lab.results.map((r: { id: string }) => r.id),
				['openai-math/Second-Result', 'openai-math/First-Result'],
			);
			const references = await read('/r/openai-math/Second-Result/references', '?status=unresolved');
			assert.equal(references.total, 1);
			assert.equal(references.results[0].resolved_id, null);
			assert.equal(references.results[0].title, 'A work not yet indexed');
			assert.equal(resolvePublicRoute('/authors', '?_rsc=1').text, undefined);
			assert.equal(resolvePublicRoute('/authors/openai', '?view=references').json, undefined);
		} finally {
			useDb();
		}
	});

	test('normalizes person names and classifies entities in SQL', async () => {
		assert.deepEqual(parseAuthorNames('Lovelace, Ada; Alan Turing; Michael Reale, Ph.D.; John Smith, Jr.'), [
			'Ada Lovelace', 'Alan Turing', 'Michael Reale', 'John Smith Jr.',
		]);
		assert.equal(authorKey('José Álvarez'), 'jose-alvarez');
		const rows = (await db.query<{ name: string; clean: string; key: string; kind: string }>(
			`SELECT name, open_index.normalize_author_name(name) AS clean,
			        open_index.author_key(name) AS key, open_index.author_kind(name) AS kind
			 FROM (VALUES
			   ('Lovelace, Ada'),
			   ('A.-A. Le Blanc'),
			   ('José Álvarez'),
			   ('Michael Reale, Ph.D.'),
			   ('John Smith, Jr.'),
			   ('Daniel Spector (NTNU, Taipei)'),
			   ('with AI assistance Kevin Buehler (GitHub: Kbuehler17)'),
			   ('Eonwoo Yoo (yooeonwoo)'),
			   ('Qiyuan (Alex) Gu'),
			   ('László Székelyhidi,'),
			   ('Dr. András Pongrácz'),
			   ('Jarosław Buczy{ń}ski'),
			   ('Andrew Granville with Claude'),
			   ('Jonathan 𝑓(n) Reed'),
			   ('Codex (OpenAI)'),
			   ('OpenAI Codex'),
			   ('Claude'),
			   ('Claude Duhr'),
			   ('Jiangdong Ai'),
			   ('leanprover-community'),
			   ('Nous Research'),
			   ('OpenAI'),
			   ('Example Collaboration'),
			   ('The Formal Conjectures Authors'),
			   ('Anonymous')
			 ) AS x(name)`,
		)).rows;
		assert.deepEqual(rows, [
			{ name: 'Lovelace, Ada', clean: 'Ada Lovelace', key: 'ada-lovelace', kind: 'person' },
			{ name: 'A.-A. Le Blanc', clean: 'A.-A. Le Blanc', key: 'a-a-le-blanc', kind: 'person' },
			{ name: 'José Álvarez', clean: 'José Álvarez', key: 'jose-alvarez', kind: 'person' },
			{ name: 'Michael Reale, Ph.D.', clean: 'Michael Reale', key: 'michael-reale', kind: 'person' },
			{ name: 'John Smith, Jr.', clean: 'John Smith Jr.', key: 'john-smith-jr', kind: 'person' },
			{ name: 'Daniel Spector (NTNU, Taipei)', clean: 'Daniel Spector', key: 'daniel-spector', kind: 'person' },
			{ name: 'with AI assistance Kevin Buehler (GitHub: Kbuehler17)', clean: 'Kevin Buehler', key: 'kevin-buehler', kind: 'person' },
			{ name: 'Eonwoo Yoo (yooeonwoo)', clean: 'Eonwoo Yoo', key: 'eonwoo-yoo', kind: 'person' },
			{ name: 'Qiyuan (Alex) Gu', clean: 'Qiyuan Gu', key: 'qiyuan-gu', kind: 'person' },
			{ name: 'László Székelyhidi,', clean: 'László Székelyhidi', key: 'laszlo-szekelyhidi', kind: 'person' },
			{ name: 'Dr. András Pongrácz', clean: 'András Pongrácz', key: 'andras-pongracz', kind: 'person' },
			{ name: 'Jarosław Buczy{ń}ski', clean: 'Jarosław Buczyński', key: 'jarosław-buczynski', kind: 'person' },
			{ name: 'Andrew Granville with Claude', clean: 'Andrew Granville', key: 'andrew-granville', kind: 'person' },
			{ name: 'Jonathan 𝑓(n) Reed', clean: 'Jonathan 𝑓(n) Reed', key: 'jonathan-f-n-reed', kind: 'person' },
			{ name: 'Codex (OpenAI)', clean: 'Codex (OpenAI)', key: 'codex-openai', kind: 'software-agent' },
			{ name: 'OpenAI Codex', clean: 'OpenAI Codex', key: 'openai-codex', kind: 'software-agent' },
			{ name: 'Claude', clean: 'Claude', key: 'claude', kind: 'software-agent' },
			{ name: 'Claude Duhr', clean: 'Claude Duhr', key: 'claude-duhr', kind: 'person' },
			{ name: 'Jiangdong Ai', clean: 'Jiangdong Ai', key: 'jiangdong-ai', kind: 'person' },
			{ name: 'leanprover-community', clean: 'leanprover-community', key: 'leanprover-community', kind: 'organization' },
			{ name: 'Nous Research', clean: 'Nous Research', key: 'nous-research', kind: 'organization' },
			{ name: 'OpenAI', clean: 'OpenAI', key: 'openai', kind: 'organization' },
			{ name: 'Example Collaboration', clean: 'Example Collaboration', key: 'example-collaboration', kind: 'organization' },
			{ name: 'The Formal Conjectures Authors', clean: 'The Formal Conjectures Authors', key: 'the-formal-conjectures-authors', kind: 'organization' },
			{ name: 'Anonymous', clean: 'Anonymous', key: 'anonymous', kind: 'unknown' },
		]);
	});

	test('stores ordered structured bylines with shared canonical entities', async () => {
		const bylines = await recordAuthorLinks(db, ['arxiv/2001.00001']);
		assert.deepEqual(bylines.get('arxiv/2001.00001'), [
			{ record_id: 'arxiv/2001.00001', key: 'ada-lovelace', name: 'Ada Lovelace', kind: 'person', position: 1, has_profile: true },
			{ record_id: 'arxiv/2001.00001', key: 'openai', name: 'OpenAI', kind: 'organization', position: 2, has_profile: true },
			{ record_id: 'arxiv/2001.00001', key: 'the-formal-conjectures-authors', name: 'The Formal Conjectures Authors', kind: 'organization', position: 3, has_profile: true },
		]);
		const uncited = await recordAuthorLinks(db, ['arxiv/2001.00003']);
		assert.deepEqual(uncited.get('arxiv/2001.00003'), [
			{ record_id: 'arxiv/2001.00003', key: 'grace-hopper', name: 'Grace Hopper', kind: 'person', position: 1, has_profile: false },
		]);
	});

	test('synchronizes authorship when a record byline changes or is deleted', async () => {
		await db.query("UPDATE open_index.records SET authors = 'Grace Hopper; OpenAI' WHERE id = 'arxiv/2001.00003'");
		const updated = await recordAuthorLinks(db, ['arxiv/2001.00003']);
		assert.deepEqual(updated.get('arxiv/2001.00003')?.map((author) => [author.key, author.kind, author.position]), [
			['grace-hopper', 'person', 1], ['openai', 'organization', 2],
		]);
		await db.query("DELETE FROM open_index.records WHERE id = 'arxiv/2001.00003'");
		assert.equal((await recordAuthorLinks(db, ['arxiv/2001.00003'])).size, 0);
	});

	test('registry stacks retain the month of distinct citing works and omit undated citations', async () => {
		await db.query(`INSERT INTO open_index.citations
			(citing_key, citing_source, cited_id, relation, eligible, extractor, cited_at) VALUES
			('github/test__example', 'github', 'arxiv/2001.00001', 'uses', true, 'github_readme', '2026-11-18'),
			('github/test__undated', 'github', 'arxiv/2001.00001', 'uses', true, 'github_readme', NULL)`);
		try {
			const bundle = await authorProfileWithSources(db, 'openai');
			assert.ok(bundle);
			for (const [month, total] of Object.entries(bundle.profile.monthly)) {
				assert.equal(
					Object.values(bundle.monthlyBySource).reduce((sum, dates) => sum + (dates[month] ?? 0), 0),
					total,
				);
			}
			assert.deepEqual(bundle.monthlyBySource, {
				'openai-math': { '2026-10': 1, '2026-11': 2 },
				github: { '2026-11': 1 },
				hexagon: { '2026-12': 1 },
			});
			assert.equal(bundle.allCitingSources.github, 2);
			assert.equal(bundle.profile.citations, 6);
		} finally {
			await db.query("DELETE FROM open_index.citations WHERE citing_key IN ('github/test__example', 'github/test__undated')");
		}
	});

	test('computes h-index from per-work citation counts', () => {
		assert.equal(hIndex([10, 8, 8, 2, 1]), 3);
		assert.equal(hIndex([4, 4, 4, 4]), 4);
		assert.equal(hIndex([1, 1, 1]), 1);
		assert.equal(hIndex([0, 0]), 0);
	});

	test('aggregates distinct AI citations for people and excludes uncited people', async () => {
		const ada = await authorProfile(db, 'ada-lovelace');
		assert.ok(ada);
		assert.equal(ada.kind, 'person');
		assert.equal(ada.aiAuthor, false);
		assert.equal(ada.name, 'Ada Lovelace');
		assert.equal(ada.citations, 4);
		assert.equal(ada.workCount, 2);
		assert.equal(ada.aiWorks, 0);
		assert.equal(ada.hIndex, 1);
		assert.equal(ada.i10Index, 0);
		assert.deepEqual(ada.citingSources, { hexagon: 1, 'openai-math': 3 });
		assert.deepEqual(ada.yearly, { 2026: 4 });
		assert.deepEqual(ada.monthly, { '2026-10': 2, '2026-11': 1, '2026-12': 1 });
		// Uncited general arXiv records (e.g. bulk-harvested homonyms) are excluded from AI works and profile publications.
		assert.deepEqual(ada.works.map((w) => [w.id, w.citations]), [
			['arxiv/2001.00001', 3],
			['arxiv/2001.00002', 1],
		]);
		assert.deepEqual(ada.works[0].authors, ['Ada Lovelace', 'OpenAI', 'The Formal Conjectures Authors']);
		assert.deepEqual(ada.coauthors, [{ key: 'alan-turing', name: 'Alan Turing', works: 1 }]);
		assert.equal(await authorProfile(db, 'grace-hopper'), null);

		// Uncited AI-source works (e.g. GitHub/Lean repos) still count toward aiWorks and appear on the profile.
		const turing = await authorProfile(db, 'alan-turing');
		assert.ok(turing);
		assert.equal(turing.workCount, 1);
		assert.equal(turing.aiWorks, 1);
		assert.deepEqual(turing.works.map((w) => [w.id, w.citations]), [
			['arxiv/2001.00002', 1],
			['github/turing__lean-notes', 0],
		]);
	});

	test('builds unified Google-Scholar AI profiles for organizations including self-citations and outgoing citations', async () => {
		const openai = await authorProfile(db, 'openai');
		assert.ok(openai);
		assert.equal(openai.kind, 'organization');
		assert.equal(openai.aiAuthor, true);
		assert.equal(openai.citations, 4);
		assert.equal(openai.hIndex, 1);
		assert.equal(openai.i10Index, 0);
		assert.equal(openai.workCount, 2);
		assert.equal(openai.aiWorks, 2);
		assert.deepEqual(openai.citingSources, { 'openai-math': 3, hexagon: 1 });
		assert.deepEqual(openai.yearly, { 2026: 4 });
		assert.deepEqual(openai.monthly, { '2026-10': 1, '2026-11': 2, '2026-12': 1 });
		assert.deepEqual(openai.sources, ['arxiv', 'openai-math']);
		assert.deepEqual(openai.works.map((w) => [w.id, w.citations]), [
			['arxiv/2001.00001', 3],
			['openai-math/First-Result', 1],
			['openai-math/Second-Result', 0],
		]);
		assert.equal(openai.references, 4);
		assert.equal(openai.bibliographyReferences, 5);
		assert.equal(openai.resolvedBibliographyReferences, 4);
		assert.equal(openai.works.find((work) => work.id === 'openai-math/Second-Result')?.referenceCount, 3);
		assert.equal(openai.works.find((work) => work.id === 'openai-math/Second-Result')?.resolvedReferenceCount, 2);
		assert.equal(openai.citedAuthorCount, 4);
		// Outgoing citations count distinct (citing_key, cited_id) edges, matching each target's source-filtered profile.
		assert.deepEqual(openai.citedAuthors, [
			{ key: 'ada-lovelace', name: 'Ada Lovelace', kind: 'person', aiAuthor: false, citations: 3, works: 2 },
			{ key: 'openai', name: 'OpenAI', kind: 'organization', aiAuthor: true, citations: 3, works: 2 },
			{ key: 'the-formal-conjectures-authors', name: 'The Formal Conjectures Authors', kind: 'organization', aiAuthor: false, citations: 2, works: 1 },
			{ key: 'alan-turing', name: 'Alan Turing', kind: 'person', aiAuthor: false, citations: 1, works: 1 },
		]);
		for (const cited of openai.citedAuthors) {
			assert.ok(cited.citations >= cited.works);
			const target = await authorProfile(db, cited.key, { source: 'openai-math' });
			assert.equal(cited.citations, target?.citations);
		}

		// Organizations can also be filtered by citing source while keeping allCitingSources intact.
		const filtered = await authorProfileWithSources(db, 'openai', { source: 'hexagon' });
		assert.ok(filtered);
		assert.equal(filtered.profile.citations, 1);
		assert.equal(filtered.profile.workCount, 1);
		assert.equal(filtered.profile.aiWorks, 2);
		assert.deepEqual(filtered.profile.works.map((w) => w.id), ['arxiv/2001.00001']);
		assert.deepEqual(filtered.allCitingSources, { 'openai-math': 3, hexagon: 1 });
		assert.deepEqual(filtered.monthlyBySource, { hexagon: { '2026-12': 1 } });

		// Uncited organizations still resolve with their authored works and outgoing references.
		const hexagon = await authorProfile(db, 'hexagon');
		assert.ok(hexagon);
		assert.equal(hexagon.citations, 0);
		assert.equal(hexagon.workCount, 0);
		assert.equal(hexagon.aiWorks, 1);
		assert.equal(hexagon.references, 1);
		assert.equal(hexagon.citedAuthorCount, 3);
	});

	test('filters organizations by release, result family, and field and preserves raw bibliography evidence', async () => {
		const scoped = await authorProfileWithSources(db, 'openai', { release: '2026-10', family: '001', field: 'math.NT' });
		assert.ok(scoped);
		assert.equal(scoped.profile.works.length, 1);
		assert.equal(scoped.profile.works[0].id, 'openai-math/First-Result');
		assert.equal(scoped.profile.works[0].familyTitle, 'First result family');
		assert.equal(scoped.profile.citations, 1);
		assert.equal(scoped.profile.references, 2);
		assert.equal(scoped.profile.bibliographyReferences, 2);
		assert.equal(scoped.profile.resolvedBibliographyReferences, 2);
		assert.deepEqual(scoped.profile.releaseOptions.map((option) => option.value), ['2026-11', '2026-10', '2020-01']);
		assert.deepEqual(scoped.profile.familyOptions.map((option) => option.value), ['002', '001']);
		assert.deepEqual(scoped.profile.fieldOptions.map((option) => option.value), ['cs.CC', 'math.NT']);
		assert.deepEqual(scoped.allCitingSources, { 'openai-math': 3, hexagon: 1 });
		assert.deepEqual(scoped.scopeCounts, { all: 1, nonArxiv: 1, aiGenerated: 1 });

		// Work-scope pill URLs preserve active publication filters so destinations match displayed counts.
		const scope = { release: '2026-10', family: '001', field: 'math.NT' };
		const pills = authorWorkScopeLinks('openai', scope, scoped.scopeCounts);
		assert.deepEqual(
			pills.map(({ works, count, href, active }) => ({ works, count, href, active })),
			[
				{ works: '', count: 1, href: '/authors/openai?release=2026-10&family=001&field=math.NT', active: true },
				{ works: 'non-arxiv', count: 1, href: '/authors/openai?works=non-arxiv&release=2026-10&family=001&field=math.NT', active: false },
				{ works: 'ai-generated', count: 1, href: '/authors/openai?works=ai-generated&release=2026-10&family=001&field=math.NT', active: false },
			],
		);
		for (const pill of pills) {
			const params = new URL(pill.href, 'https://delphi.science').searchParams;
			const target = await authorProfileWithSources(db, 'openai', {
				source: params.get('source') ?? '',
				works: parseAuthorWorkScope(params.get('works') ?? ''),
				release: params.get('release') ?? '',
				family: params.get('family') ?? '',
				field: params.get('field') ?? '',
			});
			assert.equal(target?.profile.citations, pill.count);
		}
		assert.equal(
			authorPath('openai', { source: 'openai-math', works: 'ai-generated', release: '2026-10', family: '001', field: 'math.NT' }),
			'/authors/openai?source=openai-math&works=ai-generated&release=2026-10&family=001&field=math.NT',
		);
		assert.equal(authorPath('openai', 'openai-math', 'non-arxiv'), '/authors/openai?source=openai-math&works=non-arxiv');
		assert.deepEqual(authorWorkScopeLinks('ada-lovelace', {}, { all: 4, nonArxiv: 0, aiGenerated: 0 }), []);
	});

	test('unpacks author profile scopes into primitive cache arguments for reference-equality deduplication', () => {
		// Mimics React.cache: compares each argument by Object.is (SameValueZero via Map), never deep-comparing objects.
		type TrieNode<R> = { children: Map<unknown, TrieNode<R>>; hasValue: boolean; value?: R };
		const reactLikeCache = <Args extends unknown[], R>(fn: (...args: Args) => R) => {
			const root: TrieNode<R> = { children: new Map(), hasValue: false };
			return (...args: Args): R => {
				let node = root;
				for (const arg of args) {
					let next = node.children.get(arg);
					if (!next) {
						next = { children: new Map(), hasValue: false };
						node.children.set(arg, next);
					}
					node = next;
				}
				if (!node.hasValue) {
					node.value = fn(...args);
					node.hasValue = true;
				}
				return node.value as R;
			};
		};

		// Sanity check: the reference-equality cache misses on distinct object literals.
		let objectCalls = 0;
		const cachedByObject = reactLikeCache((_key: string, _scope: { source?: string }) => ++objectCalls);
		assert.equal(cachedByObject('openai', { source: 'openai-math' }), 1);
		assert.equal(cachedByObject('openai', { source: 'openai-math' }), 2);

		const seenArgTypes: string[][] = [];
		let loadCalls = 0;
		const cached = cacheAuthorProfileByScope(
			(key, scope) => ({ call: ++loadCalls, key, scope }),
			(fn) =>
				reactLikeCache((...args) => {
					seenArgTypes.push(args.map((arg) => typeof arg));
					return fn(...args);
				}),
		);

		const scopeA = { source: 'openai-math', works: 'non-arxiv' as const, release: '2026-10', family: '001', field: 'math.NT' };
		const scopeB = { source: 'openai-math', works: 'non-arxiv' as const, release: '2026-10', family: '001', field: 'math.NT' };
		assert.notEqual(scopeA, scopeB);
		const first = cached('openai', scopeA);
		const second = cached('openai', scopeB);
		assert.strictEqual(first, second);
		assert.equal(loadCalls, 1);
		assert.deepEqual(first.scope, scopeA);

		// Omitted, empty, and all-blank scopes normalize to the exact same primitive arguments.
		const d1 = cached('openai');
		const d2 = cached('openai', {});
		const d3 = cached('openai', { source: '', works: '', release: '', family: '', field: '' });
		assert.strictEqual(d1, d2);
		assert.strictEqual(d2, d3);
		assert.equal(loadCalls, 2);

		// Changing any scope dimension misses the cache and forwards the updated value.
		assert.equal(cached('openai', { ...scopeA, field: 'cs.CC' }).call, 3);
		assert.equal(cached('openai', { ...scopeA, family: '002' }).call, 4);
		assert.equal(cached('openai', { ...scopeA, release: '2026-11' }).call, 5);
		assert.equal(cached('openai', { ...scopeA, works: 'ai-generated' }).call, 6);
		assert.equal(cached('openai', { ...scopeA, source: 'hexagon' }).call, 7);
		assert.ok(seenArgTypes.every((types) => types.length === 6 && types.every((t) => t === 'string')));
	});

	test('paginates raw evidence after filtering resolution while preserving the full bibliography counts', async () => {
		const id = 'openai-math/Second-Result';
		const first = await referencePage(db, id, '', 1, 2);
		assert.ok(first);
		assert.equal(first.title, 'Second OpenAI result');
		assert.deepEqual([first.total, first.resolved, first.matching, first.pages], [3, 2, 3, 2]);
		assert.deepEqual(
			first.entries.map((r) => r.ref_index),
			[0, 1],
		);
		assert.equal(first.entries[1].resolved_title, 'First OpenAI result');
		const last = await referencePage(db, id, 'resolved', 999, 1);
		assert.ok(last);
		assert.deepEqual([last.page, last.matching, last.entries[0].ref_index], [2, 2, 1]);
		const pending = await referencePage(db, id, 'unresolved', 5, 2);
		assert.ok(pending);
		assert.deepEqual([pending.total, pending.resolved, pending.matching, pending.page], [3, 2, 1, 1]);
		assert.equal(pending.entries[0].raw_text, 'A work not yet indexed');
		assert.equal(pending.entries[0].resolved_id, null);
		const empty = await referencePage(db, 'arxiv/2001.00001', '', 3, 2);
		assert.ok(empty);
		assert.deepEqual([empty.entries, empty.page, empty.pages], [[], 1, 1]);
		assert.equal(await referencePage(db, 'missing/id', '', 1, 2), null);
	});

	test('directory and profile share one single source of truth across every author and organization', async () => {
		const all = await authorDirectory(db, { sort: 'citations' });
		assert.equal(all.total, 4);
		assert.deepEqual(all.profiles.map((p) => [p.key, p.kind, p.aiAuthor, p.citations, p.workCount, p.aiWorks]), [
			['openai', 'organization', true, 4, 2, 2],
			['ada-lovelace', 'person', false, 4, 2, 0],
			['the-formal-conjectures-authors', 'organization', false, 3, 1, 0],
			['alan-turing', 'person', false, 1, 1, 1],
		]);

		for (const summary of all.profiles) {
			const profile = await authorProfile(db, summary.key);
			assert.ok(profile, `missing profile for ${summary.key}`);
			assert.equal(profile.name, summary.name);
			assert.equal(profile.kind, summary.kind);
			assert.equal(profile.aiAuthor, summary.aiAuthor);
			assert.equal(profile.citations, summary.citations);
			assert.equal(profile.hIndex, summary.hIndex);
			assert.equal(profile.i10Index, summary.i10Index);
			assert.equal(profile.workCount, summary.workCount);
			assert.equal(profile.aiWorks, summary.aiWorks);
			assert.deepEqual(profile.citingSources, summary.citingSources);
			assert.deepEqual(profile.monthly, summary.monthly);
			assert.equal(profile.works.reduce((sum, w) => sum + w.citations, 0), profile.citations);
			assert.equal(Object.values(profile.citingSources).reduce((sum, c) => sum + c, 0), profile.citations);
			assert.equal(Object.values(profile.monthly).reduce((sum, c) => sum + c, 0), profile.citations);
		}

		// Sorting by AI works ranks AI/formal-math/software authors ahead of authors with only bulk arXiv records.
		const byAiWorks = await authorDirectory(db, { sort: 'works' });
		assert.deepEqual(byAiWorks.profiles.map((p) => [p.key, p.aiWorks, p.workCount]), [
			['openai', 2, 2],
			['alan-turing', 1, 1],
			['ada-lovelace', 0, 2],
			['the-formal-conjectures-authors', 0, 1],
		]);
		const byCitedWorks = await authorDirectory(db, { sort: 'cited-works' });
		assert.deepEqual(byCitedWorks.profiles.map((p) => [p.key, p.workCount, p.aiWorks]), [
			['openai', 2, 2],
			['ada-lovelace', 2, 0],
			['the-formal-conjectures-authors', 1, 0],
			['alan-turing', 1, 1],
		]);

		const ai = await authorDirectory(db, { kind: 'ai' });
		assert.deepEqual(ai.profiles.map((p) => p.key), ['openai']);
		const people = await authorDirectory(db, { kind: 'person', limit: 1, sort: 'citations' });
		assert.equal(people.total, 2);
		assert.equal(people.pages, 2);
		assert.equal(people.page, 1);
		assert.deepEqual(people.profiles.map((person) => person.key), ['ada-lovelace']);
		assert.equal(people.profiles[0].citations, 4);
		assert.equal(people.profiles[0].workCount, 2);
		const second = await authorDirectory(db, { kind: 'person', limit: 1, page: 2, sort: 'citations' });
		assert.deepEqual(second.profiles.map((person) => person.key), ['alan-turing']);
		const beyondEnd = await authorDirectory(db, { kind: 'person', limit: 1, page: 20, sort: 'citations' });
		assert.equal(beyondEnd.page, 2);
		assert.deepEqual(beyondEnd.profiles.map((person) => person.key), ['alan-turing']);
		const orgs = await authorDirectory(db, { kind: 'organization' });
		assert.deepEqual(orgs.profiles.map((p) => p.key), ['the-formal-conjectures-authors']);
		const named = await authorDirectory(db, { q: 'ada lovelace' });
		assert.deepEqual(named.profiles.map((person) => person.key), ['ada-lovelace']);
		const hexagon = await authorDirectory(db, { source: 'hexagon', kind: 'person' });
		assert.equal(hexagon.total, 1);
		assert.deepEqual(hexagon.profiles[0].citingSources, { hexagon: 1 });
		assert.deepEqual(hexagon.profiles[0].monthly, { '2026-12': 1 });
		assert.equal((await authorDirectory(db, { source: 'unknown' })).total, 0);
	});

	test('directory refreshes once across filters, ignores votes and replaces removed citations after serving a complete page', async () => {
		const directory = () => authorDirectory(db, { source: 'hexagon' });
		const old = await directory();
		assert.ok(old.total);
		await db.query("UPDATE open_index.records SET score = score + 1 WHERE id = 'arxiv/2001.00001'");
		assert.equal(await refreshAuthorDirectory(db), false);
		let asked = 0;
		try {
			await db.query("UPDATE open_index.citations SET eligible = false WHERE citing_source = 'hexagon'");
			await db.query("UPDATE open_index.author_directory_state SET refreshed_at = now() - interval '10 minutes'");
			const snapshot = await authorDirectory(db, { source: 'hexagon' }, () => asked++);
			assert.deepEqual(snapshot, old);
			assert.equal(asked, 1);
			assert.equal(await rebuildAuthorDirectory(db), true);
			assert.equal((await directory()).total, 0);
			assert.ok((await authorDirectory(db, { source: 'openai-math' })).total);
			assert.equal(await refreshAuthorDirectory(db), false);
		} finally {
			await db.query("UPDATE open_index.records SET score = score - 1 WHERE id = 'arxiv/2001.00001'");
			await db.query("UPDATE open_index.citations SET eligible = true WHERE citing_source = 'hexagon'");
		}
		assert.deepEqual(await directory(), old);
	});

	test('filters profiles and citation years to one AI source', async () => {
		assert.deepEqual(await authorCitationSources(db), ['hexagon', 'openai-math']);
		const openai = await authorProfile(db, 'ada-lovelace', { source: 'openai-math' });
		assert.ok(openai);
		assert.equal(openai.citations, 3);
		assert.deepEqual(openai.citingSources, { 'openai-math': 3 });
		assert.deepEqual(openai.yearly, { 2026: 3 });
		assert.deepEqual(openai.monthly, { '2026-10': 2, '2026-11': 1 });
		const hexagon = await authorProfile(db, 'ada-lovelace', { source: 'hexagon' });
		assert.ok(hexagon);
		assert.equal(hexagon.citations, 1);
		assert.equal(hexagon.workCount, 1);
		assert.deepEqual(hexagon.yearly, { 2026: 1 });
		assert.deepEqual(hexagon.monthly, { '2026-12': 1 });
		assert.equal(await authorProfile(db, 'alan-turing', { source: 'hexagon' }), null);
	});

	test('filters directory and profile metrics by non-arXiv and AI-generated work scopes', async () => {
		// Cite Turing's non-arXiv GitHub/Lean work (not ai-generated) so non-arxiv and ai-generated diverge.
		await db.query(
			`INSERT INTO open_index.citations
			   (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at)
			 VALUES
			   ('hexagon/2612.00001', 'hexagon/2612.00001', 'hexagon', 'github/turing__lean-notes', 'uses', false, true, 'github_readme', '2026-12-06')`,
		);
		try {
			const nonArxiv = await authorDirectory(db, { works: 'non-arxiv', sort: 'citations' });
			assert.deepEqual(nonArxiv.profiles.map((p) => [p.key, p.citations, p.workCount, p.aiWorks]), [
				['openai', 1, 1, 2],
				['alan-turing', 1, 1, 1],
			]);
			for (const summary of nonArxiv.profiles) {
				const bundle = await authorProfileWithSources(db, summary.key, { works: 'non-arxiv' });
				assert.ok(bundle);
				assert.equal(bundle.profile.citations, summary.citations);
				assert.equal(bundle.profile.workCount, summary.workCount);
				assert.equal(bundle.profile.aiWorks, summary.aiWorks);
				assert.deepEqual(bundle.profile.citingSources, summary.citingSources);
			}

			const aiGen = await authorDirectory(db, { works: 'ai-generated', sort: 'citations' });
			assert.deepEqual(aiGen.profiles.map((p) => [p.key, p.citations, p.workCount, p.aiWorks]), [
				['openai', 1, 1, 2],
			]);
			const openaiAi = await authorProfileWithSources(db, 'openai', { works: 'ai-generated' });
			assert.ok(openaiAi);
			assert.equal(openaiAi.profile.citations, 1);
			assert.equal(openaiAi.profile.workCount, 1);
			assert.equal(openaiAi.profile.aiWorks, 2);
			assert.deepEqual(openaiAi.profile.works.map((w) => w.id), ['openai-math/First-Result', 'openai-math/Second-Result']);
			assert.deepEqual(openaiAi.scopeCounts, { all: 4, nonArxiv: 1, aiGenerated: 1 });
			assert.deepEqual(openaiAi.allCitingSources, { 'openai-math': 1 });
			assert.deepEqual(openaiAi.monthlyBySource, { 'openai-math': { '2026-11': 1 } });
		} finally {
			await db.query("DELETE FROM open_index.citations WHERE cited_id = 'github/turing__lean-notes'");
		}
	});

	test('deduplicates multi-representation works across directory, profile, outgoing refs, and sitemap', async () => {
		const wdb = await migratedDb();
		try {
			await load(wdb, [
				{ id: 'arxiv/2607.09632', source: 'arxiv', title: 'Lean-QIT: Formal Quantum Information Theory', authors: ['Xin Wang', 'Chengkai Zhu'], url: 'https://arxiv.org/abs/2607.09632', published: '2026-07-10', category: 'research' },
				{ id: 'github/QuAIR__Lean-QIT', source: 'github', title: 'Lean-QIT', authors: ['Xin Wang', 'Chengkai Zhu'], url: 'https://github.com/QuAIR/Lean-QIT', published: '2026-07-01', category: 'library' },
				{ id: 'arxiv/2610.30216', source: 'arxiv', title: 'Lean-QuantumAlg: Quantum Algorithms in Lean', authors: ['Xin Wang'], url: 'https://arxiv.org/abs/2610.30216', published: '2026-10-20', category: 'research' },
				{ id: 'github/QudeLeap__Lean-QuantumAlg', source: 'github', title: 'QuantumAlg', authors: ['QudeLeap'], url: 'https://github.com/QudeLeap/Lean-QuantumAlg', published: '2026-10-15', category: 'library' },
				{ id: 'arxiv/2601.99999', source: 'arxiv', title: 'Solo Self-Cited Work', authors: ['Jane Solo'], url: 'https://arxiv.org/abs/2601.99999', published: '2026-01-01', category: 'research' },
				{ id: 'github/solo__work', source: 'github', title: 'Solo Work Repo', authors: ['Jane Solo'], url: 'https://github.com/solo/work', published: '2026-01-02', category: 'library' },
				{ id: 'github/Timeroot__Lean-QuantumInfo', source: 'github', title: 'Lean-QuantumInfo', authors: ['Timeroot'], url: 'https://github.com/Timeroot/Lean-QuantumInfo', published: '2026-08-01', category: 'library' },
				{ id: 'hexagon/2612.01016', source: 'hexagon', title: 'Hexagon Citing Paper', authors: ['Hex Author'], url: 'https://hexagonmath.org/abs/2612.01016', published: '2026-12-01', category: 'research', origin: 'ai-generated' },
				{ id: 'palomar/PALOMAR-2026-10-13-000001', source: 'palomar', title: 'Palomar Citing Entry', authors: ['Pal Author'], url: 'https://palomar-registry.org/entry.html?id=PALOMAR-2026-10-13-000001', published: '2026-10-13', category: 'research' },
				{ id: 'github/competemath__tengoku', source: 'github', title: 'Tengoku', authors: ['CompeteMath'], url: 'https://github.com/competemath/tengoku', published: '2026-11-01', category: 'library' },
			]);
			await wdb.query(
				`INSERT INTO open_index.works (id, title) VALUES
				   ('arxiv/2607.09632', 'Lean-QIT: Formal Quantum Information Theory'),
				   ('arxiv/2610.30216', 'Lean-QuantumAlg: Quantum Algorithms in Lean'),
				   ('arxiv/2601.99999', 'Solo Self-Cited Work')`,
			);
			await wdb.query(
				`INSERT INTO open_index.work_records (work_id, record_id, relation) VALUES
				   ('arxiv/2607.09632', 'arxiv/2607.09632', 'primary'),
				   ('arxiv/2607.09632', 'github/QuAIR__Lean-QIT', 'code'),
				   ('arxiv/2610.30216', 'arxiv/2610.30216', 'primary'),
				   ('arxiv/2610.30216', 'github/QudeLeap__Lean-QuantumAlg', 'code'),
				   ('arxiv/2601.99999', 'arxiv/2601.99999', 'primary'),
				   ('arxiv/2601.99999', 'github/solo__work', 'code')`,
			);
			await wdb.query(
				`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at) VALUES
				   -- Intra-work self-citations (MUST be ignored everywhere)
				   ('github/QuAIR__Lean-QIT', 'github/QuAIR__Lean-QIT', 'github', 'arxiv/2607.09632', 'cites', true, true, 'readme_url', '2026-07-10'),
				   ('github/QudeLeap__Lean-QuantumAlg', 'github/QudeLeap__Lean-QuantumAlg', 'github', 'arxiv/2610.30216', 'cites', false, true, 'readme_url', '2026-10-20'),
				   ('github/solo__work', 'github/solo__work', 'github', 'arxiv/2601.99999', 'cites', true, true, 'readme_url', '2026-01-02'),
				   -- Same citing repo citing BOTH paper and companion repo of Lean-QIT (MUST count once)
				   ('github/Timeroot__Lean-QuantumInfo', 'github/Timeroot__Lean-QuantumInfo', 'github', 'arxiv/2607.09632', 'cites', false, true, 'readme_url', '2026-08-01'),
				   ('github/Timeroot__Lean-QuantumInfo', 'github/Timeroot__Lean-QuantumInfo', 'github', 'github/QuAIR__Lean-QIT', 'cites', false, true, 'readme_url', '2026-08-01'),
				   -- Paper-only and repo-only citers of Lean-QIT
				   ('hexagon/2612.01016', 'hexagon/2612.01016', 'hexagon', 'arxiv/2607.09632', 'cites', false, true, 'hexagon_api', '2026-12-01'),
				   ('palomar/PALOMAR-2026-10-13-000001', 'palomar/PALOMAR-2026-10-13-000001', 'palomar', 'github/QuAIR__Lean-QIT', 'uses', false, true, 'palomar_api', '2026-10-13'),
				   -- Citer of org-authored companion repo credits the canonical work (and its paper author Xin Wang)
				   ('github/competemath__tengoku', 'github/competemath__tengoku', 'github', 'github/QudeLeap__Lean-QuantumAlg', 'adapts', false, true, 'gh_notice', '2026-11-01')`,
			);

			const xin = await authorProfile(wdb, 'xin-wang');
			assert.ok(xin);
			assert.equal(xin.workCount, 2);
			assert.equal(xin.aiWorks, 2);
			assert.equal(xin.citations, 4);
			assert.equal(xin.hIndex, 1);
			assert.deepEqual(xin.citingSources, { github: 2, hexagon: 1, palomar: 1 });
			assert.deepEqual(xin.works.map((w) => [w.id, w.citations, w.sameAs]), [
				['arxiv/2607.09632', 3, ['github/QuAIR__Lean-QIT']],
				['arxiv/2610.30216', 1, ['github/QudeLeap__Lean-QuantumAlg']],
			]);
			// Primary byline stays clean (does not leak org name from companion repo).
			assert.deepEqual(xin.works[1].authors, ['Xin Wang']);
			// Co-author work count is deduplicated to 1 work, not 2.
			assert.deepEqual(xin.coauthors, [{ key: 'chengkai-zhu', name: 'Chengkai Zhu', works: 1 }]);

			// Org profile for QudeLeap sees unified work, 1 citation, and 0 outgoing refs (intra-work edge dropped).
			const qudeleap = await authorProfile(wdb, 'qudeleap');
			assert.ok(qudeleap);
			assert.equal(qudeleap.workCount, 1);
			assert.equal(qudeleap.aiWorks, 1);
			assert.equal(qudeleap.citations, 1);
			assert.equal(qudeleap.references, 0);

			// Directory matches profile on every field.
			const dir = await authorDirectory(wdb, { sort: 'citations' });
			const xinSummary = dir.profiles.find((p) => p.key === 'xin-wang');
			assert.ok(xinSummary);
			assert.equal(xinSummary.citations, xin.citations);
			assert.equal(xinSummary.workCount, xin.workCount);
			assert.equal(xinSummary.aiWorks, xin.aiWorks);
			assert.equal(xinSummary.hIndex, xin.hIndex);
			assert.deepEqual(xinSummary.citingSources, xin.citingSources);

			// Person with only an intra-work self-citation is excluded from profile, directory, and sitemap (zero 404s).
			assert.equal(await authorProfile(wdb, 'jane-solo'), null);
			assert.equal(dir.profiles.some((p) => p.key === 'jane-solo'), false);
			const sitemapUrls = (await sitemapAuthors(wdb, 'https://delphi.science')).map((u) => u.loc);
			assert.ok(sitemapUrls.includes('https://delphi.science/authors/xin-wang'));
			assert.equal(sitemapUrls.includes('https://delphi.science/authors/jane-solo'), false);

			// A companion byline fills a missing primary byline, even for an organization.
			assert.deepEqual(qudeleap.works[0].authors, ['Xin Wang']);
			await wdb.query("UPDATE open_index.records SET authors = '' WHERE id = 'arxiv/2610.30216'");
			const fallback = await authorProfile(wdb, 'qudeleap');
			assert.deepEqual(fallback?.works[0].authors, ['QudeLeap']);
		} finally {
			await wdb.close();
		}
	});

	test('resolves canonical_id author aliases across directory, profiles, coauthors, bylines, and sitemap', async () => {
		const adb = await migratedDb();
		try {
			await load(adb, [
				{ id: 'arxiv/2601.00001', source: 'arxiv', title: 'First Alias Paper', authors: ['Arthur Freitas Ramos', 'David Barros Hulak'], url: 'https://arxiv.org/abs/2601.00001', published: '2026-01-10', category: 'research' },
				{ id: 'palomar/PALOMAR-2026-02-01-000001', source: 'palomar', title: 'Second Alias Paper', authors: ['Arthur F. Ramos', 'David B. Hulak'], url: 'https://palomar-registry.org/entry.html?id=PALOMAR-2026-02-01-000001', published: '2026-02-01', category: 'research' },
				{ id: 'github/arthur__first-alias-paper', source: 'github', title: 'First Alias Companion Repo', authors: ['Arthur F. Ramos'], url: 'https://github.com/arthur/first-alias-paper', published: '2026-01-11', category: 'library' },
				{ id: 'hexagon/2612.00100', source: 'hexagon', title: 'Citing Paper One', authors: ['OpenAI Codex'], url: 'https://hexagonmath.org/abs/2612.00100', published: '2026-12-01', category: 'research', origin: 'ai-generated' },
				{ id: 'hexagon/2612.00101', source: 'hexagon', title: 'Citing Paper Two', authors: ['Codex (OpenAI)'], url: 'https://hexagonmath.org/abs/2612.00101', published: '2026-12-02', category: 'research', origin: 'ai-generated' },
			]);
			// Unify arxiv/2601.00001 + github/arthur__first-alias-paper as one canonical work (where both Arthur aliases appear!)
			await adb.query("INSERT INTO open_index.works (id, title) VALUES ('arxiv/2601.00001', 'First Alias Paper')");
			await adb.query(
				`INSERT INTO open_index.work_records (work_id, record_id, relation) VALUES
				   ('arxiv/2601.00001', 'arxiv/2601.00001', 'primary'),
				   ('arxiv/2601.00001', 'github/arthur__first-alias-paper', 'code')`,
			);
			// Point alias rows to canonical rows
			await adb.query(
				`UPDATE open_index.authors alias
				 SET canonical_id = canon.id
				 FROM open_index.authors canon
				 WHERE (alias.key = 'arthur-f-ramos' AND canon.key = 'arthur-freitas-ramos')
				    OR (alias.key = 'david-b-hulak' AND canon.key = 'david-barros-hulak')
				    OR (alias.key = 'codex-openai' AND canon.key = 'openai-codex')`,
			);
			await adb.query(
				`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at) VALUES
				   ('hexagon/2612.00100', 'hexagon/2612.00100', 'hexagon', 'arxiv/2601.00001', 'cites', false, true, 'hexagon_api', '2026-12-01'),
				   ('hexagon/2612.00101', 'hexagon/2612.00101', 'hexagon', 'arxiv/2601.00001', 'cites', false, true, 'hexagon_api', '2026-12-02'),
				   ('hexagon/2612.00100', 'hexagon/2612.00100', 'hexagon', 'palomar/PALOMAR-2026-02-01-000001', 'cites', false, true, 'hexagon_api', '2026-12-01')`,
			);

			// Profile lookup by canonical key OR alias key resolves identically to canonical key
			const arthur = await authorProfile(adb, 'arthur-freitas-ramos');
			const viaAlias = await authorProfileWithSources(adb, 'arthur-f-ramos');
			assert.ok(arthur);
			assert.deepEqual(viaAlias?.profile, arthur);
			assert.deepEqual(viaAlias?.monthlyBySource, { hexagon: { '2026-12': 3 } });
			assert.equal(arthur.key, 'arthur-freitas-ramos');
			assert.equal(arthur.name, 'Arthur Freitas Ramos');
			assert.equal(arthur.citations, 3);
			assert.equal(arthur.workCount, 2);
			assert.equal(arthur.aiWorks, 2); // unified work (with GitHub code) + Palomar work
			assert.equal(arthur.hIndex, 1);
			// Co-author deduplicates David Barros Hulak + David B. Hulak into 1 entry with 2 works (and never lists Arthur himself)
			assert.deepEqual(arthur.coauthors, [{ key: 'david-barros-hulak', name: 'David Barros Hulak', works: 2 }]);

			// Directory matches profile and finds canonical author when searching by alias name
			const dir = await authorDirectory(adb, { sort: 'citations' });
			assert.deepEqual(dir.profiles.map((p) => [p.key, p.name, p.citations, p.workCount, p.aiWorks]), [
				['arthur-freitas-ramos', 'Arthur Freitas Ramos', 3, 2, 2],
				['david-barros-hulak', 'David Barros Hulak', 3, 2, 2],
			]);
			const byAliasQuery = await authorDirectory(adb, { q: 'Arthur F. Ramos' });
			assert.deepEqual(byAliasQuery.profiles.map((p) => p.key), ['arthur-freitas-ramos']);

			// Software-agent alias unifies outgoing citations and works under openai-codex
			const codex = await authorProfile(adb, 'codex-openai');
			assert.ok(codex);
			assert.equal(codex.key, 'openai-codex');
			assert.equal(codex.kind, 'software-agent');
			assert.equal(codex.aiAuthor, true);
			assert.equal(codex.aiWorks, 2);
			assert.equal(codex.references, 3);
			assert.deepEqual(codex.citedAuthors.map((c) => [c.key, c.citations, c.works]), [
				['arthur-freitas-ramos', 3, 2],
				['david-barros-hulak', 3, 2],
			]);

			// Record bylines preserve paper's printed byline while linking straight to canonical author key
			const links = await recordAuthorLinks(adb, ['palomar/PALOMAR-2026-02-01-000001']);
			assert.deepEqual(links.get('palomar/PALOMAR-2026-02-01-000001'), [
				{ record_id: 'palomar/PALOMAR-2026-02-01-000001', key: 'arthur-freitas-ramos', name: 'Arthur F. Ramos', kind: 'person', position: 1, has_profile: true },
				{ record_id: 'palomar/PALOMAR-2026-02-01-000001', key: 'david-barros-hulak', name: 'David B. Hulak', kind: 'person', position: 2, has_profile: true },
			]);

			// Sitemap emits ONLY canonical keys (never alias URLs)
			const sitemapUrls = (await sitemapAuthors(adb, 'https://delphi.science')).map((u) => u.loc);
			assert.deepEqual(sitemapUrls, [
				'https://delphi.science/authors/arthur-freitas-ramos',
				'https://delphi.science/authors/david-barros-hulak',
				'https://delphi.science/authors/openai-codex',
			]);
		} finally {
			await adb.close();
		}
	});
});

test('an author page says what to do with the papers before it lists them, and a paper has both things it names', () => {
	const read = (file: string) => readFileSync(new URL(`../../app/${file}`, import.meta.url), 'utf8');
	const page = read('authors/[name]/page.tsx');
	const heading = page.indexOf('id="publications-heading"'), step = page.indexOf('<AuthorNextStep />'), list = page.indexOf('publications(shown, first)');
	assert.ok(heading > 0 && heading < step && step < list);
	assert.match(read('authors/profile-parts.tsx'), /comment on it or have your agent review it\. <a href="\/connect">/);
	const record = read('record-discussion.tsx');
	assert.match(record, /<PostForm kind="record"/);
	assert.match(record, /id="agent-review"/);
});
