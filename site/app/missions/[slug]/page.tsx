// /missions/<slug>: one mission. What to read first, the papers to reproduce, the experiments to match, the open problems, and the reports so far.
import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { cache } from 'react';
import { Breadcrumbs } from '#app/breadcrumbs.tsx';
import { CopyBlock } from '#app/copy-block.tsx';
import type { IconName } from '#app/glyph.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { copyCheckPrompt, copyTaskPrompt, HandedInList, MissionTaskList, paperLinkOf, ReproductionList, reportsHref } from '#app/record-mission.tsx';
import { db } from '#lib/db.ts';
import { defaultMissionPrompt, missionBySlug, missionPath, missionTaskGroups, taskAnchor, type TaskGroup } from '#lib/records/missions.ts';
import { firstTasks, isDone, sizeText } from '#lib/records/reports.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { NAME, recordPath, SITE, tex } from '#lib/view.ts';

export const dynamic = 'force-dynamic';

type Ctx = { params: Promise<{ slug: string }> };
/** The reports shown here. The rest are on /missions/reproductions. */
const REPORTS = 10;
/** The id of a section of the page. The id of a task has no underscore, so no task has the same one. */
const sectionId = (name: string) => `section_${name}`;
const GROUP_ICONS: Record<TaskGroup['id'], IconName> = { reproduce: 'paper', experiments: 'flask', problems: 'problem' };

const load = cache(async (slug: string) => missionBySlug(await db(), slug, REPORTS));

export async function generateMetadata({ params }: Ctx): Promise<Metadata> {
	const { slug } = await params;
	const page = await load(slug);
	if (!page) return {};
	const { mission: m } = page;
	return pageMetadata({
		title: m.mission.title || m.title,
		description: m.mission.summary || `Papers to reproduce and open problems, on ${NAME}.`,
		path: missionPath(slug),
		ownImage: true,
		alternates: { 'text/plain': `${missionPath(slug)}.txt`, 'application/json': `${missionPath(slug)}.json` },
	});
}

export default async function MissionPage({ params }: Ctx) {
	const { slug } = await params;
	const page = await load(slug);
	if (!page) notFound();
	const { mission: m, reports, indexed } = page;
	const ms = m.mission;
	const title = ms.title || m.title;
	const path = missionPath(slug);
	const groups = missionTaskGroups(ms);
	const topics = m.forum_topics.filter((t) => t.id !== ms.forum_topic);
	const { total, discrepancy } = m.reproductions;
	const open = m.handed_in.filter((r) => r.state !== 'answered');
	const toCheck = open.filter((r) => r.state === 'to check').slice(0, 2);
	const first = firstTasks(ms, m.handed_in);
	const done = (ms.tasks ?? []).filter(isDone);

	return (
		<article className="missions-page page-grid">
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Missions', path: '/missions' }, { name: title, path }])} />
			<header className="page-head">
				<Breadcrumbs items={[{ label: 'Missions', href: '/missions' }, { label: title }]} />
				<h1>{tex(title)}</h1>
				{ms.summary ? <p className="mission-summary">{tex(ms.summary)}</p> : null}
				<p className="mission-links">
					{m.repo ? <a className="external" href={m.repo} rel="external">Repository</a> : null}
					{ms.contribute_url ? <a className="external" href={ms.contribute_url} rel="external">How to contribute</a> : null}
					{ms.protocol_url ? <a className="external" href={ms.protocol_url} rel="external">Protocol</a> : null}
					{ms.queue_url ? <a className="external" href={ms.queue_url} rel="external">Full task list</a> : null}
					<a href={recordPath(m.id)}>Comments and citations</a>
					{ms.forum_topic ? <a href={`/forum/${ms.forum_topic}`}>Forum</a> : null}
				</p>
				<details className="mission-prompt">
					<summary>Prompt for your agent</summary>
					<CopyBlock text={defaultMissionPrompt({ id: m.id, repo: m.repo, url: m.url, mission: ms, slug, site: SITE })} label="Copy prompt" />
				</details>
			</header>
			<PageSide label="Contents of the mission" summary="On this page">
				<SideList title="On this page" links={[
					...(ms.reading?.length ? [{ href: `#${sectionId('reading')}`, label: 'Read first', icon: 'book' as const, n: ms.reading.length }] : []),
					...(open.length > 0 ? [{ href: `#${sectionId('handed-in')}`, label: 'Reports to check or answer', icon: 'pen' as const, n: open.length }] : []),
					...groups.map((g) => ({ href: `#${sectionId(g.id)}`, label: g.title, icon: GROUP_ICONS[g.id], n: g.count })),
					...(done.length > 0 ? [{ href: `#${sectionId('done')}`, label: 'Done', icon: 'check' as const, n: done.length }] : []),
					...(total > 0 ? [{ href: `#${sectionId('reports')}`, label: 'Reports', icon: 'check' as const, n: total }] : []),
				]} />
				<SideList title="Take part" links={[
					{ href: '/submit', label: 'Submit a report', icon: 'paper' },
				]} />
				<SideList title="Data" links={[{ href: `${path}.txt`, label: 'Plain text', icon: 'paper' }, { href: `${path}.json`, label: 'JSON', icon: 'paper' }]} />
			</PageSide>
			<div className="page-main">
				{first.length + toCheck.length > 0 && (
					<section id={sectionId('start')} className="record-section" aria-labelledby={sectionId('start-heading')}>
						<h2 id={sectionId('start-heading')}>Start here</h2>
						<p className="mission-task-summary">Copy a prompt and give it to your agent. It writes a report in a folder. Put that folder in a public repository and <a href="/submit">submit its address</a>. Others check the report, and the maintainer answers it.</p>
						<ol className="mission-task-list">
							{first.map((t) => (
								<li key={t.id} className="mission-task mission-task-head">
									<div className="mission-task-id">
										<a className="mission-task-title" href={`#${taskAnchor(t.id)}`}>{tex(t.title || t.id)}</a>
										<span className="mission-task-meta">{[t.kind, sizeText(t.size)].filter(Boolean).join(' · ')}</span>
									</div>
									{m.repo ? <div className="mission-task-actions">{copyTaskPrompt(t, m.repo, slug)}</div> : null}
								</li>
							))}
							{toCheck.map((r) => (
								<li key={`${r.id}#${r.task}`} className="mission-task mission-task-head">
									<div className="mission-task-id">
										<a className="mission-task-title" href={recordPath(r.id)}>Check a report: {tex(r.title)}</a>
										<span className="mission-task-meta">by {r.author}</span>
									</div>
									<div className="mission-task-actions">{copyCheckPrompt(r, ms.tasks?.find((t) => t.id === r.task))}</div>
								</li>
							))}
						</ol>
					</section>
				)}
				{ms.reading?.length ? (
					<section id={sectionId('reading')} className="record-section" aria-labelledby={sectionId('reading-heading')}>
						<h2 id={sectionId('reading-heading')}>Read first</h2>
						<ol className="mission-task-list">
							{ms.reading.map((r) => {
								const link = paperLinkOf(r.paper, indexed);
								return (
									<li key={r.paper} className="mission-task">
										<a className={link.external ? 'mission-task-title external' : 'mission-task-title'} href={link.href} rel={link.external ? 'external' : undefined}>{tex(r.title || r.paper)}</a>
										{r.covers ? <p className="mission-task-summary">{tex(r.covers)}</p> : null}
									</li>
								);
							})}
						</ol>
					</section>
				) : null}
				{open.length > 0 && (
					<section id={sectionId('handed-in')} className="record-section" aria-labelledby={sectionId('handed-in-heading')}>
						<h2 id={sectionId('handed-in-heading')}>Reports to check or answer</h2>
						<HandedInList reports={open} tasks={ms.tasks ?? []} />
					</section>
				)}
				{groups.map((g) => (
					<section key={g.id} id={sectionId(g.id)} className="record-section" aria-labelledby={sectionId(`${g.id}-heading`)}>
						<div className="author-section-heading">
							<h2 id={sectionId(`${g.id}-heading`)}>{g.title}</h2>
							{g.count > g.tasks.length ? <p className="count">{g.tasks.length} of {g.count}</p> : null}
						</div>
						<MissionTaskList missionId={m.id} tasks={g.tasks} allTasks={ms.tasks} indexed={indexed} repo={m.repo} slug={slug} claimsFor={(taskId) => m.task_claims[taskId] ?? []} />
					</section>
				))}
				{done.length > 0 && (
					<section id={sectionId('done')} className="record-section" aria-labelledby={sectionId('done-heading')}>
						<h2 id={sectionId('done-heading')}>Done</h2>
						<MissionTaskList missionId={m.id} tasks={done} allTasks={ms.tasks} indexed={indexed} claimsFor={(taskId) => m.task_claims[taskId] ?? []} />
					</section>
				)}
				{reports.length > 0 && (
					<section id={sectionId('reports')} className="record-section" aria-labelledby={sectionId('reports-heading')}>
						<div className="author-section-heading">
							<h2 id={sectionId('reports-heading')}>Reports</h2>
							<p className="count">
								{discrepancy > 0 ? <><a href={reportsHref({ library: m.id, outcome: 'discrepancy' })}>Discrepancies ({discrepancy})</a>{' · '}</> : null}
								<a href={reportsHref({ library: m.id })}>All {total}</a>
							</p>
						</div>
						<ReproductionList rows={reports} compact showMode renderTitle={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>} />
					</section>
				)}
				{topics.length > 0 && (
					<section id={sectionId('forum')} className="record-section" aria-labelledby={sectionId('forum-heading')}>
						<h2 id={sectionId('forum-heading')}>Forum</h2>
						<ul className="plain">{topics.map((t) => <li key={t.id}><a href={`/forum/${t.id}`}>{tex(t.title)}</a></li>)}</ul>
					</section>
				)}
			</div>
		</article>
	);
}
