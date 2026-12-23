// The pictures of the issue about open problems: notices on a wall.
import type { ReactNode } from 'react';
import styles from './blog.module.css';

const INK = '#1d1d1b', RED = '#c8241b', BLUE = '#1f4fa3', YELLOW = '#ffd84a', PAPER = '#fffdf5';

const Hole = () => <><circle r="38" fill={INK} /><ellipse rx="70" ry="15" fill="none" stroke={RED} strokeWidth="6" /></>;
const Mark = ({ size, children, fill = '#fff' }: { size: number; children: ReactNode; fill?: string }) => <text y={size * 0.36} fontSize={size} fontWeight="700" textAnchor="middle" fill={fill}>{children}</text>;

export function Notices() {
	const notices: [name: string, year: number, picture: ReactNode][] = [
		['magnetic monopole', 1931, <><circle r="40" fill={RED} /><Mark size={44}>N</Mark></>],
		['warm superconductor', 1964, <><rect x="-44" y="-40" width="88" height="30" fill={INK} /><path d="M-30 4v20M0 4v20M30 4v20" stroke={BLUE} strokeWidth="6" /><ellipse cy="42" rx="70" ry="12" fill="#b9b9b0" /></>],
		['decaying proton', 1973, <><circle cx="-24" r="36" fill={RED} /><g transform="translate(-24 0)"><Mark size={40}>p</Mark></g><path d="M22 -12l44 -26M22 12l44 26" stroke={INK} strokeWidth="6" /></>],
		['glow of a black hole', 1974, <Hole />],
	];
	return (
		<svg className={styles.fill} viewBox="0 0 640 600" role="img" aria-label={notices.map(([name, year]) => `${name}, wanted since ${year}`).join('; ')}>
			{notices.map(([name, year, picture], i) => (
				<g key={name} transform={`translate(${(i % 2) * 322 + 159} ${Math.floor(i / 2) * 304 + 148}) rotate(${[-2, 1.5, 1.2, -1.6][i]})`}>
					<rect x="-148" y="-136" width="296" height="280" fill={PAPER} /><rect x="-36" y="-148" width="72" height="24" fill={YELLOW} />
					<g transform="translate(0 -44)">{picture}</g>
					<text y="66" fontSize="25" fontWeight="700" textAnchor="middle" fill={INK}>{name}</text><text y="112" fontSize="30" textAnchor="middle" fill={RED}>since {year}</text>
				</g>
			))}
		</svg>
	);
}

/** One magnet, cut into two and then four: every piece has both poles. */
export function Magnets() {
	return (
		<svg className={styles.fill} viewBox="0 0 640 480" role="img" aria-label="A magnet cut into two and then four pieces; every piece has a north and a south pole">
			{[1, 2, 4].map((pieces, row) => Array.from({ length: pieces }, (_, i) => {
				const width = (640 - (pieces - 1) * 28) / pieces, x = i * (width + 28);
				return <g key={`${row}${i}`} transform={`translate(${x} ${row * 168 + 12})`}><rect width={width / 2} height="112" fill={RED} /><rect x={width / 2} width={width / 2} height="112" fill={BLUE} /><g transform={`translate(${width / 4} 56)`}><Mark size={56}>N</Mark></g><g transform={`translate(${width * 0.75} 56)`}><Mark size={56}>S</Mark></g></g>;
			}))}
		</svg>
	);
}

/** Three temperatures in °C, warmest first, on one scale from absolute zero up. */
export function Thermometer({ marks }: { marks: [celsius: number, label: string, colour: string][] }) {
	const y = (celsius: number) => 470 - ((celsius + 273) / 310) * 440;
	return (
		<svg className={styles.fill} viewBox="0 0 640 520" role="img" aria-label={marks.map(([c, label]) => `${label}: ${c} °C`).join('; ')}>
			<rect x="60" y="14" width="56" height="456" rx="28" fill={PAPER} stroke={INK} strokeWidth="6" /><circle cx="88" cy="470" r="44" fill={BLUE} stroke={INK} strokeWidth="6" />
			<rect x="76" y={y(marks[0][0])} width="24" height={470 - y(marks[0][0])} fill={BLUE} />
			{marks.map(([celsius, label, colour], i) => { const at = y(celsius) + [14, -14, 44][i]; return <g key={label} fill={colour}><path d={`M100 ${y(celsius)}H170L200 ${at - 15}`} fill="none" stroke={colour} strokeWidth="6" /><text x="212" y={at} fontSize="44" fontWeight="700">{String(celsius).replace('-', '−')} °C</text><text x="400" y={at} fontSize="28" fill={INK}>{label}</text></g>; })}
		</svg>
	);
}

/** Numbers of years written out in full. */
export function LongTimes({ times }: { times: [label: string, digits: string][] }) {
	return (
		<div className={styles.times}>
			{times.map(([label, digits]) => <div key={label}><h3>{label}</h3><p>{digits.replace(/\B(?=(\d{3})+$)/g, ' ')}</p></div>)}
		</div>
	);
}

export function Glow() {
	return (
		<svg className={styles.fill} viewBox="0 0 640 480" role="img" aria-label="A black hole as heavy as the Sun: 0.00000006 degrees above absolute zero. Empty space: 2.7 degrees.">
			<rect width="640" height="480" fill="#0c1220" />{Array.from({ length: 60 }, (_, i) => <circle key={i} cx={(i * 0.618 * 640) % 640} cy={(i * 0.7549 * 480) % 480} r={1 + (i % 3)} fill="#fff" opacity="0.6" />)}
			<g transform="translate(320 150) scale(2.2)"><circle r="40" fill="#000" stroke="#ff9d3c" strokeWidth="1.5" /></g>
			<g fill="#fff" textAnchor="middle"><text x="320" y="298" fontSize="52" fontWeight="700">0.00000006 degrees</text><text x="320" y="334" fontSize="28">a black hole as heavy as the Sun</text><text x="320" y="420" fontSize="52" fontWeight="700" fill={YELLOW}>2.7 degrees</text><text x="320" y="456" fontSize="28">the space around it</text></g>
		</svg>
	);
}

/** A pile of notices for each period. */
export function Piles({ periods }: { periods: [label: string, problems: number][] }) {
	const top = Math.max(...periods.map(([, n]) => n)), width = 640 / periods.length;
	return (
		<svg className={styles.fill} viewBox="0 0 640 500" role="img" aria-label={periods.map(([label, n]) => `${label}: ${n}`).join(', ')}>
			{periods.map(([label, n], i) => {
				const height = (n / top) * 390;
				return <g key={label} fontSize="25" fontWeight="700" textAnchor="middle" fill={INK}><rect x={i * width + 4} y={450 - height} width={width - 8} height={height} fill={PAPER} stroke={INK} strokeWidth="3" /><text x={(i + 0.5) * width} y={438 - height}>{n.toLocaleString('en-US')}</text><text x={(i + 0.5) * width} y="486">{label}</text></g>;
			})}
		</svg>
	);
}

/** 100 notices: open, partly solved (half filled) and solved (filled). */
export function Status({ partly, solved }: { partly: number; solved: number }) {
	const open = 100 - partly - solved;
	return (
		<svg className={styles.fill} viewBox="0 0 640 540" role="img" aria-label={`Of 100 problems, ${open} are open, ${partly} are partly solved and ${solved} is solved`}>
			{Array.from({ length: 100 }, (_, i) => { const x = (i % 10) * 64 + 6, y = Math.floor(i / 10) * 48 + 4; return <g key={i}><rect x={x} y={y} width="52" height="38" fill={PAPER} />{i >= open && <rect x={x} y={y} width={i >= 100 - solved ? 52 : 26} height="38" fill={i >= 100 - solved ? RED : BLUE} />}<rect x={x} y={y} width="52" height="38" fill="none" stroke={INK} strokeWidth="3" /></g>; })}
			<g fontSize="28" fontWeight="700" fill={INK}><rect x="6" y="502" width="26" height="26" fill={PAPER} stroke={INK} strokeWidth="3" /><text x="42" y="525">open</text><rect x="170" y="502" width="26" height="26" fill={BLUE} /><text x="206" y="525">partly solved</text><rect x="440" y="502" width="26" height="26" fill={RED} /><text x="476" y="525">solved</text></g>
		</svg>
	);
}
