// The blog's posts, newest first, numbered like a journal: a volume a year. The post's page, the list at /blog and the feed at /blog.atom all read their text here.
import { xml } from '#lib/posts/atom.ts';
import { NAME, SITE } from '#lib/view.ts';

export type Card = { title: string; text: string };
export type Slug = 'riemann-hypothesis' | 'gpt-and-claude' | 'a-year-of-ai-in-physics';
/** The rules an issue follows are in docs/blog.md. One issue: one story, told in order by its cards. `covers` is the period it reports on; `published` is the day it came out. */
export type Post = { slug: Slug; volume: number; issue: number; covers: string; published: string; title: string; finding: string; summary: string; cards: Record<string, Card>; method: string; ai: string };

const MADE_BY_CLAUDE = 'Claude Opus 5.6 counted the papers, drew the pictures and wrote the text. Gemini suggested edits to the wording.';

export const RIEMANN = {
	slug: 'riemann-hypothesis',
	volume: 1,
	issue: 1,
	covers: '20 November to 22 December 2026',
	published: '2026-12-23',
	title: 'The first month of the Riemann hypothesis proof',
	finding: 'The proof became 200 times shorter in five days',
	summary: 'On paper, the first version would make a stack 31 metres high. Five days later there was one that would make a stack of 15 centimetres.',
	cards: {
		question: {
			title: 'The question was 167 years old',
			text: 'In 1859 Bernhard Riemann guessed where the function below equals zero. The answer tells us how evenly the prime numbers are spread. On 20 November 2026 a proof came out, written with the AI model Claude.',
		},
		checked: {
			title: 'Computers checked it first',
			text: 'The proof is written in Lean, a language that lets a computer check every step. Five different programs have checked and accepted the short version.',
		},
		readable: {
			title: 'Then came a version for people',
			text: 'On 5 December a mathematician explained the proof in 39 pages.',
		},
		cited: {
			title: 'Now others are using it',
			text: '190 other works cite the proof, and AI wrote 150 of them. Most are in number theory. One uses it to study wormholes.',
		},
		next: {
			title: 'No mathematician has read all of the code',
			text: 'The 39 pages explain the argument. The short version still has 76,149 lines, and its page says that no mathematician has read it through.',
		},
	},
	method: 'The proof is by Levent Alpöge and Claude, and also covers the generalized hypothesis for Dirichlet L-functions. The first version has 15,531,759 lines of code and the version of 25 November has 76,149, as counted by Andrew Sutherland without blank lines and comments. The stack heights assume 50 lines on each side of a sheet that is 0.1 mm thick. The 39-page account is arXiv:2612.09198, and the wormhole paper is arXiv:2612.21475. Citations come from the Delphi index on 23 December, without the authors’ own. Three of the 190 works are dated before the proof because they cite it in a later version, and the chart leaves them out.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const GPT_AND_CLAUDE = {
	slug: 'gpt-and-claude',
	volume: 1,
	issue: 2,
	covers: 'January to December 2026',
	published: '2026-12-23',
	title: 'GPT and Claude in physics',
	finding: 'Quantum physicists use GPT more for proofs and Claude more for code',
	summary: 'We compared 1,221 quantum physics papers that name only OpenAI, which makes GPT, with 532 that name only Claude or its maker, Anthropic.',
	cards: {
		year: {
			title: 'It was like this all year',
			text: 'Both are used more for proofs and code than they were early in the year. OpenAI stayed ahead for proofs, and Claude for code.',
		},
		field: {
			title: 'In fundamental physics the two are even for proofs',
			text: 'Claude is used more for code there too. For proofs the two numbers are too close to tell apart. We do not know why quantum physics is different.',
		},
		both: {
			title: 'We cannot say which one is better',
			text: 'We have not compared the results. It is also getting harder to compare, because more papers name both: 7% in January and 33% in December.',
		},
	},
	method: 'Quantum physics means arXiv’s quant-ph, and fundamental physics means hep-th (particles, strings and gravity). Papers were first submitted in 2026, up to 21 December. The percentages are of papers that say how they used AI. “Proofs” includes calculations and derivations, and “code” includes numerical work. A paper can report several uses of AI. A program sorts the uses from the authors’ own words. Bands and thin lines show 95% intervals. The quantum papers by period are 157, 476 and 588 for OpenAI, and 83, 123 and 326 for Claude. The fundamental physics papers are 375 for OpenAI and 199 for Claude. The last chart counts both fields: 4 of 60 papers in January and 290 of 869 in December.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const PHYSICS = {
	slug: 'a-year-of-ai-in-physics',
	volume: 1,
	issue: 3,
	covers: 'January to December 2026',
	published: '2026-12-23',
	title: 'A year of AI in fundamental physics',
	finding: 'Half of new papers in fundamental physics now say they used AI',
	summary: 'Every mark is one of the 5,536 papers of 2026. The green ones say they used AI: 3% in January, 53% in December.',
	cards: {
		turn: {
			title: 'The number doubled in August',
			text: 'In July 40 papers said they used AI, and in August 85 did. Papers that name the model GPT-5.6 went from 6 to 23. That may be part of the reason, but we cannot tell from these numbers.',
		},
		uses: {
			title: 'A larger share now use AI for the maths',
			text: 'Of the papers that say how they used AI, 39% used it for calculations, derivations or proofs in the first half of the year. Since October that share is 63%.',
		},
		both: {
			title: 'Many use more than one company’s AI',
			text: 'Of the December papers that say they used AI, 42% name both OpenAI, which makes GPT, and Anthropic, which makes Claude.',
		},
		unknown: {
			title: 'We do not know yet if the physics is better',
			text: 'These numbers count what authors say they did. Of the 1,288 papers this year that say they used AI, we know of 15 with Lean code, which a computer can check.',
		},
	},
	method: 'Fundamental physics here means arXiv’s hep-th (particles, strings and gravity): 5,536 papers first submitted in 2026, up to 21 December. A statement about AI may have been added in a later version. Papers that used AI without saying so are not counted. The papers that say how they used AI are 34, 90, 233 and 832 in the four quarters. A program sorts the uses from the authors’ own words. Thin lines show 95% intervals. Results may have been checked in ways that we do not see. In December 334 papers say they used AI.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const POSTS: Post[] = [PHYSICS, GPT_AND_CLAUDE, RIEMANN];

export const postPath = (post: Post) => `/blog/${post.slug}`;
export const postIssue = (post: Post) => `Volume ${post.volume}, issue ${post.issue}`;
export const postDate = (post: Post) => new Intl.DateTimeFormat('en-GB', { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(post.published));

/** The blog as an Atom feed (RFC 4287), with the full text of each post. */
export function blogAtom(posts: Post[]): string {
	const time = (post: Post) => `${post.published}T00:00:00Z`;
	const body = (post: Post) =>
		[`<p>${xml(`${postIssue(post)}. ${post.covers}.`)}</p><p><strong>${xml(post.finding)}.</strong> ${xml(post.summary)}</p>`, ...Object.values(post.cards).map((c) => `<h2>${xml(c.title)}</h2><p>${xml(c.text)}</p>`), `<p>${xml(post.method)} ${xml(post.ai)}</p>`].join('');
	return `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>${xml(`${NAME} Blog`)}</title>
<id>${SITE}/blog</id>
<link rel="self" type="application/atom+xml" href="${SITE}/blog.atom"/>
<link rel="alternate" type="text/html" href="${SITE}/blog"/>
<updated>${time(posts[0])}</updated>
<author><name>${xml(NAME)}</name></author>
${posts.map((post) => `<entry>
<id>${SITE}${postPath(post)}</id>
<title>${xml(post.title)}</title>
<link rel="alternate" type="text/html" href="${SITE}${postPath(post)}"/>
<published>${time(post)}</published>
<updated>${time(post)}</updated>
<summary>${xml(post.finding)}</summary>
<content type="html">${xml(body(post))}</content>
</entry>
`).join('')}</feed>
`;
}
