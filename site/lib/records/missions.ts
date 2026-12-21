// Active research missions, open reproduction/certification tasks, verification reports, and forum claim lookup.
import type { Db } from '#lib/db.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { identifierUrl, recordPath } from '#lib/view.ts';
import prefixes from './prefixes.json' with { type: 'json' };
import type { ReproductionReport } from './citations.ts';

const KNOWN_PREFIXES = new Set(Object.keys(prefixes.prefixes));
const BARE_ARXIV_RE = /^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/i;

export const MISSION_KINDS = ['reproduction', 'certification', 'formalization', 'benchmark', 'research'] as const;
export type MissionKind = (typeof MISSION_KINDS)[number];

export const VERIFICATION_MODES = ['formal', 'numerical', 'experimental'] as const;
export type VerificationMode = (typeof VERIFICATION_MODES)[number];

export const EXPERIMENTAL_PLATFORMS = [
	'trapped-ion', 'superconducting', 'neutral-atom', 'optical-lattice',
	'photonic', 'nv-center', 'nmr', 'spin-qubit', 'other',
] as const;
export type ExperimentalPlatform = (typeof EXPERIMENTAL_PLATFORMS)[number];
const EXPERIMENTAL_PLATFORM_SET = new Set<string>(EXPERIMENTAL_PLATFORMS);

export const EXPERIMENTAL_SCOPES = ['full', 'subroutine', 'proof-of-principle', 'benchmark'] as const;
export type ExperimentalScope = (typeof EXPERIMENTAL_SCOPES)[number];
const EXPERIMENTAL_SCOPE_SET = new Set<string>(EXPERIMENTAL_SCOPES);

export type ExperimentalScale = { count: number; unit: string };

/** Shared SQL predicate for a machine-checked formal Lean disproof on table alias `rep`. */
export const FORMAL_DISPROOF_SQL = `(rep.metrics->>'kind' = 'formal' AND (
  rep.metrics->>'mission_status' = 'Disproved'
  OR coalesce((rep.metrics->'goals'->>'disproved')::int, 0) > 0
  OR coalesce((rep.metrics->'milestones'->>'disproved')::int, 0) > 0
))`;

export type MissionTask = {
	id: string;
	title?: string;
	paper?: string;
	kind?: string;
	group?: string;
	url?: string;
	summary?: string;
};

export type MissionData = {
	title?: string;
	summary?: string;
	kind?: MissionKind;
	queue_url?: string;
	contribute_url?: string;
	protocol_url?: string;
	forum_topic?: number;
	prompt?: string;
	skill?: string;
	queue?: string[];
	tasks?: MissionTask[];
	stats?: {
		open_tasks?: number;
		completed?: number;
		discrepancies?: number;
		families?: number;
	};
};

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

export type PaperMissionTask = {
	mission_id: string;
	mission_title: string;
	forum_topic?: number;
	skill?: string;
	task: MissionTask;
	claims: ForumClaim[];
};

export type DiscrepancyEntry = { id?: string; title: string; url?: string; severity?: number; confidence?: number };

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

function validLevel(v: unknown): number | undefined {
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
		for (const item of raw) {
			if (!item || typeof item !== 'object') continue;
			const rec = item as Record<string, unknown>;
			const title = typeof rec.title === 'string' ? rec.title.trim() : '';
			if (!title) continue;
			const id = typeof rec.id === 'string' && rec.id.trim() ? rec.id.trim() : undefined;
			const rawUrl = typeof rec.url === 'string' && /^https?:\/\//i.test(rec.url.trim()) ? rec.url.trim() : undefined;
			const severity = validLevel(rec.severity);
			const confidence = validLevel(rec.confidence);
			out.push({
				...(id ? { id } : {}),
				title,
				...(rawUrl || fallbackUrl ? { url: rawUrl || fallbackUrl } : {}),
				...(severity !== undefined ? { severity } : {}),
				...(confidence !== undefined ? { confidence } : {}),
			});
		}
		if (out.length) {
			out.sort((a, b) => (b.severity ?? 0) - (a.severity ?? 0) || (b.confidence ?? 0) - (a.confidence ?? 0));
			return out;
		}
	}
	const text = (rep.discrepancy || '').trim();
	if (!text) return [];
	return text.split(/\s*;\s*/).map((part) => part.trim()).filter(Boolean).map((title) => ({
		title,
		...(fallbackUrl ? { url: fallbackUrl } : {}),
	}));
}

function mergeScorePair(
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

/** Summarizes a record's loaded reproduction/verification reports for badges (shared by /r/[prefix]/[suffix]). */
export function summarizeReproductions(rows: ReproductionReport[]): ReproductionSummary | undefined {
	if (!rows.length) return undefined;
	const libraries: ReproductionLibrary[] = [];
	const byId = new Map<string, ReproductionLibrary>();
	const topScore: { maxSeverity?: number; maxConfidence?: number } = {};
	const byOutcome: Partial<Record<ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }>> = {};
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
	const outcomeScores: NonNullable<ReproductionSummary['outcomeScores']> = {};
	for (const [oc, pair] of Object.entries(byOutcome) as Array<[ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }]>) {
		if (pair.maxSeverity !== undefined || pair.maxConfidence !== undefined) {
			outcomeScores[oc] = {
				...(pair.maxSeverity !== undefined ? { severity: pair.maxSeverity } : {}),
				...(pair.maxConfidence !== undefined ? { confidence: pair.maxConfidence } : {}),
			};
		}
	}
	return {
		total: rows.length,
		reproduced: rows.filter((x) => x.outcome === 'reproduced').length,
		partial: rows.filter((x) => x.outcome === 'partial').length,
		discrepancy: rows.filter((x) => x.outcome === 'discrepancy').length,
		failed: rows.filter((x) => x.outcome === 'failed').length,
		verified: rows.filter((x) => x.verified).length,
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
		return { cls: 'pill warn', text: `formal discrepancy${via}`, title: `Formalization discrepancy reported${via ? ` (${via.slice(3)})` : ''}`, formal: true };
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

export type ForumClaim = {
	id: number;
	title: string;
	body?: string;
	open: boolean;
	record_id: string;
};

export type MissionListing = {
	id: string;
	source: string;
	title: string;
	authors: string[];
	url: string;
	repo: string;
	published: string | null;
	citations: number;
	mission: MissionData;
	reproductions: ReproductionSummary;
	forum_topics: ForumClaim[];
	task_claims: Record<string, ForumClaim[]>;
};

const EMPTY_SUMMARY: ReproductionSummary = { total: 0, reproduced: 0, partial: 0, discrepancy: 0, failed: 0, verified: 0 };

/** SQL ORDER BY clause ranking competing reproductions: verified first, then full/discrepancy/partial/failed, compute provenance, recency. */
export const REPRODUCTION_ORDER_SQL = `
  rep.verified DESC,
  CASE rep.outcome WHEN 'reproduced' THEN 0 WHEN 'discrepancy' THEN 1 WHEN 'partial' THEN 2 ELSE 3 END,
  (rep.compute <> '' OR rep.runtime <> '') DESC,
  rep.updated_at DESC
`;

/** True when `value` starts with a registered Delphi record prefix (`<prefix>/<suffix>`). */
export function isDelphiRecordId(value: string): boolean {
	const idx = value.indexOf('/');
	return idx > 0 && KNOWN_PREFIXES.has(value.slice(0, idx));
}

/** Resolves a mission task's `paper` field to either an internal Delphi record path or a valid external URL. */
export function taskPaperLink(paper: string): { href: string; external: boolean } {
	const p = paper.trim();
	if (/^https?:\/\//i.test(p)) return { href: p, external: true };
	if (isDelphiRecordId(p)) return { href: recordPath(p), external: false };
	if (/^arxiv:/i.test(p)) return { href: `https://arxiv.org/abs/${p.slice(6).replace(/v\d+$/i, '')}`, external: true };
	if (BARE_ARXIV_RE.test(p)) return { href: `https://arxiv.org/abs/${p.replace(/v\d+$/i, '')}`, external: true };
	return { href: identifierUrl(p), external: true };
}

/** Matches forum topics on a mission to a specific task ID (excluding the mission's general anchor thread). */
export function matchTaskClaims(taskId: string, missionTopics: ForumClaim[], anchorTopicId?: number): ForumClaim[] {
	const needle = taskId.trim().toLowerCase();
	if (!needle) return [];
	const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
	const re = new RegExp(`(?<![a-z0-9_-])${escaped}(?![a-z0-9_-])`, 'i');
	return missionTopics.filter((t) => t.id !== anchorTopicId && (re.test(t.title) || (t.body ? re.test(t.body) : false)));
}

/** Builds a pre-filled /forum URL so a contributor can publicly claim or discuss a mission task before running compute. */
export function claimTaskHref(missionId: string, task: { id: string; title?: string; paper?: string; summary?: string }): string {
	const label = task.title && task.title.toLowerCase() !== task.id.toLowerCase() ? `${task.id}: ${task.title}` : task.id;
	const title = `Working on ${label} (${missionId})`.slice(0, 190);
	const body = [
		`Claiming / coordinating work on mission task \`${task.id}\` from ${missionId}.`,
		task.paper ? `Target record: ${task.paper}` : '',
		task.summary ? `Scope: ${task.summary}` : '',
		'',
		'Planned setup / compute / questions:',
	].filter((line, idx, arr) => line !== '' || idx === arr.length - 2).join('\n');
	return `/forum?${new URLSearchParams({ section: 'reproduction', title, body })}#start-topic`;
}

export type ReproductionSummaryRow = {
	target_id: string;
	total: number;
	reproduced: number;
	partial: number;
	discrepancy: number;
	failed: number;
	verified: number;
	formal_disproved: number;
	experimental: number;
	unconfirmed: number;
	numerical_unconfirmed: number;
	libs: Array<{
		id: string | null;
		title: string | null;
		outcome: ReproductionReport['outcome'];
		kind: string | null;
		verified: boolean | null;
		max_severity: number | null;
		max_confidence: number | null;
	}>;
};

export const REPRODUCTION_SUMMARY_SQL = `SELECT rep.target_id,
		        count(*)::int AS total,
		        count(*) FILTER (WHERE rep.outcome = 'reproduced')::int AS reproduced,
		        count(*) FILTER (WHERE rep.outcome = 'partial')::int AS partial,
		        count(*) FILTER (WHERE rep.outcome = 'discrepancy')::int AS discrepancy,
		        count(*) FILTER (WHERE rep.outcome = 'failed')::int AS failed,
		        count(*) FILTER (WHERE rep.verified)::int AS verified,
		        count(*) FILTER (WHERE ${FORMAL_DISPROOF_SQL})::int AS formal_disproved,
		        count(*) FILTER (WHERE rep.kind = 'experimental')::int AS experimental,
		        count(*) FILTER (WHERE rep.outcome = 'discrepancy'
		                           AND (lower(coalesce(rep.metrics->>'paper_status', '')) = 'unconfirmed'
		                                OR (CASE WHEN jsonb_typeof(rep.metrics->'tags') = 'array' THEN rep.metrics->'tags' ELSE '[]'::jsonb END) ? 'unconfirmed'))::int AS unconfirmed,
		        count(*) FILTER (WHERE rep.kind = 'numerical'
		                           AND rep.outcome = 'discrepancy'
		                           AND (lower(coalesce(rep.metrics->>'paper_status', '')) = 'unconfirmed'
		                                OR (CASE WHEN jsonb_typeof(rep.metrics->'tags') = 'array' THEN rep.metrics->'tags' ELSE '[]'::jsonb END) ? 'unconfirmed'))::int AS numerical_unconfirmed,
		        jsonb_agg(
		          jsonb_build_object(
		            'id', coalesce(rep.library_id, rep.source_record_id, nullif(rep.metrics->>'platform', '')),
		            'title', CASE WHEN rep.kind = 'experimental'
		                          THEN coalesce(nullif(rep.metrics->>'experiment_label', ''), nullif(rep.metrics->>'platform_label', ''), lr.title, nullif(rep.metrics->>'platform', ''))
		                          ELSE coalesce(lr.title, nullif(rep.metrics->>'platform_label', ''), nullif(rep.metrics->>'platform', '')) END,
		            'outcome', rep.outcome,
		            'kind', rep.kind,
		            'verified', rep.verified,
		            'max_severity', CASE WHEN coalesce(rep.metrics->>'max_severity', '') ~ '^[1-5]$' THEN (rep.metrics->>'max_severity')::int END,
		            'max_confidence', CASE WHEN coalesce(rep.metrics->>'max_confidence', '') ~ '^[1-5]$' THEN (rep.metrics->>'max_confidence')::int END
		          )
		          ORDER BY ${REPRODUCTION_ORDER_SQL}, rep.id DESC
		        ) AS libs
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records lr ON lr.id = coalesce(rep.library_id, rep.source_record_id)
		 WHERE rep.target_id = ANY($1)
		 GROUP BY rep.target_id`;

/** Summarizes structured reproduction outcomes and primary reproducing libraries per target record ID. */
export function reproductionSummaries(rows: ReproductionSummaryRow[]) {
	const map = new Map<string, ReproductionSummary>();
	for (const r of rows) {
		const libraries: ReproductionLibrary[] = [];
		const byId = new Map<string, ReproductionLibrary>();
		const topScore: { maxSeverity?: number; maxConfidence?: number } = {};
		const byOutcome: Partial<Record<ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }>> = {};
		const numerical: Partial<Record<ReproductionReport['outcome'], number>> = {};
		for (const item of Array.isArray(r.libs) ? r.libs : []) {
			const sev = validLevel(item?.max_severity);
			const conf = validLevel(item?.max_confidence);
			mergeScorePair(topScore, sev, conf);
			if (item?.outcome) {
				const ocScore = byOutcome[item.outcome] ?? (byOutcome[item.outcome] = {});
				mergeScorePair(ocScore, sev, conf);
				if (item.kind !== 'formal' && item.kind !== 'experimental') {
					numerical[item.outcome] = (numerical[item.outcome] ?? 0) + 1;
				}
			}
			if (!item?.id) continue;
			let entry = byId.get(item.id);
			if (!entry) {
				entry = {
					id: item.id,
					label: item.kind === 'experimental' ? (item.title || shortLibraryLabel(item.title, item.id)) : shortLibraryLabel(item.title, item.id),
					outcomes: [],
					...(item.kind === 'formal' ? { kind: 'formal' as const } : item.kind === 'experimental' ? { kind: 'experimental' as const } : {}),
					...(item.verified === false ? { unverified: true } : {}),
				};
				byId.set(item.id, entry);
				libraries.push(entry);
			} else if (item.verified === true && entry.unverified) {
				delete entry.unverified;
			}
			if (item.outcome && !entry.outcomes.includes(item.outcome)) entry.outcomes.push(item.outcome);
			mergeScorePair(entry, sev, conf);
		}
		const formalDisproved = Number(r.formal_disproved ?? 0);
		const experimental = Number(r.experimental ?? 0);
		const outcomeScores: NonNullable<ReproductionSummary['outcomeScores']> = {};
		for (const [oc, pair] of Object.entries(byOutcome) as Array<[ReproductionReport['outcome'], { maxSeverity?: number; maxConfidence?: number }]>) {
			if (pair.maxSeverity !== undefined || pair.maxConfidence !== undefined) {
				outcomeScores[oc] = {
					...(pair.maxSeverity !== undefined ? { severity: pair.maxSeverity } : {}),
					...(pair.maxConfidence !== undefined ? { confidence: pair.maxConfidence } : {}),
				};
			}
		}
		const unc = Number(r.unconfirmed ?? 0);
		const numUnc = Number(r.numerical_unconfirmed ?? 0);
		map.set(r.target_id, {
			total: Number(r.total), reproduced: Number(r.reproduced), partial: Number(r.partial),
			discrepancy: Number(r.discrepancy), failed: Number(r.failed), verified: Number(r.verified),
			...(formalDisproved > 0 ? { formalDisproved } : {}),
			...(experimental > 0 ? { experimental } : {}),
			...(unc > 0 ? { unconfirmed: unc } : {}),
			...(Object.keys(numerical).length ? { numerical } : {}),
			...(numUnc > 0 ? { numericalUnconfirmed: numUnc } : {}),
			...(topScore.maxSeverity !== undefined ? { maxSeverity: topScore.maxSeverity } : {}),
			...(topScore.maxConfidence !== undefined ? { maxConfidence: topScore.maxConfidence } : {}),
			...(Object.keys(outcomeScores).length ? { outcomeScores } : {}),
			...(libraries.length ? { libraries } : {}),
		});
	}
	return map;
}

export function paperMissionSql(needle: '$1' | '$3') {
	return `FROM open_index.records r
		 WHERE NOT r.gone AND r.record ? 'mission'
		   AND EXISTS (
		     SELECT 1
		     FROM jsonb_array_elements(
		       CASE WHEN jsonb_typeof(r.record->'mission'->'tasks') = 'array' THEN r.record->'mission'->'tasks' ELSE '[]'::jsonb END
		     ) elem
		     WHERE lower(trim(coalesce(elem->>'paper', ''))) = ${needle}
		   )`;
}

/** Finds open mission tasks targeting a specific Delphi record ID (attached to the paper's record page). */
export async function missionTasksForRecord(db: Db, recordId: string): Promise<PaperMissionTask[]> {
	const needle = recordId.trim().toLowerCase();
	if (!needle) return [];
	const { rows } = await db.query<{ id: string; title: string; mission: MissionData }>(
		`SELECT r.id, r.title, r.record->'mission' AS mission
		 ${paperMissionSql('$1')}
		 ORDER BY r.citations_count DESC, r.published DESC NULLS LAST, r.id
		 LIMIT 50`,
		[needle],
	);
	const matchedMissions: Array<{ row: { id: string; title: string; mission: MissionData }; tasks: MissionTask[] }> = [];
	for (const row of rows) {
		const tasks = (row.mission?.tasks ?? []).filter((t) => (t.paper ?? '').trim().toLowerCase() === needle);
		if (tasks.length) matchedMissions.push({ row, tasks });
	}
	if (!matchedMissions.length) return [];
	const claimsByMission = await forumClaimsByRecordIds(db, matchedMissions.map((m) => m.row.id));
	const out: PaperMissionTask[] = [];
	for (const { row, tasks } of matchedMissions) {
		const topics = claimsByMission.get(row.id) ?? [];
		const mTitle = shortLibraryLabel(row.mission?.title || row.title, row.id);
		for (const task of tasks) {
			out.push({
				mission_id: row.id,
				mission_title: mTitle,
				forum_topic: row.mission?.forum_topic,
				skill: row.mission?.skill,
				task,
				claims: matchTaskClaims(task.id, topics, row.mission?.forum_topic).map(({ body: _body, ...rest }) => rest),
			});
		}
	}
	return out;
}

/** Public forum topics naming any of the given record IDs (for anti-collision task claiming). */
export async function forumClaimsByRecordIds(db: Db, ids: string[]): Promise<Map<string, ForumClaim[]>> {
	const map = new Map<string, ForumClaim[]>();
	if (!ids.length) return map;
	const { rows } = await db.query<{ id: number; title: string; body: string; open: boolean; record_id: string }>(
		`SELECT DISTINCT t.id::int AS id, t.title, left(coalesce(q.body, ''), 1200) AS body, (t.accepted_id IS NULL) AS open, m.record_id, t.last_at
		 FROM open_index.mentions m
		 JOIN open_index.comments c ON c.id = m.comment_id
		 JOIN open_index.topics t ON t.id = c.topic_id
		 LEFT JOIN open_index.comments q ON q.id = t.question_id
		 WHERE t.space_id = $2 AND m.record_id = ANY($1)
		 ORDER BY t.last_at DESC, id DESC
		 LIMIT 200`,
		[ids, FORUM],
	);
	for (const r of rows) {
		const list = map.get(r.record_id) ?? [];
		if (!list.some((x) => x.id === r.id)) list.push({ id: Number(r.id), title: r.title, body: r.body, open: Boolean(r.open), record_id: r.record_id });
		map.set(r.record_id, list);
	}
	return map;
}

type RawReproduction = Omit<ReproductionReport, 'id' | 'updated_at'> & { id: string | number; updated_at: string | Date };

/** Lists structured reproductions & formal verifications across the index, filterable by outcome, library/platform, or mode. */
export async function listReproductions(
	db: Db,
	opts: { outcome?: string; library?: string; verification?: VerificationMode; limit?: number } = {},
): Promise<ReproductionReport[]> {
	const conds: string[] = [];
	const params: unknown[] = [];
	if (opts.outcome && opts.outcome !== 'all') {
		params.push(opts.outcome);
		conds.push(`rep.outcome = $${params.length}`);
	}
	if (opts.library) {
		params.push(opts.library);
		conds.push(`(rep.library_id = $${params.length} OR rep.source_record_id = $${params.length} OR rep.metrics->>'platform' = $${params.length})`);
	}
	if (opts.verification === 'formal' || opts.verification === 'experimental' || opts.verification === 'numerical') {
		params.push(opts.verification);
		conds.push(`rep.kind = $${params.length}`);
	}
	const limit = Math.min(Math.max(Number(opts.limit ?? 50) || 50, 1), 100);
	params.push(limit);
	const where = conds.length ? `WHERE ${conds.join(' AND ')}` : '';
	const { rows } = await db.query<RawReproduction>(
		`SELECT rep.id, rep.target_id, tr.title AS target_title, rep.source_record_id, sr.title AS source_title,
		        rep.library_id, lr.title AS library_title, rep.artifact_url, rep.coverage,
		        rep.outcome, rep.discrepancy, rep.compute, rep.runtime, rep.metrics,
		        rep.source_kind, rep.submitted_by, rep.agent, rep.verified, rep.updated_at
		 FROM open_index.reproductions rep
		 LEFT JOIN open_index.records tr ON tr.id = rep.target_id
		 LEFT JOIN open_index.records sr ON sr.id = rep.source_record_id
		 LEFT JOIN open_index.records lr ON lr.id = rep.library_id
		 ${where}
		 ORDER BY ${REPRODUCTION_ORDER_SQL}
		 LIMIT $${params.length}`,
		params,
	);
	return rows.map((r) => ({ ...r, id: Number(r.id), updated_at: new Date(r.updated_at).toISOString() }));
}

/** Lists active missions, reproduction counts, and matching forum claims alongside reproduction and verification reports. */
export async function listMissions(
	db: Db,
	opts: { kind?: string; outcome?: string; library?: string; verification?: VerificationMode; limit?: number } = {},
) {
	const params: unknown[] = [];
	let kindSql = '';
	if (opts.kind && opts.kind !== 'all') {
		params.push(opts.kind);
		kindSql = `AND coalesce(r.record->'mission'->>'kind', 'reproduction') = $${params.length}`;
	}
	const [missionRows, libCounts, reproductions, totalCounts] = await Promise.all([
		db.query<{
			id: string; source: string; title: string; authors: string; url: string; repo: string;
			published: string | null; citations: number; mission: MissionData;
		}>(
			`SELECT r.id, r.source, r.title, coalesce(r.authors, '') AS authors, r.url,
			        coalesce(r.record->>'repo', '') AS repo,
			        to_char(r.published, 'YYYY-MM-DD') AS published,
			        r.citations_count AS citations,
			        r.record->'mission' AS mission
			 FROM open_index.records r
			 WHERE NOT r.gone AND r.record ? 'mission' ${kindSql}
			 ORDER BY coalesce((r.record->'mission'->'stats'->>'open_tasks')::int, 0) DESC,
			          r.citations_count DESC, r.published DESC NULLS LAST, r.id
			 LIMIT 50`,
			params,
		).then((r) => r.rows),
		db.query<{
			lib: string; total: number; reproduced: number; partial: number; discrepancy: number; failed: number; verified: number;
		}>(
			`SELECT coalesce(library_id, source_record_id) AS lib,
			        count(*)::int AS total,
			        count(*) FILTER (WHERE outcome = 'reproduced')::int AS reproduced,
			        count(*) FILTER (WHERE outcome = 'partial')::int AS partial,
			        count(*) FILTER (WHERE outcome = 'discrepancy')::int AS discrepancy,
			        count(*) FILTER (WHERE outcome = 'failed')::int AS failed,
			        count(*) FILTER (WHERE verified)::int AS verified
			 FROM open_index.reproductions
			 WHERE coalesce(library_id, source_record_id) IS NOT NULL
			 GROUP BY 1`,
		).then((r) => r.rows),
		listReproductions(db, { outcome: opts.outcome, library: opts.library, verification: opts.verification, limit: opts.limit }),
		db.query<{ total: number; discrepancies: number; formal: number; experimental: number; disproved: number }>(
			`SELECT count(*)::int AS total,
			        count(*) FILTER (WHERE rep.outcome = 'discrepancy')::int AS discrepancies,
			        count(*) FILTER (WHERE rep.kind = 'formal')::int AS formal,
			        count(*) FILTER (WHERE rep.kind = 'experimental')::int AS experimental,
			        count(*) FILTER (WHERE ${FORMAL_DISPROOF_SQL})::int AS disproved
			 FROM open_index.reproductions rep`,
		).then((r) => r.rows[0] ?? { total: 0, discrepancies: 0, formal: 0, experimental: 0, disproved: 0 }),
	]);

	const byLib = new Map<string, ReproductionSummary>();
	for (const c of libCounts) {
		byLib.set(c.lib, {
			total: Number(c.total), reproduced: Number(c.reproduced), partial: Number(c.partial),
			discrepancy: Number(c.discrepancy), failed: Number(c.failed), verified: Number(c.verified),
		});
	}

	const missionRecordIds = missionRows.map((m) => m.id);
	const claims = await forumClaimsByRecordIds(db, missionRecordIds);

	const missions: MissionListing[] = missionRows.map((row) => {
		const missionTopics = claims.get(row.id) ?? [];
		const taskClaims: Record<string, ForumClaim[]> = {};
		for (const t of row.mission?.tasks ?? []) {
			const matched = matchTaskClaims(t.id, missionTopics, row.mission?.forum_topic);
			if (matched.length) taskClaims[t.id] = matched;
		}
		return {
			id: row.id,
			source: row.source,
			title: row.title,
			authors: row.authors ? row.authors.split(';').map((s) => s.trim()).filter(Boolean) : [],
			url: row.url,
			repo: row.repo,
			published: row.published,
			citations: Number(row.citations ?? 0),
			mission: row.mission ?? {},
			reproductions: byLib.get(row.id) ?? { ...EMPTY_SUMMARY },
			forum_topics: missionTopics.map(({ body: _body, ...rest }) => rest),
			task_claims: Object.fromEntries(
				Object.entries(taskClaims).map(([k, list]) => [k, list.map(({ body: _body, ...rest }) => rest)]),
			),
		};
	});

	const openTasks = missions.reduce((sum, m) => sum + (m.mission.stats?.open_tasks ?? m.mission.tasks?.length ?? m.mission.queue?.length ?? 0), 0);
	return {
		missions,
		reproductions,
		counts: {
			missions: missions.length,
			open_tasks: openTasks,
			reproductions: Number(totalCounts.total),
			discrepancies: Number(totalCounts.discrepancies),
			formal: Number(totalCounts.formal),
			experimental: Number(totalCounts.experimental),
			disproved: Number(totalCounts.disproved),
		},
	};
}

/** Shared default agent runner prompt for a mission repository (/missions and /r/<id>). */
export function defaultMissionPrompt(opts: {
	id: string;
	repo?: string | null;
	url: string;
	mission?: MissionData;
	site: string;
}): string {
	const ms = opts.mission;
	if (ms?.prompt) return ms.prompt;
	return [
		`Use ${opts.repo || opts.url} (${opts.id}) to work on an open task on my machine.`,
		ms?.skill ? `Read ${ms.skill} in the repository first.` : 'Read AGENTS.md / README.md in the repository first.',
		...(ms?.queue?.length ? [`Open targets: ${ms.queue.slice(0, 8).join(', ')}.`] : []),
		`Before running compute, check ${opts.site}/missions (or Delphi CLI / MCP) for existing forum claims, partial reproductions, and known discrepancies.`,
		'Run the calculation or formalization, open a PR (or APP release), and submit coverage, compute, runtime, and any discrepancies back to Delphi.',
	].join('\n');
}
