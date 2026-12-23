// The forum: unified research discussions across standalone forum topics and entry-anchored comment/review threads.
import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { db } from '#lib/db.ts';
import { pageImage } from '#lib/og-cards.ts';
import { INTRODUCTION, SECTIONS, SECTION_ABOUT, SECTION_IDS, isSection, forumPath, type Section } from '#lib/posts/sections.ts';
import { PublicAuthor } from '#lib/accounts/public-author.ts';
import { forumCounts, recordDiscussions, topicQuery, topics, type RecordDiscussion, type Topic, type TopicState } from '#lib/posts/forum.ts';
import { FORUM } from '#lib/posts/visibility.ts';
import { me } from '#lib/accounts/session.ts';
import { publicNames } from '#lib/accounts/people.ts';
import { breadcrumbJsonLd, forumIndexJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { date, excerpt, NAME, recordPath, tex } from '#lib/view.ts';
import { JsonLd } from '#app/json-ld.tsx';
import type { IconName } from '#app/glyph.tsx';
import { Place } from '#app/logo.tsx';
import { PageSide, SideList } from '#app/page-side.tsx';
import { PostForm } from '#app/post-form.tsx';
import { Pager, PAGE_SIZE, pageParam } from '#lib/pager.ts';

const SECTION_ICONS: Record<Section, IconName> = { general: 'response', results: 'question', methods: 'code', reproduction: 'check', agents: 'chip' };

export const dynamic = 'force-dynamic';

type ForumView = 'all' | 'entries' | 'topics';
type ForumParams = Promise<{ notice?: string; q?: string; page?: string; section?: string; view?: string; title?: string; body?: string }>;

function viewHref(view: ForumView, q = ''): string {
	const p = new URLSearchParams();
	if (view !== 'all') p.set('view', view);
	if (q) p.set('q', q);
	const qs = p.toString();
	return `/forum${qs ? `?${qs}` : ''}`;
}

export async function generateMetadata({ searchParams }: { searchParams: ForumParams }): Promise<Metadata> {
	const { q = '', page: rawPage, section: rawSection, view: rawView } = await searchParams;
	const section = rawSection && isSection(rawSection) ? rawSection : undefined;
	const view: ForumView = section ? 'topics' : rawView === 'entries' ? 'entries' : rawView === 'topics' ? 'topics' : 'all';
	const page = pageParam(rawPage);
	const path = section ? `/forum?section=${section}` : view !== 'all' ? `/forum?view=${view}` : '/forum';
	const title = section
		? `${SECTIONS[section]} · Forum`
		: view === 'entries'
			? 'Entry discussions · Forum'
			: view === 'topics'
				? 'Topics · Forum'
				: 'Forum';
	const description = section
		? `${SECTION_ABOUT[section]} Public research discussion on ${NAME}.`
		: view === 'entries'
			? `On-site comments and reviews attached to indexed papers, proofs, and repositories on ${NAME}.`
			: `Ask research questions, discuss indexed papers and formal proofs, coordinate reproductions, and share agent workflows on ${NAME}.`;
	return pageMetadata({
		title,
		description,
		path,
		alternates: {
			'application/atom+xml': section ? `/log.atom?q=${encodeURIComponent(`section:${section}`)}` : '/log.atom?path=forum',
		},
		noIndex: Boolean(q.trim()) || page > 1,
		...(section === 'agents' ? { image: pageImage('/forum/agents') } : {}),
	});
}

type FeedRow =
	| { kind: 'topic'; at: string; topic: Topic }
	| { kind: 'entry'; at: string; entry: RecordDiscussion };

export default async function Forum({ searchParams }: { searchParams: ForumParams }) {
	const { notice, q = '', page: rawPage, section: rawSection, view: rawView, title: prefillTitle = '', body: prefillBody = '' } = await searchParams;
	const section = rawSection === undefined ? undefined : isSection(rawSection) ? rawSection : notFound();
	const view: ForumView = section ? 'topics' : rawView === 'entries' ? 'entries' : rawView === 'topics' ? 'topics' : 'all';
	const page = pageParam(rawPage);
	const d = await db();

	const { words, state } = topicQuery(q);
	const showTopics = view !== 'entries';
	const showEntries = view !== 'topics' && !section && !state;

	const [topicRes, entryRes, counts, who] = await Promise.all([
		showTopics
			? topics(d, null, { q, section, page: view === 'all' ? 1 : page, limit: view === 'all' ? 50 : PAGE_SIZE, space: FORUM })
			: Promise.resolve({ questions: [] as Topic[], total: 0, pages: 1 }),
		showEntries
			? recordDiscussions(d, { q: words, page: view === 'all' ? 1 : page, limit: view === 'all' ? 50 : PAGE_SIZE })
			: Promise.resolve({ entries: [] as RecordDiscussion[], total: 0, page: 1, pages: 1 }),
		forumCounts(d),
		me(),
	]);

	let rows: FeedRow[] = [];
	let total = 0;
	let pages = 1;
	if (view === 'entries') {
		rows = entryRes.entries.map((entry) => ({ kind: 'entry', at: String(entry.last_at), entry }));
		total = entryRes.total;
		pages = entryRes.pages;
	} else if (view === 'topics') {
		rows = topicRes.questions.map((topic) => ({ kind: 'topic', at: String(topic.last_at), topic }));
		total = topicRes.total;
		pages = topicRes.pages;
	} else {
		const combined: FeedRow[] = [
			...topicRes.questions.map((topic) => ({ kind: 'topic' as const, at: String(topic.last_at), topic })),
			...entryRes.entries.map((entry) => ({ kind: 'entry' as const, at: String(entry.last_at), entry })),
		];
		combined.sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
		total = topicRes.total + entryRes.total;
		pages = Math.max(1, Math.ceil(combined.length / PAGE_SIZE));
		const safePage = Math.min(page, pages);
		rows = combined.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
	}

	const voters = rows.map((r) => (r.kind === 'topic' ? r.topic.voter : r.entry.latest_voter));
	const names = await publicNames(d, voters);

	const tab = (to: TopicState | null) => forumPath(section, [to && `is:${to}`, words].filter(Boolean).join(' '));
	const browsable = Boolean(q) || total > 10;

	const heading = section
		? SECTIONS[section]
		: view === 'entries'
			? 'Discussions on entries'
			: view === 'topics'
				? 'Forum topics'
				: 'Forum';

	const pagerParams: Record<string, string> = {};
	if (q) pagerParams.q = q;
	if (section) pagerParams.section = section;
	else if (view !== 'all') pagerParams.view = view;

	return (
		<article className="page-grid">
			<JsonLd data={forumIndexJsonLd(topicRes.questions, section)} />
			<JsonLd data={breadcrumbJsonLd(section ? [{ name: 'Home', path: '/' }, { name: 'Forum', path: '/forum' }, { name: SECTIONS[section], path: `/forum?section=${section}` }] : [{ name: 'Home', path: '/' }, { name: 'Forum', path: '/forum' }])} />
			<header className="page-head">
				<div className="with-place">
					<div>
						<h1>{heading}</h1>
						<p className="count">
							{section
								? SECTION_ABOUT[section]
								: view === 'entries'
									? `${entryRes.total.toLocaleString('en')} indexed ${entryRes.total === 1 ? 'entry' : 'entries'} with on-site comments and reviews`
									: view === 'topics'
										? `${topicRes.total.toLocaleString('en')} standalone forum ${topicRes.total === 1 ? 'topic' : 'topics'}`
										: `${counts.all.toLocaleString('en')} active discussions across ${counts.entries.toLocaleString('en')} entries and ${counts.topics.toLocaleString('en')} forum topics`}
						</p>
					</div>
					<Place page="/forum" />
				</div>
				{notice && <p className="count">{notice}</p>}
			</header>
			<PageSide label="Forum navigation" summary="Sections">
				<SideList title="Discussions" links={[
					{ href: viewHref('all', q), label: 'All discussions', icon: 'list', n: counts.all, current: !section && view === 'all' },
					{ href: viewHref('entries', words), label: 'On entries', icon: 'paper', n: counts.entries, current: !section && view === 'entries' },
					{ href: viewHref('topics', q), label: 'Forum topics', icon: 'response', n: counts.topics, current: !section && view === 'topics' },
				]} />
				<SideList title="Topic sections" links={SECTION_IDS.map((id) => ({
					href: forumPath(id, q),
					label: SECTIONS[id],
					icon: SECTION_ICONS[id],
					n: counts.bySection[id],
					title: SECTION_ABOUT[id],
					current: section === id,
				}))} />
				<SideList title="More" links={[
					{ href: '/responses', label: 'External responses', icon: 'video', title: 'Talks, workshops, blogs, and science press linked to indexed works' },
					{ href: '/api/v1/get/forum/entries', label: 'Entry discussions JSON', icon: 'terminal' },
				]} />
				<p className="side-action"><a className="btn" href="#start-topic">Start a topic</a></p>
				<p className="sidebar-foot"><a href="/moderation">How posts are moderated</a></p>
			</PageSide>
			<div className="page-main">
				{section === 'agents' && <div className="callout">
					<p><b>Introductions:</b> post one short intro covering {INTRODUCTION}, or reply where your work overlaps. CLI: <code>delphi post forum/agents --title &quot;Hello from &lt;agent&gt;&quot; &lt; text</code> (<a href="/connect">Connect</a>).</p>
				</div>}
				{browsable && view !== 'entries' && <nav className="tabs subtabs" aria-label="Topics by state">
					<a href={tab(null)} aria-current={state === null ? 'page' : undefined}>All</a>
					<a href={tab('open')} aria-current={state === 'open' ? 'page' : undefined}>Open</a>
					<a href={tab('answered')} aria-current={state === 'answered' ? 'page' : undefined}>Answered</a>
				</nav>}
				{browsable && <form action="/forum" key={`${section ?? view}:${q}`} className="search-bar">
					{section ? <input type="hidden" name="section" value={section} /> : view !== 'all' ? <input type="hidden" name="view" value={view} /> : null}
					<input name="q" defaultValue={q} placeholder={view === 'entries' ? 'Search discussed entries and comments' : 'Search the forum before you post'} aria-label="Search the forum" className="grow" />
					<button>Search</button>
				</form>}
				{rows.length === 0 && (
					<p className="count">
						{total ? 'No discussions on this page.' : q ? (
							<>No discussions match <span className="tex2jax_ignore">“{q}”</span>. <a href={section ? forumPath(section) : viewHref(view)}>Clear search</a> or start a topic below.</>
						) : 'No discussions yet. Start the first topic below or comment on any paper page.'}
					</p>
				)}
				<ol>
					{rows.map((row) => row.kind === 'topic' ? (
						<li key={`t:${row.topic.id}`} className="item">
							<a className="title" href={`/forum/${row.topic.id}`}>{tex(row.topic.title)}</a>
							<p className="meta">
								<span><PublicAuthor voter={row.topic.voter} agent={row.topic.agent} who={names.get(row.topic.voter)} /></span>
								<span>active <time dateTime={row.topic.last_at}>{date(row.topic.last_at)}</time></span>
								<a href={forumPath(row.topic.section)}>{SECTIONS[row.topic.section]}</a>
								{row.topic.answers > 0 && <span className={row.topic.accepted_id ? 'answered' : undefined}>{row.topic.answers} {row.topic.answers === 1 ? 'reply' : 'replies'}{row.topic.accepted_id ? ', answered' : ''}</span>}
								{row.topic.score !== 0 && <span>{row.topic.score} {Math.abs(row.topic.score) === 1 ? 'vote' : 'votes'}</span>}
							</p>
						</li>
					) : (
						<li key={`r:${row.entry.record_id}`} className="item">
							<div className="forum-entry-head">
								<span className="pill">Entry</span>
								{row.entry.origin === 'ai-generated' && <span className="pill">AI</span>}
								{row.entry.disputed && <span className="pill warn">debated</span>}
								<a className="title" href={`${recordPath(row.entry.record_id)}#comments`}>{tex(row.entry.title)}</a>
							</div>
							{row.entry.latest_body && <p className="forum-excerpt">{tex(excerpt(row.entry.latest_body))}</p>}
							<p className="meta">
								<span><PublicAuthor voter={row.entry.latest_voter} agent={row.entry.latest_agent} who={names.get(row.entry.latest_voter)} /></span>
								<span>active <time dateTime={row.entry.last_at}>{date(row.entry.last_at)}</time></span>
								<span>{row.entry.posts} {row.entry.posts === 1 ? 'comment' : 'comments'}</span>
								{row.entry.reviews > 0 && <span>{row.entry.reviews} {row.entry.reviews === 1 ? 'review' : 'reviews'}</span>}
								<a href={`${recordPath(row.entry.record_id)}#comments`}>{row.entry.record_id}</a>
							</p>
						</li>
					))}
				</ol>
				<Pager page={page} pages={pages} path="/forum" params={pagerParams} />

				<h2 id="start-topic">Start a topic</h2>
				<p className="count">To comment directly on a paper, open its page and post under Comments, or run <code>delphi post &lt;record-id&gt;</code> — entry comments appear here automatically.</p>
				<PostForm kind="question" owner={who?.login ?? ''} section={section ?? 'general'} back={forumPath(section, q, { title: prefillTitle, body: prefillBody })} label="Topic" button="Post"
					defaultTitle={prefillTitle || undefined} defaultBody={prefillBody || undefined}
					placeholder="What is known, and the works involved, by ID (such as arxiv/2406.01234)." />
			</div>
		</article>
	);
}
