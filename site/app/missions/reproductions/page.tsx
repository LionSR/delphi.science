// /missions/reproductions: every reproduction report, from the missions and from other projects.
import type { Metadata } from 'next';
import { Breadcrumbs } from '#app/breadcrumbs.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { db } from '#lib/db.ts';
import { pageParam } from '#lib/pager.ts';
import { listMissions, REPRODUCTIONS_PATH, VERIFICATION_MODES, type VerificationMode } from '#lib/records/missions.ts';
import { REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { breadcrumbJsonLd, pageMetadata, reproductionsJsonLd } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { ReportFilters, Reports } from './reports.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{ outcome?: string; verification?: string; library?: string; page?: string }>;

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { outcome, verification, library, page } = await searchParams;
	return pageMetadata({
		title: 'Reproductions',
		description: `Reports on papers reproduced with a calculation, a Lean proof or experimental data, on ${NAME}.`,
		path: REPRODUCTIONS_PATH,
		alternates: { 'text/plain': '/missions.txt', 'application/json': '/api/v1/missions' },
		noIndex: Boolean((outcome && outcome !== 'all') || (verification && verification !== 'all') || library || pageParam(page) > 1),
	});
}

export default async function ReproductionsPage({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const outcome = REPRODUCTION_OUTCOMES.find((o) => o === params.outcome) ?? 'all';
	const verification: VerificationMode | 'all' = VERIFICATION_MODES.find((v) => v === params.verification) ?? 'all';
	const library = params.library ?? '';
	const { reproductions, counts } = await listMissions(await db(), {
		outcome: outcome === 'all' ? undefined : outcome,
		verification: verification === 'all' ? undefined : verification,
		library: library || undefined,
		limit: 100,
	});
	const filters = { outcome, verification, library };

	return (
		<article className="missions-page page-grid">
			<JsonLd data={reproductionsJsonLd({ reproductions, counts })} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions', path: '/missions' }, { name: 'Reproductions', path: REPRODUCTIONS_PATH }])} />
			<header className="page-head">
				<Breadcrumbs items={[{ label: 'Missions', href: '/missions' }, { label: 'Reproductions' }]} />
				<div className="with-place">
					<div>
						<h1>Reproductions</h1>
						<p className="submit-intro">
							Reports on papers reproduced with a calculation, a Lean proof or experimental data. Each <a href="/missions">mission</a> lists the papers it still has to reproduce.
						</p>
					</div>
					<Place page="/missions/reproductions" />
				</div>
			</header>
			<PageSide label="Report filters" summary="Filter reports">
				<ReportFilters counts={counts} {...filters} />
				<SideList title="Take part" links={[{ href: '/submit?tab=report', label: 'Submit a reproduction', icon: 'paper' }]} />
				<SideList title="Data" links={[
					{ href: '/missions.txt', label: 'Plain text', icon: 'paper' },
					{ href: '/api/v1/missions', label: 'JSON', icon: 'code' },
				]} />
			</PageSide>
			<div className="page-main">
				<Reports reproductions={reproductions} counts={counts} {...filters} rawPage={params.page} />
			</div>
		</article>
	);
}
