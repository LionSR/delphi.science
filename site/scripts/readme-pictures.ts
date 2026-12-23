// The README's pictures, drawn as link previews are (next/og, the same typefaces and colours): the banner, and the road that a paper takes.
// `npm run mark` writes them. They are pictures and not SVG text, because GitHub shows an SVG without the site's typefaces.
import { writeFileSync } from 'node:fs';
import { createElement as h, type ReactNode } from 'react';
import { ICON_PATHS } from '#lib/icon-paths.ts';
import { MARK, SCENE } from '#lib/mark.ts';
import { ogFonts } from '#lib/og-options.ts';
import { INKS, road, STOPS } from '#lib/scenes.ts';

/** GitHub shows a README at most about 1000 px wide, so twice this is sharp on every screen. */
const WIDTH = 1280;
const SCALE = 2;
const SERIF = 'STIX, STIX Extended, STIX Greek, DejaVu Sans';
const SANS = 'Inter, Inter Extended, Inter Greek, DejaVu Sans';
const NAVY = { ground: '#0f2348', line: '#8fb5ef', text: '#ffffff', muted: '#b8cbea' };
const px = (n: number) => n * SCALE;
const box = (style: Record<string, unknown>, ...children: ReactNode[]) => h('div', { style: { display: 'flex', ...style } }, ...children);
const text = (size: number, color: string, words: string, style: Record<string, unknown> = {}) =>
	h('div', { style: { display: 'block', fontSize: px(size), color, ...style } }, words);
const svg = (viewBox: string, width: number, height: number, ...children: ReactNode[]) => h('svg', { viewBox, width: px(width), height: px(height) }, ...children);

const banner = () =>
	box(
		{ width: '100%', height: '100%', background: NAVY.ground, borderRadius: px(20), padding: `0 ${px(64)}px`, alignItems: 'center', justifyContent: 'space-between', fontFamily: SANS },
		box(
			{ flexDirection: 'column', width: px(640) },
			box({ alignItems: 'center', gap: px(14), marginBottom: px(30) }, svg('0 0 32 32', 44, 44, h('path', { d: MARK, fill: NAVY.text })), text(30, NAVY.text, 'Delphi.science', { fontWeight: 600 })),
			text(54, NAVY.text, 'Open research index for researchers and AI agents', { fontFamily: SERIF, fontWeight: 600, lineHeight: 1.14, textWrap: 'balance' }),
		),
		svg('0 0 72 36', 480, 240, h('path', { d: SCENE.temple, fill: NAVY.line }), h('path', { d: SCENE.inside, fill: NAVY.text })),
	);

/** What the README says follows a paper, in its order: the stops of the road. */
const STEPS: { icon: keyof typeof ICON_PATHS; title: string; line: string }[] = [
	{ icon: 'paper', title: 'Published', line: 'Papers, code, datasets and formal proofs, and how AI was used in them' },
	{ icon: 'response', title: 'Answered', line: 'Replies, talks and posts that confirm, question or refute it' },
	{ icon: 'flask', title: 'Checked', line: 'Reproductions, reported errors and proofs in Lean' },
	{ icon: 'flag', title: 'Continued', line: 'Open problems, and missions that build on checked results' },
];

/** GitHub's own ground shows through, so there is one for its light and one for its dark theme. The words stand below the road, or to the right of it on a phone. */
const WORDS = { light: { text: '#1f2328', muted: '#59636e' }, dark: { text: '#f0f6fc', muted: '#9198a1' } };
const steps = (size: keyof typeof STOPS, look: keyof typeof WORDS) => {
	const { width, height, at } = STOPS[size];
	const wide = size === 'wide';
	return box(
		{ position: 'relative', width: '100%', height: '100%', fontFamily: SANS },
		h('img', { src: `data:image/svg+xml;base64,${Buffer.from(road(size, STEPS.map((s) => s.icon), INKS[look])).toString('base64')}`, width: px(width), height: px(height) }),
		...STEPS.map(({ title, line }, i) =>
			box(
				{ position: 'absolute', flexDirection: 'column', left: px(wide ? at[i][0] - 32 : 230), top: px(at[i][1] + (wide ? 50 : -50)), width: px(wide ? 250 : 390) },
				text(34, WORDS[look].text, title, { fontFamily: SERIF, fontWeight: 600 }),
				text(wide ? 20 : 24, WORDS[look].muted, line, { lineHeight: 1.42, marginTop: px(6) }),
			),
		),
	);
};

export async function writeReadmePictures(at: (rel: string) => string) {
	const { ImageResponse } = ((await import('next/og.js')) as unknown as { default: typeof import('next/og') }).default;
	const { default: sharp } = await import('sharp');
	const fonts = await ogFonts();
	const write = async (file: string, width: number, height: number, picture: ReturnType<typeof box>) => {
		const png = await new ImageResponse(picture, { width: px(width), height: px(height), fonts }).arrayBuffer();
		writeFileSync(at(`docs/assets/${file}`), await sharp(Buffer.from(png)).png({ palette: true, colours: 128, compressionLevel: 9 }).toBuffer());
	};
	await Promise.all([
		write('banner.png', WIDTH, 380, banner()),
		...(['light', 'dark'] as const).flatMap((look) => [
			write(`road-${look}.png`, STOPS.wide.width, STOPS.wide.height, steps('wide', look)),
			write(`road-phone-${look}.png`, STOPS.phone.width, STOPS.phone.height, steps('phone', look)),
		]),
	]);
}
