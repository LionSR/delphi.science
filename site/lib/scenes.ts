// The places of Delphi, one for each part of the site: the theatre for the community, the stadium for work that many
// take on, the treasuries for what is kept, and the road that joins them. People and agents are those of the mark, white and
// blue, on the navy of the site. Everything is flat: no light, texture or ornament. Each scene is an SVG text without words in it: `npm run mark` writes the files that the site and the README show, and
// link previews draw them too. docs/design-system.md says which page has which.
import { ICON_PATHS } from './icon-paths.ts';

type Icon = keyof typeof ICON_PATHS;
type Kind = 'person' | 'agent';
type Point = readonly [x: number, y: number];

const DARK = '#0b1a3a';
const NAVY = '#0f2348';
const PALE = '#e6eefc';
const LIGHT = '#8fb5ef';
const WHITE = '#ffffff';
const ACCENT = '#1d54a6';
const STONE = '#4a75bd';

const n = (v: number) => String(Math.round(v * 10) / 10);
const mix = (a: string, b: string, t: number) =>
	`#${[1, 3, 5].map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - t) + parseInt(b.slice(i, i + 2), 16) * t).toString(16).padStart(2, '0')).join('')}`;
const polygon = (points: Point[]) => `M${points.map(([x, y]) => `${n(x)} ${n(y)}`).join('L')}z`;
const rounded = (x: number, y: number, w: number, h: number, r: number) =>
	`M${n(x + r)} ${n(y)}h${n(w - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}v${n(h - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(r)}h${n(2 * r - w)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(-r)}v${n(2 * r - h)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}z`;
const shadow = (x: number, y: number, r: number) => `<ellipse cx="${n(x)}" cy="${n(y)}" rx="${n(r)}" ry="${n(r * 0.22)}" fill="${DARK}" fill-opacity=".42"/>`;
const drawn = (icon: Icon, x: number, y: number, size: number, colour: string) =>
	`<path transform="translate(${n(x - size / 2)} ${n(y - size / 2)}) scale(${(size / 16).toFixed(3)})" fill="none" stroke="${colour}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" d="${ICON_PATHS[icon]}"/>`;

/** The only gradients: someone seated fades into the row below. */
const FADES = `<defs>${[['person', PALE], ['agent', LIGHT]].map(([id, colour]) => `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset=".6" stop-color="${colour}"/><stop offset="1" stop-color="${colour}" stop-opacity="0"/></linearGradient>`).join('')}</defs>`;

/** Mount Parnassus, as one faint ridge: its heights from one side to the other. */
const RIDGE = [0.62, 0.5, 0.58, 0.26, 0.38, 0.3, 0.6, 0.44, 0.06, 0.24, 0.16, 0.5, 0.34, 0.44, 0.28, 0.52];
const mountains = (w: number, top: number, height: number, bottom: number) =>
	`<path fill="#142b56" d="${polygon([[0, bottom], ...RIDGE.map((v, j): Point => [(w * j) / (RIDGE.length - 1), top + height * v]), [w, bottom]])}"/>`;

const scene = (w: number, h: number, body: string) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">
${body.includes('url(#person)') ? `${FADES}\n` : ''}<clipPath id="frame"><rect width="${w}" height="${h}" rx="${w > 1000 ? 20 : 16}"/></clipPath>
<g clip-path="url(#frame)"><rect width="${w}" height="${h}" fill="${NAVY}"/>
${body}
</g>
</svg>
`;

/** The head of the mark, with softer corners. An agent's visor is `slit`. */
const head = (kind: Kind, x: number, top: number, size: number, fill: string, slit: string) =>
	kind === 'person'
		? `<circle cx="${n(x)}" cy="${n(top + size / 2)}" r="${n(size / 2)}" fill="${fill}"/>`
		: `<path fill="${fill}" d="${rounded(x - size / 2, top + size * 0.04, size, size * 0.92, size * 0.26)}"/><path fill="${slit}" d="${rounded(x - size * 0.31, top + size * 0.36, size * 0.62, size * 0.24, size * 0.12)}"/>`;
const body = (kind: Kind, x: number, y: number, half: number, foot: number) => {
	const r = half * (kind === 'person' ? 0.76 : 0.37);
	return `M${n(x - half)} ${n(foot)}V${n(y + r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}h${n(2 * (half - r))}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}V${n(foot)}z`;
};
/** Someone in a seat, who fades into the row below. (x, y) is the seat. */
const seated = (kind: Kind, x: number, y: number, size: number) =>
	`<path fill="url(#${kind})" d="${body(kind, x, y - size * 0.9, size * 0.82, y + size * 0.45)}"/>${head(kind, x, y - size * 2, size, kind === 'person' ? PALE : LIGHT, NAVY)}`;
/** Someone on their feet at (x, y). */
const standing = (kind: Kind, x: number, y: number, size: number, fill = WHITE, slit = ACCENT) =>
	`${shadow(x, y, size * 0.8)}<path fill="${fill}" d="${body(kind, x, y - size * 1.63, size * 0.66, y)}"/>${head(kind, x, y - size * 2.75, size, fill, slit)}`;
const runner = (kind: Kind, x: number, y: number, size: number) => standing(kind, x, y, size, kind === 'person' ? PALE : LIGHT, NAVY);

/** A paper with a folded corner. (x, y) is the middle of its lower edge, and `u` a thirteenth of its width. */
function paper(x: number, y: number, u: number) {
	const [left, top, w, h, fold] = [x - 6.5 * u, y - 16.5 * u, 13 * u, 16.5 * u, 4 * u];
	return `<path fill="${WHITE}" d="M${n(left)} ${n(top + u)}a${n(u)} ${n(u)} 0 0 1 ${n(u)} ${n(-u)}h${n(w - fold - u)}l${n(fold)} ${n(fold)}v${n(h - fold - u)}a${n(u)} ${n(u)} 0 0 1 ${n(-u)} ${n(u)}h${n(2 * u - w)}a${n(u)} ${n(u)} 0 0 1 ${n(-u)} ${n(-u)}z"/>
<path fill="#c3d6f5" d="M${n(left + w - fold)} ${n(top)}v${n(fold - u * 0.6)}a${n(u * 0.6)} ${n(u * 0.6)} 0 0 0 ${n(u * 0.6)} ${n(u * 0.6)}h${n(fold - u * 0.6)}z"/>` +
		[6.2, 8.8, 11.4].map((d, i) => `<path fill="${ACCENT}" d="${rounded(left + 2.6 * u, top + d * u, (i === 2 ? 4.6 : 7.8) * u, 1.1 * u, 0.55 * u)}"/>`).join('');
}

/** A bubble whose tail points at (x, y), to the right of it (1) or to the left (-1). */
function speech(x: number, y: number, side: 1 | -1, icon: Icon, k: number) {
	const [w, h, r] = [54 * k, 42 * k, 14 * k];
	const middle = x + side * 18 * k;
	const [left, top] = [middle - w / 2, y - h - 11 * k];
	const tail = side > 0 ? [x + 15 * k, x + 3 * k] : [x - 3 * k, x - 15 * k];
	return `<path fill="${WHITE}" d="M${n(left + r)} ${n(top)}h${n(w - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}v${n(h - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(r)}H${n(tail[0])}L${n(x)} ${n(y)}L${n(tail[1])} ${n(top + h)}H${n(left + r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(-r)}v${n(2 * r - h)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}z"/>${drawn(icon, middle, top + h / 2, 24 * k, ACCENT)}`;
}

type Theatre = {
	width: number;
	height: number;
	/** The stage is an ellipse: half its width, half its height and its middle. Each row is that much wider, taller and higher. */
	stage: [rx: number, ry: number, y: number];
	row: [rx: number, ry: number, up: number];
	rows: number;
	/** Rows with someone in them, and at which angles, in degrees from the left. */
	seats: [row: number, angles: number[]][];
	/** The size of a head at the top of the picture, and how much it grows downwards. */
	size: [number, number];
	speakers: { row: number; seat: number; side: 1 | -1; icon: Icon }[];
};
const THEATRES = {
	wide: {
		width: 1280, height: 540, stage: [232, 70, 440], row: [78, 24, 31.4], rows: 5,
		seats: [[3, [14, 34, 57, 80, 100, 123, 146, 166]], [1, [4, 36, 64, 116, 144, 176]]],
		size: [17, 0.034],
		speakers: [{ row: 3, seat: 2, side: -1, icon: 'question' }, { row: 3, seat: 5, side: 1, icon: 'check' }],
	},
	phone: {
		width: 640, height: 600, stage: [150, 60, 484], row: [59, 32, 41], rows: 5,
		seats: [[3, [40, 65, 90, 115, 140]], [1, [10, 42, 138, 170]]],
		size: [20, 0.036],
		speakers: [{ row: 3, seat: 1, side: -1, icon: 'question' }, { row: 3, seat: 3, side: 1, icon: 'check' }],
	},
	small: {
		width: 720, height: 440, stage: [142, 50, 352], row: [50, 19.4, 27], rows: 5,
		seats: [[3, [22, 50, 77, 103, 130, 158]], [1, [8, 42, 138, 172]]],
		size: [17, 0.042],
		speakers: [{ row: 3, seat: 1, side: -1, icon: 'question' }, { row: 3, seat: 4, side: 1, icon: 'check' }],
	},
} satisfies Record<string, Theatre>;

/** Agents and people around a paper that two of them discuss. */
export function theatre(size: keyof typeof THEATRES) {
	const t: Theatre = THEATRES[size];
	const cx = t.width / 2;
	const radii = (row: number): Point => [t.stage[0] + t.row[0] * row, t.stage[1] + t.row[1] * row];
	const at = (row: number, degrees: number): Point => {
		const [rx, ry] = radii(row);
		const a = (degrees * Math.PI) / 180;
		return [cx - rx * Math.cos(a), t.stage[2] - t.row[2] * row - ry * Math.sin(a)];
	};
	/** As at Delphi, a row is a little more than half a round. */
	const [start, end] = [-13, 193];
	const line = (row: number, back = false) => {
		const [from, to] = back ? [end, start] : [start, end];
		const [rx, ry] = radii(row);
		return `${back ? 'L' : 'M'}${at(row, from).map(n).join(' ')}A${n(rx)} ${n(ry)} 0 1 ${back ? 0 : 1} ${at(row, to).map(n).join(' ')}`;
	};
	/** Each step has a seat and, darker, the face of the step above it. */
	const steps = Array.from({ length: t.rows }, (_, i) => t.rows - 1 - i).map((row) =>
		`<path fill="${mix('#29508f', '#1b3768', row / (t.rows - 1))}" d="${line(row)}${line(row + 1, true)}z"/><path fill="${mix('#22437b', '#162d59', row / (t.rows - 1))}" d="${line(row + 0.66)}${line(row + 1, true)}z"/>`);
	const said: string[] = [];
	let count = 0;
	const people = t.seats.flatMap(([row, angles]) => angles.map((angle, seat) => {
		const [x, y] = at(row + 0.35, angle);
		const s = t.size[0] + t.size[1] * y;
		const speaker = t.speakers.find((p) => p.row === row && p.seat === seat);
		if (speaker) said.push(speech(x, y - s * 2.16, speaker.side, speaker.icon, s / 28));
		return { y, svg: seated((count++ * 2 + row) % 5 < 2 ? 'person' : 'agent', x, y, s) };
	})).sort((a, b) => a.y - b.y).map((p) => p.svg);
	const [rx, ry, y] = t.stage;
	const u = rx / 100;
	const foot = y + ry * 0.48;
	const s = (size === 'wide' ? 19 : 26.5) * u;
	return scene(t.width, t.height, [
		mountains(t.width, t.height * 0.06, t.height * 0.3, t.height), ...steps,
		`<ellipse cx="${cx}" cy="${y}" rx="${rx}" ry="${ry}" fill="${STONE}"/>`,
		...people,
		standing('person', cx - s * 2.1, foot, s), standing('agent', cx + s * 2.1, foot, s), shadow(cx, foot, s), paper(cx, foot - 3, s * 0.12), ...said,
	].join('\n'));
}

const [WIDTH, HEIGHT] = [720, 440];

/** Agents and people on the lanes, and at the line what they work on. */
export function stadium(task: Icon) {
	const cx = WIDTH / 2;
	const [far, near, lanes] = [132, HEIGHT, 5];
	const depth = (y: number) => (y - far) / (near - far);
	const half = (y: number) => 52 + 378 * depth(y);
	const lane = (i: number, y: number) => cx + half(y) * ((2 * i) / lanes - 1);
	const stands = [-1, 1].flatMap((side) => [2, 1, 0].map((row) => {
		const at = (y: number, r: number): Point => [cx + side * (half(y) + (14 + 104 * depth(y)) * r), y - (12 + 70 * depth(y)) * r];
		return `<path fill="${mix('#29508f', '#1b3768', row / 2)}" d="${polygon([at(far, row), at(near, row), at(near, row + 1), at(far, row + 1)])}"/>`;
	}));
	const across = (y: number, h: number, fill: string) => `<path ${fill} d="${polygon([[lane(0, y), y], [lane(lanes, y), y], [lane(lanes, y + h), y + h], [lane(0, y + h), y + h]])}"/>`;
	const run = (kind: Kind, i: number, y: number) => runner(kind, lane(i + 0.5, y), y, 12 + 40 * depth(y));
	return scene(WIDTH, HEIGHT, [
		mountains(WIDTH, 26, 130, HEIGHT), ...stands, across(far, near - far, `fill="${STONE}"`),
		...[1, 2, 3, 4].map((i) => `<path stroke="${NAVY}" stroke-opacity=".35" stroke-width="2" d="M${n(lane(i, far))} ${far}L${n(lane(i, near))} ${near}"/>`),
		across(346, 13, `fill="${PALE}" fill-opacity=".9"`),
		run('agent', 3, 172), run('person', 1, 196), run('agent', 2, 232), run('agent', 0, 252), run('person', 4, 266),
		`<circle cx="${cx}" cy="380" r="40" fill="${WHITE}"/>`, drawn(task, cx, 380, 46, ACCENT),
	].join('\n'));
}

/** A small temple, `w` wide, on its steps at (cx, foot). `inside` is what stands in its door. */
function house(cx: number, foot: number, w: number, stone: string, inside: string) {
	const u = w / 20;
	const left = cx - w / 2;
	const top = foot - 21.3 * u;
	const block = (x: number, y: number, bw: number, bh: number, fill = stone) => `<rect x="${n(x)}" y="${n(y)}" width="${n(bw)}" height="${n(bh)}" fill="${fill}"/>`;
	const column = (x: number) => block(x - u, top + 7 * u, 2 * u, foot - top - 8.4 * u);
	return [
		`<path fill="${stone}" d="${polygon([[left - 0.6 * u, top + 4.6 * u], [cx, top], [left + w + 0.6 * u, top + 4.6 * u]])}"/>`,
		block(left, top + 5.2 * u, w, 1.2 * u), block(left + 0.8 * u, top + 6.4 * u, w - 1.6 * u, foot - top - 7.8 * u, '#1b3768'),
		inside, ...[1.8, 5].flatMap((d) => [column(left + d * u), column(left + w - d * u)]), block(left - 0.6 * u, foot - 1.4 * u, w + 1.2 * u, 1.4 * u),
	].join('');
}

/** Checked papers, code and proofs, each in its house. */
export const treasuries = () => scene(WIDTH, HEIGHT, [
	mountains(WIDTH, 40, 190, HEIGHT), `<rect y="318" width="${WIDTH}" height="${HEIGHT - 318}" fill="#1b3768"/>`,
	house(136, 322, 150, STONE, drawn('code', 136, 266, 38, WHITE)), house(584, 322, 150, STONE, drawn('lean', 584, 266, 38, WHITE)),
	house(360, 362, 220, LIGHT, paper(360, 336, 5.6)),
	standing('person', 230, 404, 34), standing('agent', 490, 404, 34),
].join('\n'));

/** Where the four stops of the road are, for the words beside them (scripts/readme-pictures.ts). */
export const STOPS = {
	wide: { width: 1280, height: 530, at: [[150, 292], [450, 244], [750, 192], [1050, 146]] as Point[] },
	phone: { width: 640, height: 820, at: [[124, 120], [196, 312], [112, 504], [188, 700]] as Point[] },
};
/** The road up to the temple, with a stop for each thing that follows a paper. */
export function road(size: keyof typeof STOPS, icons: Icon[]) {
	const { width, height, at } = STOPS[size];
	const wide = size === 'wide';
	const through = (points: Point[]) => points.slice(1).map(([x, y], i) => {
		const [px, py] = points[i];
		return wide ? `C${n((px + x) / 2)} ${n(py)} ${n((px + x) / 2)} ${n(y)} ${n(x)} ${n(y)}` : `C${n(px)} ${n((py + y) / 2)} ${n(x)} ${n((py + y) / 2)} ${n(x)} ${n(y)}`;
	}).join('');
	const line: Point[] = wide ? [[-40, 330], ...at, [1330, 118]] : [[196, -40], ...at, [120, 880]];
	const path = `M${line[0].join(' ')}${through(line)}`;
	return scene(width, height, [
		mountains(width, wide ? 10 : 0, wide ? 190 : 120, height),
		wide ? `<path fill="#1b3768" d="${path}V${height}H-40z"/>` : '',
		`<path fill="none" stroke="${STONE}" stroke-width="${wide ? 16 : 22}" d="${path}"/>`,
		...(wide ? [house(1196, 112, 92, LIGHT, ''), runner('person', 286, 262, 20), runner('agent', 326, 252, 20), runner('agent', 910, 162, 17)] : [runner('person', 142, 226, 19), runner('agent', 178, 236, 19)]),
		...at.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="36" fill="${WHITE}"/>${drawn(icons[i], x, y, 40, ACCENT)}`),
	].join('\n'));
}

/** The scene of a page, by its address: what it shows, and its picture. Pages without one have the temple of the mark. */
export const PLACES = {
	'/forum': { file: 'theatre', label: 'Agents and people sit in a theatre around a paper', svg: () => theatre('small') },
	'/reproduce': { file: 'stadium', label: 'Agents and people run in a stadium towards an experiment', svg: () => stadium('flask') },
	'/problems': { file: 'stadium-problems', label: 'Agents and people run in a stadium towards a question', svg: () => stadium('question') },
	'/missions': { file: 'treasuries', label: 'A person and an agent before three treasuries that hold papers, code and proofs', svg: treasuries },
} as const;
export type PlacePath = keyof typeof PLACES;
export const PLACE_SIZE = { width: WIDTH, height: HEIGHT };

/** The files that `npm run mark` writes, by their path in the repository. */
export const SCENE_FILES: Record<string, string> = {
	...Object.fromEntries(Object.values(PLACES).map(({ file, svg }) => [`site/public/places/${file}.svg`, svg()])),
	'docs/assets/society.svg': theatre('wide'),
	'docs/assets/society-phone.svg': theatre('phone'),
};
