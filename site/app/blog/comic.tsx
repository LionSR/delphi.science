// The scenes of the issue about acknowledgements: people have a round head and a black shirt, AI has a square head and an antenna.
import type { ReactNode } from 'react';
import styles from './blog.module.css';

const INK = '#141414', RED = '#e5291f';
const Line = ({ d, w = 6, c = INK }: { d: string; w?: number; c?: string }) => <path d={d} fill="none" stroke={c} strokeWidth={w} strokeLinecap="round" strokeLinejoin="round" />;
const Words = ({ x, y, size, c = INK, children }: { x: number; y: number; size: number; c?: string; children: ReactNode }) => <text x={x} y={y} fontSize={size} fontWeight="700" fill={c} textAnchor="middle">{children}</text>;
const Scene = ({ label, children }: { label: string; children: ReactNode }) => <svg className={styles.fill} viewBox="0 0 640 480" role="img" aria-label={label}>{children}</svg>;
const Floor = () => <Line d="M10 462H630" />;

type Pose = { ai?: boolean; x: number; y?: number; size?: number; eyes?: 'open' | 'shut' | 'glasses'; mouth?: 'smile' | 'flat' | 'round'; left?: string; right?: string; legs?: boolean };
/** One figure, standing at x, y. `left` and `right` are the arms, from each shoulder. */
function Figure({ ai = false, x, y = 456, size = 1, eyes = 'open', mouth = 'smile', left = 'l-34 40', right = 'l34 40', legs = true }: Pose) {
	return (
		<g transform={`translate(${x} ${y}) scale(${size})`}>
			{legs && <Line d="M-20 -42v38h-14M20 -42v38h14" />}
			<Line d={`M-42 -104${left}M42 -104${right}`} />
			<path d="M-44 -42v-62q0 -22 22 -22h44q22 0 22 22v62z" fill={ai ? '#fff' : INK} stroke={INK} strokeWidth="6" />
			{ai ? (
				<>
					<circle cy="-82" r="9" fill={RED} />
					<Line d="M0 -230v-24" />
					<circle cy="-262" r="9" fill={RED} />
					<rect x="-60" y="-230" width="120" height="98" rx="18" fill="#fff" stroke={INK} strokeWidth="6" />
				</>
			) : (
				<>
					<circle cy="-184" r="56" fill="#fff" stroke={INK} strokeWidth="6" />
					<Line d="M-44 -220q12 -34 46 -28q34 -6 44 30" w={9} />
				</>
			)}
			{eyes === 'shut' ? <Line d="M-34 -188q10 10 20 0M14 -188q10 10 20 0" w={5} /> : (
				<g className={styles.blink} style={{ animationDelay: `${-(x % 40) / 10}s` }}>
					<circle cx="-24" cy="-188" r="8" fill={INK} /><circle cx="24" cy="-188" r="8" fill={INK} />
				</g>
			)}
			{eyes === 'glasses' && <><circle cx="-24" cy="-188" r="19" fill="none" stroke={INK} strokeWidth="5" /><circle cx="24" cy="-188" r="19" fill="none" stroke={INK} strokeWidth="5" /><Line d="M-5 -188h10" w={5} /></>}
			{mouth === 'round' ? <circle cy="-156" r="9" fill={INK} /> : <Line d={mouth === 'smile' ? 'M-16 -160q16 16 32 0' : 'M-14 -158h28'} w={5} />}
		</g>
	);
}
const Sheet = ({ x, y, turn = 0, size = 1 }: { x: number; y: number; turn?: number; size?: number }) => (
	<g transform={`translate(${x} ${y}) rotate(${turn}) scale(${size})`}><rect x="-24" y="-32" width="48" height="64" fill="#fff" stroke={INK} strokeWidth="5" /><Line d="M-13 -16h26M-13 -3h26M-13 10h15" w={4} /></g>
);

export const Students = () => (
	<Scene label="Two AI students in a classroom; one raises a hand">
		<rect x="16" y="16" width="250" height="150" fill={INK} /><Words x={141} y={82} size={40} c="#fff">H = −J Σ σσ</Words><Words x={141} y={136} size={40} c="#fff">+ …</Words>
		<Figure x={90} size={0.95} right="l66 -56" />
		<Figure ai x={320} legs={false} /><Figure ai x={520} legs={false} right="l36 -124" />
		{[320, 520].map((x) => <g key={x}><rect x={x - 84} y="384" width="168" height="24" fill="#fff" stroke={INK} strokeWidth="6" /><Line d={`M${x - 66} 408v50M${x + 66} 408v50`} /></g>)}
		<Words x={594} y={166} size={52} c={RED}>Me!</Words><Floor />
	</Scene>
);
export const Lesson = () => (
	<Scene label="An AI teacher shows a polynomial to a person">
		<rect x="20" y="16" width="360" height="180" fill={INK} /><Words x={200} y={92} size={50} c="#fff">Φ₁₂(x) =</Words><Words x={200} y={160} size={50} c="#fff">x⁴ − x² + 1</Words>
		<Figure ai x={510} size={1.2} left="l-78 -70" /><Figure x={190} size={0.85} mouth="round" /><Floor />
	</Scene>
);
export const PepTalk = () => (
	<Scene label="An AI has fallen asleep and a person tells it that it gave up too quickly">
		<path d="M20 20h400v120h-90l-34 48l-10 -48h-266z" fill="#fff" stroke={INK} strokeWidth="6" strokeLinejoin="round" />
		<Words x={220} y={70} size={38}>“you gave up</Words><Words x={220} y={116} size={38}>too quickly”</Words>
		<Figure x={330} size={1} left="l-70 -20" /><g transform="rotate(-14 140 456)"><Figure ai x={130} size={0.95} eyes="shut" mouth="flat" left="l30 34" right="l-30 34" /></g>
		<rect x="466" y="200" width="150" height="110" fill="#fff" stroke={INK} strokeWidth="6" /><Words x={541} y={248} size={40} c={RED}>two</Words><Words x={541} y={290} size={36} c={RED}>qubits</Words><Line d="M541 310v150" /><Floor />
	</Scene>
);
export const DaysAndMinutes = () => (
	<Scene label="A person with a pile of paper after days; an AI with one sheet after minutes">
		<Line d="M330 30V440" w={4} /><Words x={165} y={90} size={64}>days</Words><Words x={490} y={90} size={64} c={RED}>minutes</Words>
		<Figure x={90} mouth="flat" right="l58 20" />{Array.from({ length: 15 }, (_, i) => <Sheet key={i} x={236 + (i % 3) * 14} y={424 - i * 16} turn={90 + ((i * 37) % 13) - 6} />)}
		<Figure ai x={440} right="l70 -30" /><Sheet x={570} y={300} turn={8} size={1.4} /><Floor />
	</Scene>
);
export const Forty = () => (
	<Scene label="Forty copies of GPT">{Array.from({ length: 40 }, (_, i) => <Figure key={i} ai x={(i % 8) * 78 + 47} y={Math.floor(i / 8) * 94 + 112} size={0.34} legs={false} mouth={(['smile', 'flat', 'round', 'smile'] as const)[(i * 5) % 4]} right={i % 3 ? 'l30 34' : 'l34 -50'} />)}</Scene>
);
export const NewTitle = () => (
	<Scene label="An AI and a person hold up a banner that says title">
		<rect x="30" y="24" width="580" height="130" fill="#fff" stroke={INK} strokeWidth="6" /><Words x={320} y={118} size={84} c={RED}>THE TITLE</Words>
		<Figure ai x={170} left="l-26 -156" right="l40 -156" /><Figure x={460} left="l-40 -156" right="l36 -156" /><Floor />
	</Scene>
);
export const Report = () => (
	<Scene label="An AI with glasses marks a paper in red">
		<Figure ai x={150} size={1.3} eyes="glasses" mouth="flat" right="l90 -20" />
		<g transform="rotate(5 460 230)"><rect x="330" y="40" width="250" height="350" fill="#fff" stroke={INK} strokeWidth="6" /><Line d="M362 96h186M362 142h186M362 188h120M362 234h186M362 280h186M362 326h140" /><Line d="M354 166q90 -40 190 -6M362 262l176 50" w={9} c={RED} /><Words x={536} y={216} size={80} c={RED}>?</Words></g><Floor />
	</Scene>
);
export const Rewrite = () => (
	<Scene label="Sheets of paper fly around while a person rewrites one of them by hand">
		{[[210, 60, -24], [330, 110, 30], [450, 50, 18], [230, 200, -40], [560, 130, -16], [360, 230, 34], [60, 60, 12], [250, 330, 60]].map(([x, y, turn]) => <Sheet key={x} x={x} y={y} turn={turn} size={1.1} />)}
		<Figure ai x={96} mouth="round" left="l-32 -90" right="l46 -90" /><Figure x={540} mouth="flat" left="l-90 26" legs={false} />
		<rect x="330" y="368" width="296" height="22" fill="#fff" stroke={INK} strokeWidth="6" /><Line d="M356 390v68M600 390v68" /><Sheet x={410} y={346} turn={80} /><Line d="M424 340l34 -50" w={9} c={RED} /><Floor />
	</Scene>
);
export const Reader = () => (
	<Scene label="A person reads by a lamp while an AI looks in through the window">
		<rect x="30" y="30" width="260" height="250" fill={INK} /><circle cx="248" cy="76" r="20" fill="#fff" /><Figure ai x={140} y={326} size={0.8} mouth="flat" legs={false} right="l32 -86" />
		<rect x="18" y="276" width="284" height="60" fill="var(--card, #fff)" /><Line d="M18 280h284M30 30h260v250M30 30v250" w={8} />
		<Figure x={420} eyes="shut" left="l12 38" right="l-12 38" legs={false} /><path d="M356 366l64 18l64 -18v66l-64 18l-64 -18z" fill="#fff" stroke={INK} strokeWidth="6" strokeLinejoin="round" /><Line d="M420 384v64" />
		<Line d="M570 456V190M534 456h72" /><path d="M518 190l28 -76h48l28 76z" fill={RED} stroke={INK} strokeWidth="6" strokeLinejoin="round" /><Floor />
	</Scene>
);
