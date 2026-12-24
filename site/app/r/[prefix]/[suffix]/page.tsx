// One record: metadata, votes, the files and checks the peer-to-peer network holds for it, comments and reviews,
// and external discussion.
import type { Metadata } from 'next';
import { notFound, permanentRedirect } from 'next/navigation';
import { cache, type ReactNode } from 'react';
import { comments, mentionedInRecordNotes } from '#lib/posts/comments.ts';
import { topicsNaming } from '#lib/posts/forum.ts';
import { extractMentionTargets, mentionSpans } from '#lib/posts/mentions.ts';
import { newInThread } from '#lib/accounts/queries.ts';
import { seqParam } from '#lib/feed-view.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { db } from '#lib/db.ts';
import { rebuildAuthorsLater } from '#lib/records/public.ts';
import { getRecordPage, emptyCitationHistory } from '#lib/records/detail.ts';
import { citationsWithHistory, libraryReproductionsOf, type CitationSort, type ExternalCitations } from '#lib/records/citations.ts';
import { aiCollaboratorsOf } from '#lib/records/collaborations.ts';
import { experimentalRealizationInfo, missionSlugs, missionTasksForRecord, reportedTasks, summarizeReproductions, type MissionData } from '#lib/records/missions.ts';
import type { ReportData } from '#lib/records/reports.ts';
import { me } from '#lib/accounts/session.ts';
import { abstractParagraph, date, identifierUrl, idPath, original, publishedWhen, reception, recordId, recordPath, SITE, source, tex, type IdParams, voteMark } from '#lib/view.ts';
import { publicNames } from '#lib/accounts/people.ts';
import { resolveAuthorProfiles } from '#lib/records/authors.ts';
import { buildReceptionMentionMap, discussionAuthorNames, linkReceptionPeople } from '#lib/records/reception-links.ts';
import { divisionOf, subjectLabel } from '#lib/records/taxonomy.ts';
import { votes } from '#lib/records/votes.ts';
import { artifacts } from '#lib/p2p/claims.ts';
import { MonthBars } from '#app/activity/month-bars.tsx';
import { recentMonths } from '#app/activity/months.ts';
import { Icon, isIcon, type IconName } from '#app/glyph.tsx';
import { Breadcrumbs } from '#app/breadcrumbs.tsx';
import { SharedFiles } from '#app/shared-files.tsx';
import { RecordAiModels } from '#app/ai-model-logos.tsx';
import { RecordAiCollaborations } from '#app/record-collaborations.tsx';
import { RecordRepositories } from '#app/record-repositories.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { CodeLanguageBadges } from '#app/code-language-badges.tsx';
import { RecordAuthors } from '#app/record-authors.tsx';
import { citingAnchor, isRepository, RecordCitationsSection, RecordProposals, sourceOf } from '#app/record-citations.tsx';
import { RecordTimeline } from '#app/record-timeline.tsx';
import { disputes, RecordComments, RecordMentionedIn, RecordResponses, responseAnchors, type DiscussionLink } from '#app/record-discussion.tsx';
import { RecordImplementedSection, RecordMissionSection, RecordReportSection, RecordReproductionsSection } from '#app/record-mission.tsx';
import { RecordProblem } from '#app/record-problem.tsx';
import { RecordMasterBanner, RecordWorkAside, RecordWorkEditions, RecordWorkTalks } from '#app/record-work.tsx';
import type { Item } from '#lib/api/schema.ts';
import { Vote } from '#app/vote.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { recordBreadcrumbsJsonLd, recordJsonLd, recordMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';

const record = cache(async (id: string) => getRecordPage(await db(), id, rebuildAuthorsLater));

export async function generateMetadata(ctx: IdParams): Promise<Metadata> {
	const id = await recordId(ctx);
	const page = await record(id);
	return page ? recordMetadata(page.record, page.record.id, page.work && !page.work.is_master ? { canonicalId: page.work.id } : undefined) : {};
}

export default async function Record(ctx: IdParams & { searchParams: Promise<{ notice?: string; new?: string; csort?: string }> }) {
	const id = await recordId(ctx);
	const page = await record(id);
	if (!page) notFound();
	const { record: r, byline, work } = page;
	if (r.id !== id) permanentRedirect(recordPath(r.id));
	const d = await db();
	const { notice, new: carried, csort: rawCsort } = await ctx.searchParams;
	const csort: CitationSort = rawCsort === 'newest' ? 'newest' : 'important';
	const external = (r.external_citations as ExternalCitations | undefined) ?? null;
	const [thread, voters, who, shared, asked, mentionedIn, citData, libRepros, paperTasks, collaborations, reported] = await Promise.all([
		r.comments === 0 ? [] : comments(d, id),
		page.has_votes ? votes(d, id) : [],
		me(),
		page.has_files ? artifacts(d, id) : [],
		r.mentions === 0 ? [] : topicsNaming(d, id),
		r.mentions === 0 ? [] : mentionedInRecordNotes(d, id),
		page.has_history ? citationsWithHistory(d, id, csort, external) : emptyCitationHistory(external),
		r.source === 'github' || r.source === 'app' || page.has_implementations ? libraryReproductionsOf(d, id) : Promise.resolve([]),
		page.has_tasks ? missionTasksForRecord(d, id) : [],
		aiCollaboratorsOf(d, id),
		reportedTasks(d, String(r.repo || r.url), r.task_report as ReportData | undefined),
	]);
	const { cites, externalCitations, reproductions } = citData;
	const implementedTargets = libRepros.filter((x) => Boolean(experimentalRealizationInfo(x)));
	const missionLibRepros = r.source === 'github' || r.source === 'app'
		? libRepros.filter((x) => !experimentalRealizationInfo(x))
		: [];
	const mission = r.mission as MissionData | undefined;
	const missionSlug = mission ? (await missionSlugs(d)).get(id) : undefined;
	const reproSummary = summarizeReproductions(reproductions);
	const stands = reception(r);
	const owner = who?.login ?? '';
	const mine = who ? voters.find((v) => v.voter === who.login) : undefined;
	// External posts and articles about the record (index.py discuss).
	const links = (Array.isArray(r.discussion) ? r.discussion : []) as DiscussionLink[];
	const voteNotes = voters.flatMap((v) => (v.note ? [v.note] : []));
	const voteNoteTargets = voteNotes.length ? (() => {
		const ids = new Set<string>();
		const urls = new Set<string>();
		for (const note of voteNotes) {
			const t = extractMentionTargets(note);
			for (const x of t.ids) ids.add(x);
			for (const x of t.urls) urls.add(x);
		}
		return { ids: [...ids], urls: [...urls] };
	})() : null;
	const [fresh, names, receptionProfiles, voteNoteRecords] = await Promise.all([
		// The posts that came after the reader last opened My feed (docs/my-feed.md).
		newInThread(d, who, { record: id }, seqParam(carried)),
		publicNames(d, [...voters.map((v) => v.voter), ...thread.map((c) => c.voter), ...mentionedIn.map((m) => m.voter), ...(stands?.reviewed_by ? [String(stands.reviewed_by)] : [])]),
		stands ? resolveAuthorProfiles(d, discussionAuthorNames(links)) : Promise.resolve(new Map()),
		voteNoteTargets && (voteNoteTargets.ids.length || voteNoteTargets.urls.length)
			? d.query<{ id: string; url: string | null }>(
				'SELECT id, url FROM open_index.records WHERE (id = ANY($1) OR url = ANY($2)) AND id <> $3',
				[voteNoteTargets.ids, voteNoteTargets.urls, id],
			).then((res) => res.rows)
			: Promise.resolve([]),
	]);
	const voteIds = new Set(voteNoteRecords.map((row) => row.id));
	const voteUrls = new Map(voteNoteRecords.filter((row) => row.url).map((row) => [row.url!, row.id]));
	const renderVoteNote = (note: string) => {
		const spans = mentionSpans(note);
		if (!spans.length) return note;
		const out: ReactNode[] = [];
		let at = 0;
		for (const span of spans) {
			const target = span.ids.find((x) => voteIds.has(x)) ?? span.urls.map((u) => voteUrls.get(u)).find(Boolean);
			if (!target) continue;
			if (span.start > at) out.push(note.slice(at, span.start));
			out.push(<a key={span.start} href={recordPath(target)}>{span.raw}</a>);
			at = span.end;
		}
		if (!out.length) return note;
		if (at < note.length) out.push(note.slice(at));
		return out;
	};
	const back = recordPath(id), slug = idPath(id);
	const reactions = Object.entries((r.reactions ?? {}) as Record<string, number>).filter(([k]) => k !== 'up' && k !== 'down');
	// Records whose discussion links this one, set at build time.
	const discusses = (Array.isArray(r.discusses) ? r.discusses : []) as { id: string; title: string }[];
	// What a Lean record formalizes (for a problem: the paper or question that poses it), and a record's Lean formalizations.
	const problem = r.problem as Item['problem'];
	const sameAs = (Array.isArray(r.same_as) ? r.same_as : []) as string[];
	const formalizedBy = (r.formalized_by ?? []) as NonNullable<Item['formalized_by']>;
	const formalizes = (r.formalizes ?? []) as NonNullable<Item['formalizes']>;
	const formalizations = (r.formalizations ?? []) as NonNullable<Item['formalizations']>;
	const repositories = (r.repositories ?? []) as NonNullable<Item['repositories']>;
	// Label for a reception link: its author, site, or host.
	const cite = (url: string) => {
		const l = links.find((x) => x.url === url);
		return l?.author || l?.site || url.replace(/^https?:\/\/(www\.)?/, '').split('/')[0];
	};
	const api = `/api/v1/records/${slug}`;
	// The original work at its upstream site.
	const from = original(r);
	const tag = source(r.source);
	const summary = problem?.statement || r.summary;
	const division = divisionOf(String(r.subject ?? ''));
	const stars = Number(r.stars ?? 0);
	// Recent citations, drawn beside the count.
	const months = recentMonths();
	const monthly: Record<string, number> = {};
	for (const [day, n] of Object.entries(citData.independentByDay)) monthly[day.slice(0, 7)] = (monthly[day.slice(0, 7)] ?? 0) + n;
	const anchors = responseAnchors(links);
	const receptionSegments = stands
		? linkReceptionPeople(stands.text, buildReceptionMentionMap(links, stands.links ?? [], receptionProfiles, anchors))
		: null;
	const questioned = links.filter(disputes);
	const priorityClaimed = links.filter((l) => l.stance === 'priority');
	// A response that is also a citing work shows once, as a response. A work can cite in several ways; it is one event.
	const answered = new Set(links.flatMap((l) => (l.record ? [l.record] : [])));
	const citing = [...new Map(citData.citedBy.filter((c) => c.eligible && !(c.citing_id && answered.has(c.citing_id))).map((c) => [c.citing_key, c])).values()];
	const citingEvents = (code: boolean) => citing.filter((c) => isRepository(sourceOf(c)) === code)
		.map((c) => ({ date: c.cited_at ? String(c.cited_at) : null, title: c.title || c.citing_key, anchor: citingAnchor(c) }));
	const silentVoters = voters.filter((v) => !v.note);
	const workTalks = work?.is_master ? work.members.filter((m) => m.relation === 'talk') : [];
	const contents = ([
		['#reproductions', 'check', 'Verification', reproductions.length],
		['#talks', 'video', 'Talks', workTalks.length],
		['#discussed', 'response', 'Responses', links.length],
		['#citations', 'cite', 'Cited by', citData.independentCitedBy || (citData.citedBy.length || externalCitations?.count || 0)],
		['#references', 'list', 'References', Math.max(citData.totalExtractedRefs, citData.totalCites)],
		['#comments', 'pen', 'Comments and reviews', thread.length],
		['#mentioned-in', 'pen', 'Mentioned in notes', mentionedIn.length],
	] as [string, IconName, string, number][]).filter(([, , , n]) => n > 0);
	return (
		<article className="record-page">
			<JsonLd data={recordJsonLd(r, id, byline, { thread, asked, cites, reproductions, externalCitations })} />
			<JsonLd data={recordBreadcrumbsJsonLd(r, id)} />
			<Breadcrumbs items={[{ label: tag.name, href: tag.href }, { label: id }]} />
			{notice && <p className="count">{notice}</p>}
			<div className="record-lead">
				<header className="record-head">
					<h1>{tex(r.title)}</h1>
					<RecordAuthors authors={Array.isArray(r.authors) ? r.authors : []} links={byline} record={r} />
					{r.published || r.journal_ref ? <p className="dateline">{r.published ? <time dateTime={String(r.published_at ?? r.published)}>{r.source === 'arxiv' ? 'Submitted' : 'Published'} {publishedWhen(r)}</time> : null}{r.published && r.journal_ref ? ', ' : ''}{r.journal_ref ? tex(r.journal_ref) : null}</p> : null}
				</header>
				<RecordMasterBanner work={work} currentId={id} />
				{summary ? (() => {
					const paragraphs = summary
						.replace(/```math[ \t]*\n([\s\S]*?)\n```/g, (_, m: string) => `\n\n$$${m.trim()}$$\n\n`)
						.replace(/^(?:abstract|summary)\s*[:.—–-]\s*/i, '')
						.split(/\n{2,}/)
						.map((p) => p.trim())
						.filter(Boolean);
					return (
						<div className="abstract">
							{!problem && <p className="abstract-label">Abstract</p>}
							{paragraphs.map((para, idx) => (
								<p key={idx}>{tex(abstractParagraph(para))}</p>
							))}
						</div>
					);
				})() : null}
				<p className="read-links">
					{from && <a className="btn-primary" href={from.href} rel="external" title={from.href}>Read at {from.host}<Icon name="out" /></a>}
					{r.pdf && r.pdf !== from?.href ? <a className="btn" href={String(r.pdf)}><Icon name="paper" />PDF</a> : null}
					{r.repo && r.repo !== from?.href ? <a className="btn" href={String(r.repo)}><Icon name="code" />Repository</a> : null}
				</p>
				<RecordWorkEditions work={work} currentId={id} repoUrl={typeof r.repo === 'string' ? r.repo : null} fromHref={from?.href ?? null} />
				{stands && (
					<section className="reception" aria-label="Reception summary">
						<h2>Reception</h2>
						<p>
							{(receptionSegments ?? [{ kind: 'text' as const, text: stands.text }]).map((seg, idx) =>
								seg.kind === 'link'
									? <a key={idx} className={seg.isProfile ? 'reception-person' : 'reception-mention'} href={seg.href} title={seg.title}>{seg.text}</a>
									: <span key={idx}>{tex(seg.text)}</span>,
							)}
						</p>
						<p className="meta">
							<span>{date(stands.written)}</span>
							{stands.reviewed_by
								? <span>reviewed by <PublicAuthor voter={stands.reviewed_by} who={names.get(stands.reviewed_by)} /></span>
								: <span>AI-generated summary</span>}
							{(stands.links ?? []).map((u) => <a key={u} href={u}>{cite(u)}</a>)}
						</p>
					</section>
				)}
			</div>

			<aside className="record-aside" aria-label="About this work">
				<dl>
					{/* A row whose badges are all absent is hidden in CSS. */}
					<div>
						<dt>{r.category === 'library' || r.category === 'dataset' ? 'Type and status' : 'Status'}</dt>
						<dd className="statuses"><RecordBadges
							record={r}
							repro={reproSummary}
							reproHref="#reproductions"
							challengedHref={links.length > 0 ? '#discussed' : undefined}
							hideModels
						/></dd>
					</div>
					{questioned.length > 0 && <div><dt>Questioned by</dt><dd className="names">{questioned.slice(0, 3).map((l) => <a key={l.url} href={`#${anchors.get(l)}`}>{l.author || l.site || 'a response'}</a>)}{questioned.length > 3 && <a href="#discussed">{questioned.length - 3} more</a>}</dd></div>}
					{priorityClaimed.length > 0 && <div><dt>Priority claimed by</dt><dd className="names">{priorityClaimed.slice(0, 3).map((l) => <a key={l.url} href={`#${anchors.get(l)}`}>{l.author || l.site || 'a response'}</a>)}{priorityClaimed.length > 3 && <a href="#discussed">{priorityClaimed.length - 3} more</a>}</dd></div>}
					{r.subject ? <div><dt>Subject</dt><dd><a href={`/?q=${encodeURIComponent(`cat:${String(r.subject)}`)}`}>{isIcon(division) && <Icon name={division} />}{subjectLabel(String(r.subject))}</a></dd></div> : null}
					{/* The source filters the index; it is not a link to the paper. */}
					<div><dt>Source</dt><dd><a href={tag.href} title={tag.title}>{tag.name}</a></dd></div>
					{r.doi ? <div><dt>DOI</dt><dd><a href={identifierUrl(String(r.doi))} rel="external">{String(r.doi)}</a></dd></div> : null}
					{((Array.isArray(r.languages) && r.languages.length > 0) || (Array.isArray(r.code_tools) && r.code_tools.length > 0)) && (
						<div>
							<dt>Languages &amp; tools</dt>
							<dd className="code-stack-list">
								<CodeLanguageBadges
									languages={Array.isArray(r.languages) ? (r.languages as string[]) : []}
									tools={Array.isArray(r.code_tools) ? (r.code_tools as string[]) : []}
									maxLanguages={6}
									maxTools={8}
								/>
							</dd>
						</div>
					)}
					<div><dt>Index ID</dt><dd>{id}</dd></div>
					<RecordWorkAside work={work} currentId={id} />
					{stars > 0 ? <div><dt>GitHub stars</dt><dd><a href={String(r.repo || r.url)} rel="external">{stars.toLocaleString('en')}</a></dd></div> : null}
				</dl>
				{contents.length > 0 && (
					<nav className="record-contents" aria-label="On this page">
						<p>On this page</p>
						<ul>
							{contents.map(([href, icon, label, n]) => <li key={href}><a href={href}><Icon name={icon} />{label}</a>{href === '#citations' && <MonthBars months={months} counts={monthly} label="Independent citations" />}{n ? <span>{n.toLocaleString('en')}</span> : null}</li>)}
						</ul>
					</nav>
				)}
				<Vote id={id} reactions={r.reactions} mine={mine?.value} back={back} />
				{reactions.length > 0 && <p className="meta">{reactions.map(([k, n]) => <span key={k}>{k} {n}</span>)}</p>}
			</aside>

			<div className="record-body">
				<RecordTimeline
					responses={links.map((l) => ({ date: l.date, stance: l.stance, title: l.title, who: l.author || l.site, anchor: anchors.get(l)! }))}
					papers={citingEvents(false)}
					code={citingEvents(true)}
					published={r.published ? String(r.published) : null}
					until={new Date().toISOString().slice(0, 10)}
					note={citData.totalCitedBy > citData.citedBy.length ? `Shows ${citData.citedBy.length} of ${citData.totalCitedBy.toLocaleString('en')} citing works.` : undefined}
				/>
				<RecordProblem
					recordSource={String(r.source)}
					problem={problem}
					sameAs={sameAs}
					formalizes={formalizes}
					formalizedBy={formalizedBy}
					formalizations={formalizations}
					reproductionUrls={reproductions.map((x) => x.artifact_url).filter(Boolean)}
				/>
				{discusses.length > 0 && (
					<p className="meta">
						<span>Discusses</span>
						{discusses.map((d) => <a key={d.id} href={recordPath(d.id)}>{tex(d.title)}</a>)}
					</p>
				)}
				{asked.length > 0 && (
					<p className="meta">
						<span>Asked about in the forum</span>
						{asked.map((t) => <a key={t.id} href={`/forum/${t.id}`}>{tex(t.title)} ({t.open ? 'open' : 'answered'})</a>)}
					</p>
				)}
				<RecordReportSection reports={reported} />
				<RecordMissionSection id={id} slug={missionSlug} record={r} libRepros={missionLibRepros} />
				<RecordImplementedSection implementations={implementedTargets} />
				<RecordReproductionsSection reproductions={reproductions} tasks={paperTasks} />
				<RecordWorkTalks work={work} />
				{/* In order of what a reader needs: outside responses, then works that build on it, then the thread here. */}
				<RecordResponses links={links} />

				<RecordCitationsSection id={id} back={back} citData={citData} sort={csort} quoted={new Set(links.flatMap((l) => (l.record && l.text ? [l.record] : [])))} />
				<RecordComments id={id} back={back} owner={owner} thread={thread} fresh={fresh} names={names}>
					{voters.some((v) => v.note) && (
						<ul className="voters">
							{voters.filter((v) => v.note).map((v) => (
								<li key={v.voter}>
									<p className="meta">
										<span><PublicAuthor voter={v.voter} agent={v.agent} who={names.get(v.voter)} /></span>
										<span>{v.value === 1 ? 'voted up' : v.value === -1 ? 'voted down' : 'reacted'}{v.emoji ? ` ${v.emoji}` : ''}, {date(v.at)}</span>
									</p>
									<p>{renderVoteNote(v.note!)}</p>
								</li>
							))}
						</ul>
					)}
				</RecordComments>
				<RecordMentionedIn items={mentionedIn} names={names} />
				<RecordAiModels record={r} />
				<RecordAiCollaborations events={collaborations} />
				<RecordRepositories repositories={repositories} />
				<SharedFiles artifacts={shared} />

				<section className="record-section record-tools" aria-label="Contribute and use the API">
					<h2><Icon name="cs" />Contribute and use the API</h2>
					<RecordProposals id={id} back={back} proposals={citData.proposals} />
					{silentVoters.length > 0 && (
						<details className="panel">
							<summary>Votes ({silentVoters.length})</summary>
							<ul className="plain">
								{silentVoters.map((v) => (
									<li key={v.voter}>{voteMark(v.value)}{v.emoji ? ` ${v.emoji}` : ''} <PublicAuthor voter={v.voter} agent={v.agent} who={names.get(v.voter)} />, {date(v.at)}</li>
								))}
							</ul>
						</details>
					)}
					<details className="panel">
						<summary>CLI and API</summary>
						<p className="count">Reading needs no account: <a href={api}>JSON</a> or <a href={`${back}.txt`} rel="alternate" type="text/plain">text</a>. To vote or post, set up a client on <a href="/connect">Connect</a>. All endpoints are in <a href="/llms.txt">/llms.txt</a>.</p>
						<pre>{`delphi get ${id}
delphi vote ${id} --value 1
delphi post ${id} --review < review.md
curl ${SITE}/api/v1/get/${slug}`}</pre>
					</details>
				</section>
			</div>
		</article>
	);
}
