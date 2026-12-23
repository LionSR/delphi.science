// Unit and Postgres integration tests for canonical programming languages, proof assistants,
// scientific tools, lang:/tool: search, and /models language analytics.
import { strict as assert } from 'node:assert';
import { after, before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { languageCounts, modelAnalytics } from './ai-models.ts';
import { codeLanguageInfo, codeToolInfo, resolveCodeLanguageQuery, resolveCodeToolQuery } from './code-languages.ts';
import { load, type Item } from './load.ts';
import { search } from './query.ts';
import { homeMetadata } from './seo.ts';
import { migratedDb } from '#lib/testing.ts';

describe('code language and scientific tool catalog', () => {
	test('resolves canonical IDs, Linguist names, and aliases', () => {
		assert.equal(resolveCodeLanguageQuery('python')?.meta.id, 'python');
		assert.equal(resolveCodeLanguageQuery('C++')?.meta.id, 'cpp');
		assert.equal(resolveCodeLanguageQuery('Lean 4')?.meta.id, 'lean');
		assert.equal(resolveCodeLanguageQuery('Coq')?.meta.id, 'rocq');
		assert.equal(resolveCodeLanguageQuery('Wolfram Language')?.meta.id, 'mathematica');
		assert.equal(resolveCodeLanguageQuery('PyTorch')?.kind, 'tool');
		assert.equal(resolveCodeLanguageQuery('PyTorch')?.meta.id, 'pytorch');
		assert.equal(resolveCodeToolQuery('mathlib4')?.id, 'mathlib');
		assert.equal(resolveCodeToolQuery('sklearn')?.id, 'scikit-learn');
		assert.equal(resolveCodeLanguageQuery('not-a-language'), null);
		assert.equal(codeLanguageInfo('python')?.color, '#3572A5');
		assert.equal(codeToolInfo('jax')?.label, 'JAX');
	});

	test('SEO metadata describes lang: and tool: filter views', () => {
		const langMeta = homeMetadata({ q: 'lang:julia' });
		assert.match(String(langMeta.title), /Julia/);
		assert.equal(langMeta.alternates?.canonical, '/?q=lang%3Ajulia');

		const toolMeta = homeMetadata({ q: 'tool:pytorch' });
		assert.match(String(toolMeta.title), /PyTorch/);
		assert.equal(toolMeta.alternates?.canonical, '/?q=tool%3Apytorch');
	});
});

describe('lang:/tool: search and /models language analytics (PGlite)', () => {
	let pg: PGlite;

	before(async () => {
		pg = await migratedDb();
		const items: Item[] = [
			{
				id: 'github/test__tnlean',
				source: 'github',
				url: 'https://github.com/test/tnlean',
				repo: 'https://github.com/test/tnlean',
				title: 'TNLean formalization library',
				category: 'library',
				published: '2026-11-10',
				formalized: true,
				ai_models: ['Claude Opus 5.5'],
				ai_providers: ['anthropic'],
				ai_model_ids: ['claude-opus-5.5'],
				ai_disclosure: 'declared',
				ai_acknowledgement: {
					source: 'readme',
					quote: 'Formalized in Lean 4 using Mathlib4 with Claude Opus 5.5.',
					uses: ['formalization', 'code'],
					uses_by: 'helium',
				},
				languages: ['lean', 'python'],
				code_tools: ['mathlib'],
				languages_by: 'github+helium',
			},
			{
				id: 'arxiv/2611.99901',
				source: 'arxiv',
				url: 'https://arxiv.org/abs/2611.99901',
				title: 'Neural tensor network benchmarks',
				category: 'research',
				subject: 'quant-ph',
				division: 'physics',
				published: '2026-11-12',
				ai_models: ['GPT-6.2 Astra'],
				ai_providers: ['openai'],
				ai_model_ids: ['gpt-6.2-astra'],
				ai_disclosure: 'declared',
				ai_acknowledgement: {
					source: 'arxiv_html',
					quote: 'We used GPT-6.2 to write Python and Julia simulations with PyTorch and ITensor.',
					uses: ['code'],
					uses_by: 'helium',
				},
				languages: ['python', 'julia'],
				code_tools: ['pytorch', 'itensor'],
				languages_by: 'helium',
			},
		];
		await load(pg, items);
	});

	after(async () => {
		await pg.close();
	});

	test('filters by lang: and tool: and returns compact language fields', async () => {
		const py = await search(pg, 'lang:python');
		assert.equal(py.total, 2);
		assert.equal(Array.isArray(py.results[0].languages) && (py.results[0].languages as string[]).includes('python'), true);

		const lean = await search(pg, 'lang:lean4');
		assert.equal(lean.total, 1);
		assert.equal(lean.results[0].id, 'github/test__tnlean');

		const pytorch = await search(pg, 'tool:pytorch');
		assert.equal(pytorch.total, 1);
		assert.equal(pytorch.results[0].id, 'arxiv/2611.99901');

		const viaLangAlias = await search(pg, 'lang:mathlib');
		assert.equal(viaLangAlias.total, 1);
		assert.equal(viaLangAlias.results[0].id, 'github/test__tnlean');

		const combined = await search(pg, 'use:code lang:julia');
		assert.equal(combined.total, 1);
		assert.equal(combined.results[0].id, 'arxiv/2611.99901');
	});

	test('counts sidebar languages and aggregates /models language and tool stats', async () => {
		const counts = await languageCounts(pg);
		assert.deepEqual(counts, [
			{ id: 'python', n: 2 },
			{ id: 'julia', n: 1 },
			{ id: 'lean', n: 1 },
		]);

		const analytics = await modelAnalytics(pg);
		assert.equal(analytics.codeStats.withLanguage, 2);
		assert.equal(analytics.codeStats.withTool, 2);
		assert.equal(analytics.codeLanguages[0].id, 'python');
		assert.equal(analytics.codeLanguages[0].total, 2);
		assert.deepEqual(analytics.codeLanguages[0].byProvider, { anthropic: 1, openai: 1 });
		assert.ok(analytics.codeTools.some((t) => t.id === 'mathlib' && t.total === 1));
		assert.ok(analytics.codeTools.some((t) => t.id === 'pytorch' && t.total === 1));
	});
});
