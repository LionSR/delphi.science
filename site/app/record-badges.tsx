// Status pills shared by record cards on / and the header on /r/<prefix>/<suffix>.
import type { Item } from '#lib/api/schema.ts';
import { scoreCode, scoreMeaning, type ReproductionSummary } from '#lib/records/missions.ts';
import { recordPath } from '#lib/view.ts';

function matchingLibraries(repro: ReproductionSummary, outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed') {
	return (repro.libraries ?? []).filter((lib) => lib.outcomes.includes(outcome));
}

function viaLabel(matching: NonNullable<ReproductionSummary['libraries']>): string {
	if (matching.length === 1) return ` · via ${matching[0].label}`;
	if (matching.length > 1) return ` · via ${matching[0].label} +${matching.length - 1}`;
	return '';
}

function reproBadge(repro: ReproductionSummary | undefined): { cls: string; text: string; title: string; formal?: boolean } | null {
	if (!repro) return null;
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

	if (repro.discrepancy > 0) {
		const matching = matchingLibraries(repro, 'discrepancy');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal && (repro.formalDisproved ?? 0) > 0) {
			return { cls: 'pill warn', text: `disproved${via}`, title: `Formal Lean disproof reported${via ? ` (${via.slice(3)})` : ''}`, formal: true };
		}
		if (allFormal) {
			return { cls: 'pill warn', text: `formal discrepancy${via}`, title: `Formalization discrepancy reported${via ? ` (${via.slice(3)})` : ''}`, formal: true };
		}
		const { severity, suffix, meaning } = scoreFor('discrepancy');
		const highSeverity = (severity ?? 0) >= 4;
		const hasFormalDisproof = (repro.formalDisproved ?? 0) > 0;
		const isUnconfirmed = !hasFormalDisproof && (repro.unconfirmed ?? 0) >= repro.discrepancy;
		// Reserve warning styling for high-severity (S4/S5), formal disproofs, or explicit non-unconfirmed discrepancy reports.
		const cls = highSeverity || hasFormalDisproof || !isUnconfirmed ? 'pill warn' : 'pill muted';
		const label = isUnconfirmed && !highSeverity ? 'unconfirmed' : 'discrepancy';
		const titleParts = [
			hasFormalDisproof
				? 'Numerical discrepancy and formal Lean disproof reported'
				: isUnconfirmed ? 'Unconfirmed numerical comparison' : 'Numerical discrepancy reported',
			meaning,
			via ? via.slice(3) : '',
		].filter(Boolean);
		return { cls, text: `${label}${suffix}${via}`, title: titleParts.join(' · ') };
	}
	if (repro.reproduced > 0) {
		const matching = matchingLibraries(repro, 'reproduced');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal) {
			return { cls: 'pill accent', text: `proved${via}`, title: `Formally proved in Lean${via ? ` (${via.slice(3)})` : ''}`, formal: true };
		}
		const { meaning } = scoreFor('reproduced');
		const titleParts = ['Reproduced', meaning, via ? via.slice(3) : ''].filter(Boolean);
		return { cls: 'pill accent', text: `reproduced${via}`, title: titleParts.join(' · ') };
	}
	if (repro.partial > 0) {
		const matching = matchingLibraries(repro, 'partial');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal) {
			return { cls: 'pill muted', text: `partial proof${via}`, title: `Partial formal verification${via ? ` (${via.slice(3)})` : ''}`, formal: true };
		}
		const { severity, suffix, meaning } = scoreFor('partial');
		const cls = (severity ?? 0) >= 5 ? 'pill warn' : 'pill muted';
		const titleParts = ['Partial reproduction', meaning, via ? via.slice(3) : ''].filter(Boolean);
		return { cls, text: `partial${suffix}${via}`, title: titleParts.join(' · ') };
	}
	if (repro.failed > 0) {
		const via = viaLabel(matchingLibraries(repro, 'failed'));
		return { cls: 'pill warn', text: `failed repro${via}`, title: `Failed reproduction attempt${via ? ` (${via.slice(3)})` : ''}` };
	}
	return null;
}

export function RecordBadges({
	record: r,
	repro,
	reproHref,
	challengedHref,
	isMission,
}: {
	record: Record<string, unknown>;
	repro?: ReproductionSummary;
	reproHref?: string;
	challengedHref?: string;
	isMission?: boolean;
}) {
	const problem = r.problem as Item['problem'];
	const solution = (r.discussion as Item['discussion'] | undefined)?.find((d) => d.stance === 'solves');
	const solutionHref = solution?.record ? recordPath(solution.record) : solution?.url;
	const rep = reproBadge(repro);
	return (
		<>
			{problem?.claimed_solved ? <span className="pill warn">claimed solved</span> : problem?.status === 'solved' ? solutionHref ? <a className="pill accent" href={solutionHref} title={solution?.title ? `Solution: ${solution.title}` : 'Open solution'}>Solved!</a> : <span className="pill accent">Solved!</span> : problem?.status ? <span className="pill">{problem.status} problem</span> : problem ? <span className="pill muted">problem</span> : null}
			{r.category === 'library' && <span className="pill muted">library</span>}
			{(isMission || Boolean(r.mission)) && <span className="pill accent">mission</span>}
			{r.origin === 'ai-generated' && <span className="pill muted">AI-generated</span>}
			{!rep?.formal && (r.verified ? <span className="pill accent">machine-checked</span> : r.formalized ? <span className="pill accent">Lean</span> : null)}
			{rep ? (
				reproHref ? <a className={rep.cls} href={reproHref} title={rep.title}>{rep.text}</a>
					: <span className={rep.cls} title={rep.title}>{rep.text}</span>
			) : null}
			{r.disputed ? (
				challengedHref ? (
					<a className="pill warn" href={challengedHref} title="Linked technical responses question or debate this work">debated</a>
				) : (
					<span className="pill warn" title="Linked technical responses question or debate this work">debated</span>
				)
			) : null}
			{r.withdrawn ? <span className="pill warn">withdrawn</span> : null}
		</>
	);
}
