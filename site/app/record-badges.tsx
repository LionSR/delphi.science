// Status pills shared by record cards on / and the header on /r/<prefix>/<suffix>.
import type { Item } from '#lib/api/schema.ts';
import type { ReproductionSummary } from '#lib/records/missions.ts';
import { recordPath } from '#lib/view.ts';

function matchingLibraries(repro: ReproductionSummary, outcome: 'reproduced' | 'partial' | 'discrepancy' | 'failed') {
	return (repro.libraries ?? []).filter((lib) => lib.outcomes.includes(outcome));
}

function viaLabel(matching: NonNullable<ReproductionSummary['libraries']>): string {
	if (matching.length === 1) return ` · via ${matching[0].label}`;
	if (matching.length > 1) return ` · via ${matching[0].label} +${matching.length - 1}`;
	return '';
}

function reproBadge(repro: ReproductionSummary | undefined): { cls: string; text: string; title: string } | null {
	if (!repro) return null;
	if (repro.discrepancy > 0) {
		const matching = matchingLibraries(repro, 'discrepancy');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal && (repro.formalDisproved ?? 0) > 0) {
			return { cls: 'pill warn', text: `disproved${via}`, title: `Formal Lean disproof reported${via ? ` (${via.slice(3)})` : ''}` };
		}
		if (allFormal) {
			return { cls: 'pill warn', text: `formal discrepancy${via}`, title: `Formalization discrepancy reported${via ? ` (${via.slice(3)})` : ''}` };
		}
		return { cls: 'pill warn', text: `discrepancy${via}`, title: `Numerical discrepancy reported${via ? ` (${via.slice(3)})` : ''}` };
	}
	if (repro.reproduced > 0) {
		const matching = matchingLibraries(repro, 'reproduced');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal) {
			return { cls: 'pill accent', text: `proved${via}`, title: `Formally proved in Lean${via ? ` (${via.slice(3)})` : ''}` };
		}
		return { cls: 'pill accent', text: `reproduced${via}`, title: `Reproduced${via ? ` (${via.slice(3)})` : ''}` };
	}
	if (repro.partial > 0) {
		const matching = matchingLibraries(repro, 'partial');
		const via = viaLabel(matching);
		const allFormal = matching.length > 0 && matching.every((l) => l.kind === 'formal');
		if (allFormal) {
			return { cls: 'pill muted', text: `partial proof${via}`, title: `Partial formal verification${via ? ` (${via.slice(3)})` : ''}` };
		}
		return { cls: 'pill muted', text: `partial repro${via}`, title: `Partial reproduction${via ? ` (${via.slice(3)})` : ''}` };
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
			{r.verified ? <span className="pill accent">machine-checked</span> : r.formalized ? <span className="pill accent">Lean</span> : null}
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
