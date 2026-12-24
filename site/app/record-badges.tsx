// Status pills shared by record cards on / and the header on /r/<prefix>/<suffix>.
import type { Item } from '#lib/api/schema.ts';
import { reproBadges, type ReproductionSummary } from '#lib/records/missions.ts';
import { hasPriorityClaim, recordPath } from '#lib/view.ts';
import { ModelLogoBadges } from './ai-model-logos.tsx';
import { CodeLanguageBadges } from './code-language-badges.tsx';
import { Icon, type IconName } from './glyph.tsx';

const CLASS_ICON: [string, IconName][] = [['warn', 'alert'], ['accent', 'check'], ['muted', 'part']];
/** The result as an icon and one word; who produced it is in the tooltip and on the record page. */
function Result({ text, cls }: { text: string; cls: string }) {
	const icon = CLASS_ICON.find(([c]) => cls.split(' ').includes(c))?.[1];
	return <>{icon && <Icon name={icon} />}{text.split(' · ')[0]}</>;
}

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
	const hasLeanBadge = hasFormalBadge || Boolean(r.verified || r.formalized);
	const languages = Array.isArray(r.languages) ? (r.languages as string[]) : [];
	return (
		<>
			{problem?.claimed_solved ? <span className="pill warn">claimed solved</span> : problem?.status === 'solved' ? solutionHref ? <a className="pill accent" href={solutionHref} title={solution?.title ? `Solution: ${solution.title}` : 'Open solution'}>solved</a> : <span className="pill accent">solved</span> : problem?.status ? <span className="pill"><Icon name="problem" />{problem.status} problem</span> : problem ? <span className="pill muted">problem</span> : null}
			{r.category === 'library' && <span className="pill muted"><Icon name="code" />library</span>}
			{r.category === 'dataset' && <span className="pill muted"><Icon name="data" />dataset</span>}
			{(isMission || Boolean(r.mission)) && <span className="pill accent">mission</span>}
			{r.origin === 'ai-generated' && <span className="pill muted"><Icon name="chip" />AI-generated</span>}
			{!hideModels && <ModelLogoBadges record={r} />}
			{!hasFormalBadge && (r.verified ? <span className="pill accent"><Icon name="check" />machine-checked</span> : r.formalized ? <span className="pill accent"><Icon name="lean" />Lean</span> : null)}
			{languages.length > 0 && <CodeLanguageBadges languages={languages} maxLanguages={2} skipLean={hasLeanBadge} />}
			{reps.map((rep) => (
				reproHref
					? <a key={rep.text} className={rep.cls} href={reproHref} title={rep.title ?? rep.text}><Result text={rep.text} cls={rep.cls} /></a>
					: <span key={rep.text} className={rep.cls} title={rep.title ?? rep.text}><Result text={rep.text} cls={rep.cls} /></span>
			))}
			{r.disputed ? (
				challengedHref ? (
					<a className="pill warn" href={challengedHref} title="Linked technical responses question or debate this work"><Icon name="question" />debated</a>
				) : (
					<span className="pill warn" title="Linked technical responses question or debate this work"><Icon name="question" />debated</span>
				)
			) : null}
			{hasPriorityClaim(r) ? (
				challengedHref ? (
					<a className="pill priority" href={challengedHref} title="Linked responses assert prior work, an earlier proof, or a scooping claim"><Icon name="flag" />Priority claim</a>
				) : (
					<span className="pill priority" title="Linked responses assert prior work, an earlier proof, or a scooping claim"><Icon name="flag" />Priority claim</span>
				)
			) : null}
			{r.withdrawn ? <span className="pill warn"><Icon name="cross" />withdrawn</span> : null}
		</>
	);
}
