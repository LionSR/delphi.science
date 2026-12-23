// Pictures for blog posts.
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
					<svg viewBox={`0 0 98 ${rows * 10}`} role="img" aria-label={`${month}: ${declared} of ${papers} papers`}>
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
export function Found({ papers, found }: { papers: number; found: number }) {
	return <div className={styles.found} role="img" aria-label={`${found} of ${papers} papers`}>{Array.from({ length: papers }, (_, i) => <i key={i} className={i < found ? styles.on : undefined} />)}</div>;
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

const LABS = [['OpenAI', '#0b6b52'], ['Claude', '#c93f14']] as const;

/** Proofs and code over the periods of the year: a line for each lab in its 95% band. */
export function Trends({ periods, proofs, code }: { periods: string[]; proofs: [openai: Interval[], claude: Interval[]]; code: [openai: Interval[], claude: Interval[]] }) {
	const x = (i: number) => 24 + (i * 280) / (periods.length - 1), y = (n: number) => 250 - n * 2.8;
	return (
		<div className={`${styles.two} ${styles.stack}`}>
			{([['Proofs', proofs], ['Code', code]] as const).map(([use, series]) => (
				<div key={use}>
					<h3>{use}</h3>
					<svg viewBox="0 0 400 290" role="img" aria-label={series.map((line, k) => `${LABS[k][0]}: ${line.map(([, n]) => `${n}%`).join(', ')}`).join('. ')}>
						{series.map((line, k) => (
							<g key={k} fill={LABS[k][1]} fontSize="19" fontWeight="700">
								<path d={`M${line.map(([low], i) => `${x(i)} ${y(low)}`).join('L')}L${line.map(([, , high], i) => `${x(i)} ${y(high)}`).reverse().join('L')}z`} opacity="0.2" />
								<path d={`M${line.map(([, n], i) => `${x(i)} ${y(n)}`).join('L')}`} fill="none" stroke={LABS[k][1]} strokeWidth="4" />
								{line.map(([, n], i) => <circle key={i} cx={x(i)} cy={y(n)} r="5" />)}
								<text x={x(0)} y={y(line[0][1]) + (line[0][1] > series[1 - k][0][1] ? -14 : 28)} textAnchor="middle">{line[0][1]}%</text>
								<text x={x(line.length - 1) + 12} y={y(line.at(-1)![1]) - 2}>{LABS[k][0]}</text>
								<text x={x(line.length - 1) + 12} y={y(line.at(-1)![1]) + 19}>{line.at(-1)![1]}%</text>
							</g>
						))}
						{periods.map((period, i) => <text key={period} x={x(i)} y="280" fontSize="16" fill="#170f3d" textAnchor={i ? 'middle' : 'start'} dx={i ? 0 : -24}>{period}</text>)}
					</svg>
				</div>
			))}
		</div>
	);
}

/** One sheet for every paper; the first `marked` ones of each group are coloured. */
export function Papers({ groups, marked }: { groups: [label: string, papers: number, marked: number][]; marked: string }) {
	return (
		<>
			<div className={styles.two}>
				{groups.map(([label, papers, n]) => (
					<div key={label}>
						<div className={styles.big}>{papers}</div>
						<b>{label}</b>
						<div className={styles.papers}>{Array.from({ length: papers }, (_, i) => <i key={i} className={i < n ? styles.on : undefined} />)}</div>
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
		<div className={`${styles.two} ${styles.stack}`}>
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

/** Parts of a hundred, as one strip. */
export function Strip({ parts }: { parts: [label: string, percent: number, colour: string][] }) {
	return (
		<div className={styles.strip} style={{ '--parts': parts.map(([, n]) => `${n}fr`).join(' ') } as CSSProperties}>
			{parts.map(([label, n, colour]) => <div key={label} style={{ background: colour }}><strong>{n}%</strong><span>{label}</span></div>)}
		</div>
	);
}

/** The two versions of the proof as stacks of paper, with a person, all at one scale. */
export function Stacks() {
	const metre = 18, floor = 580, person = 1.75 * metre;
	return (
		<svg className={`${styles.wide} ${styles.stacks}`} viewBox="0 0 1000 640" role="img" aria-label="A stack of paper 31 metres high, a person, and a stack 15 centimetres high">
			<g fill="#fff">{Array.from({ length: 62 }, (_, i) => <rect key={i} x={60 + ((i * 7) % 5) * 2} y={floor - (i + 1) * 9} width="200" height="7.5" />)}</g>
			<g fill="#170f3d"><circle cx="400" cy={floor - person + 4} r="5" /><rect x="394" y={floor - person + 11} width="12" height={person - 11} rx="4" /></g>
			<rect x="620" y={floor - 0.15 * metre} width="200" height={0.15 * metre} fill="#c93f14" />
			<path d={`M0 ${floor + 1}H1000`} stroke="#170f3d" strokeWidth="3" />
			<g fill="#170f3d"><text x="300" y="80" className={styles.value}>31 m</text><text x="300" y="130">20 November</text><text x="620" y={floor - 90} className={styles.value} fill="#a32f0c">15 cm</text><text x="620" y={floor - 38}>25 November</text><text x="400" y="626" textAnchor="middle">a person</text></g>
		</svg>
	);
}

export function Stamps({ names }: { names: string[] }) {
	return (
		<div className={styles.stamps}>
			{names.map((name, i) => (
				<svg key={name} viewBox="0 0 200 200" role="img" aria-label={`${name}: accepted`}>
					<g transform={`rotate(${[-8, 6, -4, 9, -6][i % 5]} 100 100)`} fill="none" stroke="#b3260f">
						<circle cx="100" cy="100" r="90" strokeWidth="7" /><circle cx="100" cy="100" r="76" strokeWidth="3" />
						<path d="M76 56l16 17 34-36" strokeWidth="9" />
						<text x="100" y="112" textAnchor="middle" fontSize="24" fontWeight="700" fill="#b3260f" stroke="none">{name}</text>
						<text x="100" y="142" textAnchor="middle" fontSize="19" fontWeight="700" fill="#b3260f" stroke="none">accepted</text>
					</g>
				</svg>
			))}
		</div>
	);
}

/** A stamp that nobody has given yet. */
export function EmptyStamp({ name }: { name: string }) {
	return (
		<svg className={styles.single} viewBox="0 0 200 200" role="img" aria-label={`${name}: not yet`}>
			<circle cx="100" cy="100" r="90" fill="none" stroke="#170f3d" strokeWidth="5" strokeDasharray="12 9" />
			<g fill="#170f3d" fontWeight="700" textAnchor="middle"><text x="100" y="98" fontSize="20">{name}</text><text x="100" y="128" fontSize="19">not yet</text></g>
		</svg>
	);
}

/** Pages spread like a hand of cards. */
export function Fan({ pages }: { pages: number }) {
	return (
		<svg className={styles.wide} viewBox="0 0 1000 480" role="img" aria-label={`${pages} pages`}>
			{Array.from({ length: pages }, (_, i) => <rect key={i} x="450" y="20" width="100" height="250" fill="#fff6e6" stroke="#170f3d" strokeWidth="2" transform={`rotate(${-86 + (172 * i) / (pages - 1)} 500 460)`} />)}
			<text x="500" y="460" textAnchor="middle" fontSize="130" fontWeight="700" fill="#170f3d">{pages}</text>
		</svg>
	);
}

// Works citing the proof by the day they came out, 21 November to 22 December: [by AI, by others].
const CITING = [[6, 1], [0, 4], [11, 1], [6, 2], [4, 1], [3, 1], [1, 2], [5, 1], [9, 2], [7, 0], [6, 2], [2, 2], [10, 1], [2, 1], [1, 3], [1, 0], [3, 1], [2, 2], [4, 1], [6, 1], [2, 2], [1, 1], [2, 0], [3, 3], [21, 1], [7, 0], [7, 1], [3, 0], [3, 0], [3, 0], [2, 1], [6, 0]];

/** A square for every work that cites the proof, by day. */
export function Citations() {
	return (
		<>
			<p className={styles.key}><i style={{ background: '#2ecfa0' }} /> by AI <i style={{ background: '#ffc31f' }} /> by others</p>
			<svg className={styles.wide} viewBox="0 0 1024 512" role="img" aria-label="Works citing the proof on each day, 21 November to 22 December">
				{CITING.map(([ai, other], day) => Array.from({ length: ai + other }, (_, i) => <rect key={`${day}.${i}`} x={day * 32 + 2} y={512 - (i + 1) * 23} width="28" height="20" rx="3" fill={i < ai ? '#2ecfa0' : '#ffc31f'} />))}
			</svg>
			<div className={styles.ends}><b>21 November</b><b>22 December</b></div>
		</>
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
	const x = (t: number) => (t / 51) * 1120, floor = 300;
	const curve = Array.from({ length: 901 }, (_, i) => (i * 51) / 900).map((t) => `${x(t).toFixed(1)} ${(floor - 80 * zeta(t)).toFixed(1)}`);
	return (
		<svg className={styles.wide} viewBox="0 0 1120 330" role="img" aria-label="The size of the Riemann zeta function on the critical line. It reaches zero ten times.">
			<path d={`M${curve.join('L')}V${floor}H0z`} fill="#2ecfa0" />
			<path d={`M0 ${floor}H1120`} stroke="#f5efdd" strokeWidth="3" />
			{ZEROS.map((t) => <circle key={t} cx={x(t)} cy={floor} r="10" fill="#ffc31f" />)}
		</svg>
	);
}
