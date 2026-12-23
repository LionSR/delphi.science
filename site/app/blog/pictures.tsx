// Pictures for blog posts. Each one fills the space that its card gives it, whatever its shape.
import type { CSSProperties } from 'react';
import styles from './blog.module.css';

/** Every paper as one mark, in a column for each month; the marks at the bottom say they used AI. */
export function EveryPaper({ months }: { months: [month: string, papers: number, declared: number][] }) {
	const wide = 10, rows = Math.ceil(Math.max(...months.map(([, papers]) => papers)) / wide);
	const marks = (from: number, to: number) => Array.from({ length: to - from }, (_, k) => k + from).map((i) => `M${(i % wide) * 10} ${(rows - 1 - Math.floor(i / wide)) * 10}h8v8h-8z`).join('');
	return (
		<div className={styles.months}>
			{months.map(([month, papers, declared]) => (
				<div key={month}>
					<svg viewBox={`0 0 98 ${rows * 10}`} preserveAspectRatio="xMidYMax" role="img" aria-label={`${month}: ${declared} of ${papers} papers`}>
						<path d={marks(0, declared)} fill="#2ecfa0" />
						<path d={marks(declared, papers)} fill="#5d5590" />
					</svg>
					<b>{Math.round((100 * declared) / papers)}%</b>
					<span>{month}</span>
				</div>
			))}
		</div>
	);
}

/** Every paper as one small mark, the first `found` ones filled. */
export function Found({ papers, found, wide = 40 }: { papers: number; found: number; wide?: number }) {
	return (
		<svg className={styles.fill} viewBox={`0 0 ${wide * 10} ${Math.ceil(papers / wide) * 10}`} role="img" aria-label={`${found} of ${papers} papers`}>
			{Array.from({ length: papers }, (_, i) => <rect key={i} x={(i % wide) * 10 + 1.5} y={Math.floor(i / wide) * 10 + 1.5} width="7" height="7" rx="1" fill={i < found ? 'var(--on, currentColor)' : 'none'} stroke={i < found ? 'var(--on, currentColor)' : 'var(--off, currentColor)'} />)}
		</svg>
	);
}

type Interval = [low: number, value: number, high: number];

/** A bar for each period, in percent, with a thin line for the 95% interval when there is one. */
export function Columns({ rows }: { rows: [label: string, value: number, interval?: [low: number, high: number]][] }) {
	const top = Math.max(...rows.map(([, value, interval]) => interval?.[1] ?? value));
	return (
		<div className={styles.columns} style={{ '--columns': rows.length } as CSSProperties}>
			{rows.map(([label, value, interval]) => (
				<div key={label}>
					<div className={styles.plot}>
						<div style={{ height: `${(100 * value) / top}%` }} />
						{interval && <i style={{ bottom: `${(100 * interval[0]) / top}%`, height: `${(100 * (interval[1] - interval[0])) / top}%` }} />}
					</div>
					<b>{value}%</b>
					<span>{label}</span>
				</div>
			))}
		</div>
	);
}

const LABS = [['OpenAI', 'var(--openai, #0b6b52)'], ['Claude', 'var(--claude, #c93f14)']] as const;

/** Proofs and code over the periods of the year: a line for each lab in its 95% band. */
export function Trends({ periods, proofs, code }: { periods: string[]; proofs: [openai: Interval[], claude: Interval[]]; code: [openai: Interval[], claude: Interval[]] }) {
	const x = (i: number) => 28 + (i * 144) / (periods.length - 1), y = (n: number) => 232 - n * 2.5;
	return (
		<div className={styles.two}>
			{([['Proofs', proofs], ['Code', code]] as const).map(([use, series]) => (
				<div key={use}>
					<h3>{use}</h3>
					<svg className={styles.fill} viewBox="0 0 200 232" preserveAspectRatio="xMidYMin" role="img" aria-label={series.map((line, k) => `${LABS[k][0]}: ${line.map(([, n]) => `${n}%`).join(', ')}`).join('. ')}>
						{series.map((line, k) => {
							const upper = line[0][1] > series[1 - k][0][1];
							return (
								<g key={k} fill={LABS[k][1]} fontSize="15" fontWeight="700" textAnchor="middle">
									<path d={`M${line.map(([low], i) => `${x(i)} ${y(low)}`).join('L')}L${line.map(([, , high], i) => `${x(i)} ${y(high)}`).reverse().join('L')}z`} opacity="0.2" />
									<path d={`M${line.map(([, n], i) => `${x(i)} ${y(n)}`).join('L')}`} fill="none" stroke={LABS[k][1]} strokeWidth="3" />
									{line.map(([low, n, high], i) => (
										<g key={i}>
											<circle cx={x(i)} cy={y(n)} r="4" />
											<text x={x(i)} y={upper ? y(high) - 7 : y(low) + 17}>{i === 1 ? LABS[k][0] : `${n}%`}</text>
										</g>
									))}
								</g>
							);
						})}
						{periods.map((period, i) => <text key={period} x={x(i)} y="227" fontSize="13" fill="currentColor" textAnchor="middle">{period}</text>)}
					</svg>
				</div>
			))}
		</div>
	);
}

/** One sheet for every paper; the first `marked` ones of each group are coloured. */
export function Papers({ groups, marked }: { groups: [label: string, papers: number, marked: number][]; marked: string }) {
	const wide = 10, rows = Math.ceil(Math.max(...groups.map(([, papers]) => papers)) / wide);
	return (
		<>
			<div className={styles.two}>
				{groups.map(([label, papers, n]) => (
					<div key={label}>
						<div><span className={styles.big}>{papers}</span> <b>{label}</b></div>
						<svg className={styles.fill} viewBox={`0 0 ${wide * 10} ${rows * 12}`} preserveAspectRatio="xMinYMin" role="img" aria-label={`${label}: ${n} of ${papers}`}>
							{Array.from({ length: papers }, (_, i) => <rect key={i} x={(i % wide) * 10} y={Math.floor(i / wide) * 12} width="8.5" height="10.5" rx="1.5" fill={i < n ? 'var(--on, currentColor)' : 'var(--off, #fff)'} />)}
						</svg>
					</div>
				))}
			</div>
			<p className={styles.key}><i /> {marked}</p>
		</>
	);
}

/** Proofs and code in percent, OpenAI above Claude, each with its 95% interval as a thin line. */
export function Compare({ proofs, code }: { proofs: [openai: Interval, claude: Interval]; code: [openai: Interval, claude: Interval] }) {
	return (
		<div className={styles.compare}>
			{([['Proofs', proofs], ['Code', code]] as const).map(([use, values]) => (
				<div key={use}>
					<h3>{use}</h3>
					{values.map(([low, n, high], k) => (
						<div key={k} className={styles.track}>
							<div className={styles.bar} style={{ width: `${n}%`, background: LABS[k][1] }}><span>{LABS[k][0]}</span><span>{n}%</span></div>
							<i style={{ left: `${low}%`, width: `${high - low}%` }} />
						</div>
					))}
				</div>
			))}
		</div>
	);
}

/** Parts of a hundred, each as high as its share. */
export function Strip({ parts }: { parts: [label: string, percent: number, colour: string][] }) {
	return (
		<div className={styles.strip}>
			{parts.map(([label, n, colour]) => <div key={label} style={{ background: colour, flexGrow: n }}><strong>{n}%</strong><span>{label}</span></div>)}
		</div>
	);
}

/** A stamp for every proof and everyone who checked it. */
export function Checked({ proofs, people }: { proofs: string[]; people: [name: string, place: string][] }) {
	return (
		<svg className={styles.fill} viewBox="0 0 900 620" role="img" aria-label={`${people.map(([name]) => name).join(' and ')} checked the proofs by ${proofs.join(' and ')}`}>
			<g fill="currentColor" textAnchor="middle">
				{proofs.map((proof, i) => <text key={proof} x={i * 290 + 430} y="40" fontSize="38" fontWeight="700">{proof}</text>)}
			</g>
			{people.map(([name, place], row) => (
				<g key={name}>
					<path d={`M0 ${row * 280 + 64}H900`} stroke="currentColor" strokeWidth="2" opacity="0.4" />
					<text x="0" y={row * 280 + 200} fontSize="38" fontWeight="700" fill="currentColor">{name}</text>
					<text x="0" y={row * 280 + 244} fontSize="32" fill="currentColor">{place}</text>
					{proofs.map((proof, i) => (
						<g key={proof} transform={`translate(${i * 290 + 430} ${row * 280 + 204}) rotate(${[-8, 6, 5, -6][row * 2 + i]})`} fill="none" stroke="#b3261e">
							<circle r="112" strokeWidth="8" /><circle r="96" strokeWidth="3" />
							<path d="M-38 -22l28 30 54 -62" strokeWidth="14" />
							<text y="58" textAnchor="middle" fontSize="36" fontWeight="700" fill="#b3261e" stroke="none">passed</text>
						</g>
					))}
				</g>
			))}
		</svg>
	);
}

/** The numbers from 1 to 50, with a pile of marks on every prime: each mark is one more count of it. */
export function Primes() {
	const primes = Array.from({ length: 49 }, (_, i) => i + 2).filter((n) => Array.from({ length: n - 2 }, (_, k) => k + 2).every((d) => n % d));
	return (
		<svg className={styles.fill} viewBox="0 0 1040 620" role="img" aria-label="Every prime number up to 50 with a pile of marks on it">
			{Array.from({ length: 50 }, (_, i) => <circle key={i} cx={i * 20 + 30} cy="560" r="3" fill="currentColor" />)}
			{primes.map((p) => (
				<g key={p}>
					{Array.from({ length: 26 }, (_, k) => <circle key={k} cx={p * 20 + 10} cy={536 - k * 20} r="8" fill="#b3261e" opacity={1 - k * 0.03} />)}
					<text x={p * 20 + 10} y="602" textAnchor="middle" fontSize="28" fontWeight="700" fill="currentColor">{p}</text>
				</g>
			))}
		</svg>
	);
}

/** `steps` links in one chain, folded into rows. */
export function Chain({ steps, wide = 40 }: { steps: number; wide?: number }) {
	const rows = Math.ceil(steps / wide), at = (i: number) => { const row = Math.floor(i / wide), k = i % wide; return [(row % 2 ? wide - 1 - k : k) * 20 + 14, row * 20 + 14]; };
	return (
		<svg className={styles.fill} viewBox={`0 0 ${wide * 20 + 8} ${rows * 20 + 8}`} role="img" aria-label={`A chain of ${steps} steps`}>
			<path d={`M${Array.from({ length: steps }, (_, i) => at(i).join(' ')).join('L')}`} fill="none" stroke="#c93f14" strokeWidth="3" opacity="0.5" />
			{Array.from({ length: steps }, (_, i) => <circle key={i} cx={at(i)[0]} cy={at(i)[1]} r={i === 0 || i === steps - 1 ? 10 : 6} fill="#c93f14" />)}
		</svg>
	);
}

/** A block of `n` by `n` by `n` cells, seen from a corner; `x` and `y` are its nearest top corner. */
function Block({ n, cell, x, y }: { n: number; cell: number; x: number; y: number }) {
	const a = cell * 0.866, b = cell / 2;
	const faces: [colour: string, corner: (i: number, j: number) => [number, number], u: [number, number], v: [number, number]][] = [
		['#3fa98a', (i, j) => [x + (i - j) * a, y - (i + j) * b], [a, -b], [-a, -b]],
		['#0b6b52', (i, j) => [x - i * a, y - i * b + j * cell], [-a, -b], [0, cell]],
		['#084c3b', (i, j) => [x + i * a, y - i * b + j * cell], [a, -b], [0, cell]],
	];
	return <g stroke="#f7f0e1" strokeWidth="2">{faces.map(([colour, corner, u, v]) => Array.from({ length: n * n }, (_, k) => {
		const [cx, cy] = corner(k % n, Math.floor(k / n));
		return <path key={`${colour}${k}`} fill={colour} d={`M${cx} ${cy}l${u.join(' ')}l${v.join(' ')}l${-u[0]} ${-u[1]}z`} />;
	}))}</g>;
}

/** A list, a table and a tensor of numbers: one, two and three directions. */
export function Tensor() {
	return (
		<svg className={styles.fill} viewBox="0 0 900 480" role="img" aria-label="A list of numbers, a table of numbers, and a block of numbers, which is a tensor">
			<g fill="#0b6b52">
				{Array.from({ length: 5 }, (_, i) => <rect key={i} x="30" y={i * 48 + 130} width="44" height="44" />)}
				{Array.from({ length: 25 }, (_, i) => <rect key={i} x={(i % 5) * 48 + 190} y={Math.floor(i / 5) * 48 + 130} width="44" height="44" />)}
			</g>
			<Block n={5} cell={42} x={700} y={228} />
			<g fill="currentColor" fontSize="34" fontWeight="700" textAnchor="middle"><text x="52" y="470">list</text><text x="308" y="470">matrix</text><text x="700" y="470">tensor</text></g>
		</svg>
	);
}

/** What the two proofs are built from: a chain of steps, and a tensor. */
export function TwoTools() {
	const links = Array.from({ length: 36 }, (_, i) => [(Math.floor(i / 6) % 2 ? 5 - (i % 6) : i % 6) * 64 + 50, Math.floor(i / 6) * 64 + 50]);
	return (
		<svg className={styles.fill} viewBox="0 0 1000 560" role="img" aria-label="Claude: a chain of steps. OpenAI: a tensor.">
			<path d={`M${links.map((p) => p.join(' ')).join('L')}`} fill="none" stroke="#c93f14" strokeWidth="7" opacity="0.5" />
			{links.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="18" fill="#c93f14" />)}
			<Block n={5} cell={42} x={760} y={230} />
			<g fontSize="38" fontWeight="700" textAnchor="middle"><text x="210" y="490" fill="#b3360f">Claude</text><text x="760" y="490" fill="#0b6b52">OpenAI</text></g>
			<g fontSize="34" textAnchor="middle" fill="currentColor"><text x="210" y="536">a chain of steps</text><text x="760" y="536">a tensor</text></g>
		</svg>
	);
}

/** The two versions of the proof as stacks of paper, with a person, all at one scale. */
export function Stacks() {
	const metre = 18, floor = 580, person = 1.75 * metre;
	return (
		<svg className={`${styles.fill} ${styles.stacks}`} viewBox="0 0 1000 640" role="img" aria-label="A stack of paper 31 metres high, a person, and a stack 15 centimetres high">
			<g fill="#fff" stroke="currentColor" strokeOpacity="0.5">{Array.from({ length: 62 }, (_, i) => <rect key={i} x={60 + ((i * 7) % 5) * 2} y={floor - (i + 1) * 9} width="200" height="7.5" />)}</g>
			<g fill="currentColor"><circle cx="400" cy={floor - person + 4} r="5" /><rect x="394" y={floor - person + 11} width="12" height={person - 11} rx="4" /></g>
			<rect x="620" y={floor - 0.15 * metre} width="200" height={0.15 * metre} fill="#c93f14" />
			<path d={`M0 ${floor + 1}H1000`} stroke="currentColor" strokeWidth="3" />
			<g fill="currentColor"><text x="300" y="80" className={styles.value}>31 m</text><text x="300" y="130">20 November</text><text x="620" y={floor - 90} className={styles.value} fill="#a32f0c">15 cm</text><text x="620" y={floor - 38}>25 November</text><text x="400" y="626" textAnchor="middle">a person</text></g>
		</svg>
	);
}

// The size of zeta(1/2 + it), from the first N terms of its Euler–Maclaurin expansion.
function zeta(t: number): number {
	const N = 100;
	let re = 0, im = 0;
	const add = (size: number, angle: number) => { re += size * Math.cos(angle); im += size * Math.sin(angle); };
	for (let n = 1; n < N; n++) add(n ** -0.5, -t * Math.log(n));
	const a = -t * Math.log(N);
	add(0.5 * N ** -0.5, a);
	add(N ** 0.5 / Math.hypot(0.5, t), a - Math.atan2(t, -0.5));
	add(Math.hypot(0.5, t) * N ** -1.5 / 12, a + Math.atan2(t, 0.5));
	return Math.hypot(re, im);
}
const ZEROS = [14.1347, 21.022, 25.0109, 30.4249, 32.9351, 37.5862, 40.9187, 43.3271, 48.0052, 49.7738];

export function Zeta() {
	const x = (t: number) => (t / 51) * 1120, floor = 600;
	const curve = Array.from({ length: 901 }, (_, i) => (i * 51) / 900).map((t) => `${x(t).toFixed(1)} ${(floor - 160 * zeta(t)).toFixed(1)}`);
	return (
		<svg className={styles.fill} viewBox="0 0 1120 616" role="img" aria-label="The size of the Riemann zeta function on the critical line. It reaches zero ten times.">
			<path d={`M${curve.join('L')}V${floor}H0z`} fill="#2ecfa0" />
			<path d={`M0 ${floor}H1120`} stroke="#f5efdd" strokeWidth="3" />
			{ZEROS.map((t) => <circle key={t} cx={x(t)} cy={floor} r="14" fill="#ffc31f" />)}
		</svg>
	);
}

/** Companies in the order of how many works name them, open models in a second colour. */
export function Ranking({ rows }: { rows: [maker: string, works: number, open?: boolean][] }) {
	const top = Math.max(...rows.map(([, works]) => works));
	return (
		<>
			<p className={styles.key}><i /> closed <i style={{ background: '#c93f14' }} /> open</p>
			<div className={styles.ranking}>
				{rows.map(([maker, works, open]) => (
					<div key={maker}>
						<span>{maker}</span>
						<div><i style={{ width: `${(100 * works) / top}%`, background: open ? '#c93f14' : 'currentColor' }} /></div>
						<b>{works.toLocaleString('en-GB')}</b>
					</div>
				))}
			</div>
		</>
	);
}

const UNDERSTOOD = [['all of it', '#2ecfa0'], ['some of it', '#ffc31f'], ['nobody', '#ff5a3c']] as const;
type Shares = [all: number, some: number, nobody: number];
const UnderstoodKey = () => <p className={styles.key}>{UNDERSTOOD.map(([label, colour]) => <span key={label}><i style={{ background: colour }} /> {label}</span>)}</p>;

/** A hundred sheets of paper, coloured by how much of the paper a person has understood. */
export function Sheets({ shares }: { shares: Shares }) {
	return (
		<>
			<UnderstoodKey />
			<svg className={styles.fill} viewBox="0 0 500 460" role="img" aria-label={shares.map((n, k) => `${UNDERSTOOD[k][0]}: ${n}%`).join(', ')}>
				{Array.from({ length: 100 }, (_, i) => <path key={i} transform={`translate(${(i % 10) * 50 + 8} ${Math.floor(i / 10) * 46 + 2})`} d="M0 0h23l11 11v31h-34z M7 18h20v3h-20z M7 26h20v3h-20z M7 34h13v3h-13z" fillRule="evenodd" fill={UNDERSTOOD[i < shares[0] ? 0 : i < shares[0] + shares[1] ? 1 : 2][1]} />)}
			</svg>
		</>
	);
}

/** For each group of papers, how much a person has understood, in percent. */
export function Understood({ groups }: { groups: [label: string, papers: number, shares: Shares][] }) {
	return (
		<div className={styles.compare}>
			<UnderstoodKey />
			{groups.map(([label, papers, shares]) => (
				<div key={label}>
					<h3>{label}, {papers.toLocaleString('en-GB')} papers</h3>
					<div className={styles.shares}>{shares.map((n, k) => <span key={k} style={{ flexGrow: n, background: UNDERSTOOD[k][1] }}>{n > 6 && `${n}%`}</span>)}</div>
				</div>
			))}
		</div>
	);
}
