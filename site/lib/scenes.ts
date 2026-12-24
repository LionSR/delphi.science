// The places of Delphi, one for each part of the site: the theatre for the community, the stadium for work that many
// take on, the treasuries for what is kept, the road that joins them, and the temple for the home page and all the rest. They are drawn as the icons are, in lines of one
// width on no ground of their own, and the people and agents have the heads of the mark. docs/design-system.md says which page has which.
import { ICON_PATHS } from './icon-paths.ts';

type Icon = keyof typeof ICON_PATHS;
type Kind = 'person' | 'agent';
type Point = readonly [x: number, y: number];
/** The colours of a scene: the place, those who are in it, and what they work on. */
export type Ink = { place: string; people: string; work: string };
export const INKS = {
	page: { place: 'var(--place)', people: 'var(--ink)', work: 'var(--accent)' },
	light: { place: '#a3b4d0', people: '#141821', work: '#1d54a6' },
	dark: { place: '#4d6186', people: '#eef1f7', work: '#7da6e8' },
	navy: { place: '#5a7fbd', people: '#ffffff', work: '#8fb5ef' },
} satisfies Record<string, Ink>;

const LINE = 1.6;
const n = (v: number) => String(Math.round(v * 100) / 100);
const rounded = (x: number, y: number, w: number, h: number, r: number) =>
	`M${n(x + r)} ${n(y)}h${n(w - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}v${n(h - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(r)}h${n(2 * r - w)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(-r)}v${n(2 * r - h)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}z`;
const round = (x: number, y: number, rx: number, ry = rx) => `M${n(x - rx)} ${n(y)}a${n(rx)} ${n(ry)} 0 1 1 ${n(2 * rx)} 0a${n(rx)} ${n(ry)} 0 1 1 ${n(-2 * rx)} 0z`;

/** Something in front of the place: its outline, the lines inside it, and an icon of the site. */
type Thing = { colour: keyof Ink; outline: string; inside?: string; icon?: [name: Icon, x: number, y: number, size: number] };

/** `s` is the size of the head, and (x, y) the middle of the feet. Someone in a seat shows less of the body. */
function figure(kind: Kind, x: number, y: number, s: number, seated = false): Thing {
	const [half, body, gap] = [s * 0.68, s * (seated ? 0.95 : 1.55), s * 0.24];
	const r = half * (kind === 'person' ? 0.8 : 0.35);
	const top = y - body - gap - s;
	return {
		colour: 'people',
		outline: `${kind === 'person' ? round(x, top + s / 2, s / 2) : rounded(x - s / 2, top, s, s, s * 0.24)}M${n(x - half)} ${n(y)}V${n(y - body + r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}h${n(2 * (half - r))}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}V${n(y)}z`,
		inside: kind === 'agent' ? `M${n(x - s * 0.18)} ${n(top + s * 0.5)}h${n(s * 0.36)}` : '',
	};
}

/** A sheet with a folded corner, `w` wide. (x, y) is the middle of its lower edge. */
function paper(x: number, y: number, w: number): Thing {
	const [h, fold, left] = [w * 1.28, w * 0.3, x - w / 2];
	return {
		colour: 'work',
		outline: `M${n(left)} ${n(y)}v${n(-h)}h${n(w - fold)}l${n(fold)} ${n(fold)}v${n(h - fold)}z`,
		inside: `M${n(left + w - fold)} ${n(y - h)}v${n(fold)}h${n(fold)}M${n(left + w * 0.25)} ${n(y - h * 0.52)}h${n(w * 0.5)}M${n(left + w * 0.25)} ${n(y - h * 0.28)}h${n(w * 0.3)}`,
	};
}

/** A bubble whose tail points at (x, y), to the right of it (1) or to the left (-1). */
function speech(x: number, y: number, side: 1 | -1, icon: Icon, w: number): Thing {
	const [h, r] = [w * 0.8, w * 0.24];
	const [left, top] = [x + side * w * 0.3 - w / 2, y - h - w * 0.24];
	const tail = side > 0 ? [x + w * 0.28, x + w * 0.04] : [x - w * 0.04, x - w * 0.28];
	return {
		colour: 'work',
		outline: `M${n(left + r)} ${n(top)}h${n(w - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}v${n(h - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(r)}H${n(tail[0])}L${n(x)} ${n(y)}L${n(tail[1])} ${n(top + h)}H${n(left + r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(-r)}v${n(2 * r - h)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}z`,
		icon: [icon, left + w / 2, top + h / 2, w * 0.56],
	};
}

/** A small temple, `w` wide, on its steps at (x, y). */
function temple(x: number, y: number, w: number): string {
	const u = w / 20;
	const [left, top] = [x - w / 2, y - 20 * u];
	const columns = [2.4, 5.4].flatMap((d) => [left + d * u, left + w - d * u]).map((cx) => `M${n(cx)} ${n(top + 7.4 * u)}V${n(y - 1.8 * u)}`).join('');
	return `M${n(left)} ${n(top + 5 * u)}L${n(x)} ${n(top)}L${n(left + w)} ${n(top + 5 * u)}zM${n(left + 0.8 * u)} ${n(top + 7.4 * u)}h${n(w - 1.6 * u)}${columns}M${n(left)} ${n(y)}v${n(-1.8 * u)}h${n(w)}v${n(1.8 * u)}z`;
}

/** The lines of the place stop just before the things in front of it. */
function scene(width: number, height: number, ink: Ink, place: string, things: Thing[], line = LINE, clear = '') {
	const draw = ({ colour, outline, inside = '', icon }: Thing) => {
		const path = `<path stroke="${ink[colour]}" d="${outline}${inside}"/>`;
		if (!icon) return path;
		const [name, x, y, size] = icon;
		return `${path}<path stroke="${ink[colour]}" stroke-width="${n((line * 16) / size)}" transform="translate(${n(x - size / 2)} ${n(y - size / 2)}) scale(${n(size / 16)})" d="${ICON_PATHS[name]}"/>`;
	};
	return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" fill="none" stroke-width="${line}" stroke-linecap="round" stroke-linejoin="round">
<mask id="behind" maskUnits="userSpaceOnUse" x="0" y="0" width="${width}" height="${height}"><path fill="#fff" d="M0 0h${width}v${height}H0z"/><path fill="#000" stroke="#000" stroke-width="${line * 5}" d="${clear}${things.map((t) => t.outline).join('')}"/></mask>
<path mask="url(#behind)" stroke="${ink.place}" d="${place}"/>
${things.map(draw).join('\n')}
</svg>
`;
}

type Theatre = {
	width: number;
	height: number;
	/** The stage is an ellipse: half its width, half its height and its middle. Each row is that much wider, taller and higher. */
	stage: [rx: number, ry: number, y: number];
	row: [rx: number, ry: number, up: number];
	/** Rows with someone in them, and at which angles, in degrees from the left. */
	seats: [row: number, angles: number[]][];
	/** The size of a head in a seat, and of the two on the stage. */
	size: [number, number];
	/** Which of those in the seats speak, counted from the left of the first row above. */
	speakers: [seat: number, side: 1 | -1, icon: Icon][];
};
const THEATRES = {
	wide: { width: 560, height: 236, stage: [92, 24, 196], row: [48, 15, 18], seats: [[3, [29, 52, 78, 102, 128, 151]], [1, [38, 142]]], size: [15, 22], speakers: [[1, -1, 'question'], [4, 1, 'check']] },
	phone: { width: 300, height: 250, stage: [62, 22, 214], row: [26, 16, 21], seats: [[3, [36, 72, 108, 144]], [1, [46, 134]]], size: [14, 19], speakers: [[1, -1, 'question'], [2, 1, 'check']] },
	small: { width: 240, height: 150, stage: [54, 15, 126], row: [20, 9, 12], seats: [[3, [34, 70, 110, 146]]], size: [10.5, 14.5], speakers: [[1, -1, 'question'], [2, 1, 'check']] },
} satisfies Record<string, Theatre>;

/** Agents and people around a paper that two of them discuss. */
export function theatre(size: keyof typeof THEATRES, ink: Ink) {
	const { width, height, stage, row: step, seats, size: [seat, main], speakers }: Theatre = THEATRES[size];
	const x = width / 2;
	const at = (row: number, degrees: number): Point => {
		const a = (degrees * Math.PI) / 180;
		return [x - (stage[0] + step[0] * row) * Math.cos(a), stage[2] - step[2] * row - (stage[1] + step[1] * row) * Math.sin(a)];
	};
	/** The rows open like a fan, and end before they turn back. */
	const [start, end] = [16, 164];
	const rows = [1, 2, 3].map((row) => `M${at(row, start).map(n).join(' ')}A${n(stage[0] + step[0] * row)} ${n(stage[1] + step[1] * row)} 0 0 1 ${at(row, end).map(n).join(' ')}`);
	const sides = [start, end].map((a) => `M${at(1, a).map(n).join(' ')}L${at(3, a).map(n).join(' ')}`);
	const people = seats.flatMap(([row, angles]) => angles.map((a, i): [Kind, Point] => [(i + row) % 3 === 1 ? 'person' : 'agent', at(row, a)]));
	const foot = stage[2] + stage[1] * 0.35;
	/** No line of the rows shows between the two on the stage and their paper. */
	const clear = rounded(x - main * 2.2, foot - main * 2.9, main * 4.4, main * 2.6, main * 0.5);
	return scene(width, height, ink, round(x, stage[2], stage[0], stage[1]) + rows.join('') + sides.join(''), [
		...people.map(([kind, [px, py]]) => figure(kind, px, py + seat * 0.3, seat, true)),
		...speakers.map(([i, side, icon]) => speech(people[i][1][0], people[i][1][1] - seat * 2.15, side, icon, seat * 1.75)),
		figure('person', x - main * 1.85, foot, main), figure('agent', x + main * 1.85, foot, main), paper(x, foot, main * 1.45),
	], LINE, clear);
}

const [WIDTH, HEIGHT] = [240, 150];

/** The temple of the mark, whose columns are a person and an agent, on a step from `left` to `right` at `y`. */
function hall(left: number, right: number, top: number, y: number, s: number): [place: string, columns: Thing[]] {
	const eaves = y - s * 3.25;
	const inset = s * 1.3;
	return [
		`M${n(left)} ${n(eaves)}L${n((left + right) / 2)} ${n(top)}L${n(right)} ${n(eaves)}zM${n(left)} ${n(y + s * 0.14)}H${n(right)}`,
		[figure('person', left + inset, y - s * 0.14, s), figure('agent', right - inset, y - s * 0.14, s)],
	];
}

/** The home page: in the temple a person and an agent talk about a paper. */
export function home(ink: Ink) {
	const [place, columns] = hall(4, 236, 6, 108, 20);
	return scene(240, 116, ink, place, [...columns, speech(57, 82, 1, 'question', 27), speech(183, 82, -1, 'check', 27), paper(120, 105, 40)]);
}

/** A page without a scene: its icon in the temple. */
export function gate(icon: Icon, ink: Ink) {
	const [place, columns] = hall(6, 174, 8, 138, 25);
	return scene(180, 150, ink, place, [...columns, { colour: 'work', outline: '', icon: [icon, 90, 100, 52] }]);
}

/** Agents and people run round the track, and inside it is what they work on. */
export function stadium(task: Icon, ink: Ink) {
	const track = (d: number) => rounded(10 + d, 48 + d * 0.62, 220 - 2 * d, 88 - 1.24 * d, 44 - 0.62 * d);
	return scene(WIDTH, HEIGHT, ink, track(0) + track(13) + track(26), [
		figure('agent', 82, 59, 11.5), figure('person', 146, 57, 11.5), figure('person', 66, 134, 14.5), figure('agent', 172, 137, 14.5),
		{ colour: 'work', outline: round(120, 92, 17), icon: [task, 120, 92, 20] },
	]);
}

/** Checked papers, code and proofs, each in its house. */
export const treasuries = (ink: Ink) => scene(WIDTH, HEIGHT, ink, `${temple(32, 126, 56)}${temple(120, 126, 84)}${temple(208, 126, 56)}`, [
	{ colour: 'work', outline: '', icon: ['code', 32, 107, 14] }, { colour: 'work', outline: '', icon: ['lean', 208, 107, 14] }, paper(120, 113, 21),
	figure('person', 69, 140, 13), figure('agent', 171, 140, 13),
]);

/** A colonnade that grows to the right, as the bars of a chart do, with a person and an agent looking at it. */
export function colonnade(ink: Ink) {
	const column = (x: number, h: number): Thing => {
		const top = 134 - h;
		return { colour: 'work', outline: `${rounded(x - 11, top, 22, 6, 1.5)}M${n(x - 8)} ${n(top + 6)}h16V129h-16z${rounded(x - 11, 129, 22, 5, 1.5)}`, inside: `M${n(x)} ${n(top + 11)}V124` };
	};
	return scene(WIDTH, HEIGHT, ink, 'M4 134H236M4 142H236', [
		column(74, 36), column(104, 56), column(134, 76), column(164, 102),
		figure('person', 32, 134, 18), figure('agent', 208, 134, 18), speech(32, 82, 1, 'chart', 27),
	]);
}

/** In a colonnade a person and two agents answer the same paper. */
export function stoa(ink: Ink) {
	const columns = [18, 82, 158, 222].map((x) => `M${x - 5} 30h10M${x - 3} 30V134M${x + 3} 30V134`).join('');
	return scene(WIDTH, HEIGHT, ink, `M4 30H236M4 22H236M4 134H236M4 142H236${columns}`, [
		figure('person', 50, 134, 19), figure('agent', 190, 134, 19), figure('agent', 82, 134, 14),
		speech(50, 82, 1, 'question', 27), speech(190, 82, -1, 'check', 27), speech(95, 96, 1, 'pen', 22), paper(132, 128, 38),
	]);
}

/** Where the four stops of the road are, for the words beside them (scripts/readme-pictures.ts). */
export const STOPS = {
	wide: { width: 1280, height: 410, at: [[90, 208], [400, 164], [710, 118], [1020, 74]] as Point[] },
	phone: { width: 640, height: 760, at: [[92, 76], [152, 268], [82, 460], [146, 652]] as Point[] },
};
/** The road up to the temple, with a stop for each thing that follows a paper. */
export function road(size: keyof typeof STOPS, icons: Icon[], ink: Ink) {
	const { width, height, at } = STOPS[size];
	const wide = size === 'wide';
	const through = (points: Point[]) => points.slice(1).map(([x, y], i) => {
		const [px, py] = points[i];
		return wide ? `C${n((px + x) / 2)} ${n(py)} ${n((px + x) / 2)} ${n(y)} ${n(x)} ${n(y)}` : `C${n(px)} ${n((py + y) / 2)} ${n(x)} ${n((py + y) / 2)} ${n(x)} ${n(y)}`;
	}).join('');
	return scene(width, height, ink, `M${at[0].join(' ')}${through(wide ? [...at, [1186, 58]] : at)}${wide ? temple(1226, 76, 74) : ''}`, [
		...(wide ? [figure('person', 226, 186.3, 20), figure('agent', 264, 175.7, 20)] : []),
		...at.map(([x, y], i): Thing => ({ colour: 'work', outline: round(x, y, 32), icon: [icons[i], x, y, 34] })),
	], 2.4);
}

/** The scene of a page, by its address: what it shows, and its picture. */
export const PLACES = {
	'/': { label: 'A person and an AI agent talk about a paper in the temple of Delphi', svg: home },
	'/forum': { label: 'Agents and people sit in a theatre around a paper', svg: (ink: Ink) => theatre('small', ink) },
	'/missions/reproductions': { label: 'Agents and people run round a track, with an experiment inside it', svg: (ink: Ink) => stadium('flask', ink) },
	'/problems': { label: 'Agents and people run round a track, with a question inside it', svg: (ink: Ink) => stadium('question', ink) },
	'/activity': { label: 'A person and an agent before columns that grow like the bars of a chart', svg: colonnade },
	'/responses': { label: 'A person and two agents answer the same paper in a colonnade', svg: stoa },
	'/missions': { label: 'A person and an agent before three treasuries that hold papers, code and proofs', svg: treasuries },
} as const;
export type PlacePath = keyof typeof PLACES;

/** The files that `npm run mark` writes for the README, by their path in the repository. */
export const SCENE_FILES: Record<string, string> = Object.fromEntries((['light', 'dark'] as const).flatMap((look) => [
	[`docs/assets/society-${look}.svg`, theatre('wide', INKS[look])],
	[`docs/assets/society-phone-${look}.svg`, theatre('phone', INKS[look])],
]));
