// Canonical AI provider & llm-zoo model version catalog, alias resolution, and indexed SQL aggregations for /models.
import taxonomy from './ai-models.json' with { type: 'json' };
import type { Db } from '#lib/db.ts';

export type AiProviderInfo = {
	readonly id: string;
	readonly name: string;
	readonly short: string;
	readonly colorLight: string;
	readonly colorDark: string;
	readonly aliases: readonly string[];
};

export type AiFamilyInfo = {
	readonly id: string;
	readonly provider: string;
	readonly label: string;
	readonly aliases: readonly string[];
};

export type AiModelInfo = {
	readonly id: string;
	readonly ref?: string;
	readonly provider: string;
	readonly family: string;
	readonly version: string;
	readonly label: string;
	readonly shortLabel: string;
	readonly kind: 'model' | 'harness';
	readonly released?: string;
	readonly retired?: boolean;
	readonly aliases: readonly string[];
};

export type AiDisclosureState = '' | 'declared' | 'explicit_none' | 'none_found';

export type AiAcknowledgement = {
	quote?: string;
	section?: string;
	source: string;
	url?: string;
	extracted_at?: string;
};

export const AI_PROVIDERS: readonly AiProviderInfo[] = taxonomy.providers;
export const AI_FAMILIES: readonly AiFamilyInfo[] = taxonomy.families;
export const AI_MODELS: readonly AiModelInfo[] = taxonomy.models as unknown as AiModelInfo[];
export const AI_PROVIDER_IDS: readonly string[] = AI_PROVIDERS.map((p) => p.id);

const PROVIDER_BY_ID = new Map<string, AiProviderInfo>(AI_PROVIDERS.map((p) => [p.id, p]));
const PROVIDER_ORDER = new Map<string, number>(AI_PROVIDERS.map((p, idx) => [p.id, idx]));
const FAMILY_BY_ID = new Map<string, AiFamilyInfo>(AI_FAMILIES.map((f) => [f.id, f]));
const MODEL_BY_ID = new Map<string, AiModelInfo>(AI_MODELS.map((m) => [m.id, m]));

const normKey = (s: string) =>
	s.trim().toLowerCase()
		.replace(/[–—_]+/g, '-')
		.replace(/\s+/g, ' ');

const normLoose = (s: string) =>
	normKey(s)
		.replace(/(\d)-(\d)/g, '$1.$2')
		.replace(/[-/]+/g, ' ')
		.replace(/\s+/g, ' ')
		.trim();

const PROVIDER_ALIAS = new Map<string, string>();
for (const p of AI_PROVIDERS) {
	for (const k of [p.id, p.name, p.short, ...p.aliases]) {
		PROVIDER_ALIAS.set(normKey(k), p.id);
		PROVIDER_ALIAS.set(normLoose(k), p.id);
	}
}

const FAMILY_ALIAS = new Map<string, string>();
for (const f of AI_FAMILIES) {
	for (const k of [f.id, f.label, ...f.aliases]) {
		FAMILY_ALIAS.set(normKey(k), f.id);
		FAMILY_ALIAS.set(normLoose(k), f.id);
	}
}

const MODEL_ALIAS = new Map<string, string>();
for (const m of AI_MODELS) {
	for (const k of [m.id, m.label, ...(m.ref ? [m.ref] : []), ...m.aliases]) {
		const nk = normKey(k);
		const nl = normLoose(k);
		// Prefer concrete versioned models over generic entries if an alias collides.
		const prefer = (existing: string | undefined) => {
			if (!existing) return true;
			const cur = MODEL_BY_ID.get(existing);
			return Boolean(cur && !cur.version && m.version);
		};
		if (prefer(MODEL_ALIAS.get(nk))) MODEL_ALIAS.set(nk, m.id);
		if (prefer(MODEL_ALIAS.get(nl))) MODEL_ALIAS.set(nl, m.id);
	}
}

export function providerInfo(id: string): AiProviderInfo {
	return PROVIDER_BY_ID.get(id) ?? PROVIDER_BY_ID.get('other')!;
}

export function modelInfo(id: string): AiModelInfo | undefined {
	return MODEL_BY_ID.get(id);
}

export function familyInfo(id: string): AiFamilyInfo | undefined {
	return FAMILY_BY_ID.get(id);
}

/** Resolves a provider slug or friendly alias (e.g. "claude" -> "anthropic", "gemini" -> "google"). */
export function resolveProviderAlias(raw: string): string | null {
	const nk = normKey(raw);
	return PROVIDER_ALIAS.get(nk) ?? PROVIDER_ALIAS.get(normLoose(raw)) ?? null;
}

export type ResolvedModelQuery =
	| { kind: 'model'; id: string; label: string; provider: string }
	| { kind: 'family'; id: string; label: string; provider: string }
	| { kind: 'provider'; id: string; label: string }
	| { kind: 'substring'; raw: string };

/**
 * Resolves any user-typed `model:` query (provider, model family, exact version, or human alias like
 * "Opus 5.5", "claude-opus-5-5", "Astra 6.3", "Gemini Neon 4", "codex") into an indexed target.
 */
export function resolveModelQuery(raw: string): ResolvedModelQuery {
	const nk = normKey(raw);
	const nl = normLoose(raw);
	if (!nk) return { kind: 'substring', raw };

	// 1. Exact provider slug/alias when user explicitly names a lab (e.g. openai, anthropic, google, claude, gemini)
	//    Wait: check concrete versioned model or harness FIRST so "codex", "chatgpt", "aristotle", "opus 5.5" match specifically!
	const modId = MODEL_ALIAS.get(nk) ?? MODEL_ALIAS.get(nl);
	if (modId) {
		const mod = MODEL_BY_ID.get(modId)!;
		// If the user typed a broad family alias (e.g. "gpt-6", "claude opus", "claude fable", "gemini 4")
		// prefer family match so `model:gpt-6` finds GPT-6 Astra, GPT-6.2 Astra, GPT-6.3 Astra, GPT-6.1 Sol, etc.!
		const famId = FAMILY_ALIAS.get(nk) ?? FAMILY_ALIAS.get(nl);
		if (famId && (mod.id === famId || !mod.version || famId === 'gpt-6' && nk.replace(/\s+/g, '-') === 'gpt-6')) {
			const fam = FAMILY_BY_ID.get(famId)!;
			return { kind: 'family', id: fam.id, label: fam.label, provider: fam.provider };
		}
		// If the user typed a bare lab name like "claude", "gemini", "grok", "deepseek", "kimi", "qwen", "glm", "minimax", "mistral",
		// match the whole provider so `model:claude` finds every Claude version (Opus 5.5, Fable 5.2, Sonnet 5.5, Claude Code...).
		const provId = PROVIDER_ALIAS.get(nk) ?? PROVIDER_ALIAS.get(nl);
		if (provId && (mod.id === provId || mod.id === 'claude' || mod.id === 'gemini' || mod.id === 'grok' || mod.id === 'kimi' || mod.id === 'qwen' || mod.id === 'glm' || mod.id === 'minimax' || mod.id === 'mistral' || mod.id === 'openai-internal')) {
			const prov = PROVIDER_BY_ID.get(provId)!;
			return { kind: 'provider', id: prov.id, label: prov.name };
		}
		return { kind: 'model', id: mod.id, label: mod.label, provider: mod.provider };
	}

	// 2. Family match (e.g. "gpt-6", "claude-opus", "gemini-4", "grok-4", "kimi-k3", "glm-5")
	const famId = FAMILY_ALIAS.get(nk) ?? FAMILY_ALIAS.get(nl);
	if (famId) {
		const fam = FAMILY_BY_ID.get(famId)!;
		return { kind: 'family', id: fam.id, label: fam.label, provider: fam.provider };
	}

	// 3. Provider match (e.g. "openai", "anthropic", "google", "xai", "zhipu")
	const provId = PROVIDER_ALIAS.get(nk) ?? PROVIDER_ALIAS.get(nl);
	if (provId) {
		const prov = PROVIDER_BY_ID.get(provId)!;
		return { kind: 'provider', id: prov.id, label: prov.name };
	}

	return { kind: 'substring', raw: raw.trim() };
}

export function sortProviders(ids: Iterable<string>): string[] {
	const unique = new Set<string>();
	for (const id of ids) {
		if (PROVIDER_BY_ID.has(id)) unique.add(id);
	}
	if (unique.size > 1) unique.delete('other');
	return [...unique].sort((a, b) => (PROVIDER_ORDER.get(a) ?? 99) - (PROVIDER_ORDER.get(b) ?? 99));
}

// Non-AI software, CAS, theorem provers, compilers, and libraries that Hexagon tools[] sometimes mixes in.
const NON_AI_TOOL_RE = /^(?:python(?:\s*3(?:\.\d+)?)?|cpython|sympy|numpy|scipy|pandas|matplotlib|sagemath|sage|mathematica|magma|maple|matlab|pari\/?gp|gap|macaulay2|singular|normaliz|flint|arb|python-flint|mpmath|gmp|gmpy2|cadical|kissat|pysat|drat-trim|lrat-check|z3(?:\s+smt\s+solver)?|nauty|bliss|highs|gfan|walnut|oscar\.jl|rust|c\+\+|c|g\+\+|gcc|clang|apple\s+clang|zig|julia|node\.js|lean(?:\s*4)?|mathlib4?|lake|nanoda(?:_bin)?|con-ron|lean4export|comparator|palomar\s+comparator|hol\s+light|isabelle|agda|coq|rocq|mace4|prover9|pdflatex|xelatex|lualatex|latexmk|tex\s+live|microsoft\s+word|ec2|google\s+cloud\s+vm|networkx|decimal|pandsysroots|pandroots|sl2reps|symtex|sage-flatsurf|cake_lpr|primesum|programming\s+language|exact\s+rational.*|computational.*|smt\s+and\s+horn.*|outward-rounded.*|pro|q)$/i;

/** Normalizes a raw model string (with optional effort notes/parentheticals) into its canonical llm-zoo AiModelInfo. */
export function matchCatalogModel(raw: string): AiModelInfo | null {
	const s = raw.trim();
	if (!s || NON_AI_TOOL_RE.test(s)) return null;
	// Try exact match first
	const direct = MODEL_ALIAS.get(normKey(s)) ?? MODEL_ALIAS.get(normLoose(s));
	if (direct) return MODEL_BY_ID.get(direct) ?? null;

	// Strip trailing effort/date/mode parentheticals and colon notes (Hexagon style)
	const stripped = s.replace(/\s*\([^)]*\)/g, ' ').replace(/:\s+.*$/, '').replace(/\s+/g, ' ').trim();
	if (stripped && stripped !== s) {
		const hit = MODEL_ALIAS.get(normKey(stripped)) ?? MODEL_ALIAS.get(normLoose(stripped));
		if (hit) return MODEL_BY_ID.get(hit) ?? null;
	}

	// Longest-alias substring fallback over cleaned text
	const hay = ` ${normLoose(s)} `;
	let best: AiModelInfo | null = null;
	let bestLen = 0;
	for (const m of AI_MODELS) {
		for (const alias of m.aliases) {
			const al = normLoose(alias);
			if (al.length < 3 || al.length <= bestLen) continue;
			if (hay.includes(` ${al} `)) {
				best = m;
				bestLen = al.length;
			}
		}
	}
	return best;
}

/** Backwards-compatible wrapper returning { label, provider }. */
export function normalizeModelFamily(raw: string): { label: string; provider: string } | null {
	const m = matchCatalogModel(raw);
	return m ? { label: m.label, provider: m.provider } : null;
}

/** Infers canonical AI provider slugs from raw model/tool strings. */
export function inferProvidersFromModels(models: readonly string[] | null | undefined): string[] {
	if (!models?.length) return [];
	const found: string[] = [];
	for (const raw of models) {
		const m = matchCatalogModel(String(raw ?? ''));
		if (m) found.push(m.provider);
		else {
			const p = resolveProviderAlias(String(raw ?? ''));
			if (p) found.push(p);
		}
	}
	return sortProviders(found);
}

/** Infers canonical model IDs from a record's `ai_model_ids` or raw `ai_models`. */
export function inferModelIds(record: Record<string, unknown>): string[] {
	const out = new Set<string>();
	if (Array.isArray(record.ai_model_ids)) {
		for (const id of record.ai_model_ids) {
			const s = String(id ?? '').trim();
			if (MODEL_BY_ID.has(s)) out.add(s);
		}
	}
	if (out.size === 0 && Array.isArray(record.ai_models)) {
		for (const raw of record.ai_models) {
			const m = matchCatalogModel(String(raw ?? ''));
			if (m) out.add(m.id);
		}
	}
	return [...out];
}

/** Expands canonical model IDs into the GIN-indexed search array (model IDs + parent family IDs). */
export function expandIndexModelIds(modelIds: Iterable<string>): string[] {
	const out = new Set<string>();
	for (const id of modelIds) {
		const m = MODEL_BY_ID.get(id);
		if (!m) continue;
		out.add(m.id);
		if (m.family) out.add(m.family);
	}
	return [...out].sort();
}

/** Resolves a record's canonical AI provider list from `ai_providers`, `ai_model_ids`, or fallback `ai_models`. */
export function recordProviders(record: Record<string, unknown>): string[] {
	if (Array.isArray(record.ai_providers) && record.ai_providers.length > 0) {
		return sortProviders(record.ai_providers.map(String));
	}
	const mids = inferModelIds(record);
	if (mids.length > 0) {
		return sortProviders(mids.map((id) => MODEL_BY_ID.get(id)?.provider ?? '').filter(Boolean));
	}
	if (Array.isArray(record.ai_models) && record.ai_models.length > 0) {
		return inferProvidersFromModels(record.ai_models.map(String));
	}
	return [];
}

/** Resolves a record's canonical AI disclosure state ('declared' | 'explicit_none' | 'none_found' | ''). */
export function recordAiDisclosure(record: Record<string, unknown>): AiDisclosureState {
	const raw = typeof record.ai_disclosure === 'string' ? record.ai_disclosure.trim() : '';
	if (raw === 'declared') return 'declared';
	if (recordProviders(record).length > 0) return 'declared';
	if (raw === 'explicit_none' || raw === 'none_found') return raw;
	return '';
}

/** True when a record should display AI model logos or an explicit "No AI declared" chip beside its author row. */
export function hasAuthorRowAiBadge(record: Record<string, unknown>): boolean {
	const state = recordAiDisclosure(record);
	return state === 'declared' || state === 'explicit_none';
}

/** Resolves structured canonical models & harnesses for UI chips and record cards. */
export function recordStructuredModels(record: Record<string, unknown>): {
	providers: string[];
	models: AiModelInfo[];
	harnesses: AiModelInfo[];
	bestVersionByProvider: Map<string, AiModelInfo>;
} {
	const mids = inferModelIds(record);
	const resolved = mids.map((id) => MODEL_BY_ID.get(id)).filter((m): m is AiModelInfo => Boolean(m));
	const models = resolved.filter((m) => m.kind === 'model');
	const harnesses = resolved.filter((m) => m.kind === 'harness');
	const providers = recordProviders(record);

	// For each provider on a paper card, pick its most specific versioned model (else highest-signal harness like Codex / Claude Code).
	const bestVersionByProvider = new Map<string, AiModelInfo>();
	for (const prov of providers) {
		const provModels = models.filter((m) => m.provider === prov && m.version);
		if (provModels.length > 0) {
			// Sort newest / highest version first
			provModels.sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true }) || b.id.length - a.id.length);
			bestVersionByProvider.set(prov, provModels[0]);
			continue;
		}
		const provNamed = models.filter((m) => m.provider === prov && m.id !== prov && m.id !== 'openai-internal' && m.id !== 'claude' && m.id !== 'gemini');
		if (provNamed.length > 0) {
			bestVersionByProvider.set(prov, provNamed[0]);
			continue;
		}
		const provHarnesses = harnesses.filter((m) => m.provider === prov && m.id !== 'chatgpt');
		if (provHarnesses.length > 0) {
			bestVersionByProvider.set(prov, provHarnesses[0]);
		}
	}
	return { providers, models, harnesses, bestVersionByProvider };
}

/** Filters an array of raw `ai_models` strings down to clean, deduplicated AI model names. */
export function cleanAiModels(models: readonly string[] | null | undefined): string[] {
	if (!models?.length) return [];
	const out: string[] = [];
	const seen = new Set<string>();
	for (const raw of models) {
		const m = matchCatalogModel(String(raw ?? ''));
		if (!m || seen.has(m.label)) continue;
		seen.add(m.label);
		out.push(m.label);
	}
	return out;
}

/** Normalized rows for inserting into `open_index.record_ai_models`. */
export function recordModelRows(recordId: string, record: Record<string, unknown>): {
	record_id: string;
	model_id: string;
	provider: string;
	family: string;
	version: string;
	label: string;
	kind: 'model' | 'harness';
}[] {
	const mids = inferModelIds(record);
	const rows = mids
		.map((id) => MODEL_BY_ID.get(id))
		.filter((m): m is AiModelInfo => Boolean(m))
		.map((m) => ({
			record_id: recordId,
			model_id: m.id,
			provider: m.provider,
			family: m.family,
			version: m.version,
			label: m.label,
			kind: m.kind,
		}));
	// If a record has ai_providers without specific model IDs, emit a generic provider-level row so SQL counts stay exact.
	if (!rows.length) {
		for (const prov of recordProviders(record)) {
			const p = providerInfo(prov);
			rows.push({
				record_id: recordId,
				model_id: prov,
				provider: prov,
				family: prov,
				version: '',
				label: p.name,
				kind: 'model',
			});
		}
	}
	return rows;
}

// ---- Indexed SQL aggregations for sidebar & /models visualizations ----

export type ProviderCount = { provider: string; n: number };
export type TopModelCount = { id: string; label: string; shortLabel: string; provider: string; version: string; kind: 'model' | 'harness'; n: number };

/** Paper counts per canonical AI provider, most first (for homepage sidebar). */
export async function providerCounts(db: Db): Promise<ProviderCount[]> {
	try {
		const rows = (await db.query<{ provider: string; n: number }>(`
			SELECT p AS provider, count(*)::int AS n
			FROM open_index.records r, unnest(r.ai_providers) AS p
			WHERE NOT r.gone AND cardinality(r.ai_providers) > 0
			GROUP BY p
			ORDER BY n DESC, p ASC
		`)).rows;
		return rows.map((r) => ({ provider: r.provider, n: Number(r.n) }));
	} catch {
		return [];
	}
}

/** Top specific model versions across all registries (for homepage sidebar quick-filters). */
export async function topModelCounts(db: Db, limit = 10): Promise<TopModelCount[]> {
	try {
		const rows = (await db.query<{
			model_id: string; label: string; provider: string; version: string; kind: 'model' | 'harness'; n: number;
		}>(`
			SELECT m.model_id, m.label, m.provider, m.version, m.kind, count(*)::int AS n
			FROM open_index.record_ai_models m
			JOIN open_index.records r ON r.id = m.record_id
			WHERE NOT r.gone AND m.version <> '' AND m.kind = 'model'
			GROUP BY m.model_id, m.label, m.provider, m.version, m.kind
			ORDER BY n DESC, m.model_id ASC
			LIMIT $1
		`, [limit])).rows;
		return rows.map((r) => ({
			id: r.model_id,
			label: r.label,
			shortLabel: MODEL_BY_ID.get(r.model_id)?.shortLabel ?? r.label,
			provider: r.provider,
			version: r.version,
			kind: r.kind,
			n: Number(r.n),
		}));
	} catch {
		return [];
	}
}

export type ModelAnalyticsOptions = {
	source?: string;
	division?: string;
};

export type ModelAnalytics = {
	totals: {
		papers: number;
		arxivPapers: number;
		multiLabPapers: number;
		withQuote: number;
		distinctLabs: number;
		distinctVersions: number;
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
	topModels: {
		id: string;
		label: string;
		shortLabel: string;
		provider: string;
		version: string;
		kind: 'model' | 'harness';
		count: number;
	}[];
	topHarnesses: {
		id: string;
		label: string;
		provider: string;
		count: number;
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

const toIsoDay = (v: string | Date | null | undefined): string => {
	if (!v) return '';
	if (v instanceof Date) return v.toISOString().slice(0, 10);
	return String(v).slice(0, 10);
};

/** Computes full multi-dimensional analytics using indexed Postgres aggregations (zero full-JSONB scan!). */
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
		const [
			availSrcRows,
			availDivRows,
			baseRows,
			versionRows,
			recentRows,
			disclosureRows,
			explicitNoneRows,
		] = await Promise.all([
			db.query<{ source: string; n: number }>(`
				SELECT source, count(*)::int AS n
				FROM open_index.records
				WHERE NOT gone AND cardinality(ai_providers) > 0
				GROUP BY source ORDER BY n DESC
			`).then((r) => r.rows),
			db.query<{ division: string; n: number }>(`
				SELECT division, count(*)::int AS n
				FROM open_index.records
				WHERE NOT gone AND cardinality(ai_providers) > 0 AND division <> ''
				GROUP BY division ORDER BY n DESC
			`).then((r) => r.rows),
			// Lightweight projection (NO full JSONB record column!) for exact provider, timeline, matrix, subject & registry math
			db.query<{
				source: string;
				published: string | Date | null;
				division: string;
				subject: string;
				formalized: boolean;
				ai_providers: string[];
				has_quote: boolean;
			}>(`
				SELECT
					r.source, r.published, r.division, r.subject, r.formalized, r.ai_providers,
					(coalesce(r.record->'ai_acknowledgement'->>'quote', '') <> '') AS has_quote
				FROM open_index.records r
				WHERE ${where}
			`, params).then((r) => r.rows),
			// Indexed SQL GROUP BY over normalized record_ai_models table!
			db.query<{
				model_id: string;
				label: string;
				provider: string;
				version: string;
				kind: 'model' | 'harness';
				n: number;
			}>(`
				SELECT m.model_id, m.label, m.provider, m.version, m.kind, count(*)::int AS n
				FROM open_index.record_ai_models m
				JOIN open_index.records r ON r.id = m.record_id
				WHERE ${where}
				GROUP BY m.model_id, m.label, m.provider, m.version, m.kind
				ORDER BY n DESC, m.model_id ASC
			`, params).then((r) => r.rows).catch(() => []),
			// Only fetch 24 recent records with verbatim quotes
			db.query<{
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
			}>(`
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
			`, params).then((r) => r.rows),
			// Indexed 3-state disclosure breakdown (declared / explicit_none / none_found)
			db.query<{ state: string; n: number }>(`
				SELECT
					CASE
						WHEN r.ai_disclosure = 'declared' OR cardinality(r.ai_providers) > 0 THEN 'declared'
						ELSE r.ai_disclosure
					END AS state,
					count(*)::int AS n
				FROM open_index.records r
				WHERE ${scopeWhere} AND (r.ai_disclosure <> '' OR cardinality(r.ai_providers) > 0)
				GROUP BY 1
			`, params).then((r) => r.rows).catch(() => []),
			// Recent explicit "no AI used" declarations with verbatim author quotes
			db.query<{
				id: string;
				source: string;
				title: string;
				published: string | Date | null;
				division: string;
				subject: string;
				ack: AiAcknowledgement;
				authors: string[] | null;
			}>(`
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
			`, params).then((r) => r.rows).catch(() => []),
		]);

		let arxivPapers = 0;
		let multiLabPapers = 0;
		let withQuote = 0;

		const provStats = new Map<string, {
			id: string; total: number; solo: number; multi: number; arxiv: number; formalized: number;
			bySource: Record<string, number>;
		}>();
		const monthlyMap = new Map<string, { ym: string; total: number; byProvider: Record<string, number> }>();
		const subjectMap = new Map<string, { key: string; total: number; byProvider: Record<string, number> }>();
		const registryMap = new Map<string, { source: string; total: number; byProvider: Record<string, number> }>();
		const matrix: Record<string, Record<string, number>> = {};
		const comboMap = new Map<string, number>();

		for (const r of baseRows) {
			const providers = sortProviders(r.ai_providers ?? []);
			if (!providers.length) continue;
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

			// Registry × lab breakdown
			let reg = registryMap.get(r.source);
			if (!reg) {
				reg = { source: r.source, total: 0, byProvider: {} };
				registryMap.set(r.source, reg);
			}
			reg.total++;
			for (const p of providers) reg.byProvider[p] = (reg.byProvider[p] ?? 0) + 1;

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

			const pub = toIsoDay(r.published);
			if (pub >= '2025-01-01' && pub <= '2027-01-01') {
				const ym = pub.slice(0, 7);
				let m = monthlyMap.get(ym);
				if (!m) {
					m = { ym, total: 0, byProvider: {} };
					monthlyMap.set(ym, m);
				}
				m.total++;
				for (const p of providers) m.byProvider[p] = (m.byProvider[p] ?? 0) + 1;
			}

			const subj = r.subject || r.division;
			if (subj) {
				let s = subjectMap.get(subj);
				if (!s) {
					s = { key: subj, total: 0, byProvider: {} };
					subjectMap.set(subj, s);
				}
				s.total++;
				for (const p of providers) s.byProvider[p] = (s.byProvider[p] ?? 0) + 1;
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

		const GENERIC_STUBS = new Set([
			'openai', 'openai-internal', 'anthropic', 'claude', 'google', 'gemini', 'deepseek',
			'xai', 'grok', 'moonshot', 'kimi', 'alibaba', 'qwen', 'glm', 'minimax', 'meta', 'mistral', 'other',
		]);
		const topModels = versionRows
			.filter((v) => v.kind === 'model' && (v.version !== '' || !GENERIC_STUBS.has(v.model_id)))
			.filter((v) => v.version !== '' || v.model_id === 'aristotle' || v.model_id === 'axiomprover' || v.model_id === 'alphaproof')
			.slice(0, 24)
			.map((v) => ({
				id: v.model_id,
				label: v.label,
				shortLabel: MODEL_BY_ID.get(v.model_id)?.shortLabel ?? v.label,
				provider: v.provider,
				version: v.version,
				kind: v.kind,
				count: Number(v.n),
			}));

		const topHarnesses = versionRows
			.filter((v) => v.kind === 'harness')
			.slice(0, 12)
			.map((v) => ({
				id: v.model_id,
				label: v.label,
				provider: v.provider,
				count: Number(v.n),
			}));

		const distinctVersions = versionRows.filter((v) => v.kind === 'model' && v.version !== '').length;

		const disclosureMap = new Map(disclosureRows.map((d) => [d.state, Number(d.n)]));
		const declaredCount = Math.max(baseRows.length, disclosureMap.get('declared') ?? 0);
		const explicitNoneCount = disclosureMap.get('explicit_none') ?? 0;
		const noneFoundCount = disclosureMap.get('none_found') ?? 0;

		return {
			totals: {
				papers: baseRows.length,
				arxivPapers,
				multiLabPapers,
				withQuote,
				distinctLabs: providersList.filter((p) => p.id !== 'other').length,
				distinctVersions,
			},
			providers: providersList,
			monthly: [...monthlyMap.values()].sort((a, b) => a.ym.localeCompare(b.ym)),
			coUsage: { labs: topLabs, matrix, topPairs: topPairs.slice(0, 10), topCombos },
			subjects: [...subjectMap.values()].sort((a, b) => b.total - a.total || a.key.localeCompare(b.key)).slice(0, 14),
			registries: [...registryMap.values()].sort((a, b) => b.total - a.total || a.source.localeCompare(b.source)),
			topModels,
			topHarnesses,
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
		return {
			totals: { papers: 0, arxivPapers: 0, multiLabPapers: 0, withQuote: 0, distinctLabs: 0, distinctVersions: 0 },
			providers: [], monthly: [], coUsage: { labs: [], matrix: {}, topPairs: [], topCombos: [] },
			subjects: [], registries: [], topModels: [], topHarnesses: [],
			availableSources: [], availableDivisions: [],
			disclosure: { checked: 0, declared: 0, explicitNone: 0, noneFound: 0, recentExplicitNone: [] },
			recentAcknowledgements: [],
		};
	}
}
