// Small marks beside a word: a state, a kind of work or a subject. Each is drawn on a 16-unit square at the text's own size and colour.
import { ICON_PATHS as PATHS } from '#lib/icon-paths.ts';

export type IconName = keyof typeof PATHS;
/** States are drawn heavier than kinds of work and subjects. */
const STATES = new Set<IconName>(['check', 'cross', 'question', 'alert', 'part', 'out']);
/** The drawing alone, for pictures that are not part of a page (lib/og.tsx). */
export const iconPath = (name: IconName) => PATHS[name];
export const isIcon = (name: string): name is IconName => Object.hasOwn(PATHS, name);

/** Decorative: the word beside it says the same thing. */
export const Icon = ({ name }: { name: IconName }) => (
	<svg className="icon" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth={STATES.has(name) ? 1.8 : 1.4} strokeLinecap="round" strokeLinejoin="round">
		<path d={PATHS[name]} fill={name === 'part' ? 'currentColor' : undefined} fillOpacity={name === 'part' ? 0.35 : undefined} />
	</svg>
);
