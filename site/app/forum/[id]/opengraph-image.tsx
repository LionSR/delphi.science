import { ImageResponse } from 'next/og';
import { db } from '#lib/db.ts';
import { forumPreview } from '#lib/og-data.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_CONTENT_TYPE, OG_SIZE, OgSheet, type OgFact } from '#lib/og.tsx';
import { SECTIONS } from '#lib/posts/sections.ts';
import { readableSnippet } from '#lib/records/seo.ts';
import { date, NAME, readableText, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research forum discussion on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function ForumTopicOpenGraphImage({ params }: { params: Promise<{ id: string }> }) {
	const id = Number((await params).id);
	const topic = Number.isSafeInteger(id) ? await forumPreview(await db(), id).catch(() => null) : null;

	const facts: OgFact[] = [];
	if (topic) {
		if (topic.accepted_id) facts.push({ label: 'Answered', icon: 'check', tone: 'accent' });
		else facts.push({ label: 'Open', icon: 'problem' });
		if (topic.answers > 0) facts.push({ value: String(topic.answers), label: topic.answers === 1 ? 'reply' : 'replies' });
		if (topic.score > 0) facts.push({ value: String(topic.score), label: topic.score === 1 ? 'vote' : 'votes' });
		facts.push({ label: `Active ${date(topic.last_at)}` });
	}

	return new ImageResponse(
		<OgSheet
			kicker={topic ? `Forum  ·  ${SECTIONS[topic.section]}` : 'Forum'}
			title={topic ? truncate(readableText(topic.title) || topic.title, 150) : 'Research forum'}
			facts={facts}
			text={topic ? readableSnippet(topic.body, 700) : `This topic is not public, or does not exist.`}
		/>,
		{ ...size, ...(await ogOptions(topic ? 'forum' : null)) },
	);
}
