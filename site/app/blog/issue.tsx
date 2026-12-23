// The page of one issue: its cover, a card for each step of the story, and how the numbers were made.
import type { Metadata } from 'next';
import { Fragment, type ReactNode } from 'react';
import { JsonLd } from '#app/json-ld.tsx';
import { Logo } from '#app/logo.tsx';
import { blogPostJsonLd, type Note, noteParts, type Post, postDate, postImage, postIssue, postPages, postPath } from '#lib/blog.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { SITE } from '#lib/view.ts';
import { COVERS, LOOKS } from './covers.tsx';
import styles from './blog.module.css';
import { ShareIssue } from './share.tsx';

export type Colour = 'navy' | 'sky' | 'yellow' | 'green' | 'peach' | 'orange';

export function issueMetadata(post: Post): Metadata {
	const page = pageMetadata({ title: post.title, description: `${post.finding}. ${post.summary}`, path: postPath(post), type: 'article', alternates: { 'application/atom+xml': '/blog.atom' } });
	const images = [{ url: postImage(post, 'share'), width: 1200, height: 630, alt: `${post.title}: ${post.finding}` }];
	return { ...page, openGraph: { ...page.openGraph, type: 'article', publishedTime: post.published, images }, twitter: { ...page.twitter, images } };
}

/** The number at the foot of a card. The mark stands before it on every card but the cover, which has it at the top: each card is also shared alone. */
const PageNumber = ({ n, mark = true }: { n: number; mark?: boolean }) => (
	<a href={`#p${n}`} className={styles.page} aria-label={`Page ${n}`}>{mark ? <Logo /> : null}<span data-page>{n}</span></a>
);

/** The words of a card, and under them the notes that they name. */
function Words({ text, notes = [] }: { text: string; notes?: Note[] }) {
	const parts = noteParts(text);
	const named = parts.filter((part) => typeof part === 'number');
	return (
		<>
			<p>{parts.map((part, i) => <Fragment key={i}>{typeof part === 'number' ? <sup><a href={`#note${part}`} aria-label={`Note ${part}`}>{part}</a></sup> : part}</Fragment>)}</p>
			{named.length ? <ol className={styles.notes}>{named.map((n) => <li key={n} id={`note${n}`}>{n} <a href={notes[n - 1].url}>{notes[n - 1].text}</a></li>)}</ol> : null}
		</>
	);
}

/** `pictures` gives every card of the post its colour and picture. */
export function Issue<P extends Post>({ post, pictures }: { post: P; pictures: Record<keyof P['cards'], [Colour, ReactNode]> }) {
	const [colour, cover] = COVERS[post.slug];
	const look = LOOKS[post.slug];
	const [first] = postPages(post);
	return (
		<article className="full">
			<JsonLd data={blogPostJsonLd(post)} />
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Blog', path: '/blog' }, { name: post.title, path: postPath(post) }])} />
			<header id={`p${first}`} className={`${styles.card} ${styles[look]} ${styles[colour]}`}>
				<div className={styles.brand}><a href="/blog"><Logo />Delphi Blog</a><span>{postIssue(post)}</span><time dateTime={post.published}>{postDate(post)}</time></div>
				<div className={styles.body}>
					<div>
						<h1>{post.title}</h1>
						<p className={styles.finding}>{post.finding}</p>
						<p data-summary>{post.summary}</p>
					</div>
					<div className={styles.picture}>{cover}</div>
				</div>
				<PageNumber n={first} mark={false} />
			</header>
			{Object.entries(post.cards).map(([key, card], i) => {
				const [background, picture] = pictures[key as keyof P['cards']];
				return (
					<section key={key} id={`p${first + 1 + i}`} className={`${styles.card} ${styles[look]} ${styles[background]}`}>
						<div className={styles.body}>
							<div>
								<h2>{card.title}</h2>
								<Words text={card.text} notes={post.notes} />
							</div>
							<div className={styles.picture}>{picture}</div>
						</div>
						<PageNumber n={first + 1 + i} />
					</section>
				);
			})}
			<section className={styles.method} aria-label="Notes">
				<ShareIssue url={SITE + postPath(post)} text={`${post.title}: ${post.finding}`} />
				<h2>Method</h2>
				<p>{post.method}</p>
				<p>{post.ai}</p>
				<p><a href="/blog">All issues</a> · <a href="/blog.atom">Atom feed</a></p>
			</section>
		</article>
	);
}
