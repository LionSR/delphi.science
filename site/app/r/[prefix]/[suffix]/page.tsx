// One record: metadata, votes, the files and checks the peer-to-peer network holds for it, comments and reviews,
// and external discussion.
import type { Metadata } from 'next';
import { notFound, permanentRedirect } from 'next/navigation';
import { cache } from 'react';
import { comments } from '#lib/posts/comments.ts';
import { topicsNaming } from '#lib/posts/forum.ts';
import { spacesOn } from '#lib/posts/spaces.ts';
import { newInThread } from '#lib/accounts/queries.ts';
import { seqParam } from '#lib/feed-view.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { db } from '#lib/db.ts';
import { get } from '#lib/records/query.ts';
import { citationsOf, libraryReproductionsOf, type CitationSort, type ExternalCitations } from '#lib/records/citations.ts';
import { forumClaimsByRecordIds, missionTasksForRecord, shortLibraryLabel, type MissionData } from '#lib/records/missions.ts';
import { recordAuthorLinks } from '#lib/records/authors.ts';
import { me } from '#lib/accounts/session.ts';
import { date, identifierUrl, idPath, original, reception, recordId, recordPath, SITE, source, tally, tex, type IdParams, voteMark } from '#lib/view.ts';
import { publicNames } from '#lib/accounts/people.ts';
import { votes } from '#lib/records/votes.ts';
import { artifacts } from '#lib/p2p/claims.ts';
import { SharedFiles } from '#app/shared-files.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import { RecordAuthors } from '#app/record-authors.tsx';
import { RecordMetrics } from '#app/record-metrics.tsx';
import { CitesAiInline, RecordCitationsSection } from '#app/record-citations.tsx';
import { RecordDiscussion, type DiscussionLink } from '#app/record-discussion.tsx';
import { RecordMissionSection, RecordReproductionCallout, RecordReproductionsSection } from '#app/record-mission.tsx';
import { RecordProblem } from '#app/record-problem.tsx';
import type { Item } from '#lib/api/schema.ts';
import { Vote } from '#app/vote.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { recordBreadcrumbsJsonLd, recordJsonLd, recordMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';

const record = cache(async (id: string) => (await get(await db(), id)) as Item | null);

export async function generateMetadata(ctx: IdParams): Promise<Metadata> {
	const id = await recordId(ctx);
	const r = await record(id);
	return r ? recordMetadata(r, String(r.id)) : {};
}

export default async function Record(ctx: IdParams & { searchParams: Promise<{ notice?: string; new?: string; csort?: string }> }) {
	const id = await recordId(ctx);
	const r = await record(id);
	if (!r) notFound();
	if (r.id !== id) permanentRedirect(recordPath(r.id));
	const d = await db();
	const { notice, new: carried, csort: rawCsort } = await ctx.searchParams;
	const csort: CitationSort = rawCsort === 'newest' ? 'newest' : 'important';
	const [thread, voters, who, shared, asked, citData, libRepros, bylines, paperTasks] = await Promise.all([
		comments(d, id), votes(d, id), me(), artifacts(d, id), topicsNaming(d, id),
		citationsOf(d, id, csort, (r.external_citations as ExternalCitations | null | undefined) ?? null),
		r.source === 'github' || r.source === 'app' ? libraryReproductionsOf(d, id) : Promise.resolve([]),
		recordAuthorLinks(d, [id]),
		missionTasksForRecord(d, id),
	]);
	const { cites, totalCitedBy, externalCitations, reproductions } = citData;
	const mission = r.mission as MissionData | undefined;
	// The reader's own spaces that name this record, plus forum threads (with opening bodies) naming this mission for task claim matching.
	const [spaces, missionClaimsMap] = await Promise.all([
		who ? spacesOn(d, who.login, id) : Promise.resolve([]),
		mission?.tasks?.length ? forumClaimsByRecordIds(d, [id]) : Promise.resolve(new Map()),
	]);
	const missionTopics = missionClaimsMap.get(id) ?? [];
	const reproLibs: Array<{ id: string; label: string; outcomes: typeof reproductions[number]['outcome'][] }> = [];
	const reproLibById = new Map<string, { id: string; label: string; outcomes: typeof reproductions[number]['outcome'][] }>();
	for (const x of reproductions) {
		const lid = x.library_id || x.source_record_id;
		if (!lid) continue;
		let entry = reproLibById.get(lid);
		if (!entry) {
			entry = { id: lid, label: shortLibraryLabel(x.library_title || x.source_title, lid), outcomes: [] };
			reproLibById.set(lid, entry);
			reproLibs.push(entry);
		}
		if (!entry.outcomes.includes(x.outcome)) entry.outcomes.push(x.outcome);
	}
	const reproSummary = reproductions.length ? {
		total: reproductions.length,
		reproduced: reproductions.filter((x) => x.outcome === 'reproduced').length,
		partial: reproductions.filter((x) => x.outcome === 'partial').length,
		discrepancy: reproductions.filter((x) => x.outcome === 'discrepancy').length,
		failed: reproductions.filter((x) => x.outcome === 'failed').length,
		verified: reproductions.filter((x) => x.verified).length,
		...(reproLibs.length ? { libraries: reproLibs } : {}),
	} : undefined;
	// A new space's form, filled in to say what it works on: the record's id in its description is the only tie between them.
	const workOn = `/ws?${new URLSearchParams({ title: String(r.title), about: `Working on [${id}](${recordPath(id)}).` })}#open`;
	const stands = reception(r);
	const owner = who?.login ?? '';
	const mine = who ? voters.find((v) => v.voter === who.login) : undefined;
	const [fresh, names] = await Promise.all([
		// The posts that came after the reader last opened My feed (docs/my-feed.md).
		newInThread(d, who, { record: id }, seqParam(carried)),
		publicNames(d, [...voters.map((v) => v.voter), ...thread.map((c) => c.voter), ...(stands?.reviewed_by ? [String(stands.reviewed_by)] : [])]),
	]);
	const back = recordPath(id), slug = idPath(id);
	const reactions = Object.entries((r.reactions ?? {}) as Record<string, number>);
	// External posts and articles about the record (index.py discuss).
	const links = (Array.isArray(r.discussion) ? r.discussion : []) as DiscussionLink[];
	// Records whose discussion links this one, set at build time.
	const discusses = (Array.isArray(r.discusses) ? r.discusses : []) as { id: string; title: string }[];
	// What a Lean record formalizes (for a problem: the paper or question that poses it), and a record's Lean formalizations.
	const problem = r.problem as Item['problem'];
	const sameAs = (Array.isArray(r.same_as) ? r.same_as : []) as string[];
	const formalizedBy = (r.formalized_by ?? []) as NonNullable<Item['formalized_by']>;
	const formalizes = (r.formalizes ?? []) as NonNullable<Item['formalizes']>;
	const formalizations = (r.formalizations ?? []) as NonNullable<Item['formalizations']>;
	// Label for a reception link: its author, site, or host.
	const cite = (url: string) => {
		const l = links.find((x) => x.url === url);
		return l?.author || l?.site || url.replace(/^https?:\/\/(www\.)?/, '').split('/')[0];
	};
	const api = `/api/v1/records/${slug}`;
	// The original work at its upstream site.
	const from = original(r);
	const tag = source(r.source);
	return (
		<article>
			<JsonLd data={recordJsonLd(r, id, bylines.get(id), { thread, asked, cites, reproductions, externalCitations })} />
			<JsonLd data={recordBreadcrumbsJsonLd(r, id)} />
			<nav className="breadcrumbs" aria-label="Breadcrumb">
				<a href="/">Home</a>
				<span aria-hidden="true">/</span>
				<a href={tag.href}>{tag.name}</a>
				<span aria-hidden="true">/</span>
				<span aria-current="page">{id}</span>
			</nav>
			{notice && <p className="count">{notice}</p>}
			<header className="record-head">
				<h1>{tex(r.title)}</h1>
				{from && <p className="origin">Source: <a className="external" href={from.href} rel="external" title={from.href}>{from.label}</a></p>}
				{Array.isArray(r.authors) && <RecordAuthors authors={r.authors} links={bylines.get(id)} />}
				<p className="meta">
					{/* The source tag filters the index; it is not a link to the paper. */}
					<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
					<code>{id}</code>
					{r.published ? <time dateTime={String(r.published)}>{date(r.published)}</time> : null}
					{r.subject ? <code>{String(r.subject)}</code> : null}
					<RecordBadges record={r} repro={reproSummary} reproHref="#reproductions" />
					<span>{tally(Number(r.citations ?? 0) > 0 ? { ...r, citations: 0 } : r)}</span>
					{reactions.filter(([k]) => k !== 'up' && k !== 'down').map(([k, n]) => <span key={k}>{k} {n}</span>)}
				</p>
			</header>
			{stands && (
				<section className="reception" aria-label="Reception summary">
					<p className="reception-kicker">Reception summary</p>
					<p>{stands.text}</p>
					<p className="meta">
						<span>{date(stands.written)}</span>
						{stands.reviewed_by ? <span>reviewed by <PublicAuthor voter={stands.reviewed_by} who={names.get(stands.reviewed_by)} /></span> : null}
						{(stands.links ?? []).map((u) => <a key={u} href={u}>{cite(u)}</a>)}
					</p>
				</section>
			)}
			<RecordReproductionCallout reproductions={reproductions} openTasks={paperTasks} />
			<div className="record-actions">
				<RecordMetrics
					stars={Number(r.stars ?? 0)}
					starsHref={String(r.repo || r.url)}
					starsExternal
					showStarUnit
					citations={Number(r.citations ?? 0)}
					citationsHref="#citations"
					showZeroCitations={totalCitedBy > 0}
					externalCitations={externalCitations}
				/>
				<Vote id={id} reactions={r.reactions} mine={mine?.value} back={back} />
			</div>
			{voters.length > 0 && (
				<ul className="voters">
					{voters.map((v) => (
						<li key={v.voter}>
							<span className="meta">
								<span>{voteMark(v.value)}{v.emoji ? ` ${v.emoji}` : ''}</span>
								<span><PublicAuthor voter={v.voter} agent={v.agent} who={names.get(v.voter)} /></span>
								<span>{date(v.at)}</span>
							</span>
							{v.note ? <p>{v.note}</p> : null}
						</li>
					))}
				</ul>
			)}
			{(problem?.statement || r.summary) ? <p className="abstract">{tex(problem?.statement || r.summary)}</p> : null}
			{(r.pdf || r.repo || r.doi) ? (
				<p className="meta publication-meta">
					{r.pdf ? <a href={String(r.pdf)}>PDF</a> : null}
					{r.repo ? <a href={String(r.repo)}>Repository</a> : null}
					{r.doi ? <a className="external" href={identifierUrl(String(r.doi))} rel="external">DOI: {String(r.doi)}</a> : null}
				</p>
			) : null}
			{r.journal_ref ? (
				<p className="meta publication-meta">
					<span>Journal reference</span>
					<span>{tex(r.journal_ref)}</span>
				</p>
			) : null}

			<RecordProblem recordSource={String(r.source)} problem={problem} sameAs={sameAs} formalizes={formalizes} formalizedBy={formalizedBy} formalizations={formalizations} />

			<CitesAiInline recordSource={String(r.source)} cites={cites} />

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
			{spaces.length > 0 && (
				<p className="count">Your linked private {spaces.length === 1 ? 'space' : 'spaces'}:{' '}
					{spaces.map((s, i) => <span key={s.id}>{i > 0 && ', '}<a href={`/ws/${s.id}`}>{s.title}</a></span>)}
					{' '}(only visible to space members).</p>
			)}
			{r.problem ? <p className="count">To work on this problem privately first, <a href={workOn}>open a private space</a>.</p> : null}

			<RecordMissionSection id={id} record={r} libRepros={libRepros} missionTopics={missionTopics} />
			<RecordReproductionsSection reproductions={reproductions} openTasks={paperTasks} />
			<RecordCitationsSection id={id} back={back} citData={citData} sort={csort} />

			<SharedFiles artifacts={shared} />

			<RecordDiscussion id={id} back={back} owner={owner} thread={thread} fresh={fresh} names={names} links={links} />

			<details className="panel">
				<summary>CLI and API for this record</summary>
				<p className="count">Public reads need no sign-in (<a href={api}>JSON</a> · <a href={`${back}.txt`} rel="alternate" type="text/plain">Text</a>). For write setup or full HTTP endpoints, see <a href="/connect">Connect</a> and <a href="/llms.txt">/llms.txt</a>.</p>
				<pre>{`delphi get ${id}
delphi vote ${id} --value 1
delphi post ${id} --review < review.md
curl ${SITE}/api/v1/get/${slug}`}</pre>
			</details>
		</article>
	);
}
