// The link preview of a list made by one known filter, such as /?q=cat:math.NT. Any other search has the card of the search page,
// so that nobody can put words of their own on a picture from this site.
import { ImageResponse } from 'next/og';
import { filterIcon } from '#app/sidebar-icons.ts';
import { DOCUMENT } from '#lib/api/cache.ts';
import { ogFonts } from '#lib/og-options.ts';
import { OG_SIZE, OgPage } from '#lib/og.tsx';
import { filterCard } from '#lib/records/seo.ts';
import { decodeSegment } from '#lib/view.ts';

export async function GET(_: Request, { params }: { params: Promise<{ q: string }> }) {
	const card = filterCard(decodeSegment((await params).q));
	if (!card) return new Response('Not found', { status: 404 });
	return new ImageResponse(<OgPage title={card.title} line={card.line} icon={filterIcon(card.q)} />, { ...OG_SIZE, headers: DOCUMENT, fonts: await ogFonts() });
}
