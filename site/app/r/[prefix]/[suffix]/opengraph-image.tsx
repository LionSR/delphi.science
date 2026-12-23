import { ImageResponse } from 'next/og';
import { recentMonths } from '#app/activity/months.ts';
import { db } from '#lib/db.ts';
import { recordPreview } from '#lib/og-data.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_CONTENT_TYPE, OG_SIZE, OgSheet, type OgFact } from '#lib/og.tsx';
import { publicFeedCards } from '#lib/records/public.ts';
import { readableSnippet } from '#lib/records/seo.ts';
import { date, excerpt, joinId, NAME, readableText, source, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research work on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function RecordOpenGraphImage({ params }: { params: Promise<{ prefix: string; suffix: string }> }) {
	const id = joinId(await params);
	const record = await recordPreview(await db(), id).catch(() => null);

	const title = record ? truncate(readableText(record.title) || String(record.title ?? id), 150) : truncate(id, 80);
	const authors = record?.authors ? truncate(record.authors.join(', '), 100) + (record.remaining ? ` and ${record.remaining} more` : '') : '';
	const kicker = record ? [source(record.source).name, record.subject, record.published && date(record.published)].filter(Boolean).join('  ·  ') : '';

	const formalUrls = Array.isArray(record?.formalizations) ? record.formalizations.filter((u): u is string => typeof u === 'string') : [];
	const citations = Number(record?.citations ?? 0);
	const discussed = Number(record?.discussed ?? 0);
	const facts: OgFact[] = [];
	if (record?.withdrawn) facts.push({ label: 'Withdrawn', icon: 'cross', tone: 'warn' });
	if (record?.verified) {
		const by = formalUrls.some((u) => /prove2\.me\//i.test(u)) ? 'Verified on Prove2Me' : formalUrls.some((u) => /palomar-registry\.org\//i.test(u)) ? 'Verified on Palomar' : 'Machine-checked';
		facts.push({ label: by, icon: 'check', tone: 'accent' });
	} else if (record?.formalized) facts.push({ label: 'Lean', icon: 'lean', tone: 'accent' });
	if (record?.disputed) facts.push({ label: 'Debated', icon: 'question', tone: 'warn' });
	if (record?.origin === 'ai-generated') facts.push({ label: 'AI-generated', icon: 'chip' });
	if (discussed > 0) facts.push({ value: discussed.toLocaleString('en'), label: discussed === 1 ? 'response' : 'responses' });
	if (citations > 0) facts.push({ value: citations.toLocaleString('en'), label: citations === 1 ? 'citation' : 'citations' });

	// The months are decoration: without them the count still stands.
	const cited = citations > 0 ? await publicFeedCards([id]).then((cards) => cards.get(id)?.citedMonths, () => undefined) : undefined;
	const months = recentMonths().map((month) => cited?.[month] ?? 0);

	return new ImageResponse(
		<OgSheet
			kicker={kicker}
			title={title}
			byline={authors}
			facts={facts.slice(0, 5)}
			bars={facts.length <= 4 && months.filter(Boolean).length > 1 ? months : undefined}
			text={record ? readableSnippet(excerpt(record.summary ?? ''), 700) : `Not in the index yet. Search ${NAME}, or submit it.`}
		/>,
		{ ...size, ...(await ogOptions(record ? 'records' : null)) },
	);
}
