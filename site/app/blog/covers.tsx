// The cover of each issue, shown on its page and in the list of issues.
import type { ReactNode } from 'react';
import type { Colour } from './issue.tsx';
import { Compare, EveryPaper, Found, Sheets, Stacks } from './pictures.tsx';

// hep-th papers by month of first submission in 2026, and how many of them say they used AI.
const MONTHS: [string, number, number][] = [['Jan', 299, 9], ['Feb', 289, 9], ['Mar', 370, 17], ['Apr', 391, 29], ['May', 418, 29], ['Jun', 458, 39], ['Jul', 446, 40], ['Aug', 434, 85], ['Sep', 505, 127], ['Oct', 611, 234], ['Nov', 684, 336], ['Dec', 631, 334]];

export const COVERS = {
	'riemann-hypothesis': ['sky', <Stacks />],
	'gpt-and-claude': ['peach', <Compare proofs={[[67, 70, 72], [37, 41, 46]]} code={[[34, 37, 39], [65, 69, 72]]} />],
	'a-year-of-ai-in-physics': ['navy', <EveryPaper months={MONTHS} />],
	'open-and-closed-models': ['yellow', <Found papers={1000} found={15} />],
	'who-understands-ai-papers': ['green', <Sheets shares={[19, 49, 32]} />],
} satisfies Record<string, [Colour, ReactNode]>;
