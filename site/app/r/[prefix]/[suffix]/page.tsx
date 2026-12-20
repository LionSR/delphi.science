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
import { citationsOf, libraryReproductionsOf, type CitationSort } from '#lib/records/citations.ts';
import { forumClaimsByRecordIds, type MissionData } from '#lib/records/missions.ts';
import { CitesAiInline, RecordCitationsSection, RecordMissionSection, RecordReproductionsSection } from '#app/record-citations.tsx';
import { RecordDiscussion, type DiscussionLink } from '#app/record-discussion.tsx';
import { me } from '#lib/accounts/session.ts';
import { date, identifierUrl, idPath, original, reception, recordId, recordPath, SITE, source, tally, tex, type IdParams, voteMark } from '#lib/view.ts';
import { publicNames } from '#lib/accounts/people.ts';
import { votes } from '#lib/records/votes.ts';
import { artifacts } from '#lib/p2p/claims.ts';
import { SharedFiles } from '#app/shared-files.tsx';
import { RecordBadges } from '#app/record-badges.tsx';
import type { Item } from '#lib/api/schema.ts';
import { Vote } from '#app/vote.tsx';

export const dynamic = 'force-dynamic';

const record = cache(async (id: string) => get(await db(), id));
const apiPath = (id: string) => `/api/v1/records/${idPath(id)}`;

// Highwire citation_* tags (read by Google Scholar, Zotero and most agents) and schema.org JSON-LD.
export async function generateMetadata(ctx: IdParams): Promise<Metadata> {
	const id = await recordId(ctx);
	const r = await record(id);
	if (!r) return {};
	const path = recordPath(id);
	const authors = Array.isArray(r.authors) ? r.authors.map(String) : [];
	const cite: Record<string, string | string[]> = { citation_title: String(r.title), citation_author: authors,
		citation_abstract_html_url: `${SITE}${path}` };
	if (r.published) cite.citation_publication_date = String(r.published).replaceAll('-', '/');
	if (r.pdf) cite.citation_pdf_url = String(r.pdf);
	if (r.doi) cite.citation_doi = String(r.doi);
	return {
		// A reviewed reception summary describes a discussed record better than its abstract.
		title: String(r.title), description: reception(r)?.text ?? (String(r.summary ?? '').slice(0, 300) || undefined),
		// The same page as text, as JSON, and its thread as a feed.
		alternates: { canonical: path, types: { 'application/json': apiPath(id), 'text/plain': `${path}.txt`,
			'application/atom+xml': `/log.atom?path=${encodeURIComponent(id)}` } },
		other: cite,
	};
}

export default async function Record(ctx: IdParams & { searchParams: Promise<{ notice?: string; new?: string; csort?: string }> }) {
	const id = await recordId(ctx);
	const r = await record(id);
	if (!r) notFound();
	if (r.id !== id) permanentRedirect(recordPath(r.id));
	const d = await db();
	const { notice, new: carried, csort: rawCsort } = await ctx.searchParams;
	const csort: CitationSort = rawCsort === 'newest' ? 'newest' : 'important';
	const [thread, voters, who, shared, asked, citData, libRepros] = await Promise.all([
		comments(d, id), votes(d, id), me(), artifacts(d, id), topicsNaming(d, id), citationsOf(d, id, csort),
		r.source === 'github' || r.source === 'app' ? libraryReproductionsOf(d, id) : Promise.resolve([]),
	]);
	const { cites, totalCitedBy, externalCitations, reproductions } = citData;
	const mission = r.mission as MissionData | undefined;
	// The reader's own spaces that name this record, plus forum threads (with opening bodies) naming this mission for task claim matching.
	const [spaces, missionClaimsMap] = await Promise.all([
		who ? spacesOn(d, who.login, id) : Promise.resolve([]),
		mission?.tasks?.length ? forumClaimsByRecordIds(d, [id]) : Promise.resolve(new Map()),
	]);
	const missionTopics = missionClaimsMap.get(id) ?? [];
	const reproSummary = reproductions.length ? {
		total: reproductions.length,
		reproduced: reproductions.filter((x) => x.outcome === 'reproduced').length,
		partial: reproductions.filter((x) => x.outcome === 'partial').length,
		discrepancy: reproductions.filter((x) => x.outcome === 'discrepancy').length,
		failed: reproductions.filter((x) => x.outcome === 'failed').length,
		verified: reproductions.filter((x) => x.verified).length,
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
	const formalizes = (r.formalizes ?? []) as NonNullable<Item['formalizes']>, formalizations = (r.formalizations ?? []) as NonNullable<Item['formalizations']>;
	// Label for a reception link: its author, site, or host.
	const cite = (url: string) => {
		const l = links.find((x) => x.url === url);
		return l?.author || l?.site || url.replace(/^https?:\/\/(www\.)?/, '').split('/')[0];
	};
	const api = `/api/v1/records/${slug}`;
	// The original work at its upstream site.
	const from = original(r);
	const tag = source(r.source);
	const ld = {
		'@context': 'https://schema.org', '@type': 'ScholarlyArticle', identifier: id, name: r.title, url: `${SITE}${back}`,
		sameAs: r.url, datePublished: r.published, abstract: r.summary, about: r.subject, keywords: r.tags,
		author: Array.isArray(r.authors) ? r.authors.map((name) => ({ '@type': 'Person', name })) : undefined,
	};
	return (
		<article>
			<script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(ld).replaceAll('<', '\\u003c') }} />
			{notice && <p className="count">{notice}</p>}
			<header className="record-head">
				<h1>{tex(r.title)}</h1>
				{from && <p className="origin">Source: <a className="external" href={from.href} rel="external" title={from.href}>{from.label}</a></p>}
				{Array.isArray(r.authors) && <p className="authors">{r.authors.join(', ')}</p>}
				<p className="meta">
					{/* The source tag filters the index; it is not a link to the paper. */}
					<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
					<code>{id}</code>
					<span>{date(r.published)}</span>
					{r.subject ? <code>{String(r.subject)}</code> : null}
					<RecordBadges record={r} repro={reproSummary} />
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
			<div className="record-actions">
				{Number(r.stars ?? 0) > 0 && (
					<a className="star-metric" href={String(r.repo || r.url)} rel="external"
						aria-label={`${Number(r.stars).toLocaleString('en')} GitHub ${Number(r.stars) === 1 ? 'star' : 'stars'}`}
						title={`${Number(r.stars).toLocaleString('en')} GitHub ${Number(r.stars) === 1 ? 'star' : 'stars'}`}>
						★ <strong>{Number(r.stars).toLocaleString('en')}</strong> {Number(r.stars) === 1 ? 'star' : 'stars'}
					</a>
				)}
				{(Number(r.citations ?? 0) > 0 || totalCitedBy > 0) && (
					<a className="cite-metric" href="#citations"
						aria-label={`Cited by ${Number(r.citations ?? 0)} independent ${Number(r.citations ?? 0) === 1 ? 'work' : 'works'}`}
						title={`Cited by ${Number(r.citations ?? 0)} independent ${Number(r.citations ?? 0) === 1 ? 'work' : 'works'}`}>
						Cited by <strong>{Number(r.citations ?? 0).toLocaleString('en')}</strong>
					</a>
				)}
				{externalCitations && externalCitations.count > 0 && (
					<a className="cite-metric" href={externalCitations.url} rel="external"
						title={`External scholarly citations indexed by ${externalCitations.source}`}>
						OpenAlex <strong>{externalCitations.count.toLocaleString('en')}</strong>
					</a>
				)}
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
			{r.summary ? <p className="abstract">{tex(r.summary)}</p> : null}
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

			{problem?.posed_by?.length || problem?.source ? (
				<p className="meta">
					{problem.posed_by?.length ? <span>Posed by {problem.posed_by.join(', ')}{problem.posed ? `, ${problem.posed}` : ''}</span> : null}
					{problem.source ? <a href={problem.source} rel="external">{problem.collection === 'iqoqi-oqp' ? 'Original statement (IQOQI Vienna)' : 'Original statement'}</a> : null}
				</p>
			) : null}
			{sameAs.length > 0 && (
				<p className="meta">
					<span>Also indexed as</span>
					{sameAs.map((other) => {
						const palId = other.startsWith('palomar/') ? other.slice(8) : '';
						return palId ? (
							<a key={other} className="external" href={`https://palomar-registry.org/entry.html?id=${encodeURIComponent(palId)}`} rel="external">
								{palId} (Palomar)
							</a>
						) : <code key={other}>{other}</code>;
					})}
				</p>
			)}
			{formalizes.length > 0 && (
				<p className="meta">
					<span>{r.problem ? 'Posed in' : 'Formalizes'}</span>
					{formalizes.map((f) => <a key={f.identifier} href={f.record ? recordPath(f.record) : identifierUrl(f.identifier)}>{tex(f.title || f.identifier)}</a>)}
				</p>
			)}
			{formalizedBy.length > 0 && (formalizedBy.length > 8 ? (
				<details className="panel">
					<summary>
						{r.source === 'github' ? `Palomar entries in this repository (${formalizedBy.length})` : `Stated in Lean (${formalizedBy.length})`}
					</summary>
					<ul className="voters">
						{formalizedBy.map((b) => (
							<li key={b.id}><a href={recordPath(b.id ?? '')}>{tex(b.title ?? b.id ?? '')}</a></li>
						))}
					</ul>
				</details>
			) : (
				<p className="meta">
					<span>{r.source === 'github' ? 'Palomar entries in this repository' : 'Stated in Lean'}</span>
					{formalizedBy.map((b) => <a key={b.id} href={recordPath(b.id ?? '')}>{tex(b.title ?? b.id ?? '')}</a>)}
				</p>
			))}
			{formalizations.length > 0 && (
				<p className="meta">
					<span>{r.problem ? 'Formal proofs of its statements' : 'Lean formalizations'}</span>
					{formalizations.map((u) => <a key={u} href={u}>{u.replace(/^https?:\/\/(www\.)?/, '').split('/').slice(0, 3).join('/')}</a>)}
				</p>
			)}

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
			<RecordReproductionsSection reproductions={reproductions} />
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
