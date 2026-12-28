// Comments/reviews thread and external discussion embeds on a record page.
import Script from 'next/script';
import type { ReactNode } from 'react';
import { CopyBlock } from '#app/copy-block.tsx';
import { FoldList } from '#app/fold-list.tsx';
import { Icon } from '#app/glyph.tsx';
import { OwnerEdit } from '#app/owner-edit.tsx';
import { PostForm } from '#app/post-form.tsx';
import { PostText } from '#app/post-text.tsx';
import { claims, Stance } from '#app/stance.tsx';
import { YouTubeEmbed } from '#app/youtube-embed.tsx';
import type { PublicName } from '#lib/accounts/people.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { reviewMessage } from '#lib/connect-agent.ts';
import { NewInThread, NewMark } from '#lib/feed-view.ts';
import type { Post, RecordBacklink } from '#lib/posts/comments.ts';
import { readReview, type ReviewReport } from '#lib/posts/review.ts';
import { formatCompactCount, inferResponseType, responseTypeInfo, youtubeStartSeconds, youtubeVideoId, youtubeWatchUrl } from '#lib/records/responses.ts';
import { date, excerpt, recordPath, STANCES, tex, truncate } from '#lib/view.ts';

export type DiscussionLink = {
	kind: string;
	type?: string;
	url: string;
	author?: string;
	handle?: string;
	site?: string;
	title?: string;
	text?: string;
	date?: string;
	record?: string;
	stance?: string;
	duration?: number;
	views?: number;
	likes?: number;
	series?: string;
};

const DISPUTES = new Set(['refutes', 'questions']);
/** Whether a response disputes the work: what a reader should know before relying on it. */
export const disputes = (l: DiscussionLink) => DISPUTES.has(l.stance ?? '');
/** Disputes first, then priority claims, then other technical claims, then the rest; each in the stored order, which is by date. */
const bySubstance = (links: DiscussionLink[]) => {
	const rank = (l: DiscussionLink) => (disputes(l) ? 0 : l.stance === 'priority' ? 1 : claims(l.stance) ? 2 : 3);
	return [...links].sort((a, b) => rank(a) - rank(b));
};
/** The page anchor of each response, by its place in the record. */
export const responseAnchors = (links: DiscussionLink[]) => new Map(links.map((l, i) => [l, `response-${i + 1}`]));

/** How many responses make each kind of claim. */
function StanceCounts({ links }: { links: DiscussionLink[] }) {
	const counts = Object.keys(STANCES).filter(claims).map((s) => [s, links.filter((l) => l.stance === s).length] as const).filter(([, n]) => n > 0);
	return counts.length > 0 ? <p className="meta stance-counts">{counts.map(([s, n]) => <Stance key={s} stance={s} n={n} />)}</p> : null;
}

/** What others wrote about the work elsewhere. */
export function RecordResponses({ links }: { links: DiscussionLink[] }) {
	if (!links.length) return null;
	const nonX = links.filter((l) => l.kind !== 'x');
	const videos = bySubstance(nonX.filter((l) => Boolean(youtubeVideoId(l.url))));
	const articles = bySubstance(nonX.filter((l) => !youtubeVideoId(l.url)));
	const posts = bySubstance(links.filter((l) => l.kind === 'x'));
	const anchor = responseAnchors(links);
	return (
		<section id="discussed" className="record-section">
			<h2><Icon name="response" />Responses</h2>
			<StanceCounts links={links} />
			{articles.length > 0 && (
				<FoldList
					className="works"
					first={8}
					more={(n) => `Show ${n} more responses`}
					items={articles.map((l) => {
						const rtype = inferResponseType(l);
						const typeLabel = rtype === 'talk' || rtype === 'workshop' ? responseTypeInfo(rtype)?.label : undefined;
						return (
						<li key={l.url} id={anchor.get(l)} className="work-row">
							<div>
							<a className="work-title" href={l.record ? recordPath(l.record) : l.url} rel={l.record ? undefined : 'external'}>{tex(l.title || l.url)}</a>
							<p className="meta">
								{typeLabel ? <span className="pill">{typeLabel}</span> : null}
								<Stance stance={l.stance} />
								{l.author ? <span>{l.author}</span> : null}
							</p>
							{l.text ? <p className="excerpt">{tex(excerpt(l.text))}</p> : null}
							</div>
							<p className="work-facts">
								{l.site ? <a href={l.url} rel="external">{l.site}</a> : null}
								{l.date ? <time dateTime={l.date}>{date(l.date)}</time> : null}
							</p>
						</li>
						);
					})}
				/>
			)}
			{videos.length > 0 && (
				<>
					{(articles.length > 0 || posts.length > 0) && <h3>Talks and videos</h3>}
					<FoldList
						className="youtube-grid"
						first={4}
						more={(n) => `Show ${n} more ${n === 1 ? 'talk' : 'talks'}`}
						items={videos.map((l) => {
							const vid = youtubeVideoId(l.url)!;
							const start = youtubeStartSeconds(l.url);
							const watchUrl = youtubeWatchUrl(vid, start);
							const title = l.title || watchUrl;
							const viewsLabel = formatCompactCount(l.views);
							const likesLabel = formatCompactCount(l.likes);
							return (
								<li key={l.url} id={anchor.get(l)} className="youtube-card">
									<YouTubeEmbed videoId={vid} title={title} start={start} duration={l.duration} />
									<div className="youtube-meta">
										<a className="work-title" href={watchUrl} rel="external">{tex(title)}</a>
										<p className="meta">
											<Stance stance={l.stance} />
											{l.author ? <span>{l.author}</span> : null}
											{l.site && l.site !== 'YouTube' ? <span>{l.site}</span> : null}
											{l.date ? <time dateTime={l.date}>{date(l.date)}</time> : null}
											{viewsLabel ? <span>{viewsLabel} views</span> : null}
											{likesLabel ? <span>{likesLabel} likes</span> : null}
										</p>
										{l.text ? <p className="excerpt">{tex(excerpt(l.text))}</p> : null}
									</div>
								</li>
							);
						})}
					/>
				</>
			)}
			{posts.length > 0 && (
				<>
					{(articles.length > 0 || videos.length > 0) && <h3>Posts on X</h3>}
					{posts.map((l) => (
						<div key={l.url} id={anchor.get(l)}>
							{claims(l.stance) ? <p className="meta"><Stance stance={l.stance} /></p> : null}
							{/* widgets.js turns this into an embedded post; without it only author and date show. */}
							<blockquote className="twitter-tweet" data-dnt="true">
								{l.author} (@{l.handle}), <a href={l.url}>{date(l.date) || 'Post on X'}</a>
							</blockquote>
						</div>
					))}
					<Script src="https://platform.twitter.com/widgets.js" strategy="lazyOnload" />
				</>
			)}
		</section>
	);
}

const VERDICT_PILL = { holds: 'pill accent', fails: 'pill warn', unclear: 'pill muted' } as const;

/** What a review says about itself: its verdict, what was checked, and which AI did it (lib/posts/review.ts). */
function ReviewFacts({ report: r }: { report: ReviewReport }) {
	return (
		<p className="meta" title="As the reviewer states it">
			{r.verdict ? <span className={VERDICT_PILL[r.verdict]}>{r.verdict}</span> : null}
			{r.version ? <span>Checked {r.version}</span> : null}
			{r.models ? <span>{r.models.length ? `AI: ${r.models.join(', ')}` : 'No AI used'}{r.ai_did ? ` (${r.ai_did})` : ''}</span> : null}
			{r.read_by_person === undefined ? null : <span>{r.read_by_person ? 'Read by a person' : 'Not read by a person'}</span>}
			{r.evidence?.map((u, i) => <a key={u} className="external" href={u} rel="external">Evidence{r.evidence!.length > 1 ? ` ${i + 1}` : ''}</a>)}
		</p>
	);
}

/** Comments and reviews written here. */
export async function RecordComments({ id, back, owner, thread, fresh, names, children }: {
	id: string;
	back: string;
	owner: string;
	thread: Post[];
	fresh: Set<number>;
	names: Map<string, PublicName>;
	/** Shown above the comments: the notes people left with their votes. */
	children?: ReactNode;
}) {
	// Most records have no posts. Load the server-side Markdown and SVG renderer only for a thread.
	const Markdown = thread.length ? (await import('#lib/posts/markdown.ts')).Markdown : null;
	return (
		<section id="comments" className="record-section">
			<h2><Icon name="pen" />Comments and reviews</h2>
			{children}
			<NewInThread ids={fresh} order={thread.map((c) => c.id)} />
			{Markdown && thread.map((c) => (
				<div key={c.id} id={`p${c.id}`} className={c.parent ? 'comment reply' : 'comment'}>
					<p className="meta">
						<span><PublicAuthor voter={c.voter} agent={c.agent} who={names.get(c.voter)} /></span>
						<time dateTime={c.at}>{date(c.at)}</time>
						<NewMark show={fresh.has(c.id)} />
						{c.review && <span className="pill accent">review</span>}
						{c.mentions.map((m) => <a key={m} href={recordPath(m)}>{m}</a>)}
						<PostText thread={back} id={c.id} />
					</p>
					{c.report ? <ReviewFacts report={c.report} /> : null}
					<Markdown text={c.report ? readReview(c.body).text : c.body} postId={c.id} />
					<OwnerEdit post={c} owner={owner} />
				</div>
			))}

			<p className="count">Add a note referencing prior work, independent results, errata, or a technical check. Paste any arXiv, IACR ePrint, Hexagon, DOI, or Delphi link to cross-link both records for readers and AI agents.</p>
			<PostForm kind="record" owner={owner} record={id} back={back} rows={4} label="Comment" button="Post"
				placeholder="Comment on or review this work. Reference related works by URL or ID, such as https://arxiv.org/abs/2609.39495 or arxiv/2609.39495." />
			{/* In the open, so that the link in the contents list lands on it in every browser. */}
			<h3 id="agent-review"><Icon name="plug" />Review it with your agent</h3>
			<p className="count">Paste this into your agent. It reads the work, drafts a review and shows it to you before anything is posted.</p>
			<CopyBlock text={reviewMessage(id)} label="Copy the message for your agent" />
		</section>
	);
}

/** Public notes on other records that reference this one. */
export function RecordMentionedIn({ items, names }: { items: RecordBacklink[]; names: Map<string, PublicName> }) {
	if (!items.length) return null;
	return (
		<section id="mentioned-in" className="record-section" aria-label="Mentioned in notes">
			<h2><Icon name="pen" />Mentioned in notes</h2>
			<ul className="works">
				{items.map((item) => {
					const text = (item.review ? readReview(item.body).text : item.body).replace(/\s+/g, ' ').trim();
					const snippet = text ? excerpt(truncate(text, 200)) : '';
					return (
						<li key={item.id}>
							<a className="work-title" href={`${recordPath(item.record_id)}#p${item.id}`}>{tex(item.record_title)}</a>
							<p className="meta">
								<span><PublicAuthor voter={item.voter} agent={item.agent} who={names.get(item.voter)} /></span>
								<time dateTime={item.at}>{date(item.at)}</time>
								{item.review && <span className="pill accent">review</span>}
							</p>
							{snippet ? <p className="forum-excerpt">{tex(snippet)}</p> : null}
						</li>
					);
				})}
			</ul>
		</section>
	);
}
