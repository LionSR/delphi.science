// The page of one issue: its cover, a card for each step of the story, and how the numbers were made.
import type { ReactNode } from 'react';
import { type Post, postDate, postIssue, postPath } from '#lib/blog.ts';
import { pageMetadata } from '#lib/records/seo.ts';
import { COVERS } from './covers.tsx';
import styles from './blog.module.css';

export type Colour = 'navy' | 'sky' | 'yellow' | 'green' | 'peach' | 'orange';

export const issueMetadata = (post: Post) =>
	pageMetadata({ title: post.title, description: `${post.finding}. ${post.summary}`, path: postPath(post), type: 'article', alternates: { 'application/atom+xml': '/blog.atom' } });

/** `pictures` gives every card of the post its colour and picture. */
export function Issue<P extends Post>({ post, pictures }: { post: P; pictures: Record<keyof P['cards'], [Colour, ReactNode]> }) {
	const [colour, cover] = COVERS[post.slug];
	return (
		<article className="full">
			<header className={`${styles.card} ${styles[colour]}`}>
				<div className={styles.brand}><a href="/blog">Delphi Blog</a><span>{postIssue(post)}</span><time dateTime={post.published}>{postDate(post)}</time></div>
				<h1>{post.title}</h1>
				<p className={styles.finding}>{post.finding}</p>
				<p>{post.summary}</p>
				{cover}
			</header>
			{Object.entries(post.cards).map(([key, card]) => {
				const [background, picture] = pictures[key as keyof P['cards']];
				return (
					<section key={key} className={`${styles.card} ${styles[background]}`}>
						<h2>{card.title}</h2>
						<p>{card.text}</p>
						{picture}
					</section>
				);
			})}
			<section className={styles.method} aria-label="Notes">
				<details>
					<summary>How we counted, and how AI was used</summary>
					<p>Covers {post.covers}. {post.method}</p>
					<p>{post.ai}</p>
				</details>
				<p><a href="/blog">All issues</a> · <a href="/blog.atom">Atom feed</a></p>
			</section>
		</article>
	);
}
