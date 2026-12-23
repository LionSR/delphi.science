import { ImageResponse } from 'next/og';
import { yearEnding } from '#app/activity/months.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_COLORS, OG_CONTENT_TYPE, OG_SIZE, OgBars, OgSheet } from '#lib/og.tsx';
import { authorKey } from '#lib/records/authors.ts';
import { publicAuthorProfile } from '#lib/records/public.ts';
import { decodeSegment, NAME, truncate } from '#lib/view.ts';
import { aiWorksLabel } from '../scope-labels.ts';

export const dynamic = 'force-dynamic';
export const alt = `AI citation profile on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function AuthorOpenGraphImage({ params }: { params: Promise<{ name: string }> }) {
	const key = authorKey(decodeSegment((await params).name));
	const profile = await publicAuthorProfile(key).catch(() => null);
	const kind = !profile || profile.kind === 'person' ? 'Author' : profile.aiAuthor ? 'AI author' : 'Organization';
	const metrics: [string, number][] = !profile
		? []
		: profile.citations > 0 || profile.kind === 'person'
			? [['AI citations', profile.citations], ['AI h-index', profile.hIndex], ['AI i10-index', profile.i10Index], ['Cited works', profile.workCount]]
			: [[aiWorksLabel(), profile.aiWorks], ['AI citations', profile.citations], ['References', profile.references], ['Cited authors', profile.citedAuthorCount]];
	const months = yearEnding(new Date().toISOString().slice(0, 7)).map((month) => profile?.monthly[month] ?? 0);

	return new ImageResponse(
		(
			<OgSheet kicker={kind} title={truncate(profile?.name ?? key, 72)}>
				<div style={{ display: 'flex', gap: 28, marginTop: 34 }}>
					{metrics.map(([label, value]) => (
						<div key={label} style={{ display: 'flex', flexDirection: 'column', flex: 1, paddingTop: 14, borderTop: `2px solid ${OG_COLORS.rule}` }}>
							<span style={{ fontSize: 25, color: OG_COLORS.muted }}>{label}</span>
							<span style={{ fontSize: 58, fontWeight: 600, lineHeight: 1.25 }}>{value.toLocaleString('en')}</span>
						</div>
					))}
				</div>
				{months.filter(Boolean).length > 1 ? (
					<div style={{ display: 'flex', flex: 1, alignItems: 'flex-end', marginTop: 24 }}><OgBars values={months} width={1000} height={150} /></div>
				) : null}
			</OgSheet>
		),
		{ ...size, ...(await ogOptions(profile ? 'records' : null)) },
	);
}
