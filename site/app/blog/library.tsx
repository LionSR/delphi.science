// The pictures of the issue about citations: books, loan stamps and library cards.
import styles from './blog.module.css';

const RED = '#b8322a', GOLD = '#d9a441', SPINES = ['#5d8f7b', '#e9dcb8', '#7a4a2b', '#4f7fa3', '#8f5d6b'];

/** 100 books on four shelves; the first `recent` are from this year. */
export function Shelves({ recent }: { recent: number }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 560" role="img" aria-label={`Of 100 books, ${recent} are from this year`}>
			{Array.from({ length: 100 }, (_, i) => {
				const height = 82 + ((i * 37) % 22), row = Math.floor(i / 25);
				return <rect key={i} x={(i % 25) * 25 + 9} y={row * 128 + 110 - height} width="22" height={height} rx="2" fill={i < recent ? GOLD : SPINES[(i * 7) % 5]} />;
			})}
			{[0, 1, 2, 3].map((row) => <rect key={row} y={row * 128 + 110} width="640" height="10" fill="#8a5a33" />)}
			<g fontSize="26" fill="currentColor"><rect x="4" y="528" width="20" height="24" fill={GOLD} /><text x="34" y="550">2026</text><rect x="150" y="528" width="20" height="24" fill={SPINES[0]} /><text x="180" y="550">1991 to 2025</text></g>
		</svg>
	);
}

/** One round stamp for each team that cited a paper. */
export function Loans({ teams }: { teams: number }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 520" role="img" aria-label={`${teams} stamps, one for each team`}>
			<rect width="640" height="520" rx="8" fill="#f7efd9" /><path d="M0 74H640" stroke={RED} strokeWidth="4" />
			<text x="28" y="50" fontSize="30" fill={RED}>arXiv:1611.02831</text><text x="612" y="50" fontSize="30" textAnchor="end" fill={RED}>2016</text>
			{Array.from({ length: teams }, (_, i) => (
				<g key={i} transform={`translate(${(i % 10) * 60 + 50} ${Math.floor(i / 10) * 70 + 122}) rotate(${((i * 53) % 40) - 20})`} fill="none" stroke={RED} opacity={0.65 + ((i * 7) % 4) * 0.1}><circle r="25" strokeWidth="4" /><path d="M-12 0l8 9l17 -19" strokeWidth="5" /></g>
			))}
		</svg>
	);
}

/** Papers with a stamp for each team that cited them. */
export function Borrowed({ papers }: { papers: [subject: string, year: number, teams: number][] }) {
	const row = 520 / papers.length;
	return (
		<svg className={styles.fill} viewBox="0 0 640 520" role="img" aria-label={papers.map(([subject, , teams]) => `${subject}: ${teams} teams`).join(', ')}>
			{papers.map(([subject, year, teams], i) => (
				<g key={subject} transform={`translate(0 ${i * row})`} fill="currentColor">
					<text y="34" fontSize="28">{subject}</text><text x="640" y="34" fontSize="28" textAnchor="end">{year}</text>
					{Array.from({ length: teams }, (_, k) => <circle key={k} cx={k * 9.8 + 5} cy="58" r="4.2" fill={GOLD} />)}
					<text x={teams * 9.8 + 12} y="67" fontSize="26" fill={GOLD}>{teams}</text>
				</g>
			))}
		</svg>
	);
}

/** Library cards with a stamp for each team. */
export function Cards({ papers }: { papers: [date: string, subject: string, teams: number][] }) {
	return (
		<svg className={styles.fill} viewBox="0 0 640 540" role="img" aria-label={papers.map(([date, subject, teams]) => `${date}, ${subject}: ${teams} teams`).join('; ')}>
			{papers.map(([date, subject, teams], i) => (
				<g key={date} transform={`translate(0 ${i * 184}) rotate(${[-0.8, 0.6, -0.4][i]} 320 80)`}>
					<rect x="6" y="4" width="628" height="164" rx="6" fill="#f7efd9" /><path d="M6 10H634" stroke={RED} strokeWidth="10" />
					<text x="30" y="52" fontSize="28" fill={RED}>{date}</text><text x="30" y="90" fontSize="30" fill="#23201b">{subject}</text>
					{Array.from({ length: teams }, (_, k) => <circle key={k} cx={k * 40 + 48} cy="130" r="16" fill="none" stroke={RED} strokeWidth="5" />)}
					<text x="612" y="146" fontSize="52" textAnchor="end" fill={RED}>{teams}</text>
				</g>
			))}
		</svg>
	);
}

/** A book for each year; its height is the number of citations. */
export function Years({ first, counts }: { first: number; counts: number[] }) {
	const top = Math.max(...counts);
	return (
		<svg className={styles.fill} viewBox="0 0 700 520" role="img" aria-label={`Citations by year of the cited paper: ${counts.map((n, i) => `${first + i}: ${n}`).join(', ')}`}>
			{counts.map((n, i) => {
				const height = (n / top) * 420, x = i * 20;
				return (
					<g key={i} fill="currentColor" fontSize="24" textAnchor="middle">
						<rect x={x + 1} y={460 - height} width="18" height={height} fill={SPINES[(i * 7) % 5]} />
						{(first + i) % 10 === 0 && <><path d={`M${x + 10} 472v8`} stroke="currentColor" strokeWidth="2" /><text x={x + 10} y="506">{first + i}</text></>}
						{n === top && <text x={x + 19} y={448 - height} textAnchor="end">{n}</text>}
					</g>
				);
			})}
			<rect y="460" width="700" height="10" fill="#8a5a33" />
		</svg>
	);
}
