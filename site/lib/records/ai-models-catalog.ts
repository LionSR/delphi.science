// Pure, client-safe AI provider & llm-zoo model version catalog, alias resolution, and record normalization.
// Safe to import in 'use client' components: zero database or server-only dependencies.
import taxonomy from './ai-models.json' with { type: 'json' };
import type { AiUseId } from './ai-uses.ts';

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
	readonly homepage?: string;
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
	uses?: AiUseId[];
	uses_by?: string;
	models_by?: string;
	source_hash?: string;
};

const AI_PROVIDERS: readonly AiProviderInfo[] = taxonomy.providers;
export const AI_FAMILIES: readonly AiFamilyInfo[] = taxonomy.families;
export const AI_MODELS: readonly AiModelInfo[] = taxonomy.models as unknown as AiModelInfo[];

const PROVIDER_BY_ID = new Map<string, AiProviderInfo>(AI_PROVIDERS.map((p) => [p.id, p]));
const PROVIDER_ORDER = new Map<string, number>(AI_PROVIDERS.map((p, idx) => [p.id, idx]));
const FAMILY_BY_ID = new Map<string, AiFamilyInfo>(AI_FAMILIES.map((f) => [f.id, f]));
const MODEL_BY_ID = new Map<string, AiModelInfo>(AI_MODELS.map((m) => [m.id, m]));

const GENERIC_PROVIDER_MODEL_IDS = new Set([
	'claude', 'gemini', 'grok', 'kimi', 'qwen', 'glm', 'minimax', 'mistral', 'openai-internal',
]);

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
		const prefer = (existing: string | undefined) => {
			if (!existing) return true;
			const cur = MODEL_BY_ID.get(existing);
			return Boolean(cur && !cur.version && m.version);
		};
		if (prefer(MODEL_ALIAS.get(nk))) MODEL_ALIAS.set(nk, m.id);
		if (prefer(MODEL_ALIAS.get(nl))) MODEL_ALIAS.set(nl, m.id);
	}
}

// Single source of truth synced from sync-llm-zoo.mjs into ai-models.json (shared with Python ai_ack.catalog).
const NON_AI_TOOL_RE = new RegExp(taxonomy.nonAiToolPattern, 'i');

// Earlier catalogues retained the model and quote but dropped TeXRA. Until cached disclosures are
// re-extracted, apply the same explicit-use test on cards, searches, and charts.
export const TEXRA_USE_RE = /(^|[^a-z0-9])(?:agents? using|we used|via|through)\s+texra(?:\.ai)?($|[^a-z0-9_-])/i;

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

	// Provider links use the provider ID, even when it also appears as a model alias (e.g. Harmonic).
	const provider = PROVIDER_BY_ID.get(nk);
	if (provider) return { kind: 'provider', id: provider.id, label: provider.name };

	const modId = MODEL_ALIAS.get(nk) ?? MODEL_ALIAS.get(nl);
	if (modId) {
		const mod = MODEL_BY_ID.get(modId)!;
		const famId = FAMILY_ALIAS.get(nk) ?? FAMILY_ALIAS.get(nl);
		if (famId && (mod.id === famId || !mod.version || (famId === 'gpt-6' && nk.replace(/\s+/g, '-') === 'gpt-6'))) {
			const fam = FAMILY_BY_ID.get(famId)!;
			return { kind: 'family', id: fam.id, label: fam.label, provider: fam.provider };
		}
		const provId = PROVIDER_ALIAS.get(nk) ?? PROVIDER_ALIAS.get(nl);
		if (provId && (mod.id === provId || GENERIC_PROVIDER_MODEL_IDS.has(mod.id))) {
			const prov = PROVIDER_BY_ID.get(provId)!;
			return { kind: 'provider', id: prov.id, label: prov.name };
		}
		return { kind: 'model', id: mod.id, label: mod.label, provider: mod.provider };
	}

	const famId = FAMILY_ALIAS.get(nk) ?? FAMILY_ALIAS.get(nl);
	if (famId) {
		const fam = FAMILY_BY_ID.get(famId)!;
		return { kind: 'family', id: fam.id, label: fam.label, provider: fam.provider };
	}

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

/** Normalizes a raw model string (with optional effort notes/parentheticals) into its canonical llm-zoo AiModelInfo. */
function matchCatalogModel(raw: string): AiModelInfo | null {
	const s = raw.trim();
	if (!s || NON_AI_TOOL_RE.test(s)) return null;

	const direct = MODEL_ALIAS.get(normKey(s)) ?? MODEL_ALIAS.get(normLoose(s));
	if (direct) return MODEL_BY_ID.get(direct) ?? null;

	const stripped = s.replace(/\s*\([^)]*\)/g, ' ').replace(/:\s+.*$/, '').replace(/\s+/g, ' ').trim();
	if (stripped && stripped !== s) {
		const hit = MODEL_ALIAS.get(normKey(stripped)) ?? MODEL_ALIAS.get(normLoose(stripped));
		if (hit) return MODEL_BY_ID.get(hit) ?? null;
	}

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
	const ack = record.ai_acknowledgement as AiAcknowledgement | undefined;
	if (record.ai_disclosure !== 'explicit_none' && record.ai_disclosure !== 'none_found' && TEXRA_USE_RE.test(ack?.quote ?? '')) {
		out.add('texra');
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

/** True when a record should display AI model logos or an explicit "States no AI use" chip beside its author row. */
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

	const bestVersionByProvider = new Map<string, AiModelInfo>();
	for (const prov of providers) {
		const provModels = models.filter((m) => m.provider === prov && m.version);
		if (provModels.length > 0) {
			provModels.sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true }) || b.id.length - a.id.length);
			bestVersionByProvider.set(prov, provModels[0]);
			continue;
		}
		const provNamed = models.filter((m) => m.provider === prov && m.id !== prov && !GENERIC_PROVIDER_MODEL_IDS.has(m.id));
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
