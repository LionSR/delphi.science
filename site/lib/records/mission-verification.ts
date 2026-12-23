// Pure, DB-free verification metadata parsers, discrepancy scoring, reproduction aggregation, and badge formatters.
import type { ReproductionReport } from './citations.ts';

export const VERIFICATION_MODES = ['formal', 'numerical', 'experimental'] as const;
export type VerificationMode = (typeof VERIFICATION_MODES)[number];

const EXPERIMENTAL_PLATFORMS = [
	'trapped-ion', 'superconducting', 'neutral-atom', 'optical-lattice',
	'photonic', 'nv-center', 'nmr', 'spin-qubit', 'other',
] as const;
type ExperimentalPlatform = (typeof EXPERIMENTAL_PLATFORMS)[number];
const EXPERIMENTAL_PLATFORM_SET = new Set<string>(EXPERIMENTAL_PLATFORMS);

const EXPERIMENTAL_SCOPES = ['full', 'subroutine', 'proof-of-principle', 'benchmark'] as const;
type ExperimentalScope = (typeof EXPERIMENTAL_SCOPES)[number];
const EXPERIMENTAL_SCOPE_SET = new Set<string>(EXPERIMENTAL_SCOPES);

type ExperimentalScale = { count: number; unit: string };

export type ReproductionLibrary = {
	id: string;
	label: string;
	outcomes: ReproductionReport['outcome'][];
	kind?: 'formal' | 'numerical' | 'experimental';
	unverified?: boolean;
	maxSeverity?: number;
	maxConfidence?: number;
};

export type ReproductionSummary = {
	total: number;
	reproduced: number;
	partial: number;
	discrepancy: number;
	failed: number;
	verified: number;
	formalDisproved?: number;
	experimental?: number;
	unconfirmed?: number;
	numerical?: Partial<Record<ReproductionReport['outcome'], number>>;
	numericalUnconfirmed?: number;
	maxSeverity?: number;
	maxConfidence?: number;
	outcomeScores?: Partial<Record<ReproductionReport['outcome'], { severity?: number; confidence?: number }>>;
	libraries?: ReproductionLibrary[];
};

export type ExperimentalRealizationInfo = {
	platform: ExperimentalPlatform;
	platformLabel: string;
	experimentLabel?: string;
	device?: string;
	scale?: ExperimentalScale;
	hardware?: string;
	system?: string;
	scope?: ExperimentalScope;
	venue?: string;
	section?: string;
	artifactLabel?: string;
	quote?: string;
	status?: string;
};

/** Discriminated verification detail for a reproduction row (formal Lean proof, experimental realization, or numerical). */
export type VerificationDetail =
	| { kind: 'formal'; info: FormalVerificationInfo }
	| { kind: 'experimental'; info: ExperimentalRealizationInfo }
	| { kind: 'numerical' };

export type FormalVerificationInfo = {
	platform: string;
	platformLabel: string;
	artifactLabel?: string;
	missionId?: string;
	missionName?: string;
	missionUrl?: string;
	missionStatus?: string;
	audited?: boolean;
	theorems?: number;
	contributors?: number;
	captain?: string;
	goalTitles?: string[];
	goals?: { proved: number; disproved: number; open: number; total: number };
	milestones?: { completed: number; disproved: number; total: number };
	toolchain?: string;
	mathlibRev?: string;
	auditUrl?: string;
	notesUrl?: string;
	sourceVersion?: string;
	divergences?: string;
	reviewStatus?: string;
};

/** Extracts structured formal-verification metadata (e.g. Prove2Me Lean 4 missions) from a report's metrics JSON. */
export function formalVerificationInfo(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): FormalVerificationInfo | null {
	const m = rep.metrics as Record<string, unknown> | null | undefined;
	if (!m || m.kind !== 'formal') return null;
	const platform = typeof m.platform === 'string' && m.platform.trim() ? m.platform.trim() : 'formal';
	const platformLabel = typeof m.platform_label === 'string' && m.platform_label.trim()
		? m.platform_label.trim()
		: (platform === 'prove2me' ? 'Prove2me' : platform);
	const rawUrl = typeof m.mission_url === 'string' && /^https?:\/\//i.test(m.mission_url.trim())
		? m.mission_url.trim()
		: (/^https?:\/\//i.test(rep.artifact_url || '') ? rep.artifact_url : undefined);
	const num = (obj: unknown, key: string) => (obj && typeof obj === 'object' ? Number((obj as Record<string, unknown>)[key] ?? 0) : 0);
	const goalsObj = m.goals && typeof m.goals === 'object' ? {
		proved: num(m.goals, 'proved'),
		disproved: num(m.goals, 'disproved'),
		open: num(m.goals, 'open'),
		total: num(m.goals, 'total'),
	} : undefined;
	const msObj = m.milestones && typeof m.milestones === 'object' ? {
		completed: num(m.milestones, 'completed'),
		disproved: num(m.milestones, 'disproved'),
		total: num(m.milestones, 'total'),
	} : undefined;
	const goalTitles = Array.isArray(m.goal_titles)
		? m.goal_titles.filter((x): x is string => typeof x === 'string' && Boolean(x.trim())).map((x) => x.trim()).slice(0, 5)
		: [];
	const theorems = typeof m.theorems === 'number' && Number.isFinite(m.theorems) && m.theorems > 0 ? Math.floor(m.theorems) : undefined;
	const contributors = typeof m.contributors === 'number' && Number.isFinite(m.contributors) && m.contributors > 0 ? Math.floor(m.contributors) : undefined;
	return {
		platform,
		platformLabel,
		...(typeof m.artifact_label === 'string' && m.artifact_label.trim() ? { artifactLabel: m.artifact_label.trim() } : {}),
		...(typeof m.mission_id === 'string' && m.mission_id.trim() ? { missionId: m.mission_id.trim() } : {}),
		...(typeof m.mission_name === 'string' && m.mission_name.trim() ? { missionName: m.mission_name.trim() } : {}),
		...(rawUrl ? { missionUrl: rawUrl } : {}),
		...(typeof m.mission_status === 'string' && m.mission_status.trim() ? { missionStatus: m.mission_status.trim() } : {}),
		...(typeof m.audited === 'boolean' ? { audited: m.audited } : {}),
		...(theorems !== undefined ? { theorems } : {}),
		...(contributors !== undefined ? { contributors } : {}),
		...(typeof m.captain === 'string' && m.captain.trim() ? { captain: m.captain.trim() } : {}),
		...(goalTitles.length ? { goalTitles } : {}),
		...(goalsObj && goalsObj.total > 0 ? { goals: goalsObj } : {}),
		...(msObj && msObj.total > 0 ? { milestones: msObj } : {}),
		...(typeof m.toolchain === 'string' && m.toolchain.trim() ? { toolchain: m.toolchain.trim() } : {}),
		...(typeof m.mathlib_rev === 'string' && m.mathlib_rev.trim() ? { mathlibRev: m.mathlib_rev.trim() } : {}),
		...(typeof m.audit_url === 'string' && /^https?:\/\//i.test(m.audit_url.trim()) ? { auditUrl: m.audit_url.trim() } : {}),
		...(typeof m.notes_url === 'string' && /^https?:\/\//i.test(m.notes_url.trim()) ? { notesUrl: m.notes_url.trim() } : {}),
		...(typeof m.source_version === 'string' && m.source_version.trim() ? { sourceVersion: m.source_version.trim() } : {}),
		...(typeof m.divergences === 'string' && m.divergences.trim() ? { divergences: m.divergences.trim() } : {}),
		...(typeof m.review_status === 'string' && m.review_status.trim() ? { reviewStatus: m.review_status.trim() } : {}),
	};
}

/** Extracts structured experimental-realization metadata from a report's metrics JSON. */
export function experimentalRealizationInfo(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): ExperimentalRealizationInfo | null {
	const m = rep.metrics as Record<string, unknown> | null | undefined;
	if (!m || m.kind !== 'experimental') return null;
	const str = (key: string) => (typeof m[key] === 'string' && m[key].trim() ? m[key].trim() : undefined);
	const rawPlatform = (str('platform') ?? 'other').toLowerCase();
	const platform: ExperimentalPlatform = EXPERIMENTAL_PLATFORM_SET.has(rawPlatform)
		? (rawPlatform as ExperimentalPlatform)
		: 'other';
	const platformLabel = str('platform_label') ?? platform;
	const rawScope = str('scope')?.toLowerCase();
	const scope = rawScope && EXPERIMENTAL_SCOPE_SET.has(rawScope) ? (rawScope as ExperimentalScope) : undefined;
	let scale: ExperimentalScale | undefined;
	if (m.scale && typeof m.scale === 'object') {
		const sc = m.scale as Record<string, unknown>;
		const count = typeof sc.count === 'number' && Number.isFinite(sc.count) && sc.count > 0 ? Math.floor(sc.count) : undefined;
		const unit = typeof sc.unit === 'string' && sc.unit.trim() ? sc.unit.trim() : undefined;
		if (count !== undefined && unit) scale = { count, unit };
	}
	return {
		platform,
		platformLabel,
		...(str('experiment_label') ? { experimentLabel: str('experiment_label') } : {}),
		...(str('device') ? { device: str('device') } : {}),
		...(scale ? { scale } : {}),
		...(str('hardware') ? { hardware: str('hardware') } : {}),
		...(str('system') ? { system: str('system') } : {}),
		...(scope ? { scope } : {}),
		...(str('venue') ? { venue: str('venue') } : {}),
		...(str('section') ? { section: str('section') } : {}),
		...(str('artifact_label') ? { artifactLabel: str('artifact_label') } : {}),
		...(str('quote') ? { quote: str('quote') } : {}),
		...(str('status') ? { status: str('status') } : {}),
	};
}

/** Single discriminated parser for any reproduction report's verification mode and typed metadata. */
export function verificationOf(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): VerificationDetail {
	const formal = formalVerificationInfo(rep);
	if (formal) return { kind: 'formal', info: formal };
	const exp = experimentalRealizationInfo(rep);
	if (exp) return { kind: 'experimental', info: exp };
	return { kind: 'numerical' };
}

/** True when a formal verification report includes a machine-checked Lean disproof (counterexample). */
export function isFormalDisproof(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url'>): boolean {
	const info = formalVerificationInfo(rep);
	if (!info) return false;
	return info.missionStatus === 'Disproved'
		|| (info.goals?.disproved ?? 0) > 0
		|| (info.milestones?.disproved ?? 0) > 0;
}

/** The outcome of a formal report in one word. A proof counts as proved only once someone else than its author checked it. */
export function formalOutcome(rep: Pick<ReproductionReport, 'metrics' | 'artifact_url' | 'outcome' | 'verified'>): string {
	if (isFormalDisproof(rep)) return 'disproved';
	if (rep.outcome === 'reproduced') return rep.verified ? 'proved' : 'proof reported';
	return rep.outcome;
}

export type ReportedAi = { model: string; agent?: string; did?: string };
export type ReportedClaim = { target: string; outcome: ReproductionReport['outcome']; evidence?: string; limits?: string };

/** What the author of a report states about it: the paper's version, the AI used and each result checked. */
export function reportedDetails(rep: Pick<ReproductionReport, 'metrics'>): { version?: string; ai?: ReportedAi[]; claims?: ReportedClaim[] } {
	const m = rep.metrics as { version?: unknown; ai?: unknown; claims?: unknown } | null | undefined;
	return {
		...(typeof m?.version === 'string' && m.version ? { version: m.version } : {}),
		...(Array.isArray(m?.ai) ? { ai: m.ai as ReportedAi[] } : {}),
		...(Array.isArray(m?.claims) && m.claims.length ? { claims: m.claims as ReportedClaim[] } : {}),
	};
}

export type DiscrepancyEntry = {
	id?: string;
	title: string;
	url?: string;
	sourceUrl?: string;
	severity?: number;
	confidence?: number;
	target?: 'source' | 'formalization';
	kind?: string;
	status?: string;
	confirmedBy?: string;
	location?: string;
	sourceVersion?: string;
};

/** Calibrated severity & confidence definitions matching gaussianx's benchmark taxonomy (S1–S5, C1–C5). */
export const SEVERITY_MEANING: Record<number, string> = {
	1: 'Minimal effect',
	2: 'Small shift',
	3: 'Noticeable change',
	4: 'Large change',
	5: 'Changes the conclusion or validity',
};

export const CONFIDENCE_MEANING: Record<number, string> = {
	1: 'Preliminary indication',
	2: 'Limited evidence',
	3: 'Direct comparison',
	4: 'Consistent checks',
	5: 'Independent checks agree',
};

export function validLevel(v: unknown): number | undefined {
	const n = typeof v === 'number' ? v : typeof v === 'string' && /^[1-5]$/.test(v.trim()) ? Number(v.trim()) : NaN;
	return Number.isInteger(n) && n >= 1 && n <= 5 ? n : undefined;
}

export function scoreCode(severity?: number, confidence?: number): string {
	if (severity && confidence) return `S${severity}/C${confidence}`;
	if (severity) return `S${severity}`;
	if (confidence) return `C${confidence}`;
	return '';
}

export function scoreMeaning(severity?: number, confidence?: number): string {
	const parts: string[] = [];
	if (severity && SEVERITY_MEANING[severity]) parts.push(`S${severity}: ${SEVERITY_MEANING[severity]}`);
	if (confidence && CONFIDENCE_MEANING[confidence]) parts.push(`C${confidence}: ${CONFIDENCE_MEANING[confidence]}`);
	return parts.join(' · ');
}

export function reproductionPaperStatus(rep: Pick<ReproductionReport, 'metrics'>): string {
	const raw = (rep.metrics as { paper_status?: unknown; tags?: unknown } | null | undefined);
	if (typeof raw?.paper_status === 'string' && raw.paper_status.trim()) return raw.paper_status.trim().toLowerCase();
	if (Array.isArray(raw?.tags) && raw.tags.some((t) => String(t).toLowerCase() === 'unconfirmed')) return 'unconfirmed';
	return '';
}

export function reproductionScores(rep: Pick<ReproductionReport, 'discrepancy' | 'artifact_url' | 'metrics'>): {
	severity?: number;
	confidence?: number;
} {
	const raw = rep.metrics as { max_severity?: unknown; max_confidence?: unknown } | null | undefined;
	const sev = validLevel(raw?.max_severity);
	const conf = validLevel(raw?.max_confidence);
	if (sev !== undefined || conf !== undefined) return { ...(sev !== undefined ? { severity: sev } : {}), ...(conf !== undefined ? { confidence: conf } : {}) };
	const top = discrepancyEntries(rep)[0];
	if (!top) return {};
	return { ...(top.severity !== undefined ? { severity: top.severity } : {}), ...(top.confidence !== undefined ? { confidence: top.confidence } : {}) };
}

/** Structured finding entries with severity/confidence scores and direct anchor links (falls back to legacy text). */
export function discrepancyEntries(rep: Pick<ReproductionReport, 'discrepancy' | 'artifact_url' | 'metrics'>): DiscrepancyEntry[] {
	const raw = (rep.metrics as { discrepancies?: unknown } | null | undefined)?.discrepancies;
	const fallbackUrl = /^https?:\/\//i.test(rep.artifact_url || '') ? rep.artifact_url : undefined;
	if (Array.isArray(raw)) {
		const out: DiscrepancyEntry[] = [];
		let hadFiltered = false;
		for (const item of raw) {
			if (!item || typeof item !== 'object') continue;
			const rec = item as Record<string, unknown>;
			if (typeof rec.target === 'string' && rec.target.trim().toLowerCase() === 'formalization') {
				hadFiltered = true;
				continue;
			}
			const title = typeof rec.title === 'string' ? rec.title.trim() : '';
			if (!title) continue;
			const id = typeof rec.id === 'string' && rec.id.trim() ? rec.id.trim() : undefined;
			const rawUrl = typeof rec.url === 'string' && /^https?:\/\//i.test(rec.url.trim()) ? rec.url.trim() : undefined;
			const sourceUrl = typeof rec.source_url === 'string' && /^https?:\/\//i.test(rec.source_url.trim()) ? rec.source_url.trim() : undefined;
			const severity = validLevel(rec.severity);
			const confidence = validLevel(rec.confidence);
			const kind = typeof rec.kind === 'string' && rec.kind.trim() ? rec.kind.trim() : undefined;
			const status = typeof rec.status === 'string' && rec.status.trim() ? rec.status.trim() : undefined;
			const confirmedBy = typeof rec.confirmed_by === 'string' && rec.confirmed_by.trim() ? rec.confirmed_by.trim() : undefined;
			const location = typeof rec.location === 'string' && rec.location.trim() ? rec.location.trim() : undefined;
			const sourceVersion = typeof rec.source_version === 'string' && rec.source_version.trim() ? rec.source_version.trim() : undefined;
			out.push({
				...(id ? { id } : {}),
				title,
				...(rawUrl || fallbackUrl ? { url: rawUrl || fallbackUrl } : {}),
				...(sourceUrl ? { sourceUrl } : {}),
				...(severity !== undefined ? { severity } : {}),
				...(confidence !== undefined ? { confidence } : {}),
				...(kind ? { kind } : {}),
				...(status ? { status } : {}),
				...(confirmedBy ? { confirmedBy } : {}),
				...(location ? { location } : {}),
				...(sourceVersion ? { sourceVersion } : {}),
			});
		}
		if (out.length) {
			out.sort((a, b) => (b.severity ?? 0) - (a.severity ?? 0) || (b.confidence ?? 0) - (a.confidence ?? 0));
			return out;
		}
		if (hadFiltered) return [];
	}
	const text = (rep.discrepancy || '').trim();
	if (!text) return [];
	return text.split(/\s*;\s*/).map((part) => part.trim()).filter(Boolean).map((title) => ({
		title,
		...(fallbackUrl ? { url: fallbackUrl } : {}),
	}));
}

export function mergeScorePair(
	cur: { maxSeverity?: number; maxConfidence?: number },
	sev?: number,
	conf?: number,
) {
	if (sev === undefined) {
		if (cur.maxSeverity === undefined && conf !== undefined && (cur.maxConfidence === undefined || conf > cur.maxConfidence)) {
			cur.maxConfidence = conf;
		}
		return;
	}
	if (cur.maxSeverity === undefined || sev > cur.maxSeverity) {
		cur.maxSeverity = sev;
		cur.maxConfidence = conf;
	} else if (sev === cur.maxSeverity && conf !== undefined && (cur.maxConfidence === undefined || conf > cur.maxConfidence)) {
		cur.maxConfidence = conf;
	}
}

/** Compact display name for a reproducing library/repository (e.g. "gaussianx: Variational ..." -> "gaussianx"). */
export function shortLibraryLabel(title: string | null | undefined, id: string | null | undefined): string {
	const raw = (title || '').trim();
	if (raw) {
		const colon = raw.indexOf(':');
		return colon > 0 && colon <= 40 ? raw.slice(0, colon).trim() : raw.slice(0, 40);
	}
	const fallback = (id || '').trim();
	if (fallback.startsWith('github/')) return fallback.slice(7).split('__').slice(1).join('__') || fallback.slice(7);
	return fallback;
}

export type ScorePair = { maxSeverity?: number; maxConfidence?: number };
export type OutcomeScorePairs = Partial<Record<ReproductionReport['outcome'], ScorePair>>;
type SummaryCounts = Record<
	'total' | 'reproduced' | 'partial' | 'discrepancy' | 'failed' | 'verified' | 'formalDisproved' | 'experimental' | 'unconfirmed' | 'numericalUnconfirmed',
	number
>;

/** Puts counts, scores and libraries in the summary's form, which leaves out whatever is zero, unscored or empty. */
export function reproductionSummary(
	{ total, reproduced, partial, discrepancy, failed, verified, formalDisproved, experimental, unconfirmed, numericalUnconfirmed }: SummaryCounts,
	{ numerical, topScore, byOutcome, libraries }: {
		numerical: Partial<Record<ReproductionReport['outcome'], number>>;
		topScore: ScorePair;
		byOutcome: OutcomeScorePairs;
		libraries: ReproductionLibrary[];
	},
): ReproductionSummary {
	const outcomeScores: NonNullable<ReproductionSummary['outcomeScores']> = {};
	for (const [outcome, { maxSeverity, maxConfidence }] of Object.entries(byOutcome) as Array<[ReproductionReport['outcome'], ScorePair]>) {
		if (maxSeverity === undefined && maxConfidence === undefined) continue;
		outcomeScores[outcome] = {
			...(maxSeverity !== undefined ? { severity: maxSeverity } : {}),
			...(maxConfidence !== undefined ? { confidence: maxConfidence } : {}),
		};
	}
	return {
		total, reproduced, partial, discrepancy, failed, verified,
		...(formalDisproved > 0 ? { formalDisproved } : {}),
		...(experimental > 0 ? { experimental } : {}),
		...(unconfirmed > 0 ? { unconfirmed } : {}),
		...(Object.keys(numerical).length ? { numerical } : {}),
		...(numericalUnconfirmed > 0 ? { numericalUnconfirmed } : {}),
		...(topScore.maxSeverity !== undefined ? { maxSeverity: topScore.maxSeverity } : {}),
		...(topScore.maxConfidence !== undefined ? { maxConfidence: topScore.maxConfidence } : {}),
		...(Object.keys(outcomeScores).length ? { outcomeScores } : {}),
		...(libraries.length ? { libraries } : {}),
	};
}

/** Summarizes a record's loaded reproduction/verification reports for badges (shared by /r/[prefix]/[suffix]). */
export function summarizeReproductions(rows: ReproductionReport[]): ReproductionSummary | undefined {
	if (!rows.length) return undefined;
	const libraries: ReproductionLibrary[] = [];
	const byId = new Map<string, ReproductionLibrary>();
	const topScore: ScorePair = {};
	const byOutcome: OutcomeScorePairs = {};
	let unconfirmed = 0;
	for (const x of rows) {
		const formal = formalVerificationInfo(x);
		const exp = experimentalRealizationInfo(x);
		const { severity, confidence } = reproductionScores(x);
		mergeScorePair(topScore, severity, confidence);
		const ocScore = byOutcome[x.outcome] ?? (byOutcome[x.outcome] = {});
		mergeScorePair(ocScore, severity, confidence);
		if (x.outcome === 'discrepancy' && reproductionPaperStatus(x) === 'unconfirmed') unconfirmed += 1;
		const lid = x.library_id || x.source_record_id || formal?.platform || exp?.platform || '';
		if (!lid) continue;
		let entry = byId.get(lid);
		if (!entry) {
			const label = exp
				? (exp.experimentLabel || exp.platformLabel)
				: (x.library_id || x.source_record_id)
					? shortLibraryLabel(x.library_title || x.source_title, lid)
					: (formal?.platformLabel ?? lid);
			entry = {
				id: lid,
				label,
				outcomes: [],
				...(formal ? { kind: 'formal' as const } : exp ? { kind: 'experimental' as const } : {}),
				...(!x.verified ? { unverified: true } : {}),
			};
			byId.set(lid, entry);
			libraries.push(entry);
		} else if (x.verified && entry.unverified) {
			delete entry.unverified;
		}
		if (!entry.outcomes.includes(x.outcome)) entry.outcomes.push(x.outcome);
		mergeScorePair(entry, severity, confidence);
	}
	const formalDisproved = rows.filter((x) => isFormalDisproof(x)).length;
	const experimental = rows.filter((x) => Boolean(experimentalRealizationInfo(x))).length;
	const numerical: Partial<Record<ReproductionReport['outcome'], number>> = {};
	let numericalUnconfirmed = 0;
	for (const x of rows) {
		if (formalVerificationInfo(x) || experimentalRealizationInfo(x)) continue;
		numerical[x.outcome] = (numerical[x.outcome] ?? 0) + 1;
		if (x.outcome === 'discrepancy' && reproductionPaperStatus(x) === 'unconfirmed') numericalUnconfirmed += 1;
	}
	const count = (outcome: ReproductionReport['outcome']) => rows.filter((x) => x.outcome === outcome).length;
	return reproductionSummary({
		total: rows.length,
		reproduced: count('reproduced'),
		partial: count('partial'),
		discrepancy: count('discrepancy'),
		failed: count('failed'),
		verified: rows.filter((x) => x.verified).length,
		formalDisproved, experimental, unconfirmed, numericalUnconfirmed,
	}, { numerical, topScore, byOutcome, libraries });
}

export type ReproductionBadgePill = { cls: string; text: string; title: string; formal?: boolean; experimental?: boolean };

function matchingLibraries(
	libs: ReproductionLibrary[],
	outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed',
): ReproductionLibrary[] {
	return libs.filter((lib) => lib.outcomes.includes(outcome));
}

function viaLabel(matching: ReproductionLibrary[]): string {
	if (matching.length === 1) return ` · via ${matching[0].label}`;
	if (matching.length > 1) return ` · via ${matching[0].label} +${matching.length - 1}`;
	return '';
}

function formalBadge(repro: ReproductionSummary, formalLibs: ReproductionLibrary[]): ReproductionBadgePill | null {
	if (!formalLibs.length) return null;
	const disc = matchingLibraries(formalLibs, 'discrepancy');
	if (disc.length > 0) {
		const via = viaLabel(disc);
		if ((repro.formalDisproved ?? 0) > 0) {
			return { cls: 'pill warn', text: `disproved${via}`, title: `Formal Lean disproof reported${via ? ` (${via.slice(3)})` : ''}`, formal: true };
		}
		const s = repro.outcomeScores?.discrepancy;
		const code = scoreCode(s?.severity, s?.confidence);
		const suffix = code ? ` · ${code}` : '';
		const meaning = scoreMeaning(s?.severity, s?.confidence);
		const isMuted = (s?.severity !== undefined && s.severity < 4) || (s?.confidence !== undefined && s.confidence < 3);
		const titleParts = ['Formalization discrepancy reported', meaning, via ? via.slice(3) : ''].filter(Boolean);
		return {
			cls: isMuted ? 'pill muted' : 'pill warn',
			text: `formal discrepancy${suffix}${via}`,
			title: titleParts.join(' · '),
			formal: true,
		};
	}
	const proved = matchingLibraries(formalLibs, 'reproduced');
	if (proved.length > 0) {
		const via = viaLabel(proved);
		return { cls: 'pill accent', text: `proved${via}`, title: `Formally proved in Lean${via ? ` (${via.slice(3)})` : ''}`, formal: true };
	}
	const partial = matchingLibraries(formalLibs, 'partial');
	if (partial.length > 0) {
		const via = viaLabel(partial);
		const allUnverified = partial.every((l) => l.unverified);
		if (allUnverified) {
			return { cls: 'pill muted', text: `Lean${via}`, title: `Author-linked Lean formalization (not independently checked)${via ? ` · ${via.slice(3)}` : ''}`, formal: true };
		}
		return { cls: 'pill muted', text: `partial proof${via}`, title: `Partial formal verification${via ? ` (${via.slice(3)})` : ''}`, formal: true };
	}
	return null;
}

function numericalBadge(repro: ReproductionSummary, numLibs: ReproductionLibrary[], hasFormal: boolean): ReproductionBadgePill | null {
	const hasNum = (outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed') => {
		if (matchingLibraries(numLibs, outcome).length > 0) return true;
		if (repro.numerical) return (repro.numerical[outcome] ?? 0) > 0;
		if (hasFormal) return false;
		return repro[outcome] > 0;
	};
	const scoreFor = (outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed') => {
		const s = repro.outcomeScores?.[outcome];
		const severity = s?.severity;
		const confidence = s?.confidence;
		const code = scoreCode(severity, confidence);
		return {
			severity,
			confidence,
			suffix: code ? ` · ${code}` : '',
			meaning: scoreMeaning(severity, confidence),
		};
	};

	if (hasNum('discrepancy')) {
		const via = viaLabel(matchingLibraries(numLibs, 'discrepancy'));
		const { severity, suffix, meaning } = scoreFor('discrepancy');
		const highSeverity = (severity ?? 0) >= 4;
		const numDiscCount = repro.numerical?.discrepancy ?? repro.discrepancy;
		const numUncCount = repro.numerical ? (repro.numericalUnconfirmed ?? 0) : (repro.unconfirmed ?? 0);
		const isUnconfirmed = numDiscCount > 0 && numUncCount >= numDiscCount;
		const cls = highSeverity || !isUnconfirmed ? 'pill warn' : 'pill muted';
		const label = isUnconfirmed && !highSeverity ? 'unconfirmed' : 'discrepancy';
		const titleParts = [
			isUnconfirmed ? 'Unconfirmed numerical comparison' : 'Numerical discrepancy reported',
			meaning,
			via ? via.slice(3) : '',
		].filter(Boolean);
		return { cls, text: `${label}${suffix}${via}`, title: titleParts.join(' · ') };
	}
	if (hasNum('reproduced')) {
		const via = viaLabel(matchingLibraries(numLibs, 'reproduced'));
		const { meaning } = scoreFor('reproduced');
		const titleParts = ['Numerically reproduced', meaning, via ? via.slice(3) : ''].filter(Boolean);
		return { cls: 'pill accent', text: `reproduced${via}`, title: titleParts.join(' · ') };
	}
	if (hasNum('partial')) {
		const via = viaLabel(matchingLibraries(numLibs, 'partial'));
		const { severity, suffix, meaning } = scoreFor('partial');
		const cls = (severity ?? 0) >= 5 ? 'pill warn' : 'pill muted';
		const titleParts = ['Partial numerical reproduction', meaning, via ? via.slice(3) : ''].filter(Boolean);
		return { cls, text: `partial${suffix}${via}`, title: titleParts.join(' · ') };
	}
	if (hasNum('failed')) {
		const via = viaLabel(matchingLibraries(numLibs, 'failed'));
		return { cls: 'pill warn', text: `failed reproduction${via}`, title: `Failed reproduction attempt${via ? ` (${via.slice(3)})` : ''}` };
	}
	return null;
}

function experimentalBadge(expLibs: ReproductionLibrary[]): ReproductionBadgePill | null {
	if (!expLibs.length) return null;
	const disc = matchingLibraries(expLibs, 'discrepancy');
	if (disc.length > 0) {
		const via = viaLabel(disc);
		return { cls: 'pill warn', text: `experimental discrepancy${via}`, title: `Experimental discrepancy reported${via ? ` (${via.slice(3)})` : ''}`, experimental: true };
	}
	const realized = matchingLibraries(expLibs, 'reproduced');
	if (realized.length > 0) {
		const suffix = realized.length === 1 ? ` · ${realized[0].label}` : ` · ${realized[0].label} +${realized.length - 1}`;
		return { cls: 'pill accent', text: `experiment${suffix}`, title: `Experimentally realized (${realized.map((l) => l.label).join(', ')})`, experimental: true };
	}
	const partial = matchingLibraries(expLibs, 'partial');
	if (partial.length > 0) {
		const suffix = partial.length === 1 ? ` · ${partial[0].label}` : ` · ${partial[0].label} +${partial.length - 1}`;
		const allUnverified = partial.every((l) => l.unverified);
		return {
			cls: allUnverified ? 'pill muted' : 'pill accent',
			text: `experiment${suffix}`,
			title: `${allUnverified ? 'Auto-linked experimental implementation' : 'Partial experimental realization'} (${partial.map((l) => l.label).join(', ')})`,
			experimental: true,
		};
	}
	return null;
}

/** Emits unified numerical, formal, and/or experimental verification pills (side-by-side when a paper has multiple). */
export function reproBadges(repro: ReproductionSummary | undefined): ReproductionBadgePill[] {
	if (!repro) return [];
	const libs = repro.libraries ?? [];
	const formalLibs = libs.filter((l) => l.kind === 'formal');
	const expLibs = libs.filter((l) => l.kind === 'experimental');
	const numLibs = libs.filter((l) => l.kind !== 'formal' && l.kind !== 'experimental');
	const out: ReproductionBadgePill[] = [];
	const nb = numericalBadge(repro, numLibs, formalLibs.length > 0 || expLibs.length > 0);
	const fb = formalBadge(repro, formalLibs);
	const eb = experimentalBadge(expLibs);
	if (nb) out.push(nb);
	if (fb) out.push(fb);
	if (eb) out.push(eb);
	return out;
}

/** Human-readable label for a formalization URL stored in `record.formalizations[]`. */
export function formatFormalizationLink(rawUrl: string): { label: string; platform?: string } {
	const url = rawUrl.trim();
	const p2mMission = url.match(/^https?:\/\/(?:www\.)?prove2\.me\/missions\/([^/?#]+)/i);
	if (p2mMission) {
		const slug = p2mMission[1];
		// Opaque IDs (UUIDs or short hyphenated slugs without Prove2Me's title encoding) keep the compact label.
		if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(slug) || !/[_%~]/.test(slug)) {
			return { label: 'Prove2me mission', platform: 'prove2me' };
		}
		let decoded = slug;
		try {
			decoded = decodeURIComponent(decoded);
		} catch {
			// keep raw slug if percent-encoding is malformed
		}
		decoded = decoded.replaceAll('_', ' ').replaceAll('~u', '_').replaceAll('~s', '/').replaceAll('~t', '~');
		return {
			label: `Prove2Me: ${decoded.length > 64 ? `${decoded.slice(0, 63).trimEnd()}…` : decoded}`,
			platform: 'prove2me',
		};
	}
	if (/^https?:\/\/(?:www\.)?prove2\.me\/theorems\/[^/?#]+/i.test(url)) {
		return { label: 'Prove2me theorem', platform: 'prove2me' };
	}
	if (/^https?:\/\/(?:data\.)?palomar-registry\.org\//i.test(url)) {
		return { label: 'Palomar', platform: 'palomar' };
	}
	const gh = url.match(/^https?:\/\/(?:www\.)?github\.com\/([^/?#]+)\/([^/?#]+)/i);
	if (gh) {
		if (gh[1].toLowerCase() === 'leanprover-community' && gh[2].toLowerCase() === 'mathlib4') {
			return { label: 'Mathlib', platform: 'mathlib' };
		}
		return { label: `${gh[1]}/${gh[2]}`, platform: 'github' };
	}
	return { label: url.replace(/^https?:\/\/(www\.)?/, '').split('/').slice(0, 3).join('/') };
}
