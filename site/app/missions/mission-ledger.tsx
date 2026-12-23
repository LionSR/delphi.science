import { compactReportSourceLink, ReproductionList } from '#app/record-mission.tsx';
import { Pager, pageParam } from '#lib/pager.ts';
import type { ReproductionReport } from '#lib/records/citations.ts';
import type { listMissions, MissionKind, VerificationMode } from '#lib/records/missions.ts';
import { recordPath, tex } from '#lib/view.ts';
import type { IconName } from '#app/glyph.tsx';
import { SideList, type SideLink } from '#app/page-side.tsx';
import type { MissionHref } from './mission-shared.ts';

const REPORTS_PAGE_SIZE = 20;

type MissionCounts = Awaited<ReturnType<typeof listMissions>>['counts'];

/** The report filters, each with how many reports it holds. */
export function ReportFilters({ counts, outcome, verification, library, hrefFor }: {
	counts: MissionCounts; outcome: string; verification: VerificationMode | 'all'; library: string; hrefFor: MissionHref;
}) {
	const numerical = Math.max(0, counts.reproductions - counts.formal - counts.experimental);
	const result = (key: string, label: string, icon: IconName, n?: number): SideLink => ({
		icon,
		href: hrefFor({ outcome: key, verification: 'all', ...(key === 'all' ? { library: '' } : {}) }, '#reports'),
		label, n, current: outcome === key && verification === 'all' && !(key === 'all' && library),
	});
	const mode = (key: VerificationMode, label: string, icon: IconName, n: number): SideLink[] => (n > 0 || verification === key
		? [{ href: hrefFor({ outcome: 'all', verification: key }, '#reports'), label, icon, n, current: verification === key }] : []);
	return (
		<SideList title="Reports" links={[
			result('all', 'All', 'list', counts.reproductions),
			...mode('formal', 'Formal (Lean)', 'lean', counts.formal),
			...mode('experimental', 'Experimental', 'flask', counts.experimental),
			...mode('numerical', 'Numerical', 'chart', numerical),
			result('reproduced', 'Full matches', 'check'),
			result('partial', 'Partial', 'part'),
			result('discrepancy', 'Discrepancies', 'alert', counts.discrepancies),
		]} />
	);
}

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
	// The ledger holds the first reports of a long list. Say of how many, where the total is counted.
	const all = outcome === 'discrepancy' ? counts.discrepancies
		: outcome !== 'all' || library ? 0
			: verification === 'all' ? counts.reproductions
				: verification === 'formal' ? counts.formal
					: verification === 'experimental' ? counts.experimental : numericalCount;
	const held = all > reproductions.length ? `the first ${reproductions.length} of ${all.toLocaleString('en')} reports` : `${reproductions.length} reports`;
	const activeModes = [counts.formal, counts.experimental, numericalCount].filter((n) => n > 0).length;

	return (
		<section id="reports" className="record-section" aria-labelledby="reports-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="reports-heading">Reports</h2>
					{(pages > 1 || library) && (
						<p className="count">
							{pages > 1
								? `${start + 1}–${start + shownRepros.length} of ${held}`
								: `${reproductions.length} ${reproductions.length === 1 ? 'report' : 'reports'}`}
							{library ? <> for <code>{library}</code>. <a href={hrefFor({ library: '' }, '#reports')}>Clear</a></> : null}
						</p>
					)}
				</div>
			</div>
			{shownRepros.length === 0 ? (
				<p className="count">
					No reports match this filter.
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
