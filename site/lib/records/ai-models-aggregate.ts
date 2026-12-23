// Pure types, empty-state factory, and row/provider/version/co-usage/disclosure aggregators
// for /models analytics and homepage model filters (zero DB/SQL dependency).
import {
	cleanAiModels,
	modelInfo,
	sortProviders,
	type AiAcknowledgement,
} from './ai-models-catalog.ts';
import { AI_USES, type AiUseId } from './ai-uses.ts';
import { codeLanguageInfo, codeToolInfo } from './code-languages.ts';
import { versionUsage, type VersionUsage } from './model-usage.ts';
import { modelImpact, type Credit, type ModelImpact } from './model-impact.ts';

export type ProviderCount = { provider: string; n: number; months: Record<string, number> };
export type AiUseCount = { use: AiUseId; n: number };
export type LanguageCount = { id: string; n: number };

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
	usePeriods: {
		h1Label: string;
		q4Label: string;
		h1Total: number;
		q4Total: number;
		withQuote: number;
	};
	uses: {
		id: AiUseId;
		label: string;
		shortLabel: string;
		description: string;
		total: number;
		h1: number;
		q4: number;
		byProvider: Record<string, number>;
	}[];
	useMonthly: {
		ym: string;
		total: number;
		byUse: Record<string, number>;
	}[];
	/** Declarations in arXiv papers since October 2026 by research field, for fields with at least 30 of them.
	 *  Other sources are left out: one lab's collection can be most of a field and share one statement. */
	useFields: {
		field: string;
		total: number;
		byUse: Record<string, number>;
	}[];
	codeStats: {
		withLanguage: number;
		withTool: number;
	};
	codeLanguages: {
		id: string;
		label: string;
		color: string;
		kind: string;
		total: number;
		byProvider: Record<string, number>;
	}[];
	codeTools: {
		id: string;
		label: string;
		color: string;
		category: string;
		total: number;
		byProvider: Record<string, number>;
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

export type TopModelRow = {
	model_id: string;
	label: string;
	provider: string;
	version: string;
	kind: 'model' | 'harness';
	n: number;
};

export type AnalyticsBaseRow = {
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
	ai_uses?: string[];
	languages?: string[];
	code_tools?: string[];
};

export type AvailableSourceRow = { source: string; n: number };
export type AvailableDivisionRow = { division: string; n: number };
export type DisclosureCountRow = { state: string; n: number };

export type ExplicitNoneRow = {
	id: string;
	source: string;
	title: string;
	published: string | Date | null;
	division: string;
	subject: string;
	ack: AiAcknowledgement;
	authors: string[] | null;
};

export type RecentAcknowledgementRow = ExplicitNoneRow & {
	ai_providers: string[];
	ai_model_ids: string[] | null;
	ai_models: string[] | null;
};

export type ProviderBucket = { total: number; byProvider: Record<string, number> };

/** What both acknowledgement lists say of a work. */
const listedWork = (r: ExplicitNoneRow) => ({
	id: r.id,
	title: r.title,
	source: r.source,
	published: toIsoDay(r.published),
	subject: r.subject || r.division || '',
	authors: Array.isArray(r.authors) ? r.authors.slice(0, 4).map(String) : [],
});

/** Below this, a share by field says more about chance than about the field. */
const MIN_FIELD_DECLARATIONS = 30;

export function toIsoDay(v: string | Date | null | undefined): string {
	if (!v) return '';
	if (v instanceof Date) return v.toISOString().slice(0, 10);
	return String(v).slice(0, 10);
}

export function emptyModelAnalytics(): ModelAnalytics {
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
		usePeriods: { h1Label: 'Jan–Jun 2026', q4Label: 'Since Oct 2026', h1Total: 0, q4Total: 0, withQuote: 0 },
		uses: [],
		useMonthly: [],
		useFields: [],
		codeStats: { withLanguage: 0, withTool: 0 },
		codeLanguages: [],
		codeTools: [],
		availableSources: [],
		availableDivisions: [],
		disclosure: { checked: 0, declared: 0, explicitNone: 0, noneFound: 0, recentExplicitNone: [] },
		recentAcknowledgements: [],
	};
}

export function shapeTopModelCounts(rows: readonly TopModelRow[]): TopModelCount[] {
	return rows.map((r) => ({
		id: r.model_id,
		label: r.label,
		shortLabel: modelInfo(r.model_id)?.shortLabel ?? r.label,
		provider: r.provider,
		version: r.version,
		kind: r.kind,
		n: Number(r.n),
	}));
}

export function addProviderCounts(map: Map<string, ProviderBucket>, key: string, providers: readonly string[]): void {
	let entry = map.get(key);
	if (!entry) {
		entry = { total: 0, byProvider: {} };
		map.set(key, entry);
	}
	entry.total++;
	for (const p of providers) entry.byProvider[p] = (entry.byProvider[p] ?? 0) + 1;
}

function recordHarnessUsage(
	toolCounts: Map<string, ModelAnalytics['topHarnesses'][number]>,
	tools: Iterable<string>,
	month: string,
): void {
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
}

function recordProviderStats(
	provStats: Map<string, ModelAnalytics['providers'][number]>,
	row: Pick<AnalyticsBaseRow, 'source' | 'formalized'>,
	providers: readonly string[],
	isMulti: boolean,
): void {
	for (const p of providers) {
		let st = provStats.get(p);
		if (!st) {
			st = { id: p, total: 0, solo: 0, multi: 0, arxiv: 0, formalized: 0, bySource: {} };
			provStats.set(p, st);
		}
		st.total++;
		if (isMulti) st.multi++;
		else st.solo++;
		if (row.source === 'arxiv') st.arxiv++;
		if (row.formalized) st.formalized++;
		st.bySource[row.source] = (st.bySource[row.source] ?? 0) + 1;
	}
}

export function recordCoUsage(
	matrix: Record<string, Record<string, number>>,
	comboMap: Map<string, number>,
	providers: readonly string[],
): void {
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
	if (providers.length >= 2) {
		const comboKey = providers.join('+');
		comboMap.set(comboKey, (comboMap.get(comboKey) ?? 0) + 1);
	}
}

export function summarizeCoUsage(
	providersList: readonly ModelAnalytics['providers'][number][],
	matrix: Record<string, Record<string, number>>,
	comboMap: ReadonlyMap<string, number>,
): ModelAnalytics['coUsage'] {
	const topLabs = providersList.filter((p) => p.id !== 'other').slice(0, 7).map((p) => p.id);
	const topPairs: { a: string; b: string; count: number }[] = [];
	for (let i = 0; i < topLabs.length; i++) {
		for (let j = i + 1; j < topLabs.length; j++) {
			const a = topLabs[i];
			const b = topLabs[j];
			const count = matrix[a]?.[b] ?? 0;
			if (count > 0) topPairs.push({ a, b, count });
		}
	}
	topPairs.sort((x, y) => y.count - x.count);

	const topCombos = [...comboMap.entries()]
		.sort((a, b) => b[1] - a[1])
		.slice(0, 8)
		.map(([key, count]) => ({ providers: key.split('+'), count }));

	return { labs: topLabs, matrix, topPairs: topPairs.slice(0, 10), topCombos };
}

export function aggregateBaseRows(
	baseRows: readonly AnalyticsBaseRow[],
): Omit<ModelAnalytics, 'availableSources' | 'availableDivisions' | 'disclosure' | 'recentAcknowledgements'> {
	let arxivPapers = 0;
	let multiLabPapers = 0;
	let withQuote = 0;
	let h1Total = 0;
	let q4Total = 0;

	const provStats = new Map<string, ModelAnalytics['providers'][number]>();
	const monthlyMap = new Map<string, ProviderBucket>();
	const subjectMap = new Map<string, ProviderBucket>();
	const registryMap = new Map<string, ProviderBucket>();
	const matrix: Record<string, Record<string, number>> = {};
	const comboMap = new Map<string, number>();
	const versionMonths: ModelAnalytics['versionMonths'] = {};
	const credits: Credit[] = [];
	const toolCounts = new Map<string, ModelAnalytics['topHarnesses'][number]>();
	const useMap = new Map<AiUseId, { total: number; h1: number; q4: number; byProvider: Record<string, number> }>(
		AI_USES.map((u) => [u.id, { total: 0, h1: 0, q4: 0, byProvider: {} }]),
	);
	const useMonthMap = new Map<string, { total: number; byUse: Record<string, number> }>();
	const useFieldMap = new Map<string, { total: number; byUse: Record<string, number> }>();
	const langMap = new Map<string, ProviderBucket>();
	const toolMap = new Map<string, ProviderBucket>();
	let withLanguage = 0;
	let withTool = 0;

	for (const r of baseRows) {
		const providers = sortProviders(r.ai_providers ?? []);
		if (!providers.length) continue;

		const versionedFamilies = new Set(r.versions.map((id) => modelInfo(id)?.family || id));
		const month = toIsoDay(r.published).slice(0, 7);
		const tools = new Set(r.tools);
		if (r.texra) tools.add('texra');

		recordHarnessUsage(toolCounts, tools, month);

		// One record can declare several releases. Count it once in the denominator of each family.
		if (month && versionedFamilies.size) {
			for (const family of ['', ...versionedFamilies]) {
				const totals = (versionMonths[family] ??= {});
				totals[month] = (totals[month] ?? 0) + 1;
			}
		}

		const creditFamilies = new Set(versionedFamilies);
		for (const id of r.unversioned) {
			const model = modelInfo(id);
			if (model && model.id !== 'openai-internal') creditFamilies.add(model.family || id);
		}

		credits.push({
			work: { id: r.work_id, all: r.citations, independent: r.independent },
			providers: providers.filter((p) => p !== 'other'),
			families: [...creditFamilies],
			versions: r.versions,
			tools: [...tools],
		});

		const isMulti = providers.length >= 2;
		if (r.source === 'arxiv') arxivPapers++;
		if (isMulti) multiLabPapers++;
		if (r.has_quote) {
			withQuote++;
			const isH1 = month >= '2026-01' && month <= '2026-06';
			const isQ4 = month >= '2026-10';
			if (isH1) h1Total++;
			if (isQ4) q4Total++;
			const field = isQ4 && r.source === 'arxiv' && r.subject;
			const fBucket = field ? (useFieldMap.get(field) ?? { total: 0, byUse: {} }) : undefined;
			if (field && fBucket) {
				fBucket.total++;
				useFieldMap.set(field, fBucket);
			}
			let mBucket: { total: number; byUse: Record<string, number> } | undefined;
			if (month) {
				mBucket = useMonthMap.get(month);
				if (!mBucket) {
					mBucket = { total: 0, byUse: {} };
					useMonthMap.set(month, mBucket);
				}
				mBucket.total++;
			}
			for (const rawUse of r.ai_uses ?? []) {
				const bucket = useMap.get(rawUse as AiUseId);
				if (!bucket) continue;
				bucket.total++;
				if (isH1) bucket.h1++;
				if (isQ4) bucket.q4++;
				if (mBucket) mBucket.byUse[rawUse] = (mBucket.byUse[rawUse] ?? 0) + 1;
				if (fBucket) fBucket.byUse[rawUse] = (fBucket.byUse[rawUse] ?? 0) + 1;
				for (const p of providers) bucket.byProvider[p] = (bucket.byProvider[p] ?? 0) + 1;
			}
		}

		recordProviderStats(provStats, r, providers, isMulti);
		addProviderCounts(registryMap, r.source, providers);
		if (month) addProviderCounts(monthlyMap, month, providers);
		const subj = r.subject || r.division;
		if (subj) addProviderCounts(subjectMap, subj, providers);
		const langs = r.languages ?? [];
		if (langs.length) {
			withLanguage++;
			for (const l of langs) addProviderCounts(langMap, l, providers);
		}
		const ctools = r.code_tools ?? [];
		if (ctools.length) {
			withTool++;
			for (const t of ctools) addProviderCounts(toolMap, t, providers);
		}
		recordCoUsage(matrix, comboMap, providers);
	}

	const providersList = [...provStats.values()].sort((a, b) => b.total - a.total || a.id.localeCompare(b.id));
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
		coUsage: summarizeCoUsage(providersList, matrix, comboMap),
		subjects: [...subjectMap.entries()]
			.map(([key, v]) => ({ key, ...v }))
			.sort((a, b) => b.total - a.total || a.key.localeCompare(b.key))
			.slice(0, 14),
		registries: [...registryMap.entries()]
			.map(([source, v]) => ({ source, ...v }))
			.sort((a, b) => b.total - a.total || a.source.localeCompare(b.source)),
		topModels,
		topHarnesses,
		usePeriods: {
			h1Label: 'Jan–Jun 2026',
			q4Label: 'Since Oct 2026',
			h1Total,
			q4Total,
			withQuote,
		},
		uses: AI_USES.map((meta) => {
			const bucket = useMap.get(meta.id)!;
			return {
				id: meta.id,
				label: meta.label,
				shortLabel: meta.shortLabel,
				description: meta.description,
				total: bucket.total,
				h1: bucket.h1,
				q4: bucket.q4,
				byProvider: bucket.byProvider,
			};
		}).filter((u) => u.total > 0),
		useMonthly: [...useMonthMap.entries()]
			.map(([ym, v]) => ({ ym, ...v }))
			.sort((a, b) => a.ym.localeCompare(b.ym)),
		useFields: [...useFieldMap.entries()]
			.map(([field, v]) => ({ field, ...v }))
			.filter((f) => f.total >= MIN_FIELD_DECLARATIONS)
			.sort((a, b) => b.total - a.total || a.field.localeCompare(b.field)),
		codeStats: { withLanguage, withTool },
		codeLanguages: [...langMap.entries()]
			.map(([id, v]) => {
				const meta = codeLanguageInfo(id);
				return {
					id,
					label: meta?.label ?? id,
					color: meta?.color ?? '#64748B',
					kind: meta?.kind ?? 'language',
					total: v.total,
					byProvider: v.byProvider,
				};
			})
			.sort((a, b) => b.total - a.total || a.label.localeCompare(b.label))
			.slice(0, 16),
		codeTools: [...toolMap.entries()]
			.map(([id, v]) => {
				const meta = codeToolInfo(id);
				return {
					id,
					label: meta?.label ?? id,
					color: meta?.color ?? '#64748B',
					category: meta?.category ?? 'tool',
					total: v.total,
					byProvider: v.byProvider,
				};
			})
			.sort((a, b) => b.total - a.total || a.label.localeCompare(b.label))
			.slice(0, 16),
	};
}

export function buildDisclosureSummary(
	declaredBaseCount: number,
	disclosureRows: readonly DisclosureCountRow[],
	explicitNoneRows: readonly ExplicitNoneRow[],
): ModelAnalytics['disclosure'] {
	const disclosureMap = new Map(disclosureRows.map((d) => [d.state, Number(d.n)]));
	const declared = Math.max(declaredBaseCount, disclosureMap.get('declared') ?? 0);
	const explicitNone = disclosureMap.get('explicit_none') ?? 0;
	const noneFound = disclosureMap.get('none_found') ?? 0;
	return {
		checked: declared + explicitNone + noneFound,
		declared,
		explicitNone,
		noneFound,
		recentExplicitNone: explicitNoneRows.map((r) => ({
			...listedWork(r),
			ack: r.ack,
		})),
	};
}

export function shapeRecentAcknowledgements(
	rows: readonly RecentAcknowledgementRow[],
): ModelAnalytics['recentAcknowledgements'] {
	return rows.map((r) => ({
		...listedWork(r),
		providers: sortProviders(r.ai_providers ?? []),
		modelIds: Array.isArray(r.ai_model_ids) ? r.ai_model_ids.map(String) : [],
		models: cleanAiModels(Array.isArray(r.ai_models) ? r.ai_models.map(String) : []),
		ack: r.ack,
	}));
}

export function assembleModelAnalytics(input: {
	baseRows: readonly AnalyticsBaseRow[];
	availSrcRows: readonly AvailableSourceRow[];
	availDivRows: readonly AvailableDivisionRow[];
	disclosureRows: readonly DisclosureCountRow[];
	explicitNoneRows: readonly ExplicitNoneRow[];
	recentRows: readonly RecentAcknowledgementRow[];
}): ModelAnalytics {
	return {
		...aggregateBaseRows(input.baseRows),
		availableSources: input.availSrcRows.map((r) => ({ source: r.source, n: Number(r.n) })),
		availableDivisions: input.availDivRows.map((r) => ({ division: r.division, n: Number(r.n) })),
		disclosure: buildDisclosureSummary(input.baseRows.length, input.disclosureRows, input.explicitNoneRows),
		recentAcknowledgements: shapeRecentAcknowledgements(input.recentRows),
	};
}
