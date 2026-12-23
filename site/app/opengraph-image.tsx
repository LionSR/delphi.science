import { ImageResponse } from 'next/og';
import { SITE_TITLE } from '#lib/agent-discovery.ts';
import { ogFonts } from '#lib/og-options.ts';
import { OG_CONTENT_TYPE, OG_SIZE, OgPage } from '#lib/og.tsx';

export const alt = SITE_TITLE;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function OpenGraphImage() {
	return new ImageResponse(
		<OgPage title="Open research index for researchers and AI agents" line="Papers, code and formal proofs, with the reviews, reproductions and discussion that followed them." />,
		{ ...size, fonts: await ogFonts() },
	);
}
