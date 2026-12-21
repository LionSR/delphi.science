// Server-only indexed Postgres aggregations for sidebar model filters and /models analytics.
import type { Db } from '#lib/db.ts';
import {
	cleanAiModels,
	modelInfo,
	sortProviders,
	TEXRA_USE_RE,
	type AiAcknowledgement,
} from './ai-models-catalog.ts';
import { FILTER_COUNTS } from './filter-counts.ts';
import { versionUsage, type VersionUsage } from './model-usage.ts';
import { impactCte, impactSources, modelImpact, type Credit, type ModelImpact } from './model-impact.ts';

export const TEXRA_DISCLOSURE = `(cardinality(r.ai_providers) > 0 AND strpos(lower(r.quote), 'texra') > 0 AND r.quote ~* '${TEXRA_USE_RE.source}')`;

export type ProviderCount = { provider: string; n: number; months: Record<string, number> };
export type TopModelCount = {
	id: string;
	label: string;
	shortLabel: string;
	provider: string;
	version: string;
	kind: 'model' | 'harness';
	n: number;
};

export type ModelAnalyticsOptions = {
	source?: string;
	division?: string;
};

export type ModelAnalytics = {
	impact: ModelImpact;
	// Unique records naming any version, by month. The empty key means all families.
	versionMonths: Record<string, Record<string, number>>;
	totals: {
		papers: number;
		arxivPapers: number;
		multiLabPapers: number;
		withQuote: number;
		distinctLabs: number;
		distinctVersions: number;
		versionedRecords: number;
	};
	providers: {
		id: string;
		total: number;
		solo: number;
		multi: number;
		arxiv: number;
		formalized: number;
		bySource: Record<string, number>;
	}[];
	monthly: {
		ym: string;
		total: number;
		byProvider: Record<string, number>;
	}[];
	coUsage: {
		labs: string[];
		matrix: Record<string, Record<string, number>>;
		topPairs: { a: string; b: string; count: number }[];
		topCombos: { providers: string[]; count: number }[];
	};
	subjects: {
		key: string;
		total: number;
		byProvider: Record<string, number>;
	}[];
	registries: {
		source: string;
		total: number;
		byProvider: Record<string, number>;
	}[];
	topModels: VersionUsage[];
	topHarnesses: {
		id: string;
		label: string;
		provider: string;
		count: number;
		months: Record<string, number>;
	}[];
	availableSources: { source: string; n: number }[];
	availableDivisions: { division: string; n: number }[];
	disclosure: {
		checked: number;
		declared: number;
		explicitNone: number;
		noneFound: number;
		recentExplicitNone: {
			id: string;
			title: string;
			source: string;
			published: string;
			subject: string;
			authors: string[];
			ack: AiAcknowledgement;
		}[];
	};
	recentAcknowledgements: {
		id: string;
		title: string;
		source: string;
		published: string;
		subject: string;
		authors: string[];
		providers: string[];
		modelIds: string[];
		models: string[];
		ack: AiAcknowledgement;
	}[];
};

type BaseRow = {
	work_id: string;
	citations: number;
	independent: number;
	source: string;
	published: string | Date | null;
	division: string;
	subject: string;
	formalized: boolean;
	ai_providers: string[];
	has_quote: boolean;
	versions: string[];
	unversioned: string[];
	tools: string[];
	texra: boolean;
};

const toIsoDay = (v: string | Date | null | undefined): string => {
	if (!v) return '';
	if (v instanceof Date) return v.toISOString().slice(0, 10);
	return String(v).slice(0, 10);
};

function emptyModelAnalytics(): ModelAnalytics {
	return {
		impact: modelImpact([]),
		versionMonths: {},
		totals: { papers: 0, arxivPapers: 0, multiLabPapers: 0, withQuote: 0, distinctLabs: 0, distinctVersions: 0, versionedRecords: 0 },
		providers: [],
		monthly: [],
		coUsage: { labs: [], matrix: {}, topPairs: [], topCombos: [] },
		subjects: [],
		registries: [],
		topModels: [],
		topHarnesses: [],
		availableSources: [],
		availableDivisions: [],
		disclosure: { checked: 0, declared: 0, explicitNone: 0, noneFound: 0, recentExplicitNone: [] },
		recentAcknowledgements: [],
	};
}

/** Undated records count towards a provider's total and stay out of its monthly bars. */
export async function providerCounts(db: Db): Promise<ProviderCount[]> {
	try {
		return (
			await db.query<ProviderCount>(`
			SELECT provider, sum(n)::int AS n,
			       coalesce(jsonb_object_agg(month, n) FILTER (WHERE month IS NOT NULL), '{}') AS months
			FROM (
				SELECT p AS provider, month, sum(uses)::int AS n
				FROM (
					SELECT ai_providers, to_char(published, 'YYYY-MM') AS month, count(*) AS uses
					FROM open_index.record_ai_usage
					WHERE NOT gone AND cardinality(ai_providers) > 0
					GROUP BY 1, 2
				) AS groups, unnest(groups.ai_providers) AS p
				GROUP BY 1, 2
			) AS by_month
			GROUP BY provider
			ORDER BY n DESC, provider ASC
		`)
		).rows;
	} catch {
		return [];
	}
}

/** Top specific model versions across all registries (for homepage sidebar quick-filters). */
export async function topModelCounts(db: Db, limit = 10): Promise<TopModelCount[]> {
	try {
		const rows = (
			await db.query<{
				model_id: string;
				label: string;
				provider: string;
				version: string;
				kind: 'model' | 'harness';
				n: number;
			}>(
				`
			SELECT m.model_id, m.label, m.provider, m.version, m.kind, count(*)::int AS n
			FROM open_index.record_ai_models m
			WHERE m.version <> '' AND m.kind = 'model'
			  AND m.record_id NOT IN (SELECT id FROM open_index.records WHERE gone)
			GROUP BY m.model_id, m.label, m.provider, m.version, m.kind
			ORDER BY n DESC, m.model_id ASC
			LIMIT $1
		`,
				[limit],
			)
		).rows;
		return rows.map((r) => ({
			id: r.model_id,
			label: r.label,
			shortLabel: modelInfo(r.model_id)?.shortLabel ?? r.label,
			provider: r.provider,
			version: r.version,
			kind: r.kind,
			n: Number(r.n),
		}));
	} catch {
		return [];
	}
}

function addProviderCounts(map: Map<string, { total: number; byProvider: Record<string, number> }>, key: string, providers: string[]) {
	let entry = map.get(key);
	if (!entry) {
		entry = { total: 0, byProvider: {} };
		map.set(key, entry);
	}
	entry.total++;
	for (const p of providers) entry.byProvider[p] = (entry.byProvider[p] ?? 0) + 1;
}

function aggregateBaseRows(baseRows: BaseRow[]) {
	let arxivPapers = 0;
	let multiLabPapers = 0;
	let withQuote = 0;

	const provStats = new Map<string, ModelAnalytics['providers'][number]>();
	const monthlyMap = new Map<string, { total: number; byProvider: Record<string, number> }>();
	const subjectMap = new Map<string, { total: number; byProvider: Record<string, number> }>();
	const registryMap = new Map<string, { total: number; byProvider: Record<string, number> }>();
	const matrix: Record<string, Record<string, number>> = {};
	const comboMap = new Map<string, number>();
	const versionMonths: ModelAnalytics['versionMonths'] = {};
	const credits: Credit[] = [];
	const toolCounts = new Map<string, ModelAnalytics['topHarnesses'][number]>();

	for (const r of baseRows) {
		const providers = sortProviders(r.ai_providers ?? []);
		if (!providers.length) continue;

		const families = new Set(r.versions.map((id) => modelInfo(id)?.family || id));
		const month = toIsoDay(r.published).slice(0, 7);
		const tools = new Set(r.tools);
		if (r.texra) tools.add('texra');

		for (const id of tools) {
			const info = modelInfo(id);
			const tool: ModelAnalytics['topHarnesses'][number] = toolCounts.get(id) ?? {
				id,
				label: info?.label ?? id,
				provider: info?.provider ?? 'other',
				count: 0,
				months: {},
			};
			tool.count++;
			if (month) tool.months[month] = (tool.months[month] ?? 0) + 1;
			toolCounts.set(id, tool);
		}

		// One record can declare several releases. Count it once in the denominator of each family.
		if (month && families.size) {
			for (const family of ['', ...families]) {
				const totals = (versionMonths[family] ??= {});
				totals[month] = (totals[month] ?? 0) + 1;
			}
		}
		for (const id of r.unversioned) {
			const model = modelInfo(id);
			if (model && model.id !== 'openai-internal') families.add(model.family || id);
		}

		credits.push({
			work: { id: r.work_id, all: r.citations, independent: r.independent },
			providers: providers.filter((p) => p !== 'other'),
			families: [...families],
			versions: r.versions,
			tools: [...tools],
		});

		const isMulti = providers.length >= 2;
		if (r.source === 'arxiv') arxivPapers++;
		if (isMulti) multiLabPapers++;
		if (r.has_quote) withQuote++;

		for (const p of providers) {
			let st = provStats.get(p);
			if (!st) {
				st = { id: p, total: 0, solo: 0, multi: 0, arxiv: 0, formalized: 0, bySource: {} };
				provStats.set(p, st);
			}
			st.total++;
			if (isMulti) st.multi++;
			else st.solo++;
			if (r.source === 'arxiv') st.arxiv++;
			if (r.formalized) st.formalized++;
			st.bySource[r.source] = (st.bySource[r.source] ?? 0) + 1;
		}

		addProviderCounts(registryMap, r.source, providers);
		if (month) addProviderCounts(monthlyMap, month, providers);
		const subj = r.subject || r.division;
		if (subj) addProviderCounts(subjectMap, subj, providers);

		for (let i = 0; i < providers.length; i++) {
			const a = providers[i];
			matrix[a] ??= {};
			if (providers.length === 1) matrix[a][a] = (matrix[a][a] ?? 0) + 1;
			for (let j = i + 1; j < providers.length; j++) {
				const b = providers[j];
				matrix[b] ??= {};
				matrix[a][b] = (matrix[a][b] ?? 0) + 1;
				matrix[b][a] = (matrix[b][a] ?? 0) + 1;
			}
		}
		if (isMulti) {
			const comboKey = providers.join('+');
			comboMap.set(comboKey, (comboMap.get(comboKey) ?? 0) + 1);
		}
	}

	const providersList = [...provStats.values()].sort((a, b) => b.total - a.total || a.id.localeCompare(b.id));
	const topLabs = providersList.filter((p) => p.id !== 'other').slice(0, 7).map((p) => p.id);

	const topPairs: { a: string; b: string; count: number }[] = [];
	for (let i = 0; i < topLabs.length; i++) {
		for (let j = i + 1; j < topLabs.length; j++) {
			const a = topLabs[i], b = topLabs[j];
			const count = matrix[a]?.[b] ?? 0;
			if (count > 0) topPairs.push({ a, b, count });
		}
	}
	topPairs.sort((x, y) => y.count - x.count);

	const topCombos = [...comboMap.entries()]
		.sort((a, b) => b[1] - a[1])
		.slice(0, 8)
		.map(([key, count]) => ({ providers: key.split('+'), count }));

	const { covered: versionedRecords, versions: topModels } = versionUsage(
		baseRows.map((r) => ({ versions: r.versions, source: r.source, month: toIsoDay(r.published).slice(0, 7), n: 1 })),
	);
	const topHarnesses = [...toolCounts.values()].sort((a, b) => b.count - a.count || a.id.localeCompare(b.id));

	return {
		impact: modelImpact(credits),
		versionMonths,
		totals: {
			papers: baseRows.length,
			arxivPapers,
			multiLabPapers,
			withQuote,
			distinctLabs: providersList.filter((p) => p.id !== 'other').length,
			distinctVersions: topModels.length,
			versionedRecords,
		},
		providers: providersList,
		monthly: [...monthlyMap.entries()].map(([ym, v]) => ({ ym, ...v })).sort((a, b) => a.ym.localeCompare(b.ym)),
		coUsage: { labs: topLabs, matrix, topPairs: topPairs.slice(0, 10), topCombos },
		subjects: [...subjectMap.entries()]
			.map(([key, v]) => ({ key, ...v }))
			.sort((a, b) => b.total - a.total || a.key.localeCompare(b.key))
			.slice(0, 14),
		registries: [...registryMap.entries()]
			.map(([source, v]) => ({ source, ...v }))
			.sort((a, b) => b.total - a.total || a.source.localeCompare(b.source)),
		topModels,
		topHarnesses,
	};
}

/** Computes full multi-dimensional analytics using indexed Postgres aggregations (zero full-JSONB scan). */
export async function modelAnalytics(db: Db, opts: ModelAnalyticsOptions = {}): Promise<ModelAnalytics> {
	const srcFilter = opts.source && opts.source !== 'all' ? opts.source : '';
	const divFilter = opts.division && opts.division !== 'all' ? opts.division : '';

	const params: unknown[] = [];
	const scopeConds = ['NOT r.gone'];
	if (srcFilter) {
		params.push(srcFilter);
		scopeConds.push(`r.source = $${params.length}`);
	}
	if (divFilter) {
		params.push(divFilter);
		scopeConds.push(`r.division = $${params.length}`);
	}
	const scopeWhere = scopeConds.join(' AND ');
	const where = [...scopeConds, 'cardinality(r.ai_providers) > 0'].join(' AND ');

	try {
		const [availSrcRows, availDivRows, baseRows, recentRows, disclosureRows, explicitNoneRows] = await Promise.all([
			db
				.query<{ source: string; n: number }>(
					`
				SELECT source, coalesce(sum(n) FILTER (WHERE $1 = '' OR division = $1), 0)::int AS n
				FROM ${FILTER_COUNTS} r
				WHERE NOT gone AND cardinality(ai_providers) > 0
				GROUP BY source ORDER BY n DESC, source
			`,
					[divFilter],
				)
				.then((r) => r.rows),
			db
				.query<{ division: string; n: number }>(
					`
				SELECT division, coalesce(sum(n) FILTER (WHERE $1 = '' OR source = $1), 0)::int AS n
				FROM ${FILTER_COUNTS} r
				WHERE NOT gone AND cardinality(ai_providers) > 0 AND division <> ''
				GROUP BY division ORDER BY n DESC, division
			`,
					[srcFilter],
				)
				.then((r) => r.rows),
			db
				.query<BaseRow>(
					`
				WITH ${impactCte('$' + (params.length + 1))}, models AS (
					SELECT record_id,
					       array_agg(model_id) FILTER (WHERE kind = 'model' AND version <> '') AS versions,
					       array_agg(model_id) FILTER (WHERE kind = 'model' AND version = '') AS unversioned,
					       array_agg(model_id) FILTER (WHERE kind = 'harness') AS tools
					FROM open_index.record_ai_models
					GROUP BY record_id
				)
				SELECT
					coalesce(wr.work_id, r.id) AS work_id,
					coalesce(i.citations, 0) AS citations, coalesce(i.independent, 0) AS independent,
					r.source, r.published, r.division, r.subject, r.formalized, r.ai_providers,
					coalesce(m.versions, '{}') AS versions, coalesce(m.unversioned, '{}') AS unversioned,
					coalesce(m.tools, '{}') AS tools, ${TEXRA_DISCLOSURE} AS texra,
					(r.quote <> '') AS has_quote
				FROM open_index.record_ai_usage r
				LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
				LEFT JOIN impact i ON i.cited_work_id = coalesce(wr.work_id, r.id)
				LEFT JOIN models m ON m.record_id = r.id
				WHERE ${where}
			`,
					[...params, impactSources],
				)
				.then((r) => r.rows),
			db
				.query<{
					id: string;
					source: string;
					title: string;
					published: string | Date | null;
					division: string;
					subject: string;
					ai_providers: string[];
					ai_model_ids: string[] | null;
					ai_models: string[] | null;
					ack: AiAcknowledgement;
					authors: string[] | null;
				}>(
					`
				SELECT
					r.id, r.source, r.title, r.published, r.division, r.subject,
					r.ai_providers,
					r.record->'ai_model_ids' AS ai_model_ids,
					r.record->'ai_models' AS ai_models,
					r.record->'ai_acknowledgement' AS ack,
					r.record->'authors' AS authors
				FROM open_index.records r
				WHERE ${where} AND coalesce(r.record->'ai_acknowledgement'->>'quote', '') <> ''
				ORDER BY r.published DESC NULLS LAST, r.id ASC
				LIMIT 24
			`,
					params,
				)
				.then((r) => r.rows),
			db
				.query<{ state: string; n: number }>(
					`
				SELECT
					CASE
						WHEN r.ai_disclosure = 'declared' OR cardinality(r.ai_providers) > 0 THEN 'declared'
						ELSE r.ai_disclosure
					END AS state,
					sum(n)::int AS n
				FROM ${FILTER_COUNTS} r
				WHERE ${scopeWhere} AND (r.ai_disclosure <> '' OR cardinality(r.ai_providers) > 0)
				GROUP BY 1
			`,
					params,
				)
				.then((r) => r.rows)
				.catch(() => []),
			db
				.query<{
					id: string;
					source: string;
					title: string;
					published: string | Date | null;
					division: string;
					subject: string;
					ack: AiAcknowledgement;
					authors: string[] | null;
				}>(
					`
				SELECT
					r.id, r.source, r.title, r.published, r.division, r.subject,
					r.record->'ai_acknowledgement' AS ack,
					r.record->'authors' AS authors
				FROM open_index.records r
				WHERE ${scopeWhere}
				  AND r.ai_disclosure = 'explicit_none'
				  AND coalesce(r.record->'ai_acknowledgement'->>'quote', '') <> ''
				ORDER BY r.published DESC NULLS LAST, r.id ASC
				LIMIT 12
			`,
					params,
				)
				.then((r) => r.rows)
				.catch(() => []),
		]);

		const aggregated = aggregateBaseRows(baseRows);
		const disclosureMap = new Map(disclosureRows.map((d) => [d.state, Number(d.n)]));
		const declaredCount = Math.max(baseRows.length, disclosureMap.get('declared') ?? 0);
		const explicitNoneCount = disclosureMap.get('explicit_none') ?? 0;
		const noneFoundCount = disclosureMap.get('none_found') ?? 0;

		return {
			...aggregated,
			availableSources: availSrcRows.map((r) => ({ source: r.source, n: Number(r.n) })),
			availableDivisions: availDivRows.map((r) => ({ division: r.division, n: Number(r.n) })),
			disclosure: {
				checked: declaredCount + explicitNoneCount + noneFoundCount,
				declared: declaredCount,
				explicitNone: explicitNoneCount,
				noneFound: noneFoundCount,
				recentExplicitNone: explicitNoneRows.map((r) => ({
					id: r.id,
					title: r.title,
					source: r.source,
					published: toIsoDay(r.published),
					subject: r.subject || r.division || '',
					authors: Array.isArray(r.authors) ? r.authors.slice(0, 4).map(String) : [],
					ack: r.ack,
				})),
			},
			recentAcknowledgements: recentRows.map((r) => ({
				id: r.id,
				title: r.title,
				source: r.source,
				published: toIsoDay(r.published),
				subject: r.subject || r.division || '',
				authors: Array.isArray(r.authors) ? r.authors.slice(0, 4).map(String) : [],
				providers: sortProviders(r.ai_providers ?? []),
				modelIds: Array.isArray(r.ai_model_ids) ? r.ai_model_ids.map(String) : [],
				models: cleanAiModels(Array.isArray(r.ai_models) ? r.ai_models.map(String) : []),
				ack: r.ack,
			})),
		};
	} catch {
		return emptyModelAnalytics();
	}
}
