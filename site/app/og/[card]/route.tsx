// The link previews of the site's own pages (lib/og-cards.ts), drawn once at build time.
import { ImageResponse } from 'next/og';
import { CARD_FILES, cardByFile } from '#lib/og-cards.ts';
import { ogFonts } from '#lib/og-options.ts';
import { OG_SIZE, OgPage } from '#lib/og.tsx';

export const dynamic = 'force-static';
export const dynamicParams = false;
export const generateStaticParams = () => CARD_FILES.map((card) => ({ card }));

export async function GET(_: Request, { params }: { params: Promise<{ card: string }> }) {
	const card = cardByFile((await params).card);
	if (!card) return new Response('Not found', { status: 404 });
	return new ImageResponse(<OgPage {...card} />, { ...OG_SIZE, fonts: await ogFonts() });
}
