// Comments/reviews thread and external discussion embeds on a record page.
import Script from 'next/script';
import { Fragment } from 'react';
import { OwnerEdit } from '#app/owner-edit.tsx';
import { PostForm } from '#app/post-form.tsx';
import { PostText } from '#app/post-text.tsx';
import type { PublicName } from '#lib/accounts/people.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { NewInThread, NewMark } from '#lib/feed-view.ts';
import type { Post } from '#lib/posts/comments.ts';
import { date, recordPath, STANCES } from '#lib/view.ts';

export type DiscussionLink = {
	kind: string;
	url: string;
	author?: string;
	handle?: string;
	site?: string;
	title?: string;
	text?: string;
	date?: string;
	record?: string;
	stance?: string;
};

const Stance = ({ stance }: { stance?: string }) => (stance ? <span className={`stance ${stance}`} title={STANCES[stance]}>{stance}</span> : null);

export async function RecordDiscussion({
	id,
	back,
	owner,
	thread,
	fresh,
	names,
	links,
}: {
	id: string;
	back: string;
	owner: string;
	thread: Post[];
	fresh: Set<number>;
	names: Map<string, PublicName>;
	links: DiscussionLink[];
}) {
	// Most records have no posts. Load the server-side Markdown and SVG renderer only for a thread.
	const Markdown = thread.length ? (await import('#lib/posts/markdown.ts')).Markdown : null;
	return (
		<>
			{links.length > 0 && (
				<section id="discussed" className="record-section">
					<h2>Discussed elsewhere</h2>
					{links.map((l) => l.kind === 'x' ? (
						<Fragment key={l.url}>
							{l.stance ? <p className="meta"><Stance stance={l.stance} /></p> : null}
							{/* widgets.js turns this into an embedded post; without it only author and date show. */}
							<blockquote className="twitter-tweet" data-dnt="true">
								— {l.author} (@{l.handle}) <a href={l.url}>{date(l.date) || 'Post on X'}</a>
							</blockquote>
						</Fragment>
					) : (
						<div key={l.url} className="comment">
							<p className="meta">
								<Stance stance={l.stance} />
								<a href={l.url}>{l.title || l.url}</a>
								{l.site ? <span>{l.site}</span> : null}
								{l.author ? <span>{l.author}</span> : null}
								{l.date ? <time dateTime={l.date}>{date(l.date)}</time> : null}
								{l.record ? <a href={recordPath(l.record)}>view on Delphi</a> : null}
							</p>
							{l.text ? <p>{l.text}</p> : null}
						</div>
					))}
					{links.some((l) => l.kind === 'x') && <Script src="https://platform.twitter.com/widgets.js" strategy="lazyOnload" />}
				</section>
			)}

			<section className="record-section">
				<h2>Comments and reviews</h2>
				{thread.length === 0 && <p className="count">No comments yet.</p>}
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
						<Markdown text={c.body} postId={c.id} />
						<OwnerEdit post={c} owner={owner} />
					</div>
				))}

				<PostForm kind="record" owner={owner} record={id} back={back} rows={4} label="Comment" button="Post"
					placeholder="Comment or review this work. Mention other papers or repos by ID (e.g. arxiv/2406.01234)." />
			</section>
		</>
	);
}
