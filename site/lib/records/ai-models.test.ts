// Unit and Postgres integration tests for llm-zoo model catalog, alias search across all registries,
// normalized record_ai_models syncing, and indexed /models analytics.
import { strict as assert } from 'node:assert';
import { after, before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { adoptionSeries, adoptionWindow, trendEnd, type AdoptionData } from '#app/models/adoption.ts';
import {
	cleanAiModels,
	expandIndexModelIds,
	hasAuthorRowAiBadge,
	inferProvidersFromModels,
	languageCounts,
	matchCatalogModel,
	modelAnalytics,
	providerCounts,
	recordAiDisclosure,
	recordStructuredModels,
	resolveModelQuery,
	resolveProviderAlias,
	topModelCounts,
	useCounts,
} from './ai-models.ts';
import { load, type Item } from './load.ts';
import { compile, search } from './query.ts';
import { migratedDb } from '#lib/testing.ts';

test('a failed query is an error, never an empty count that a page would show and cache', async () => {
	const broken = { query: async () => { throw new Error('connection lost'); } };
	for (const read of [providerCounts, useCounts, languageCounts, topModelCounts, modelAnalytics]) {
		await assert.rejects(read(broken), /connection lost/, read.name);
	}
});

describe('llm-zoo model taxonomy, alias resolution, and normalization', () => {
	test('a monthly comparison preserves gaps and can isolate a rare or older release', () => {
		const data: AdoptionData = {
			monthly: [
				{ ym: '2024-12', total: 3, byProvider: { openai: 3 } },
				{ ym: '2026-10', total: 6, byProvider: { openai: 3 } },
				{ ym: '2026-12', total: 80, byProvider: { openai: 12, anthropic: 30 } },
			],
			versionMonths: { '': { '2024-12': 3, '2026-10': 3, '2026-12': 34 }, 'gpt-6': { '2026-12': 12 } },
			versions: [
				{ id: 'gpt-4o', months: { '2024-12': 3 } },
				{ id: 'gpt-6-astra', months: { '2026-12': 10 } },
				{ id: 'gpt-6.2-astra', months: { '2026-12': 8 } },
				{ id: 'claude-opus-5.5', months: { '2026-10': 3, '2026-12': 30 } },
			],
			tools: ['chatgpt', 'codex', 'cursor', 'antigravity', 'poe', 'texra'].map((id, i) => ({ id, months: { '2026-12': 6 - i } })),
		};
		const releases = adoptionSeries(data, 'versions', 'gpt-6');
		assert.equal(releases.totals['2026-12'], 12);
		assert.deepEqual(
			releases.lines.map((l) => l.id),
			['gpt-6-astra', 'gpt-6.2-astra'],
		);
		const all = adoptionSeries(data, 'versions', '');
		const recent = adoptionWindow(all, '', '', false);
		assert.deepEqual(recent.months.slice(-3), ['2026-10', '2026-11', '2026-12']);
		assert.equal(all.totals['2026-11'], undefined);
		assert.equal(recent.series[0].volume, 33);
		assert.ok(!recent.series.some((line) => line.id === 'gpt-4o'));
		assert.equal(trendEnd(data, 'gpt-4o'), '2024-12');
		const tools = adoptionSeries(data, 'tools', '');
		assert.equal(tools.totals['2026-12'], 80);
		assert.deepEqual(
			adoptionWindow(tools, '', 'texra', false).series.map((s) => s.id),
			['texra'],
		);
		assert.deepEqual(
			adoptionWindow(tools, '', 'texra', true).series.map((s) => s.id),
			['chatgpt', 'codex', 'cursor', 'antigravity', 'texra'],
		);
	});

	test('resolves provider aliases cleanly', () => {
		assert.equal(resolveProviderAlias('openai'), 'openai');
		assert.equal(resolveProviderAlias('ChatGPT'), 'openai');
		assert.equal(resolveProviderAlias('claude'), 'anthropic');
		assert.equal(resolveProviderAlias('gemini'), 'google');
		assert.equal(resolveProviderAlias('grok'), 'xai');
		assert.equal(resolveProviderAlias('aristotle'), 'harmonic');
		assert.equal(resolveProviderAlias('zhipu'), 'glm');
		assert.equal(resolveProviderAlias('minimax'), 'minimax');
		assert.equal(resolveProviderAlias('nonexistent-xyz'), null);
	});

	test('resolves exact versions, human aliases, families, and providers via resolveModelQuery', () => {
		assert.deepEqual(resolveModelQuery('claude-opus-5-5'), {
			kind: 'model', id: 'claude-opus-5.5', label: 'Claude Opus 5.5', provider: 'anthropic',
		});
		assert.deepEqual(resolveModelQuery('Opus 5.5'), {
			kind: 'model', id: 'claude-opus-5.5', label: 'Claude Opus 5.5', provider: 'anthropic',
		});
		assert.deepEqual(resolveModelQuery('Astra 6.3'), {
			kind: 'model', id: 'gpt-6.3-astra', label: 'GPT-6.3 Astra', provider: 'openai',
		});
		assert.deepEqual(resolveModelQuery('GPT-Ada'), {
			kind: 'model', id: 'gpt-ada', label: 'GPT-Ada', provider: 'openai',
		});
		assert.deepEqual(resolveModelQuery('Claude Opus 5.6'), {
			kind: 'model', id: 'claude-opus-5.6', label: 'Claude Opus 5.6', provider: 'anthropic',
		});
		assert.deepEqual(resolveModelQuery('Sonnet 5.6'), {
			kind: 'model', id: 'claude-sonnet-5.6', label: 'Claude Sonnet 5.6', provider: 'anthropic',
		});
		assert.deepEqual(resolveModelQuery('Gemini Neon 4'), {
			kind: 'model', id: 'gemini-4-neon', label: 'Gemini 4 Neon', provider: 'google',
		});
		assert.deepEqual(resolveModelQuery('GLM-5.4'), {
			kind: 'model', id: 'glm-5.4', label: 'GLM-5.4', provider: 'glm',
		});
		assert.deepEqual(resolveModelQuery('codex'), {
			kind: 'model', id: 'codex', label: 'Codex', provider: 'openai',
		});
		assert.deepEqual(resolveModelQuery('gpt-6'), {
			kind: 'family', id: 'gpt-6', label: 'GPT-6 family', provider: 'openai',
		});
		assert.deepEqual(resolveModelQuery('claude-opus'), {
			kind: 'family', id: 'claude-opus', label: 'Claude Opus family', provider: 'anthropic',
		});
		assert.deepEqual(resolveModelQuery('claude'), {
			kind: 'provider', id: 'anthropic', label: 'Anthropic',
		});
		assert.deepEqual(resolveModelQuery('openai'), {
			kind: 'provider', id: 'openai', label: 'OpenAI',
		});
		assert.equal(resolveModelQuery('harmonic').kind, 'provider');
		assert.equal(resolveModelQuery('aristotle').kind, 'model');
	});

	test('strips non-AI software tools and infers canonical providers', () => {
		const raw = [
			'Python', 'SymPy', 'SageMath', 'Lean 4', 'Mathlib', 'mpmath',
			'GPT-6 Astra (ChatGPT Pro mode)', 'Claude Opus 5.5 (effort max)', 'Gemini 4 Neon (extra high effort)',
		];
		assert.deepEqual(inferProvidersFromModels(raw), ['openai', 'anthropic', 'google']);
		assert.deepEqual(cleanAiModels(raw), ['GPT-6 Astra', 'Claude Opus 5.5', 'Gemini 4 Neon']);
	});

	test('normalizes specific model labels and expands parent families', () => {
		const match = (raw: string) => {
			const model = matchCatalogModel(raw);
			return model && { label: model.label, provider: model.provider };
		};
		assert.deepEqual(match('gpt-6.3-astra (Codex)'), { label: 'GPT-6.3 Astra', provider: 'openai' });
		assert.deepEqual(match('claude-fable-5-2'), { label: 'Claude Fable 5.2', provider: 'anthropic' });
		assert.deepEqual(match('DeepSeek-V3.2'), { label: 'DeepSeek-V3', provider: 'deepseek' });
		assert.deepEqual(match('Kimi K2'), { label: 'Kimi K2', provider: 'moonshot' });
		assert.deepEqual(match('Kimi K2 Thinking'), { label: 'Kimi K2 Thinking', provider: 'moonshot' });
		assert.deepEqual(match('QwQ-32B'), { label: 'QwQ', provider: 'alibaba' });
		assert.deepEqual(match('Anthropic'), { label: 'Claude', provider: 'anthropic' });
		assert.equal(match('Python 3'), null);
		assert.equal(match('Lean 4'), null);

		const expanded = expandIndexModelIds(['gpt-6.3-astra', 'claude-opus-5.5', 'codex']);
		assert.ok(expanded.includes('gpt-6.3-astra'));
		assert.ok(expanded.includes('gpt-6'));
		assert.ok(expanded.includes('claude-opus-5.5'));
		assert.ok(expanded.includes('claude-opus'));
		assert.ok(expanded.includes('codex'));
	});

	test('separates models vs harnesses and picks best version per provider for cards', () => {
		const st = recordStructuredModels({
			ai_providers: ['openai', 'anthropic'],
			ai_model_ids: ['gpt-6.3-astra', 'gpt-6-astra', 'codex', 'claude-opus-5.5', 'claude-code'],
		});
		assert.deepEqual(st.models.map((m) => m.id), ['gpt-6.3-astra', 'gpt-6-astra', 'claude-opus-5.5']);
		assert.deepEqual(st.harnesses.map((h) => h.id), ['codex', 'claude-code']);
		assert.equal(st.bestVersionByProvider.get('openai')?.id, 'gpt-6.3-astra');
		assert.equal(st.bestVersionByProvider.get('anthropic')?.id, 'claude-opus-5.5');
	});
});

describe('AI model search across all registries and indexed /models analytics in Postgres', () => {
	let pg: PGlite;

	const ITEMS: Item[] = [
		{
			id: 'arxiv/2612.90001',
			source: 'arxiv',
			url: 'https://arxiv.org/abs/2612.90001',
			title: 'Spectral gaps via human-AI proof verification',
			authors: ['Alice Researcher'],
			published: '2026-12-10',
			subject: 'quant-ph',
			division: 'physics',
			category: 'research',
			ai_models: ['GPT-6.3 Astra', 'Claude Opus 5.5', 'Codex'],
			ai_model_ids: ['gpt-6.3-astra', 'claude-opus-5.5', 'codex'],
			ai_providers: ['openai', 'anthropic'],
			ai_acknowledgement: {
				source: 'arxiv_html',
				section: 'Use of AI',
				quote: 'We used GPT-6.3 Astra via Codex and Claude Opus 5.5 to draft intermediate lemmas.',
				url: 'https://arxiv.org/html/2612.90001',
			},
		},
		{
			id: 'hexagon/2611.90002',
			source: 'hexagon',
			url: 'https://hexagonmath.org/abs/2611.90002',
			title: 'Additive combinatorics bounds',
			authors: ['Bob Mathematician'],
			published: '2026-11-15',
			subject: 'math.CO',
			division: 'math',
			category: 'research',
			formalized: true,
			ai_models: ['Gemini 4 Neon', 'Antigravity', 'Python', 'Lean 4'],
			ai_model_ids: ['gemini-4-neon', 'antigravity'],
			ai_providers: ['google'],
			ai_acknowledgement: {
				source: 'hexagon_provenance',
				section: 'Hexagon provenance',
				quote: 'Produced with Gemini 4 Neon via Antigravity.',
			},
		},
		{
			id: 'palomar/PALOMAR-2026-12-01-90005',
			source: 'palomar',
			url: 'https://palomar.dev/formalizations/90005',
			title: 'Formalized algebraic K-theory lemma',
			authors: ['Dana Formalizer'],
			published: '2026-12-01',
			subject: 'math.KT',
			division: 'math',
			category: 'research',
			formalized: true,
			ai_models: ['Claude Opus 5.5', 'Claude Code'],
			ai_model_ids: ['claude-opus-5.5', 'claude-code'],
			ai_providers: ['anthropic'],
			ai_acknowledgement: {
				source: 'readme',
				section: 'README',
				quote: 'Built with Claude Opus 5.5 and Claude Code.',
			},
		},
		{
			id: 'openai-math/sample-90003',
			source: 'openai-math',
			url: 'https://github.com/openai/math/tree/main/preprints/sample',
			title: 'An elliptic curve theorem',
			authors: ['OpenAI'],
			published: '2026-12-01',
			subject: 'math.NT',
			division: 'math',
			category: 'research',
			origin: 'ai-generated',
			ai_models: ['OpenAI (unnamed)'],
			ai_model_ids: ['openai-internal'],
			ai_providers: ['openai'],
		},
		{
			id: 'arxiv/2612.90004',
			source: 'arxiv',
			url: 'https://arxiv.org/abs/2612.90004',
			title: 'Classical human-only theorem',
			authors: ['Carol Human'],
			published: '2026-12-05',
			subject: 'math.NT',
			division: 'math',
			category: 'research',
			ai_disclosure: 'explicit_none',
			ai_acknowledgement: {
				source: 'arxiv_html',
				section: 'AI Disclosure',
				quote: 'No generative AI tools were used in preparing this manuscript.',
				url: 'https://arxiv.org/html/2612.90004',
			},
		},
		{
			id: 'arxiv/2612.90006',
			source: 'arxiv',
			url: 'https://arxiv.org/abs/2612.90006',
			title: 'Checked paper with no disclosure statement',
			authors: ['Eve Checked'],
			published: '2026-12-04',
			subject: 'math.AG',
			division: 'math',
			category: 'research',
			ai_disclosure: 'none_found',
		},
		{
			id: 'arxiv/2612.90007',
			source: 'arxiv',
			url: 'https://arxiv.org/abs/2612.90007',
			title: 'Unchecked legacy paper',
			authors: ['Frank Unchecked'],
			published: '2026-12-03',
			subject: 'math.AG',
			division: 'math',
			category: 'research',
		},
	];

	before(async () => {
		pg = await migratedDb();
		await load(pg, ITEMS);
	});

	after(async () => {
		await pg.close();
	});

	test('search keeps unmatched model labels and follows changed and removed disclosures', async () => {
		const id = 'arxiv/2612.90101';
		const paper = { id, source: 'arxiv', title: 'Search fixture', url: 'https://arxiv.org/abs/2612.90101' };
		const ids = async (q: string) => (await search(pg, q)).results.map((r) => r.id);
		try {
			await load(pg, [{ ...paper, ai_models: ['Unlisted Search Fixture'] }]);
			assert.deepEqual(await ids('model:"SEARCH fixture"'), [id]);
			await load(pg, [{ ...paper, ai_models: ['Updated Search Label'] }]);
			assert.deepEqual(await ids('ai:"search label"'), [id]);
			assert.deepEqual(await ids('model:"search fixture"'), []);
			await load(pg, [paper]);
			assert.deepEqual(await ids('model:"search label"'), []);
			await load(pg, [{ ...paper, ai_models: ['Unlisted Search Fixture'] }]);
		} finally {
			await pg.query('DELETE FROM open_index.records WHERE id = $1', [id]);
		}
		assert.deepEqual(await ids('model:"search fixture"'), []);
	});

	test('compiles and runs alias-aware model: queries across ALL registries using indexed columns', async () => {
		assert.match(compile('model:claude').where, /ai_providers/);
		assert.match(compile('model:"Opus 5.5"').where, /ai_model_ids/);
		assert.match(compile('model:gpt-6').where, /ai_model_ids/);

		// Exact version via human alias matches across arXiv AND Palomar!
		const opusAlias = await search(pg, 'model:"Opus 5.5"');
		assert.deepEqual(
			opusAlias.results.map((r) => r.id).sort(),
			['arxiv/2612.90001', 'palomar/PALOMAR-2026-12-01-90005'],
		);

		// Slug variant with hyphens resolves identically
		const opusHyphen = await search(pg, 'model:claude-opus-5-5');
		assert.deepEqual(
			opusHyphen.results.map((r) => r.id).sort(),
			['arxiv/2612.90001', 'palomar/PALOMAR-2026-12-01-90005'],
		);

		// Family query `model:gpt-6` matches `gpt-6.3-astra` via expanded ai_model_ids
		const gpt6 = await search(pg, 'model:gpt-6');
		assert.deepEqual(gpt6.results.map((r) => r.id), ['arxiv/2612.90001']);

		// Reordered alias `"Gemini Neon 4"` matches Hexagon record
		const geminiNeon = await search(pg, 'model:"Gemini Neon 4"');
		assert.deepEqual(geminiNeon.results.map((r) => r.id), ['hexagon/2611.90002']);

		// Harness queries work too
		const codex = await search(pg, 'model:codex');
		assert.deepEqual(codex.results.map((r) => r.id), ['arxiv/2612.90001']);

		const claudeCode = await search(pg, 'model:claude-code');
		assert.deepEqual(claudeCode.results.map((r) => r.id), ['palomar/PALOMAR-2026-12-01-90005']);

		// Provider queries span all registries
		const openai = await search(pg, 'model:openai');
		assert.deepEqual(openai.results.map((r) => r.id).sort(), ['arxiv/2612.90001', 'openai-math/sample-90003']);

		const acked = await search(pg, 'is:ai-acknowledged');
		assert.equal(acked.total, 4);

		const multi = await search(pg, 'is:multi-model');
		assert.deepEqual(multi.results.map((r) => r.id), ['arxiv/2612.90001']);

		// 3-state AI disclosure search filters
		const declared = await search(pg, 'is:ai-declared');
		assert.equal(declared.total, 4);
		assert.ok(declared.results.every((r) => r.ai_disclosure === 'declared'));

		const noAi = await search(pg, 'is:no-ai-declared');
		assert.deepEqual(noAi.results.map((r) => r.id), ['arxiv/2612.90004']);
		assert.equal(noAi.results[0].ai_disclosure, 'explicit_none');
		assert.equal(recordAiDisclosure(noAi.results[0]), 'explicit_none');
		assert.equal(hasAuthorRowAiBadge(noAi.results[0]), true);

		const noneFound = await search(pg, 'is:no-ai-disclosure');
		assert.deepEqual(noneFound.results.map((r) => r.id), ['arxiv/2612.90006']);
		assert.equal(noneFound.results[0].ai_disclosure, 'none_found');
		assert.equal(hasAuthorRowAiBadge(noneFound.results[0]), false);

		const checked = await search(pg, 'is:ai-checked');
		assert.equal(checked.total, 6);
		assert.ok(!checked.results.some((r) => r.id === 'arxiv/2612.90007'));
	});

	test('adoption counts records, but model credit pools registrations and distinct citing works', async () => {
		const db = await migratedDb();
		try {
			const [paper, code, second, undated] = ['arxiv/2612.90101', 'github/lab__code', 'arxiv/2612.90102', 'github/lab__tools'];
			const item = (id: string, models: string[]): Item => ({
				id,
				source: id.split('/')[0],
				url: 'https://example.org/' + id,
				title: id,
				authors: ['A. Author'],
				category: 'research',
				published: '2026-12-01',
				ai_model_ids: models,
			});
			const ack = { source: 'arxiv_html', quote: 'Results were produced by AI agents using TeXRA with GPT-6.2 Astra.' };
			await load(db, [
				{ ...item(paper, ['gpt-6-astra', 'gpt-6.2-astra']), ai_acknowledgement: ack },
				{ ...item(code, ['gpt-6.2-astra', 'texra']), ai_acknowledgement: ack },
				item(second, ['gpt-6.2-astra', 'claude-opus-5.5', 'codex']),
				{ ...item(undated, ['gpt-6-astra']), published: undefined },
				{
					...item('github/lab__texra', ['codex']),
					title: 'TeXRA',
					ai_acknowledgement: { source: 'readme', quote: 'We used Codex. See https://texra.ai/ for related software.' },
				},
				item('openai-math/unnamed', ['openai-internal']),
			]);
			// Simulate a disclosure stored before the harness entered the catalogue.
			await db.query("DELETE FROM open_index.record_ai_models WHERE record_id=$1 AND model_id='texra'", [paper]);
			await db.query("UPDATE open_index.records SET ai_model_ids=array_remove(ai_model_ids,'texra') WHERE id=$1", [paper]);
			await db.query("INSERT INTO open_index.works (id,title) VALUES ($1,'One work')", [paper]);
			await db.query("INSERT INTO open_index.work_records(work_id,record_id,relation) VALUES ($1,$1,'primary'), ($1,$2,'code')", [paper, code]);
			await db.query(
				`INSERT INTO open_index.citations (citing_key,citing_id,citing_source,cited_id,relation,eligible,same_group,extractor) VALUES
				('hexagon/A',null,'hexagon',$1,'cites',true,false,'test'),
				('hexagon/A',null,'hexagon',$2,'uses',true,false,'test'),
				('github/B',null,'github',$2,'uses',true,false,'test'),
				('hexagon/A',null,'hexagon',$3,'cites',true,false,'test'),
				('github/B',null,'github',$3,'cites',true,false,'test'),
				('github/B',null,'github',$3,'extends',true,true,'test'),
				('arxiv/C',null,'arxiv',$3,'cites',true,false,'test'),
				('github/D',null,'github',$3,'uses',false,false,'test'),
				($2,$2,'github',$1,'cites',true,false,'test')`,
				[paper, code, second],
			);
			const stats = await modelAnalytics(db);
			assert.deepEqual(stats.versionMonths, { '': { '2026-12': 3 }, 'gpt-6': { '2026-12': 3 }, 'claude-opus': { '2026-12': 1 } });
			assert.equal(stats.totals.versionedRecords, 4);
			assert.equal(stats.topModels.find((r) => r.id === 'gpt-6.2-astra')?.count, 3);
			const family = stats.impact.families.find((r) => r.id === 'gpt-6')!;
			assert.equal(family.works, 3);
			assert.deepEqual(family.all, {
				h: 2,
				cited: 2,
				citations: 4,
				boundary: [
					{ id: paper, n: 2 },
					{ id: second, n: 2 },
					{ id: undated, n: 0 },
				],
				top: [2, 2],
			});
			assert.deepEqual(family.independent, {
				h: 1,
				cited: 2,
				citations: 3,
				boundary: [
					{ id: paper, n: 2 },
					{ id: second, n: 1 },
				],
				top: [2, 1],
			});
			assert.deepEqual(stats.impact.families.map((r) => r.id).sort(), ['claude-opus', 'gpt-6']);
			assert.equal(stats.impact.versions.find((r) => r.id === 'gpt-6.2-astra')?.all.h, 2);
			assert.equal(stats.impact.versions.find((r) => r.id === 'gpt-6-astra')?.all.h, 1);
			assert.equal(stats.impact.providers.find((r) => r.id === 'openai')?.works, 5);
			const harness = stats.topHarnesses.find((r) => r.id === 'texra')!;
			assert.equal(harness.count, 2);
			assert.deepEqual(harness.months, { '2026-12': 2 });
			assert.deepEqual(stats.impact.tools.find((r) => r.id === 'texra')?.all.boundary, [{ id: paper, n: 2 }]);
			assert.deepEqual((await search(db, 'model:texra', { sort: 'newest' })).results.map((r) => r.id).sort(), [paper, code]);
			const subset = await modelAnalytics(db, { source: 'github' });
			assert.deepEqual(subset.impact.versions.find((r) => r.id === 'gpt-6.2-astra')?.all.boundary, [{ id: paper, n: 2 }]);
			assert.equal(subset.impact.tools.find((r) => r.id === 'codex')?.all.h, 0);
		} finally {
			await db.close();
		}
	});

	test('a failed model refresh preserves the record and its existing declarations', async () => {
		const item = ITEMS[0];
		const snapshot = async () =>
			(
				await pg.query(
					`SELECT r.title, r.content_hash, m.model_id
			 FROM open_index.records r JOIN open_index.record_ai_models m ON m.record_id = r.id
			 WHERE r.id = $1 ORDER BY m.model_id`,
					[item.id],
				)
			).rows;
		const before = await snapshot();
		assert.ok(before.length > 0);
		await pg.query("ALTER TABLE open_index.record_ai_models ADD CONSTRAINT reject_new CHECK (model_id <> 'gpt-6-astra')");
		try {
			await assert.rejects(load(pg, [{ ...item, title: 'Revised', ai_model_ids: ['gpt-6-astra'] }]), /reject_new/);
			assert.deepEqual(await snapshot(), before);
		} finally {
			await pg.query('ALTER TABLE open_index.record_ai_models DROP CONSTRAINT reject_new');
		}
	});

	test('load retries transient Postgres 55P03 lock timeouts and succeeds on a later attempt', async () => {
		const retryDb = await migratedDb();
		try {
			let failures = 0;
			const flakyDb = {
				query: retryDb.query.bind(retryDb),
				async transaction<T>(fn: (tx: Parameters<Parameters<typeof retryDb.transaction>[0]>[0]) => Promise<T>): Promise<T> {
					if (failures === 0) {
						failures++;
						throw Object.assign(new Error('canceling statement due to lock timeout'), { code: '55P03' });
					}
					return retryDb.transaction(fn);
				},
			};
			const item: Item = {
				id: 'arxiv/2612.90099', source: 'arxiv', url: 'https://arxiv.org/abs/2612.90099',
				title: 'Retried after lock timeout', authors: ['A. Author'], published: '2026-12-22', category: 'research',
			};
			assert.equal(await load(flakyDb, [item]), 1);
			assert.equal(failures, 1);
			const saved = (await retryDb.query<{ title: string }>('SELECT title FROM open_index.records WHERE id = $1', [item.id])).rows[0];
			assert.equal(saved.title, 'Retried after lock timeout');
		} finally {
			await retryDb.close();
		}
	});

	test('populates normalized record_ai_models and aggregates topModelCounts and modelAnalytics', async () => {
		const counts = await providerCounts(pg);
		assert.deepEqual(counts, [
			{ provider: 'anthropic', n: 2, months: { '2026-12': 2 } },
			{ provider: 'openai', n: 2, months: { '2026-12': 2 } },
			{ provider: 'google', n: 1, months: { '2026-11': 1 } },
		]);

		const versions = await topModelCounts(pg, 10);
		assert.equal(versions[0].id, 'claude-opus-5.5');
		assert.equal(versions[0].n, 2);
		assert.ok(versions.some((v) => v.id === 'gpt-6.3-astra' && v.n === 1));
		assert.ok(versions.some((v) => v.id === 'gemini-4-neon' && v.n === 1));

		const stats = await modelAnalytics(pg);
		assert.equal(stats.totals.papers, 4);
		assert.equal(stats.totals.arxivPapers, 1);
		assert.equal(stats.totals.multiLabPapers, 1);
		assert.equal(stats.totals.withQuote, 3);
		assert.equal(stats.totals.distinctVersions, 3);
		assert.equal(stats.totals.versionedRecords, 3);
		assert.equal(
			stats.topModels.reduce((total, model) => total + model.count, 0),
			4,
		);
		assert.deepEqual(stats.topModels[0], {
			id: 'claude-opus-5.5',
			count: 2,
			months: { '2026-12': 2 },
			sources: { arxiv: 1, palomar: 1 },
		});
		assert.equal(stats.disclosure.checked, 6);
		assert.equal(stats.disclosure.declared, 4);
		assert.equal(stats.disclosure.explicitNone, 1);
		assert.equal(stats.disclosure.noneFound, 1);
		assert.equal(stats.disclosure.recentExplicitNone.length, 1);
		assert.equal(stats.disclosure.recentExplicitNone[0].id, 'arxiv/2612.90004');
		assert.equal(stats.coUsage.matrix.openai?.anthropic, 1);
		assert.equal(stats.registries.length, 4);
		assert.deepEqual(
			stats.topHarnesses.map((h) => h.id).sort(),
			['antigravity', 'claude-code', 'codex'],
		);
		assert.equal(stats.recentAcknowledgements.length, 3);

		const palomarOnly = await modelAnalytics(pg, { source: 'palomar' });
		assert.equal(palomarOnly.totals.papers, 1);
		assert.equal(palomarOnly.totals.versionedRecords, 1);
		assert.equal(palomarOnly.availableDivisions.find((d) => d.division === 'math')?.n, 1);
		assert.deepEqual(palomarOnly.topModels[0].sources, { palomar: 1 });
		assert.equal(palomarOnly.topModels[0].id, 'claude-opus-5.5');
	});

	test('indexes ai_acknowledgement.uses into record_ai_usage for use: search, useCounts, and period analytics', async () => {
		await load(pg, [
			{
				id: 'arxiv/2604.10001',
				source: 'arxiv',
				title: 'H1 Writing Paper',
				url: 'https://arxiv.org/abs/2604.10001',
				published: '2026-04-12',
				division: 'physics',
				subject: 'hep-th',
				ai_providers: ['openai'],
				ai_models: ['GPT-6.3 Astra'],
				ai_acknowledgement: {
					source: 'arxiv_tex',
					quote: 'ChatGPT was used for editing and plotting figures.',
					uses: ['writing', 'code'],
					uses_by: 'rules',
				},
			},
			{
				id: 'arxiv/2611.10002',
				source: 'arxiv',
				title: 'Q4 Proof Paper',
				url: 'https://arxiv.org/abs/2611.10002',
				published: '2026-11-18',
				division: 'physics',
				subject: 'quant-ph',
				ai_providers: ['anthropic'],
				ai_models: ['Claude Opus 5.5'],
				ai_acknowledgement: {
					source: 'arxiv_tex',
					quote: 'Claude assisted with derivations, proofs, and Lean 4 formalization.',
					uses: ['reasoning', 'formalization'],
					uses_by: 'helium',
				},
			},
		]);

		const reasoningRes = await search(pg, 'use:reasoning');
		assert.deepEqual(reasoningRes.results.map((r) => r.id), ['arxiv/2611.10002']);
		const aliasRes = await search(pg, 'use:proof');
		assert.deepEqual(aliasRes.results.map((r) => r.id), ['arxiv/2611.10002']);
		const codeRes = await search(pg, 'use:figures');
		assert.deepEqual(codeRes.results.map((r) => r.id), ['arxiv/2604.10001']);
		await assert.rejects(() => search(pg, 'use:nonexistent'), /unknown AI use/);

		const counts = await useCounts(pg);
		assert.deepEqual(counts.map((c) => c.use).sort(), ['code', 'formalization', 'reasoning', 'writing']);

		const stats = await modelAnalytics(pg, { source: 'arxiv', division: 'physics' });
		assert.equal(stats.usePeriods.h1Total, 1);
		assert.equal(stats.usePeriods.q4Total, 2);
		const rUse = stats.uses.find((u) => u.id === 'reasoning');
		assert.ok(rUse && rUse.total === 1 && rUse.h1 === 0 && rUse.q4 === 1 && rUse.byProvider.anthropic === 1);
		const wUse = stats.uses.find((u) => u.id === 'writing');
		assert.ok(wUse && wUse.total === 1 && wUse.h1 === 1 && wUse.q4 === 0 && wUse.byProvider.openai === 1);
		assert.deepEqual(
			stats.useMonthly.map((m) => ({ ym: m.ym, total: m.total, byUse: m.byUse })),
			[
				{ ym: '2026-04', total: 1, byUse: { writing: 1, code: 1 } },
				{ ym: '2026-11', total: 1, byUse: { reasoning: 1, formalization: 1 } },
				{ ym: '2026-12', total: 1, byUse: {} },
			],
		);
	});
});
