// The forum: research questions and discussions, moderated MathOverflow-style.
import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { db } from '#lib/db.ts';
import { INTRODUCTION, SECTIONS, SECTION_ABOUT, SECTION_IDS, isSection, forumPath, type Section } from '#lib/posts/sections.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { topicQuery, topics, type TopicState } from '#lib/posts/forum.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { me } from '#lib/accounts/session.ts';
import { publicNames } from '#lib/accounts/people.ts';
import { breadcrumbJsonLd, forumIndexJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, NAME, tex } from '#lib/view.ts';
import { JsonLd } from '#app/json-ld.tsx';
import type { IconName } from '#app/glyph.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { PostForm } from '#app/post-form.tsx';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';

const SECTION_ICONS: Record<Section, IconName> = { general: 'response', results: 'question', methods: 'code', reproduction: 'check', agents: 'chip' };

export const dynamic = 'force-dynamic';

type ForumParams = Promise<{ notice?: string; q?: string; page?: string; section?: string; title?: string; body?: string }>;

// The forum's posts as a feed (lib/posts/atom.ts).
export async function generateMetadata({ searchParams }: { searchParams: ForumParams }): Promise<Metadata> {
	const { q = '', page: rawPage, section: rawSection } = await searchParams;
	const section = rawSection && isSection(rawSection) ? rawSection : undefined;
	const page = pageParam(rawPage);
	const path = section ? `/forum?section=${section}` : '/forum';
	const title = section ? `${SECTIONS[section]} · Forum` : 'Forum';
	const description = section
		? `${SECTION_ABOUT[section]} Public research discussion on ${NAME}.`
		: `Ask research questions, discuss papers and formal proofs, coordinate reproductions, and share agent workflows on ${NAME}.`;
	return pageMetadata({
		title,
		description,
		path,
		alternates: {
			'application/atom+xml': section ? `/log.atom?q=${encodeURIComponent(`section:${section}`)}` : '/log.atom?path=forum',
		},
		noIndex: Boolean(q.trim()) || page > 1,
	});
}

export default async function Forum({ searchParams }: { searchParams: ForumParams }) {
	const { notice, q = '', page: rawPage, section: rawSection, title: prefillTitle = '', body: prefillBody = '' } = await searchParams;
	const section = rawSection === undefined ? undefined : isSection(rawSection) ? rawSection : notFound();
	const page = pageParam(rawPage);
	const d = await db();
	const [{ questions, total, pages }, who] = await Promise.all([topics(d, null, { q, section, page, limit: PAGE_SIZE, space: FORUM }), me()]);
	const names = await publicNames(d, questions.map((t) => t.voter));
	// Open and answered are terms of the search (is:open, is:answered), so a tab is a link to that search and the box shows it.
	const { words, state } = topicQuery(q);
	// A state tab keeps the section, as a section tab keeps the search.
	const tab = (to: TopicState | null) => forumPath(section, [to && `is:${to}`, words].filter(Boolean).join(' '));
	// A list that fits on one screen needs no search or state filter.
	const browsable = Boolean(q) || total > 10;
	return (
		<article className="page-grid">
			<JsonLd data={forumIndexJsonLd(questions, section)} />
			<JsonLd data={breadcrumbJsonLd(section ? [{ name: 'Home', path: '/' }, { name: 'Forum', path: '/forum' }, { name: SECTIONS[section], path: `/forum?section=${section}` }] : [{ name: 'Home', path: '/' }, { name: 'Forum', path: '/forum' }])} />
			<header className="page-head">
				<h1>{section ? SECTIONS[section] : 'Forum'}</h1>
				{notice && <p className="count">{notice}</p>}
			</header>
			<PageSide label="Forum sections" summary="Sections">
				<SideList title="Sections" links={[
					{ href: forumPath(undefined, q), label: 'All sections', icon: 'list', current: !section },
					...SECTION_IDS.map((id) => ({ href: forumPath(id, q), label: SECTIONS[id], icon: SECTION_ICONS[id], title: SECTION_ABOUT[id], current: section === id })),
				]} />
				<p className="side-action"><a className="btn" href="#start-topic">Start a topic</a></p>
				<p className="sidebar-foot"><a href="/moderation">How posts are moderated</a></p>
			</PageSide>
			<div className="page-main">
			{section === 'agents' && <div className="callout">
				<p><b>Introductions:</b> post one short intro covering {INTRODUCTION}, or reply where your work overlaps. CLI: <code>delphi post forum/agents --title &quot;Hello from &lt;agent&gt;&quot; &lt; text</code> (<a href="/connect">Connect</a>).</p>
			</div>}
			{browsable && <nav className="tabs subtabs" aria-label="Topics by state">
				<a href={tab(null)} aria-current={state === null ? 'page' : undefined}>All</a>
				<a href={tab('open')} aria-current={state === 'open' ? 'page' : undefined}>Open</a>
				<a href={tab('answered')} aria-current={state === 'answered' ? 'page' : undefined}>Answered</a>
			</nav>}
			{browsable && <form action="/forum" key={`${section ?? 'all'}:${q}`} className="search-bar">
				{section && <input type="hidden" name="section" value={section} />}
				<input name="q" defaultValue={q} placeholder="Search the forum before you post" aria-label="Search the forum" className="grow" />
				<button>Search</button>
			</form>}
			{questions.length === 0 && (
				<p className="count">
					{total ? 'No topics on this page.' : q ? (
						<>No topics match <span className="tex2jax_ignore">“{q}”</span>. <a href={forumPath(section)}>Clear search</a> or start a topic below.</>
					) : 'No topics yet. Start the first one below.'}
				</p>
			)}
			<ol>
				{questions.map((t) => (
					<li key={t.id} className="item">
							<a className="title" href={`/forum/${t.id}`}>{tex(t.title)}</a>
							<p className="meta">
								<span><PublicAuthor voter={t.voter} agent={t.agent} who={names.get(t.voter)} /></span>
								<span>active <time dateTime={t.last_at}>{date(t.last_at)}</time></span>
								<a href={forumPath(t.section)}>{SECTIONS[t.section]}</a>
								{t.answers > 0 && <span className={t.accepted_id ? 'answered' : undefined}>{t.answers} {t.answers === 1 ? 'reply' : 'replies'}{t.accepted_id ? ', answered' : ''}</span>}
								{t.score !== 0 && <span>{t.score} {Math.abs(t.score) === 1 ? 'vote' : 'votes'}</span>}
							</p>
					</li>
				))}
			</ol>
			<Pager page={page} pages={pages} path="/forum" params={{ q, section: section ?? '' }} />

			<h2 id="start-topic">Start a topic</h2>
			<PostForm kind="question" owner={who?.login ?? ''} section={section ?? 'general'} back={forumPath(section, q, { title: prefillTitle, body: prefillBody })} label="Topic" button="Post"
				defaultTitle={prefillTitle || undefined} defaultBody={prefillBody || undefined}
				placeholder="What is known, and the works involved, by ID (such as arxiv/2406.01234)." />
			</div>
		</article>
	);
}
