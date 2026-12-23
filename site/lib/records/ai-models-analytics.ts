// Server-only indexed Postgres aggregations for sidebar model filters and /models analytics.
import type { Db } from '#lib/db.ts';
import { TEXRA_USE_RE } from './ai-models-catalog.ts';
import { FILTER_COUNTS } from './filter-counts.ts';
import { impactCte, impactSources } from './model-impact.ts';
import {
	assembleModelAnalytics,
	emptyModelAnalytics,
	shapeTopModelCounts,
	type AiUseCount,
	type AnalyticsBaseRow,
	type AvailableDivisionRow,
	type AvailableSourceRow,
	type DisclosureCountRow,
	type ExplicitNoneRow,
	type LanguageCount,
	type ModelAnalytics,
	type ModelAnalyticsOptions,
	type ProviderCount,
	type RecentAcknowledgementRow,
	type TopModelCount,
	type TopModelRow,
} from './ai-models-aggregate.ts';
import { AI_USE_IDS } from './ai-uses.ts';

export {
	type AiUseCount,
	type LanguageCount,
	type ModelAnalytics,
	type ModelAnalyticsOptions,
	type ProviderCount,
	type TopModelCount,
};

export const TEXRA_DISCLOSURE = `(cardinality(r.ai_providers) > 0 AND strpos(lower(r.quote), 'texra') > 0 AND r.quote ~* '${TEXRA_USE_RE.source}')`;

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

/** Reported AI use counts across live declarations (for homepage sidebar quick-filters). */
export async function useCounts(db: Db): Promise<AiUseCount[]> {
	try {
		const { rows } = await db.query<{ use: string; n: number }>(`
			SELECT u AS use, count(*)::int AS n
			FROM open_index.record_ai_usage r, unnest(r.ai_uses) AS u
			WHERE NOT r.gone AND cardinality(r.ai_uses) > 0
			GROUP BY u
		`);
		const byId = new Map(rows.map((r) => [r.use, Number(r.n)]));
		return AI_USE_IDS
			.map((use) => ({ use, n: byId.get(use) ?? 0 }))
			.filter((row) => row.n > 0)
			.sort((a, b) => b.n - a.n);
	} catch {
		return [];
	}
}

/** Top programming languages and proof assistants across all live records (for homepage sidebar). */
export async function languageCounts(db: Db, limit = 12): Promise<LanguageCount[]> {
	try {
		const { rows } = await db.query<{ id: string; n: number }>(
			`
			SELECT l AS id, count(*)::int AS n
			FROM open_index.records r, unnest(r.languages) AS l
			WHERE NOT r.gone AND cardinality(r.languages) > 0
			GROUP BY l
			ORDER BY n DESC, l ASC
			LIMIT $1
		`,
			[limit],
		);
		return rows.map((r) => ({ id: r.id, n: Number(r.n) }));
	} catch {
		return [];
	}
}

/** Top specific model versions across all registries (for homepage sidebar quick-filters). */
export async function topModelCounts(db: Db, limit = 10): Promise<TopModelCount[]> {
	try {
		const { rows } = await db.query<TopModelRow>(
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
		);
		return shapeTopModelCounts(rows);
	} catch {
		return [];
	}
}

function buildAnalyticsScope(opts: ModelAnalyticsOptions) {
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
	return {
		srcFilter,
		divFilter,
		params,
		scopeWhere: scopeConds.join(' AND '),
		where: [...scopeConds, 'cardinality(r.ai_providers) > 0'].join(' AND '),
	};
}

function queryAvailableSources(db: Db, divFilter: string): Promise<AvailableSourceRow[]> {
	return db
		.query<AvailableSourceRow>(
			`
			SELECT source, coalesce(sum(n) FILTER (WHERE $1 = '' OR division = $1), 0)::int AS n
			FROM ${FILTER_COUNTS} r
			WHERE NOT gone AND cardinality(ai_providers) > 0
			GROUP BY source ORDER BY n DESC, source
		`,
			[divFilter],
		)
		.then((r) => r.rows);
}

function queryAvailableDivisions(db: Db, srcFilter: string): Promise<AvailableDivisionRow[]> {
	return db
		.query<AvailableDivisionRow>(
			`
			SELECT division, coalesce(sum(n) FILTER (WHERE $1 = '' OR source = $1), 0)::int AS n
			FROM ${FILTER_COUNTS} r
			WHERE NOT gone AND cardinality(ai_providers) > 0 AND division <> ''
			GROUP BY division ORDER BY n DESC, division
		`,
			[srcFilter],
		)
		.then((r) => r.rows);
}

function queryAnalyticsBaseRows(db: Db, where: string, params: unknown[]): Promise<AnalyticsBaseRow[]> {
	return db
		.query<AnalyticsBaseRow>(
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
				(r.quote <> '') AS has_quote, r.ai_uses, r.languages, r.code_tools
			FROM open_index.record_ai_usage r
			LEFT JOIN open_index.work_records wr ON wr.record_id = r.id
			LEFT JOIN impact i ON i.cited_work_id = coalesce(wr.work_id, r.id)
			LEFT JOIN models m ON m.record_id = r.id
			WHERE ${where}
		`,
			[...params, impactSources],
		)
		.then((r) => r.rows);
}

function queryRecentAcknowledgements(db: Db, where: string, params: unknown[]): Promise<RecentAcknowledgementRow[]> {
	return db
		.query<RecentAcknowledgementRow>(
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
		.then((r) => r.rows);
}

function queryDisclosureCounts(db: Db, scopeWhere: string, params: unknown[]): Promise<DisclosureCountRow[]> {
	return db
		.query<DisclosureCountRow>(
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
		.catch(() => []);
}

function queryRecentExplicitNone(db: Db, scopeWhere: string, params: unknown[]): Promise<ExplicitNoneRow[]> {
	return db
		.query<ExplicitNoneRow>(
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
		.catch(() => []);
}

/** Computes full multi-dimensional analytics using indexed Postgres aggregations (zero full-JSONB scan). */
export async function modelAnalytics(db: Db, opts: ModelAnalyticsOptions = {}): Promise<ModelAnalytics> {
	const { srcFilter, divFilter, params, scopeWhere, where } = buildAnalyticsScope(opts);
	try {
		const [availSrcRows, availDivRows, baseRows, recentRows, disclosureRows, explicitNoneRows] = await Promise.all([
			queryAvailableSources(db, divFilter),
			queryAvailableDivisions(db, srcFilter),
			queryAnalyticsBaseRows(db, where, params),
			queryRecentAcknowledgements(db, where, params),
			queryDisclosureCounts(db, scopeWhere, params),
			queryRecentExplicitNone(db, scopeWhere, params),
		]);
		return assembleModelAnalytics({
			baseRows,
			availSrcRows,
			availDivRows,
			disclosureRows,
			explicitNoneRows,
			recentRows,
		});
	} catch {
		return emptyModelAnalytics();
	}
}
