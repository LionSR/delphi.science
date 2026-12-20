// Status pills shared by record cards on / and the header on /r/<prefix>/<suffix>.
import type { Item } from '#lib/api/schema.ts';
import type { ReproductionSummary } from '#lib/records/missions.ts';
import { recordPath } from '#lib/view.ts';

export function RecordBadges({
	record: r,
	repro,
	isMission,
}: {
	record: Record<string, unknown>;
	repro?: ReproductionSummary;
	isMission?: boolean;
}) {
	const problem = r.problem as Item['problem'];
	const solution = (r.discussion as Item['discussion'] | undefined)?.find((d) => d.stance === 'solves');
	const solutionHref = solution?.record ? recordPath(solution.record) : solution?.url;
	return (
		<>
			{problem?.claimed_solved ? <span className="pill warn">claimed solved</span> : problem?.status === 'solved' ? solutionHref ? <a className="pill accent" href={solutionHref} title={solution?.title ? `Solution: ${solution.title}` : 'Open solution'}>Solved!</a> : <span className="pill accent">Solved!</span> : problem?.status ? <span className="pill">{problem.status} problem</span> : problem ? <span className="pill muted">problem</span> : null}
			{r.category === 'library' && <span className="pill muted">library</span>}
			{(isMission || Boolean(r.mission)) && <span className="pill accent">mission</span>}
			{r.origin === 'ai-generated' && <span className="pill muted">AI-generated</span>}
			{r.verified ? <span className="pill accent">machine-checked</span> : r.formalized ? <span className="pill accent">Lean</span> : null}
			{repro && repro.discrepancy > 0 ? <span className="pill warn">discrepancy</span>
				: repro && repro.reproduced > 0 ? <span className="pill accent">reproduced</span>
					: repro && repro.partial > 0 ? <span className="pill muted">partial repro</span> : null}
			{r.disputed ? <span className="pill warn">disputed</span> : null}
			{r.withdrawn ? <span className="pill warn">withdrawn</span> : null}
		</>
	);
}
