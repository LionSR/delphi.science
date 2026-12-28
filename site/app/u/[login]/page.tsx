import { cache } from 'react';
import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { db } from '#lib/db.ts';
import { fetchArxivAuthorPapers } from '#lib/accounts/arxiv-author.ts';
import { agentKeys, connectedAgentCount } from '#lib/accounts/keys.ts';
import { MAX_AFFILIATION, MAX_ARXIV_INPUT, MAX_BIO, MAX_NAME, MAX_URL, ownName, toPublicProfile, type OwnProfile } from '#lib/accounts/people.ts';
import { normalizeProfileLogin, profile, profileCounts, TABS, type Tab } from '#lib/accounts/profile.ts';
import { ProfileView, type ProfileTab } from '#lib/accounts/profile-view.ts';
import { profilePath } from '#lib/accounts/public-author.ts';
import { me } from '#lib/accounts/session.ts';
import { savePublicName } from '#app/actions.ts';
import { Connections } from '#app/connections.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { breadcrumbJsonLd, cleanSnippet, pageMetadata, userProfileJsonLd } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { pageParam } from '#lib/pager.ts';

export const dynamic = 'force-dynamic';
type Context = { params: Promise<{ login: string }>; searchParams: Promise<{ page?: string | string[]; tab?: string | string[]; notice?: string }> };

// Read once per request: metadata, public profile header, and owner edit form all share this row.
const readProfile = cache(async (login: string) => ownName(await db(), login).catch(() => null));

export async function generateMetadata({ params, searchParams }: Context): Promise<Metadata> {
	try {
		const [{ login: rawLogin }, { tab: rawTab, page: rawPage }] = await Promise.all([params, searchParams]);
		const login = normalizeProfileLogin(rawLogin);
		const row = await readProfile(login);
		const who = row ? toPublicProfile(row) : undefined;
		const label = who?.name ? `${who.name} (@${login})` : `@${login}`;
		const bio = who?.bio ? cleanSnippet(who.bio, 160) : '';
		const description = bio || [who?.affiliation, `Public research activity, reviews, forum posts, and submissions by ${label} on ${NAME}.`].filter(Boolean).join(' · ');
		const tab = typeof rawTab === 'string' ? rawTab : '';
		const page = pageParam(Array.isArray(rawPage) ? rawPage[0] : rawPage);
		return pageMetadata({
			title: `${label} · Profile`,
			description,
			path: `/u/${encodeURIComponent(login)}`,
			type: 'profile',
			ownImage: true,
			noIndex: Boolean(tab && tab !== 'all') || page > 1,
		});
	} catch {
		return {};
	}
}

function ProfileEditor({ login, own, notice }: { login: string; own: OwnProfile; notice?: string }) {
	const empty = ![own.name, own.affiliation, own.bio, own.url, own.arxiv_id].some(Boolean);
	return (
		<details className="profile-edit" open={Boolean(notice) || empty}>
			<summary>Edit profile</summary>
			{notice && <p className="count" role="alert">{notice}</p>}
			<form action={savePublicName}>
				<input type="hidden" name="login" value={login} />
				<div className="profile-edit-grid">
					<label>Name <input name="name" defaultValue={own.name} maxLength={MAX_NAME} autoComplete="name" /></label>
					<label>Affiliation <input name="affiliation" defaultValue={own.affiliation} maxLength={MAX_AFFILIATION} autoComplete="organization" placeholder="e.g. University of California San Diego" /></label>
					<label>Website <input name="url" defaultValue={own.url} maxLength={MAX_URL} autoComplete="url" placeholder="https://example.edu/~you" /></label>
					<label>arXiv author link or ORCID <input name="arxiv_id" defaultValue={own.arxiv_id} maxLength={MAX_ARXIV_INPUT} placeholder="arxiv.org/a/surname_i_1 or 0000-0000-0000-0000" /></label>
					<label className="full">Bio <textarea name="bio" defaultValue={own.bio} maxLength={MAX_BIO} rows={3} placeholder="Research interests, current projects, or a short note." /></label>
				</div>
				<button className="btn-primary">Save profile</button>
			</form>
			<p className="meta"><span>Your profile is public. The name and affiliation you save here replace those from GitHub. An arXiv author link or ORCID fills the Papers tab.</span></p>
		</details>
	);
}

function ConnectionsTab({ login, keys }: { login: string; keys: Awaited<ReturnType<typeof agentKeys>> }) {
	return (
		<section className="prose" aria-label="Connected agents and clients">
			<p className="count">Set up a client on <a href="/connect">Connect</a> or enter a verification code on <a href="/keys/approve">Approve connection</a>.</p>
			<Connections keys={keys} back={`${profilePath(login)}?tab=connections`} note="count" />
		</section>
	);
}

export default async function Profile({ params, searchParams }: Context) {
	let login: string;
	try { login = normalizeProfileLogin((await params).login); } catch { notFound(); }
	const { page: rawPage, tab: rawTab, notice } = await searchParams;
	const d = await db();
	const viewer = await me();
	const owner = viewer?.login.toLowerCase() === login.toLowerCase();
	const tab: ProfileTab = rawTab === 'connections' && owner
		? 'connections'
		: rawTab === 'papers'
			? 'papers'
			: (TABS as readonly string[]).includes(rawTab as string) ? rawTab as Tab : 'all';
	const nonActivity = tab === 'papers' || tab === 'connections';
	// A failure to load the activity shows "temporarily unavailable" with a retry link.
	const [row, page, counts, connectedAgents, keys] = await Promise.all([
		readProfile(login),
		nonActivity
			? Promise.resolve(null)
			: profile(d, login, { tab: !rawTab && !rawPage ? 'landing' : tab, page: pageParam(rawPage) }).catch(() => null),
		nonActivity ? profileCounts(d, login).catch(() => undefined) : Promise.resolve(undefined),
		connectedAgentCount(d, login).catch(() => undefined),
		tab === 'connections' && owner && viewer ? agentKeys(d, viewer.login) : Promise.resolve([]),
	]);
	const who = row ? toPublicProfile(row) : undefined;
	const papers = tab === 'papers' && who?.arxiv_id ? await fetchArxivAuthorPapers(d, who.arxiv_id) : null;
	const editor = owner && row ? <ProfileEditor login={login} own={row} notice={notice} /> : null;
	const connections = tab === 'connections' && owner ? <ConnectionsTab login={login} keys={keys} /> : null;
	return (
		<>
			<JsonLd data={userProfileJsonLd(login, who)} />
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: who?.name || `@${login}`, path: `/u/${encodeURIComponent(login)}` },
				])}
			/>
			<ProfileView
				login={login}
				tab={page?.tab ?? tab}
				page={page}
				counts={counts}
				who={who}
				papers={papers}
				connectedAgents={connectedAgents}
				owner={owner}
				editor={editor}
				connections={connections}
			/>
		</>
	);
}
