import { ImageResponse } from 'next/og';
import { publicProfile } from '#lib/accounts/people.ts';
import { normalizeProfileLogin, profileCounts } from '#lib/accounts/profile.ts';
import { db } from '#lib/db.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_CONTENT_TYPE, OG_SIZE, OgSheet, type OgFact } from '#lib/og.tsx';
import { readableSnippet } from '#lib/records/seo.ts';
import { decodeSegment, NAME, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research profile on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function ProfileOpenGraphImage({ params }: { params: Promise<{ login: string }> }) {
	const profile = await (async () => {
		const login = normalizeProfileLogin(decodeSegment((await params).login));
		const d = await db();
		const [who, counts] = await Promise.all([publicProfile(d, login), profileCounts(d, login).catch(() => null)]);
		return { login, counts, ...who };
	})().catch(() => null);
	const facts: OgFact[] = [];
	for (const [n, one, many] of profile?.counts ? [[profile.counts.topics, 'topic', 'topics'], [profile.counts.comments, 'comment', 'comments'], [profile.counts.submissions, 'submission', 'submissions'], [profile.counts.votes, 'vote', 'votes']] as const : []) {
		if (n > 0) facts.push({ value: n.toLocaleString('en'), label: n === 1 ? one : many });
	}
	const byline = profile ? [profile.name && `@${profile.login}`, profile.affiliation].filter(Boolean).join('  ·  ') : '';

	return new ImageResponse(
		<OgSheet
			kicker="Profile"
			title={profile ? truncate(profile.name || `@${profile.login}`, 72) : NAME}
			byline={byline}
			facts={facts}
			text={profile?.bio ? readableSnippet(profile.bio, 420) : 'Papers, reviews, forum posts and submissions.'}
		/>,
		{ ...size, ...(await ogOptions(profile ? 'forum' : null)) },
	);
}
