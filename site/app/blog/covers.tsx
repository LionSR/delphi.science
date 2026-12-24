// The cover of each issue, shown on its page and in the list of issues.
import type { ReactNode } from 'react';
import type { Slug } from '#lib/blog.ts';
import { Students } from './comic.tsx';
import type { Colour } from './issue.tsx';
import { Shelves } from './library.tsx';
import { Changed } from './metro.tsx';
import { Columns, Compare, EveryPaper, Found, Sheets, TwoTools } from './pictures.tsx';
import { Notices } from './wanted.tsx';

// hep-th papers by month of first submission in 2026, and how many of them say they used AI.
const MONTHS: [string, number, number][] = [['Jan', 299, 9], ['Feb', 289, 9], ['Mar', 370, 17], ['Apr', 391, 29], ['May', 418, 29], ['Jun', 458, 39], ['Jul', 446, 40], ['Aug', 434, 85], ['Sep', 505, 127], ['Oct', 611, 234], ['Nov', 684, 336], ['Dec', 631, 334]];

// Percent of arXiv abstracts in mathematics that mention a conjecture, by month of first submission in 2026.
const ABSTRACTS: [string, number][] = [['Jan', 6], ['Feb', 6], ['Mar', 6], ['Apr', 6], ['May', 7], ['Jun', 7], ['Jul', 9], ['Aug', 10], ['Sep', 11], ['Oct', 10], ['Nov', 10], ['Dec', 13]];

export const COVERS = {
	'riemann-hypothesis': ['sky', <TwoTools />],
	'gpt-and-claude': ['peach', <Compare proofs={[[67, 70, 72], [37, 41, 46]]} code={[[34, 37, 39], [65, 69, 72]]} />],
	'a-year-of-ai-in-physics': ['navy', <EveryPaper months={MONTHS} />],
	'open-and-closed-models': ['yellow', <Found papers={1000} found={15} />],
	'who-understands-ai-papers': ['green', <Sheets shares={[19, 49, 32]} />],
	'thanking-ai': ['yellow', <Students />],
	'what-ai-papers-cite': ['green', <Shelves recent={49} />],
	'wanted-in-physics': ['sky', <Notices />],
	'new-model-same-lab': ['green', <Changed lines={[['Replaced all models', 54, 'RED'], ['Replaced the lab', 2, 'YELLOW']]} />],
	'year-of-the-conjecture': ['sky', <Columns rows={ABSTRACTS} />],
} satisfies Record<string, [Colour, ReactNode]>;

/** Every issue has a look of its own: its letters and colours. The shape and grid of the cards stay the same. */
export const LOOKS = {
	'riemann-hypothesis': 'book',
	'gpt-and-claude': 'game',
	'a-year-of-ai-in-physics': 'night',
	'open-and-closed-models': 'poster',
	'who-understands-ai-papers': 'form',
	'thanking-ai': 'comic',
	'what-ai-papers-cite': 'library',
	'wanted-in-physics': 'wanted',
	'new-model-same-lab': 'metro',
	'year-of-the-conjecture': 'notebook',
} satisfies Record<Slug, string>;
