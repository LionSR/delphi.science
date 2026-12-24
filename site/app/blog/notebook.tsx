// The pictures of the issue about conjectures, drawn in pen in a school notebook.
import styles from './blog.module.css';

const INK = '#1f3f94', RED = '#c9302c', PALE = '#93a7d6';

/** The share of abstracts in each field, before and now: a ring, an arrow and a filled dot. */
export function FieldShares({ fields, before, now }: { fields: [name: string, before: number, now: number][]; before: string; now: string }) {
	const x = (n: number) => 20 + n * 19.5, row = 500 / fields.length;
	return (
		<svg className={styles.fill} viewBox="0 0 640 560" role="img" aria-label={fields.map(([name, a, b]) => `${name}: ${a}%, then ${b}%`).join('. ')}>
			<g fontSize="27" fill={INK}><circle cx="16" cy="20" r="9" fill="none" stroke={INK} strokeWidth="3" /><text x="36" y="29">{before}</text><circle cx="286" cy="20" r="10" fill={RED} /><text x="306" y="29">{now}</text></g>
			{fields.map(([name, a, b], i) => {
				const y = i * row + 100;
				return (
					<g key={name}>
						<text x="8" y={y - 16} fontSize="29" fill={INK}>{name}</text>
						<path d={`M${x(0)} ${y}H${x(30)}`} stroke={PALE} strokeWidth="1.5" />
						<path d={`M${x(a)} ${y}H${x(b)}`} stroke={RED} strokeWidth="4" />
						<circle cx={x(a)} cy={y} r="8" fill="#fff" stroke={INK} strokeWidth="3" />
						<circle cx={x(b)} cy={y} r="10" fill={RED} />
						<text x={x(b) + 18} y={y + 9} fontSize="28" fill={RED}>{b}%</text>
					</g>
				);
			})}
		</svg>
	);
}

/** Shares in percent as hatched bars. */
export function Hatched({ rows }: { rows: [label: string, percent: number, red?: boolean][] }) {
	const row = 560 / rows.length;
	return (
		<svg className={styles.fill} viewBox="0 0 640 560" role="img" aria-label={rows.map(([label, n]) => `${label}: ${n}%`).join('. ')}>
			<defs>{[INK, RED].map((colour, k) => <pattern key={colour} id={`hatch${k}`} width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(38)"><path d="M0 5H10" stroke={colour} strokeWidth="4" /></pattern>)}</defs>
			{rows.map(([label, n, red], i) => (
				<g key={label} transform={`translate(4 ${i * row})`} fill={red ? RED : INK}>
					<text y="38" fontSize="34" fill={INK}>{label}</text>
					<rect y="54" width={n * 10.6} height={row - 76} fill={`url(#hatch${red ? 1 : 0})`} stroke={red ? RED : INK} strokeWidth="4" />
					<text x={n * 10.6 + 16} y={54 + (row - 76) / 2 + 17} fontSize="50">{n}%</text>
				</g>
			))}
		</svg>
	);
}

/** A hundred question marks; `crossed` of them are crossed out in red. */
export function Questions({ crossed }: { crossed: number }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 600" role="img" aria-label={`${crossed} of 100 question marks are crossed out`}>
			{Array.from({ length: 100 }, (_, i) => (
				<g key={i} transform={`translate(${(i % 10) * 64 + 32} ${Math.floor(i / 10) * 60 + 30}) rotate(${((i * 47) % 24) - 12})`}>
					<text y="17" fontSize="50" textAnchor="middle" fill={i < crossed ? PALE : INK}>?</text>
					{i < crossed && <path d="M-20 -19C-8 -6 8 8 20 20M19 -21C8 -6 -8 7 -21 18" fill="none" stroke={RED} strokeWidth="6" strokeLinecap="round" />}
				</g>
			))}
		</svg>
	);
}

/** Counts as tally marks: four strokes and a fifth across them. */
export function Tally({ rows }: { rows: [name: string, n: number][] }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 580" role="img" aria-label={rows.map(([name, n]) => `${name}: ${n}`).join(', ')}>
			{rows.map(([name, n], k) => (
				<g key={name} transform={`translate(0 ${k * 83})`}>
					<text x="4" y="46" fontSize="34" fill={INK}>{name}</text>
					{Array.from({ length: n }, (_, i) => {
						const x = Math.floor(i / 5) * 72 + 262, c = i % 5, lean = ((i * 5 + k * 3) % 5) - 2;
						return <path key={i} d={c < 4 ? `M${x + c * 13 + lean} 14L${x + c * 13 - lean} 58` : `M${x - 9} 50L${x + 50} 22`} stroke={RED} strokeWidth="4.5" strokeLinecap="round" />;
					})}
					<text x="636" y="46" fontSize="34" textAnchor="end" fill={RED}>{n}</text>
				</g>
			))}
		</svg>
	);
}
