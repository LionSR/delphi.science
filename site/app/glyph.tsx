// Small marks beside a word: a state, a kind of work or a subject. Each is drawn on a 16-unit square at the text's own size and colour.
const PATHS = {
	check: 'M3 8.5l3.2 3.2L13 4.6',
	cross: 'M4 4l8 8M12 4l-8 8',
	question: 'M5.6 5.6a2.4 2.4 0 1 1 3.5 2.2c-.8.4-1.1.8-1.1 1.7M8 12.4v.1',
	alert: 'M8 3.2v6M8 12.4v.1',
	part: 'M8 2.8a5.2 5.2 0 1 0 0 10.4zM8 2.8a5.2 5.2 0 0 1 0 10.4',
	out: 'M6 4h6v6M12 4l-7.6 7.6',
	paper: 'M4 2.2h5.3l2.9 2.9v8.7H4zM9 2.4v3h3',
	code: 'M5.4 4.4L1.9 8l3.5 3.6M10.6 4.4L14.1 8l-3.5 3.6',
	data: 'M3 4.3c0-2.4 10-2.4 10 0v7.4c0 2.4-10 2.4-10 0zM3 4.3c0 2.4 10 2.4 10 0',
	problem: 'M8 2.2a5.8 5.8 0 1 0 0 11.6A5.8 5.8 0 0 0 8 2.2zM8 8v.1',
	lean: 'M2.8 2.8L8 13.4l5.2-10.6M4.8 7h6.4',
	flask: 'M5.8 2.2h4.4M6.6 2.4v4.2L2.9 13.6h10.2L9.4 6.6V2.4',
	chip: 'M4.4 4.4h7.2v7.2H4.4zM6.4 1.9v2.3M9.6 1.9v2.3M6.4 11.8v2.3M9.6 11.8v2.3M1.9 6.4h2.3M1.9 9.6h2.3M11.8 6.4h2.3M11.8 9.6h2.3',
	statement: 'M3.6 2.2h8.8v11.6H3.6zM6 5.8h4M6 8.6h4',
	none: 'M8 2.2a5.8 5.8 0 1 0 0 11.6A5.8 5.8 0 0 0 8 2.2zM4 4l8 8',
	several: 'M8 2.2l6 3.2-6 3.2-6-3.2zM2.2 9.4L8 12.6l5.8-3.2',
	response: 'M2.2 3.2h11.6v7.4H8.2l-3.4 3v-3H2.2z',
	cite: 'M6.4 4.2C4 4.8 2.8 6.4 2.8 9v2.8h3.8V8.4H4.4M13.2 4.2c-2.4.6-3.6 2.2-3.6 4.8v2.8h3.8V8.4h-2.2',
	list: 'M2.6 4h.1M2.6 8h.1M2.6 12h.1M5.8 4h7.8M5.8 8h7.8M5.8 12h7.8',
	pen: 'M2.8 13.2l.8-3.3 7.3-7.3 2.5 2.5-7.3 7.3z',
	star: 'M8 2l1.8 3.9 4.2.5-3.1 2.9.8 4.2L8 11.4l-3.7 2.1.8-4.2L2 6.4l4.2-.5z',
	math: 'M12.2 3H4l4.6 5L4 13h8.2',
	physics: 'M8 5.4c3.7 0 6.2 1.1 6.2 2.6S11.7 10.6 8 10.6 1.8 9.5 1.8 8 4.3 5.4 8 5.4zM8 1.8c1.5 0 2.6 2.5 2.6 6.2S9.5 14.2 8 14.2 5.4 11.7 5.4 8 6.5 1.8 8 1.8z',
	cs: 'M2 3.2h12v9.6H2zM4.8 6.2L6.7 8l-1.9 1.8M8.4 10h2.6',
	stat: 'M1.8 12.6c3.6 0 3.6-9 6.2-9s2.6 9 6.2 9',
	'q-bio': 'M3.2 12.8C2.6 6.4 6.4 3 13 3c.2 6.4-3 10-8.6 9.2M3 13.4l5.6-6',
	eess: 'M9.2 1.9L3.9 9h3.9l-1 5.1L12.1 7H8.2z',
	econ: 'M2 12.2l4-4.3 2.6 2.5L13.8 4.8M10.2 4.6h3.7v3.7',
} as const;

export type IconName = keyof typeof PATHS;
/** States are drawn heavier than kinds of work and subjects. */
const STATES = new Set<IconName>(['check', 'cross', 'question', 'alert', 'part', 'out']);
export const isIcon = (name: string): name is IconName => Object.hasOwn(PATHS, name);

/** Decorative: the word beside it says the same thing. */
export const Icon = ({ name }: { name: IconName }) => (
	<svg className="icon" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth={STATES.has(name) ? 1.8 : 1.4} strokeLinecap="round" strokeLinejoin="round">
		<path d={PATHS[name]} fill={name === 'part' ? 'currentColor' : undefined} fillOpacity={name === 'part' ? 0.35 : undefined} />
	</svg>
);
