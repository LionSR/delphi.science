// /blog: the posts, newest first.
import { postDate, postIssue, postPages, postPath, POSTS } from '#lib/blog.ts';
import { pageMetadata } from '#lib/records/seo.ts';
import { COVERS, LOOKS } from './covers.tsx';
import styles from './blog.module.css';

export const metadata = pageMetadata({
	title: 'Blog',
	description: 'What the papers on Delphi.science show about AI in research, one story in each issue.',
	path: '/blog',
	alternates: { 'application/atom+xml': '/blog.atom' },
});

export default function Blog() {
	return (
		<article className="full">
			<header className={styles.head}>
				<h1>Blog</h1>
				<a href="/blog.atom">Atom feed</a>
			</header>
			{POSTS.map((post) => {
				const [colour, cover] = COVERS[post.slug];
				return (
					<a key={post.slug} href={postPath(post)} className={`${styles.card} ${styles[LOOKS[post.slug]]} ${styles[colour]} ${styles.teaser}`}>
						<div className={styles.brand}><span>{postIssue(post)}, pages {postPages(post).join('–')}</span><time dateTime={post.published}>{postDate(post)}</time></div>
						<div className={styles.body}>
							<div>
								<h2>{post.title}</h2>
								<p className={styles.finding}>{post.finding}</p>
							</div>
							<div className={styles.picture}>{cover}</div>
						</div>
					</a>
				);
			})}
		</article>
	);
}
