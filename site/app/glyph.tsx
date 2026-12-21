// Small marks that carry a state next to one word. Each is drawn on a 16-unit square at the text's own size and colour.
const PATHS = {
	check: 'M3 8.5l3.2 3.2L13 4.6',
	cross: 'M4 4l8 8M12 4l-8 8',
	question: 'M5.6 5.6a2.4 2.4 0 1 1 3.5 2.2c-.8.4-1.1.8-1.1 1.7M8 12.4v.1',
	alert: 'M8 3.2v6M8 12.4v.1',
	part: 'M8 2.8a5.2 5.2 0 1 0 0 10.4zM8 2.8a5.2 5.2 0 0 1 0 10.4',
	out: 'M6 4h6v6M12 4l-7.6 7.6',
} as const;

export type IconName = keyof typeof PATHS;

/** Decorative: the word beside it says the same thing. */
export const Icon = ({ name }: { name: IconName }) => (
	<svg className="icon" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
		<path d={PATHS[name]} fill={name === 'part' ? 'currentColor' : undefined} fillOpacity={name === 'part' ? 0.35 : undefined} />
	</svg>
);
