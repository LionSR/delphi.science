import { ImageResponse } from 'next/og';
import { db } from '#lib/db.ts';
import { forumPreview } from '#lib/og-data.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_COLORS, OG_CONTENT_TYPE, OG_SIZE, OgCard, OgPill, OgTempleIcon } from '#lib/og.tsx';
import { SECTIONS } from '#lib/posts/sections.ts';
import { cleanSnippet } from '#lib/records/seo.ts';
import { date, NAME, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research forum discussion on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function ForumTopicOpenGraphImage({ params }: { params: Promise<{ id: string }> }) {
	const id = Number((await params).id);
	const topic = Number.isSafeInteger(id) ? await forumPreview(await db(), id).catch(() => null) : null;

	const title = topic ? truncate(topic.title, 130) : `Forum #${id}`;
	const excerpt = topic ? cleanSnippet(topic.body, 180) : '';
	const section = topic ? SECTIONS[topic.section] : 'Forum';
	const answered = Boolean(topic?.accepted_id);
	const replies = topic?.answers ?? 0;
	const score = topic?.score ?? 0;
	const titleSize = title.length > 90 ? 40 : title.length > 55 ? 46 : 52;

	return new ImageResponse(
		(
			<OgCard padding="50px 60px">
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
						<OgPill label={section} tone="accent" fontSize={20} />
						<OgPill label={answered ? '✓ Answered' : 'Open discussion'} tone={answered ? 'accent' : 'muted'} fontSize={19} />
					</div>
					<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
						<OgTempleIcon size={36} detailed={false} />
						<span style={{ fontSize: 24, fontWeight: 700, color: OG_COLORS.ink }}>{NAME}</span>
					</div>
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
					<div style={{ fontSize: titleSize, fontWeight: 700, lineHeight: 1.16, letterSpacing: '-0.02em', color: OG_COLORS.ink }}>
						{title}
					</div>
					{excerpt ? (
						<div style={{ fontSize: 24, lineHeight: 1.42, color: OG_COLORS.muted }}>{excerpt}</div>
					) : null}
				</div>

				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: 22, borderTop: `1px solid ${OG_COLORS.rule}` }}>
					<div style={{ display: 'flex', gap: 12 }}>
						<OgPill label={`${score} ${score === 1 ? 'vote' : 'votes'}`} fontSize={18} />
						<OgPill label={`${replies} ${replies === 1 ? 'reply' : 'replies'}`} fontSize={18} />
						{topic ? <OgPill label={`forum/${topic.id}`} fontSize={18} /> : null}
					</div>
					<span style={{ fontSize: 19, color: OG_COLORS.subtle }}>
						{topic ? `Active ${date(topic.last_at)}` : 'delphi.science/forum'}
					</span>
				</div>
			</OgCard>
		),
		{ ...size, ...(await ogOptions(topic ? 'forum' : null, title, excerpt)) },
	);
}
