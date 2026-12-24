// The pictures of the issue about changing models, drawn like the map of an underground railway.
import styles from './blog.module.css';

const RED = '#ff5a4a', YELLOW = '#ffd23f', BLUE = '#58b7ff', GREY = '#8b929c';
const COLOURS = { RED, YELLOW, BLUE, GREY };
export type Line = keyof typeof COLOURS;

/** Lines with a stop for every 100th team: the ones that changed are filled. */
export function Changed({ lines }: { lines: [label: string, percent: number, colour: Line][] }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 600" role="img" aria-label={lines.map(([label, n]) => `${label}: ${n} of 100 teams`).join('. ')}>
			{lines.map(([label, n, colour], k) => {
				const at = (i: number) => { const row = Math.floor(i / 20), c = i % 20; return [(row % 2 ? 19 - c : c) * 31.4 + 22, row * 38 + 84]; };
				return (
					<g key={label} transform={`translate(0 ${k * 304})`}>
						<text x="8" y="44" fontSize="40" fontWeight="700" fill="currentColor">{label}</text>
						<text x="632" y="44" fontSize="40" fontWeight="700" textAnchor="end" fill={COLOURS[colour]}>{n} in 100</text>
						<path d={`M${Array.from({ length: 100 }, (_, i) => at(i).join(' ')).join('L')}`} fill="none" stroke={GREY} strokeWidth="6" />
						{Array.from({ length: 100 }, (_, i) => <circle key={i} cx={at(i)[0]} cy={at(i)[1]} r="11" fill={i < n ? COLOURS[colour] : '#22262c'} stroke={i < n ? COLOURS[colour] : GREY} strokeWidth="4" />)}
					</g>
				);
			})}
		</svg>
	);
}

/** The share of papers that name each generation, week by week. `label` is where the name stands: the week and the height in percent. */
export function Generations({ weeks, months, lines }: { weeks: number; months: [name: string, week: number][]; lines: { name: string; shares: number[]; colour: Line; label: [week: number, percent: number] }[] }) {
	const x = (w: number) => 62 + (w * 566) / (weeks - 1), y = (n: number) => 520 - n * 4.9;
	return (
		<svg className={styles.fill} viewBox="0 0 640 570" role="img" aria-label={lines.map(({ name, shares }) => `${name}: from ${shares[0]}% to ${shares.at(-1)}%`).join('. ')}>
			{[0, 50, 100].map((n) => <g key={n}><path d={`M62 ${y(n)}H628`} stroke={GREY} strokeWidth="1.5" opacity="0.7" /><text x="52" y={y(n) + 9} fontSize="26" textAnchor="end" fill="currentColor">{n}%</text></g>)}
			{lines.map(({ name, shares, colour, label }) => (
				<g key={name}>
					<path d={`M${shares.map((n, w) => `${x(w)} ${y(n)}`).join('L')}`} fill="none" stroke={COLOURS[colour]} strokeWidth="9" strokeLinejoin="round" strokeLinecap="round" />
					{shares.map((n, w) => <circle key={w} cx={x(w)} cy={y(n)} r="4.5" fill="#22262c" />)}
					<text x={x(label[0])} y={y(label[1])} fontSize="34" fontWeight="700" textAnchor="middle" fill={COLOURS[colour]}>{name}</text>
				</g>
			))}
			{months.map(([name, w]) => <text key={name} x={x(w)} y="560" fontSize="28" textAnchor="middle" fill="currentColor">{name}</text>)}
		</svg>
	);
}

/** One stop for every team or paper, in groups. */
export function Stops({ groups, wide }: { groups: [label: string, n: number, colour: Line][]; wide: number }) {
	const all = groups.flatMap(([, n, colour]) => Array.from({ length: n }, () => COLOURS[colour])), rows = Math.ceil(all.length / wide), step = 640 / wide;
	const top = groups.length * 46 + 14;
	return (
		<svg className={styles.fill} viewBox={`0 0 640 ${top + rows * step}`} role="img" aria-label={groups.map(([label, n]) => `${n} ${label}`).join(', ')}>
			{groups.map(([label, n, colour], i) => (
				<g key={label} fontSize="34" fontWeight="600"><circle cx="16" cy={i * 46 + 22} r="12" fill={COLOURS[colour]} /><text x="100" y={i * 46 + 34} textAnchor="end" fontWeight="700" fill="currentColor">{n}</text><text x="114" y={i * 46 + 34} fill="currentColor">{label}</text></g>
			))}
			{all.map((colour, i) => <circle key={i} cx={(i % wide) * step + step / 2} cy={top + Math.floor(i / wide) * step + step / 2} r={step * 0.38} fill={colour} />)}
		</svg>
	);
}

const LABS = { O: YELLOW, A: RED, G: BLUE };
/** The labs a paper names, one letter each: O for OpenAI, A for Anthropic, G for Google. */
export type Labs = 'O' | 'A' | 'G' | 'OA' | 'OAG';

/** A stop in equal slices, one for each lab. */
function Stop({ labs, r }: { labs: Labs; r: number }) {
	const all = [...labs] as (keyof typeof LABS)[], at = (i: number) => { const a = (i / all.length) * 2 * Math.PI; return `${(r * Math.sin(a)).toFixed(2)} ${(-r * Math.cos(a)).toFixed(2)}`; };
	return (
		<>
			<circle r={r + 5} fill="#15181d" />
			{all.length === 1 ? <circle r={r} fill={LABS[all[0]]} /> : all.map((lab, i) => <path key={lab} d={`M0 0L${at(i)}A${r} ${r} 0 0 1 ${at(i + 1)}Z`} fill={LABS[lab]} />)}
		</>
	);
}

function LabKey() {
	return <g fontSize="30" fontWeight="600" fill="currentColor">{([['OpenAI', YELLOW, 16], ['Anthropic', RED, 176], ['Google', BLUE, 372]] as const).map(([name, colour, x]) => <g key={name}><circle cx={x} cy="20" r="12" fill={colour} /><text x={x + 22} y="30">{name}</text></g>)}</g>;
}

/** One line for each person and one stop for each paper, in order, with its month. */
export function Routes({ people }: { people: [name: string, papers: [month: string, labs: Labs][]][] }) {
	const row = 560 / people.length;
	return (
		<svg className={styles.fill} viewBox="0 0 640 620" role="img" aria-label={people.map(([name, papers]) => `${name}: ${papers.map(([month, labs]) => `${month} ${labs}`).join(', ')}`).join('. ')}>
			<LabKey />
			{people.map(([name, papers], k) => (
				<g key={name} transform={`translate(0 ${k * row + 60})`}>
					<text x="4" y="58" fontSize="32" fontWeight="700" fill="currentColor">{name}</text>
					<path d={`M236 46H${236 + (papers.length - 1) * 74}`} stroke={GREY} strokeWidth="8" />
					{papers.map(([month, labs], i) => <g key={i} transform={`translate(${236 + i * 74} 46)`}><Stop labs={labs} r={20} /><text y="52" fontSize="25" textAnchor="middle" fill="currentColor">{month}</text></g>)}
				</g>
			))}
		</svg>
	);
}

/** Papers from top to bottom, each with the authors' own words. */
export function Words({ papers }: { papers: { head: string; labs: Labs; lines: string[] }[] }) {
	const row = 124;
	return (
		<svg className={styles.fill} viewBox={`0 0 640 ${papers.length * row + 50}`} role="img" aria-label={papers.map(({ head, lines }) => `${head}: ${lines.join(' ')}`).join('. ')}>
			<LabKey />
			<path d={`M32 ${row / 2 + 50}V${row * (papers.length - 0.5) + 50}`} stroke={GREY} strokeWidth="8" />
			{papers.map(({ head, labs, lines }, i) => (
				<g key={i} transform={`translate(0 ${(i + 0.5) * row + 50})`}>
					<g transform="translate(32 0)"><Stop labs={labs} r={20} /></g>
					<text x="70" fontSize="36" fill="currentColor">
						<tspan x="70" y={lines.length * -19 + 12} fontWeight="700" fill={labs.length === 1 ? LABS[labs as keyof typeof LABS] : 'currentColor'}>{head}</tspan>
						{lines.map((line) => <tspan key={line} x="70" dy="38">{line}</tspan>)}
					</text>
				</g>
			))}
		</svg>
	);
}
