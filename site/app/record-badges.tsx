// Status pills shared by record cards on / and the header on /r/<prefix>/<suffix>.
import type { Item } from '#lib/api/schema.ts';
import { reproBadges, type ReproductionSummary } from '#lib/records/missions.ts';
import { recordPath } from '#lib/view.ts';
import { ModelLogoBadges } from './ai-model-logos.tsx';

export function RecordBadges({
	record,
	repro,
	reproHref,
	challengedHref,
	isMission,
	hideModels,
}: {
	record: Record<string, unknown>;
	repro?: ReproductionSummary;
	reproHref?: string;
	challengedHref?: string;
	isMission?: boolean;
	hideModels?: boolean;
}) {
	const r = record;
	const problem = r.problem as Item['problem'];
	const solution = (r.discussion as Item['discussion'] | undefined)?.find((d) => d.stance === 'solves');
	const solutionHref = solution?.record ? recordPath(solution.record) : solution?.url;
	const reps = reproBadges(repro);
	const hasFormalBadge = reps.some((b) => b.formal);
	return (
		<>
			{problem?.claimed_solved ? <span className="pill warn">claimed solved</span> : problem?.status === 'solved' ? solutionHref ? <a className="pill accent" href={solutionHref} title={solution?.title ? `Solution: ${solution.title}` : 'Open solution'}>solved</a> : <span className="pill accent">solved</span> : problem?.status ? <span className="pill">{problem.status} problem</span> : problem ? <span className="pill muted">problem</span> : null}
			{r.category === 'library' && <span className="pill muted">library</span>}
			{r.category === 'dataset' && <span className="pill muted">dataset</span>}
			{(isMission || Boolean(r.mission)) && <span className="pill accent">mission</span>}
			{r.origin === 'ai-generated' && <span className="pill muted">AI-generated</span>}
			{!hideModels && <ModelLogoBadges record={r} />}
			{!hasFormalBadge && (r.verified ? <span className="pill accent">machine-checked</span> : r.formalized ? <span className="pill accent">Lean</span> : null)}
			{reps.map((rep) => (
				reproHref
					? <a key={rep.text} className={rep.cls} href={reproHref} title={rep.title}>{rep.text}</a>
					: <span key={rep.text} className={rep.cls} title={rep.title}>{rep.text}</span>
			))}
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
