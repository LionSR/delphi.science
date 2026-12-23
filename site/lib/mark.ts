// The drawing of Delphi: a temple whose columns are a person and AI agents. The header, the browser tab, the home-page
// picture, the link previews and the README are all made from these shapes. docs/design-system.md describes them.
// Each drawing is one path with the nonzero fill rule: shapes run clockwise, and what is cut out of them runs the other way.

type Head = { x: number; top: number; size: number };

const n = (v: number) => String(Math.round(v * 100) / 100);
const p = (strings: TemplateStringsArray, ...values: number[]) => strings.reduce((s, part, i) => s + n(values[i - 1]) + part);

const disc = (x: number, y: number, r: number) => p`M${x - r} ${y}a${r} ${r} 0 1 1 ${2 * r} 0a${r} ${r} 0 1 1 ${-2 * r} 0z`;
const hole = (x: number, y: number, r: number) => p`M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
const box = (x: number, y: number, w: number, h: number, r: number) =>
	p`M${x + r} ${y}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${h - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}h${2 * r - w}a${r} ${r} 0 0 1 ${-r} ${-r}v${2 * r - h}a${r} ${r} 0 0 1 ${r} ${-r}z`;
/** A column from the neck of its figure down to `foot`, with shoulders rounded by `r`. */
const column = ({ x, top, size }: Head, foot: number, r: number) => {
	const w = size * 0.667;
	const y = top + size * 1.2;
	return p`M${x - w / 2} ${foot}V${y + r}a${r} ${r} 0 0 1 ${r} ${-r}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}V${foot}z`;
};
const slit = (x: number, y: number, w: number, h: number) => p`M${x} ${y}v${h}h${w}v${-h}z`;

/** A person: a round head and round shoulders. Neither figure has eyes: two holes in a white head look like a ghost. */
const person = (h: Head, foot: number) => disc(h.x, h.top + h.size / 2, h.size * 0.52) + column(h, foot, h.size * 0.24);
/** An AI agent: a square head with a visor, and square shoulders. */
const agent = (h: Head, foot: number) =>
	box(h.x - h.size / 2, h.top, h.size, h.size, h.size * 0.2) + slit(h.x - h.size * 0.3, h.top + h.size * 0.38, h.size * 0.6, h.size * 0.22) + column(h, foot, h.size * 0.08);

/** The gable from `x` to `x + w`, with its ridge at `top` and its lower edge at `y`. */
function roof(x: number, w: number, top: number, y: number) {
	const c = x + w / 2;
	const slope = (y - top - 1) / (w / 2);
	return p`M${c - 1} ${top + slope}Q${c} ${top - slope * 0.2} ${c + 1} ${top + slope}L${x + w - 0.6} ${y - 1.2}Q${x + w} ${y - 0.9} ${x + w} ${y - 0.5}Q${x + w} ${y} ${x + w - 0.6} ${y}H${x + 0.6}Q${x} ${y} ${x} ${y - 0.5}Q${x} ${y - 0.9} ${x + 0.6} ${y - 1.2}z`;
}
/** The step the columns stand on. */
const step = (x: number, w: number, y: number, h = 2) => box(x, y, w, h, 0.7);

/** On a grid of 32 with the columns on even units, so that the mark is sharp at 16 px too. */
const HEAD = { top: 12, size: 6 };
const temple = (left: string, middle: string) => roof(1, 30, 2, 10) + left + middle + agent({ x: 26, ...HEAD }, 28.5) + step(1, 30, 28);

/** The mark: a person between two agents, who carry the roof together. */
export const MARK = temple(agent({ x: 6, ...HEAD }, 28.5), person({ x: 16, ...HEAD }, 28.5));
/** The mark with room for an icon in the middle, 12 units square from (10, 13.5). */
export const TEMPLE = temple(person({ x: 6, ...HEAD }, 28.5), '');

/** A speech bubble around `x`, with its tail towards the speaker: -1 to the left, 1 to the right. */
const bubble = (x: number, y: number, side: 1 | -1) =>
	box(x - 5.5, y, 11, 8, 2) + (side < 0 ? p`M${x - 4} ${y + 7}h4l-4.5 4z` : p`M${x} ${y + 7}h4l.5 4z`);
const dots = (x: number, y: number) => [-2.6, 0, 2.6].map((d) => hole(x + d, y, 0.8)).join('');
const tick = (x: number, y: number) => p`M${x - 2.9} ${y + 0.6}l2.1 2.1l4 -4l-1.1 -1.1l-2.9 2.9l-1 -1z`;
/** A sheet of paper with its corner cut and lines of text. */
const sheet = (x: number, y: number, w: number, h: number) =>
	p`M${x} ${y + 1}a1 1 0 0 1 1 -1h${w - 5}l4 4v${h - 4}h${-w}z` + [6, 9, 12].map((d, i) => slit(x + 2.6, y + d, w - (i === 2 ? 8 : 5.2), 1.2)).join('');

export const SCENE_LABEL = 'A person and an AI agent talk about a paper in the temple of Delphi';
/** The home-page picture, 72 by 36: the mark's temple opened wide, and in it a person and an agent talking about a paper. */
export const SCENE = {
	temple: roof(1, 70, 1, 11) + person({ x: 7, top: 13, size: 7 }, 33.5) + agent({ x: 65, top: 13, size: 7 }, 33.5) + step(1, 70, 33),
	inside: sheet(29.5, 15.5, 13, 16.5) + bubble(20, 15, -1) + dots(20, 19) + bubble(52, 15, 1) + tick(52, 19),
};

/** Someone seated: the same two heads, with wide shoulders. `top` is the top of the head and `foot` the end of the body. */
export const seated = (kind: 'person' | 'agent', { x, top, size }: Head, foot: number) => {
	const y = top + size * 1.14;
	const w = size * 1.72;
	const r = size * (kind === 'person' ? 0.6 : 0.16);
	const head = kind === 'person'
		? disc(x, top + size / 2, size * 0.52)
		: box(x - size / 2, top, size, size, size * 0.2) + slit(x - size * 0.3, top + size * 0.38, size * 0.6, size * 0.22);
	const b = size * 0.16;
	return head + p`M${x - w / 2} ${foot - b}V${y + r}a${r} ${r} 0 0 1 ${r} ${-r}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}V${foot - b}a${b} ${b} 0 0 1 ${-b} ${b}h${2 * b - w}a${b} ${b} 0 0 1 ${-b} ${-b}z`;
};
/** The paper of the scene, `unit` times as large, with its middle at `x`. */
export const paper = (x: number, y: number, unit: number) =>
	p`M${x - 6.5 * unit} ${y + unit}a${unit} ${unit} 0 0 1 ${unit} ${-unit}h${8 * unit}l${4 * unit} ${4 * unit}v${12.5 * unit}h${-13 * unit}z` +
	[6, 9, 12].map((d, i) => slit(x - 3.9 * unit, y + d * unit, (i === 2 ? 5 : 7.8) * unit, 1.2 * unit)).join('');
