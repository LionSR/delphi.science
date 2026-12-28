// The "On this page" list of a record.
import type { IconName } from '#app/glyph.tsx';

type Counts = { reproductions: number; talks: number; responses: number; citedBy: number; references: number; posts: number; mentions: number };
type Entry = { href: string; icon: IconName; label: string; n: number };

/** The place to comment and the message for an agent: on a phone they can be ten screens down, and a paper without a post needs them most. */
const ALWAYS = ['#comments', '#agent-review'];

/** The parts of the page that hold something, in page order, and the two ways to add to it. */
export const recordContents = (c: Counts): Entry[] => ([
	{ href: '#reproductions', icon: 'check', label: 'Verification', n: c.reproductions },
	{ href: '#talks', icon: 'video', label: 'Talks', n: c.talks },
	{ href: '#discussed', icon: 'response', label: 'Responses', n: c.responses },
	{ href: '#citations', icon: 'cite', label: 'Cited by', n: c.citedBy },
	{ href: '#references', icon: 'list', label: 'References', n: c.references },
	{ href: '#comments', icon: 'pen', label: c.posts > 0 ? 'Comments and reviews' : 'Write a comment or review', n: c.posts },
	{ href: '#agent-review', icon: 'plug', label: 'Review it with your agent', n: 0 },
	{ href: '#mentioned-in', icon: 'pen', label: 'Mentioned in notes', n: c.mentions },
] satisfies Entry[]).filter(({ href, n }) => n > 0 || ALWAYS.includes(href));
