// The society of agents: a theatre, as there is one at Delphi, where agents and people sit in rows around a paper that two
// of them discuss. It has no words in it, so it is an SVG file (`npm run mark` writes it, for the README).
import { ICON_PATHS } from './icon-paths.ts';
import { paper, seated } from './mark.ts';

const NAVY = '#0f2348';
const LIGHT = '#8fb5ef';
const WHITE = '#ffffff';
const ACCENT = '#1d54a6';

type Speaker = { seat: number; side: 1 | -1; icon: keyof typeof ICON_PATHS };
type Theatre = {
	width: number;
	height: number;
	/** The first row: how far its seats are from the middle of the lower edge, across and up. */
	first: [number, number];
	/** From one row to the next. */
	next: [number, number];
	/** The size of a head in the rows, and from one seat to the next. */
	head: number;
	gap: number;
	/** The two on the stage: the size of their heads, and how far they stand from the paper. */
	stage: { head: number; from: number; paper: number };
	/** In the last row, counted from the left. */
	speakers: Speaker[];
};

export const WIDE: Theatre = {
	width: 1280, height: 536, first: [276, 196], next: [90, 56], head: 36, gap: 78,
	stage: { head: 64, from: 124, paper: 7 },
	speakers: [{ seat: 4, side: -1, icon: 'question' }, { seat: 8, side: -1, icon: 'flask' }, { seat: 13, side: 1, icon: 'check' }, { seat: 17, side: 1, icon: 'flag' }],
};
export const PHONE: Theatre = {
	width: 640, height: 640, first: [200, 214], next: [80, 76], head: 38, gap: 84,
	stage: { head: 60, from: 106, paper: 6.4 },
	speakers: [{ seat: 7, side: -1, icon: 'question' }, { seat: 11, side: 1, icon: 'check' }],
};
const ROWS = 4;

const n = (v: number) => String(Math.round(v * 10) / 10);
const mix = (a: string, b: string, t: number) =>
	`#${[1, 3, 5].map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - t) + parseInt(b.slice(i, i + 2), 16) * t).toString(16).padStart(2, '0')).join('')}`;

/** Seats at equal distances along half an ellipse, from the left end to the right. An even row has a seat in the middle. */
export function seats(rx: number, ry: number, gap: number, even: boolean) {
	const at = (k: number) => [-rx * Math.cos((Math.PI * k) / 1000), -ry * Math.sin((Math.PI * k) / 1000)] as const;
	const along = [0];
	for (let k = 1; k <= 1000; k++) along.push(along[k - 1] + Math.hypot(at(k)[0] - at(k - 1)[0], at(k)[1] - at(k - 1)[1]));
	let count = Math.round(along[1000] / gap);
	if ((count % 2 === 0) !== even) count++;
	return Array.from({ length: count + 1 }, (_, i) => at(along.findIndex((d) => d >= (along[1000] * i) / count - 1e-6)));
}

/** A bubble above (x, y), which its tail points at, to the right of it or to the left. */
function speech(x: number, y: number, { side, icon }: Speaker) {
	const [w, h, r] = [62, 48, 13];
	const left = x + side * 20 - w / 2;
	const top = y - h - 14;
	const tail = side > 0 ? [x + 18, x + 3] : [x - 3, x - 18];
	return `<path fill="${WHITE}" d="M${n(left + r)} ${n(top)}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${h - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}H${n(tail[0])}L${n(x)} ${n(y)}L${n(tail[1])} ${n(top + h)}H${n(left + r)}a${r} ${r} 0 0 1 ${-r} ${-r}v${2 * r - h}a${r} ${r} 0 0 1 ${r} ${-r}z"/>
<path transform="translate(${n(left + w / 2 - 14)} ${n(top + h / 2 - 14)}) scale(1.75)" fill="none" stroke="${ACCENT}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" d="${ICON_PATHS[icon]}"/>`;
}

export function societySvg({ width, height, first, next, head, gap, stage, speakers }: Theatre) {
	const cx = width / 2;
	/** Where the heads of the lowest seats are. Their shoulders run off the lower edge. */
	const cy = height - head * 1.6;
	const tier = (row: number, colour: string) => {
		const [rx, ry] = [0, 1].map((i) => first[i] + next[i] * (row + 0.62));
		return `<path fill="${colour}" d="M${n(cx - rx)} ${height}V${n(cy)}a${n(rx)} ${n(ry)} 0 0 1 ${n(2 * rx)} 0V${height}z"/>`;
	};
	const parts: string[] = [];
	const said: string[] = [];
	for (let row = ROWS - 1; row >= 0; row--) {
		const ground = mix(NAVY, LIGHT, 0.16 - 0.03 * row);
		parts.push(tier(row, ground));
		const places = seats(first[0] + next[0] * row, first[1] + next[1] * row, gap, row % 2 === 0);
		const people = places.map(([dx, dy], i) => {
			const [x, y] = [cx + dx, cy + dy - head * 0.62];
			const speaker = row === ROWS - 1 ? speakers.find((s) => s.seat === i) : undefined;
			if (speaker) said.push(speech(x, y - 6, speaker));
			/** Not so low that a shoulder shows through the visor of the one in front, but the lowest run off the edge. */
			const foot = y + head * (dy > -1 ? 2.4 : 2);
			const fromMiddle = Math.abs(i - (places.length - 1) / 2);
			const kind = (Math.floor(fromMiddle) + row) % 3 === 1 ? 'person' : 'agent';
			return { y, svg: `<path fill="${speaker ? LIGHT : mix(NAVY, LIGHT, 1 - 0.15 * row)}" stroke="${ground}" stroke-width="${n(head * 0.14)}" paint-order="stroke" d="${seated(kind, { x, top: y, size: head }, foot)}"/>` };
		});
		// The lower ones are nearer, so they are drawn over the higher ones.
		parts.push(...people.sort((a, b) => a.y - b.y).map((s) => s.svg));
	}
	parts.push(tier(-1, NAVY), ...said);
	const top = height - stage.head * 2.14;
	parts.push(`<path fill="${WHITE}" d="${seated('person', { x: cx - stage.from, top, size: stage.head }, height)}${seated('agent', { x: cx + stage.from, top, size: stage.head }, height)}${paper(cx, height - stage.paper * 24, stage.paper)}"/>`);
	return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">
<title>A society of agents</title>
<clipPath id="frame"><rect width="${width}" height="${height}" rx="20"/></clipPath>
<g clip-path="url(#frame)">
<rect width="${width}" height="${height}" fill="${NAVY}"/>
${parts.join('\n')}
</g>
</svg>
`;
}
