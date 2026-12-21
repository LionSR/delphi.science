import { compactReportSourceLink, ReproductionList } from '#app/record-mission.tsx';
import { Pager, pageParam } from '#lib/pager.ts';
import type { ReproductionReport } from '#lib/records/citations.ts';
import type { listMissions, MissionKind, VerificationMode } from '#lib/records/missions.ts';
import { recordPath, tex } from '#lib/view.ts';
import type { MissionHref } from './mission-shared.ts';

const REPORTS_PAGE_SIZE = 20;

type MissionCounts = Awaited<ReturnType<typeof listMissions>>['counts'];

export function MissionLedger({
	reproductions,
	counts,
	kind,
	outcome,
	verification,
	library,
	rawPage,
	hrefFor,
}: {
	reproductions: ReproductionReport[];
	counts: MissionCounts;
	kind: MissionKind | 'all';
	outcome: string;
	verification: VerificationMode | 'all';
	library: string;
	rawPage?: string;
	hrefFor: MissionHref;
}) {
	const pages = Math.max(1, Math.ceil(reproductions.length / REPORTS_PAGE_SIZE));
	const page = Math.min(pageParam(rawPage), pages);
	const start = (page - 1) * REPORTS_PAGE_SIZE;
	const shownRepros = reproductions.slice(start, start + REPORTS_PAGE_SIZE);

	const numericalCount = Math.max(0, counts.reproductions - counts.formal - counts.experimental);
	const activeModes = [counts.formal, counts.experimental, numericalCount].filter((n) => n > 0).length;

	return (
		<section id="reports" className="record-section" aria-labelledby="reports-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="reports-heading">Verification and reproduction reports</h2>
					<p className="count">
						{pages > 1
							? `Showing ${start + 1}–${start + shownRepros.length} of ${reproductions.length} reports`
							: `${reproductions.length} ${reproductions.length === 1 ? 'report' : 'reports'}`}
						{verification !== 'all' ? ` · ${verification}` : ''}
						{library ? <> for <code>{library}</code></> : null}
					</p>
				</div>
			</div>
			<nav className="tabs subtabs" aria-label="Filter verification reports">
				<a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')} aria-current={outcome === 'all' && verification === 'all' && !library ? 'page' : undefined}>All ({counts.reproductions})</a>
				<a href={hrefFor({ outcome: 'discrepancy', verification: 'all' }, '#reports')} aria-current={outcome === 'discrepancy' && verification === 'all' ? 'page' : undefined}>Discrepancies ({counts.discrepancies})</a>
				<a href={hrefFor({ outcome: 'reproduced', verification: 'all' }, '#reports')} aria-current={outcome === 'reproduced' && verification === 'all' ? 'page' : undefined}>Full matches</a>
				<a href={hrefFor({ outcome: 'partial', verification: 'all' }, '#reports')} aria-current={outcome === 'partial' && verification === 'all' ? 'page' : undefined}>Partial</a>
				{(counts.formal > 0 || verification === 'formal') ? (
					<a href={hrefFor({ outcome: 'all', verification: 'formal' }, '#reports')} aria-current={verification === 'formal' ? 'page' : undefined}>Formal Lean ({counts.formal})</a>
				) : null}
				{(counts.experimental > 0 || verification === 'experimental') ? (
					<a href={hrefFor({ outcome: 'all', verification: 'experimental' }, '#reports')} aria-current={verification === 'experimental' ? 'page' : undefined}>Experimental ({counts.experimental})</a>
				) : null}
				{(numericalCount > 0 || verification === 'numerical') ? (
					<a href={hrefFor({ outcome: 'all', verification: 'numerical' }, '#reports')} aria-current={verification === 'numerical' ? 'page' : undefined}>Numerical ({numericalCount})</a>
				) : null}
				{library ? <a href={hrefFor({ library: '' }, '#reports')}>Clear filter</a> : null}
			</nav>
			{shownRepros.length === 0 ? (
				<p className="count">
					No reproduction or verification reports match this filter yet.
					{(outcome !== 'all' || verification !== 'all' || library) && (
						<> <a href={hrefFor({ outcome: 'all', verification: 'all', library: '' }, '#reports')}>Clear filters</a>.</>
					)}
				</p>
			) : (
				<>
					<ReproductionList
						rows={shownRepros}
						compact
						showMode={verification === 'all' && activeModes > 1}
						renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
						renderSource={(rep) => compactReportSourceLink(rep)}
					/>
					<Pager
						page={page}
						pages={pages}
						path="/missions"
						params={{
							...(kind !== 'all' ? { kind } : {}),
							...(outcome !== 'all' ? { outcome } : {}),
							...(verification !== 'all' ? { verification } : {}),
							...(library ? { library } : {}),
						}}
					/>
				</>
			)}
		</section>
	);
}
