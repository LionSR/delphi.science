// Pure unit tests for ai-models-aggregate.ts (zero database dependency).
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
	addProviderCounts,
	aggregateBaseRows,
	assembleModelAnalytics,
	buildDisclosureSummary,
	emptyModelAnalytics,
	recordCoUsage,
	shapeRecentAcknowledgements,
	shapeTopModelCounts,
	summarizeCoUsage,
	toIsoDay,
	type AnalyticsBaseRow,
} from './ai-models-aggregate.ts';

function baseRow(overrides: Partial<AnalyticsBaseRow> = {}): AnalyticsBaseRow {
	return {
		work_id: 'arxiv/2612.00001',
		citations: 0,
		independent: 0,
		source: 'arxiv',
		published: '2026-12-10',
		division: 'math',
		subject: 'math.CO',
		formalized: false,
		ai_providers: ['openai'],
		has_quote: true,
		versions: ['gpt-6.3-astra'],
		unversioned: [],
		tools: [],
		texra: false,
		...overrides,
	};
}

describe('ai-models-aggregate pure helpers', () => {
	test('toIsoDay normalizes Date, ISO strings, and empty values', () => {
		assert.equal(toIsoDay(new Date('2026-12-10T15:30:00Z')), '2026-12-10');
		assert.equal(toIsoDay('2026-11-05T00:00:00Z'), '2026-11-05');
		assert.equal(toIsoDay('2026-09-01'), '2026-09-01');
		assert.equal(toIsoDay(null), '');
		assert.equal(toIsoDay(undefined), '');
	});

	test('emptyModelAnalytics returns a clean zeroed snapshot', () => {
		const empty = emptyModelAnalytics();
		assert.equal(empty.totals.papers, 0);
		assert.deepEqual(empty.providers, []);
		assert.deepEqual(empty.topModels, []);
		assert.deepEqual(empty.coUsage, { labs: [], matrix: {}, topPairs: [], topCombos: [] });
		assert.deepEqual(empty.disclosure, {
			checked: 0,
			declared: 0,
			explicitNone: 0,
			noneFound: 0,
			recentExplicitNone: [],
		});
		assert.deepEqual(empty.impact, { families: [], versions: [], providers: [], tools: [] });
	});

	test('shapeTopModelCounts resolves catalog shortLabel with label fallback', () => {
		const shaped = shapeTopModelCounts([
			{ model_id: 'claude-opus-5.5', label: 'Claude Opus 5.5', provider: 'anthropic', version: '5.5', kind: 'model', n: 7 },
			{ model_id: 'custom-unlisted-1', label: 'Custom Unlisted 1', provider: 'other', version: '1', kind: 'model', n: 2 },
		]);
		assert.equal(shaped[0].id, 'claude-opus-5.5');
		assert.equal(shaped[0].n, 7);
		assert.ok(shaped[0].shortLabel.length > 0);
		assert.equal(shaped[1].shortLabel, 'Custom Unlisted 1');
		assert.equal(shaped[1].n, 2);
	});

	test('addProviderCounts and co-usage helpers track solo diagonal, pairs, and top combos', () => {
		const buckets = new Map<string, { total: number; byProvider: Record<string, number> }>();
		addProviderCounts(buckets, '2026-12', ['openai', 'anthropic']);
		addProviderCounts(buckets, '2026-12', ['openai']);
		assert.deepEqual(buckets.get('2026-12'), { total: 2, byProvider: { openai: 2, anthropic: 1 } });

		const matrix: Record<string, Record<string, number>> = {};
		const comboMap = new Map<string, number>();
		recordCoUsage(matrix, comboMap, ['openai']);
		recordCoUsage(matrix, comboMap, ['openai', 'anthropic']);
		recordCoUsage(matrix, comboMap, ['openai', 'anthropic', 'google']);
		recordCoUsage(matrix, comboMap, ['openai', 'anthropic']);

		assert.equal(matrix.openai.openai, 1);
		assert.equal(matrix.openai.anthropic, 3);
		assert.equal(matrix.anthropic.openai, 3);
		assert.equal(matrix.anthropic.google, 1);

		const summary = summarizeCoUsage(
			[
				{ id: 'openai', total: 4, solo: 1, multi: 3, arxiv: 4, formalized: 0, bySource: {} },
				{ id: 'anthropic', total: 3, solo: 0, multi: 3, arxiv: 3, formalized: 0, bySource: {} },
				{ id: 'google', total: 1, solo: 0, multi: 1, arxiv: 1, formalized: 0, bySource: {} },
				{ id: 'other', total: 5, solo: 5, multi: 0, arxiv: 5, formalized: 0, bySource: {} },
			],
			matrix,
			comboMap,
		);
		assert.deepEqual(summary.labs, ['openai', 'anthropic', 'google']);
		assert.deepEqual(summary.topPairs, [
			{ a: 'openai', b: 'anthropic', count: 3 },
			{ a: 'openai', b: 'google', count: 1 },
			{ a: 'anthropic', b: 'google', count: 1 },
		]);
		assert.deepEqual(summary.topCombos, [
			{ providers: ['openai', 'anthropic'], count: 2 },
			{ providers: ['openai', 'anthropic', 'google'], count: 1 },
		]);
	});

	test('aggregateBaseRows separates versionMonths from unversioned credit families, merges texra, and pools work impact', () => {
		const rows: AnalyticsBaseRow[] = [
			baseRow({
				work_id: 'work/1',
				citations: 4,
				independent: 3,
				source: 'arxiv',
				published: '2026-12-10',
				subject: 'quant-ph',
				division: 'physics',
				ai_providers: ['anthropic', 'openai'],
				versions: ['gpt-6-astra', 'gpt-6.2-astra', 'claude-opus-5.5'],
				tools: ['codex'],
				texra: true,
			}),
			// Second registration of the same work should pool in impact but count separately in record totals.
			baseRow({
				work_id: 'work/1',
				citations: 4,
				independent: 3,
				source: 'github',
				published: null,
				subject: '',
				division: 'physics',
				formalized: true,
				ai_providers: ['openai'],
				has_quote: false,
				versions: ['gpt-6.2-astra'],
				tools: ['texra'],
			}),
			// Unversioned generic model counts for impact family (excluding openai-internal), not versionMonths.
			baseRow({
				work_id: 'work/2',
				citations: 2,
				independent: 2,
				source: 'openai-math',
				published: '2026-11-15',
				subject: 'math.NT',
				division: 'math',
				ai_providers: ['openai'],
				versions: [],
				unversioned: ['openai-internal'],
			}),
		];

		const agg = aggregateBaseRows(rows);
		assert.deepEqual(agg.totals, {
			papers: 3,
			arxivPapers: 1,
			multiLabPapers: 1,
			withQuote: 2,
			distinctLabs: 2,
			distinctVersions: 3,
			versionedRecords: 2,
		});
		// Row 1 named two gpt-6 versions in 2026-12; counted once in '' and once in 'gpt-6'. Row 2 is undated.
		assert.deepEqual(agg.versionMonths, {
			'': { '2026-12': 1 },
			'gpt-6': { '2026-12': 1 },
			'claude-opus': { '2026-12': 1 },
		});
		// TeXRA counted on row 1 (via texra flag) and row 2 (via tools), with 1 dated month.
		const texra = agg.topHarnesses.find((h) => h.id === 'texra');
		assert.equal(texra?.count, 2);
		assert.deepEqual(texra?.months, { '2026-12': 1 });
		// Work/1 pooled across arxiv + github registrations for gpt-6 family impact.
		const gpt6Impact = agg.impact.families.find((f) => f.id === 'gpt-6');
		assert.equal(gpt6Impact?.works, 1);
		assert.equal(gpt6Impact?.all.citations, 4);
		// openai-internal is excluded from impact families.
		assert.equal(agg.impact.families.find((f) => f.id === 'openai-internal'), undefined);
		// Subject falls back to division when subject is empty.
		assert.ok(agg.subjects.some((s) => s.key === 'physics' && s.total === 1));
		// Undated row excluded from monthly timeline.
		assert.deepEqual(agg.monthly.map((m) => m.ym), ['2026-11', '2026-12']);
	});

	test('buildDisclosureSummary, shapeRecentAcknowledgements, and assembleModelAnalytics format fields cleanly', () => {
		const disclosure = buildDisclosureSummary(
			5,
			[
				{ state: 'declared', n: 3 },
				{ state: 'explicit_none', n: 2 },
				{ state: 'none_found', n: 4 },
			],
			[
				{
					id: 'arxiv/2612.00010',
					source: 'arxiv',
					title: 'No AI paper',
					published: new Date('2026-12-08T00:00:00Z'),
					division: 'math',
					subject: '',
					authors: ['A1', 'A2', 'A3', 'A4', 'A5'],
					ack: { source: 'arxiv_html', quote: 'No AI used.' },
				},
			],
		);
		// declared uses max(baseRows.length=5, table=3) = 5 -> checked = 5 + 2 + 4 = 11.
		assert.equal(disclosure.declared, 5);
		assert.equal(disclosure.explicitNone, 2);
		assert.equal(disclosure.noneFound, 4);
		assert.equal(disclosure.checked, 11);
		assert.equal(disclosure.recentExplicitNone[0].published, '2026-12-08');
		assert.equal(disclosure.recentExplicitNone[0].subject, 'math');
		assert.deepEqual(disclosure.recentExplicitNone[0].authors, ['A1', 'A2', 'A3', 'A4']);

		const recent = shapeRecentAcknowledgements([
			{
				id: 'arxiv/2612.00011',
				source: 'arxiv',
				title: 'AI paper',
				published: '2026-12-09',
				division: 'physics',
				subject: 'quant-ph',
				authors: ['B1', 'B2'],
				ai_providers: ['google', 'openai'],
				ai_model_ids: ['gpt-6.3-astra', 'gemini-4-neon'],
				ai_models: ['Python', 'Lean 4', 'GPT-6.3 Astra', 'Gemini 4 Neon'],
				ack: { source: 'arxiv_html', quote: 'Used GPT-6.3 Astra and Gemini 4 Neon.' },
			},
		]);
		assert.deepEqual(recent[0].providers, ['openai', 'google']);
		assert.deepEqual(recent[0].models, ['GPT-6.3 Astra', 'Gemini 4 Neon']);

		const full = assembleModelAnalytics({
			baseRows: [baseRow()],
			availSrcRows: [{ source: 'arxiv', n: 1 }],
			availDivRows: [{ division: 'math', n: 1 }],
			disclosureRows: [{ state: 'declared', n: 1 }],
			explicitNoneRows: [],
			recentRows: [],
		});
		assert.equal(full.totals.papers, 1);
		assert.deepEqual(full.availableSources, [{ source: 'arxiv', n: 1 }]);
		assert.deepEqual(full.availableDivisions, [{ division: 'math', n: 1 }]);
		assert.equal(full.disclosure.checked, 1);
	});

	test('uses by field count arXiv declarations since October, in fields with at least 30', () => {
		const rows = (n: number, over: Partial<AnalyticsBaseRow>) => Array.from({ length: n }, () => baseRow({ ai_uses: ['code'], ...over }));
		const { useFields } = aggregateBaseRows([
			...rows(20, {}), ...rows(10, { ai_uses: ['reasoning', 'writing'] }),
			...rows(5, { published: '2026-05-01' }), ...rows(40, { source: 'hexagon' }), ...rows(29, { subject: 'math.AG' }),
		]);
		assert.deepEqual(useFields, [{ field: 'math.CO', total: 30, byUse: { code: 20, reasoning: 10, writing: 10 } }]);
	});
});
