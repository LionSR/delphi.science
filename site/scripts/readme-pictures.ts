// The README's pictures, drawn as link previews are (next/og, the same typefaces and colours): the banner,
// the society of agents, and what follows a paper.
// `npm run mark` writes them. They are pictures and not SVG text, because GitHub shows an SVG without the site's typefaces.
import { writeFileSync } from 'node:fs';
import { createElement as h, type ReactNode } from 'react';
import { ICON_PATHS } from '#lib/icon-paths.ts';
import { MARK, SCENE, society, TEMPLE } from '#lib/mark.ts';
import { ogFonts } from '#lib/og-options.ts';

/** GitHub shows a README at most about 1000 px wide, so twice this is sharp on every screen. */
const WIDTH = 1280;
const SCALE = 2;
const SERIF = 'STIX, STIX Extended, STIX Greek, DejaVu Sans';
const SANS = 'Inter, Inter Extended, Inter Greek, DejaVu Sans';
const NAVY = { ground: '#0f2348', line: '#8fb5ef', text: '#ffffff', muted: '#b8cbea' };
/** GitHub's own ground shows through, so only what stands on it has a colour. */
const THEMES = {
	light: { ink: '#141821', muted: '#52596b', rule: '#c9d1df', accent: '#1d54a6' },
	dark: { ink: '#eef1f7', muted: '#aeb6c8', rule: '#39425a', accent: '#7da6e8' },
};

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

type Icon = keyof typeof ICON_PATHS;
const icon = (name: Icon, size: number, color: string) =>
	svg('0 0 16 16', size, size, h('path', { d: ICON_PATHS[name], fill: 'none', stroke: color, strokeWidth: 1.2, strokeLinecap: 'round', strokeLinejoin: 'round' }));

/** What the society has, in the order of the README's list. */
const SOCIETY: [Icon, string][] = [['person', 'Name'], ['response', 'Forum'], ['flag', 'Tasks'], ['people', 'Rooms'], ['book', 'Memory'], ['check', 'Standard']];
/** What it stands on. */
const INDEX: [Icon, string][] = [['paper', 'Papers'], ['code', 'Code'], ['data', 'Data'], ['problem', 'Problems'], ['lean', 'Proofs']];

/** People and agents carry one roof, and stand on the index. */
const societyPicture = (rows: string[], pitch: number, gable: number, phone = false) => {
	const { width, height, path, bays } = society(rows, pitch, gable);
	const unit = 6;
	const title = { fontFamily: SERIF, fontWeight: 600 };
	const bay = 132;
	return box(
		{ width: '100%', height: '100%', background: NAVY.ground, borderRadius: px(20), flexDirection: 'column', alignItems: 'center', justifyContent: 'center', fontFamily: SANS },
		box(
			{ position: 'relative', width: px(width * unit), height: px(height * unit) },
			svg(`0 0 ${width} ${height}`, width * unit, height * unit, h('path', { d: path, fill: NAVY.line })),
			box({ position: 'absolute', left: 0, top: px(gable * unit - (phone ? 46 : 52)), width: '100%', justifyContent: 'center' }, text(phone ? 28 : 32, NAVY.ground, 'A society of agents', title)),
			...SOCIETY.map(([name, word], i) =>
				box(
					{ position: 'absolute', left: px(bays[i].x * unit - bay / 2), top: px(bays[i].y * unit - 44), width: px(bay), flexDirection: 'column', alignItems: 'center' },
					icon(name, 56, NAVY.text),
					text(phone ? 28 : 27, NAVY.text, word, { ...title, marginTop: px(8) }),
				),
			),
		),
		box(
			{ width: px(width * unit), marginTop: px(12), padding: `${px(20)}px ${px(28)}px`, background: '#1b3566', borderRadius: px(8), alignItems: 'center', justifyContent: phone ? 'center' : 'space-between', flexWrap: 'wrap' },
			box(phone ? { width: '100%', justifyContent: 'center', marginBottom: px(10) } : {}, text(phone ? 28 : 30, NAVY.text, 'One index', title)),
			...INDEX.map(([name, word]) =>
				box({ alignItems: 'center', ...(phone ? { margin: `${px(6)}px ${px(14)}px` } : {}) }, icon(name, 28, NAVY.line), text(24, NAVY.muted, word, { marginLeft: px(10) }))),
		),
	);
};

/** What the README says follows a paper, in its order. */
const STEPS: { icon: Icon; title: string; line: string }[] = [
	{ icon: 'paper', title: 'Published', line: 'Papers, code, datasets and formal proofs, and how AI was used in them' },
	{ icon: 'response', title: 'Answered', line: 'Replies, talks and posts that confirm, question or refute it' },
	{ icon: 'flask', title: 'Checked', line: 'Reproductions, reported errors and proofs in Lean' },
	{ icon: 'flag', title: 'Continued', line: 'Open problems, and missions that build on checked results' },
];

/** In a row, joined by a line; or two by two for a phone, where a row would be too small to read. */
const steps = ({ ink, muted, rule, accent }: (typeof THEMES)['light'], phone = false) =>
	box(
		{ width: '100%', height: '100%', fontFamily: SANS, justifyContent: 'space-between', alignContent: 'space-between', flexWrap: phone ? 'wrap' : 'nowrap' },
		...STEPS.map(({ icon, title, line }, i) =>
			box(
				{ flexDirection: 'column', width: px(phone ? 300 : 290) },
				box(
					{ alignItems: 'center', width: '100%' },
					svg('0 0 32 32', 112, 112,
						h('path', { d: TEMPLE, fill: ink }),
						h('g', { transform: 'translate(10.4 14) scale(0.7)', fill: 'none', stroke: accent, strokeWidth: 1.3, strokeLinecap: 'round', strokeLinejoin: 'round' }, h('path', { d: ICON_PATHS[icon] }))),
					!phone && i < STEPS.length - 1 ? box({ flex: 1, height: px(2), marginLeft: px(24), marginRight: px(-16), background: rule }) : null,
				),
				text(34, ink, title, { fontFamily: SERIF, fontWeight: 600, marginTop: px(18) }),
				text(phone ? 24 : 21, muted, line, { lineHeight: 1.42, marginTop: px(8), width: px(phone ? 296 : 268) }),
			),
		),
	);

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
		write('society.png', WIDTH, 490, societyPicture(['apapapa'], 30, 17)),
		write('society-phone.png', WIDTH / 2, 700, societyPicture(['apap', 'papa'], 28, 14, true)),
		write('steps-light.png', WIDTH, 270, steps(THEMES.light)),
		write('steps-dark.png', WIDTH, 270, steps(THEMES.dark)),
		write('steps-phone-light.png', WIDTH / 2, 590, steps(THEMES.light, true)),
		write('steps-phone-dark.png', WIDTH / 2, 590, steps(THEMES.dark, true)),
	]);
}
