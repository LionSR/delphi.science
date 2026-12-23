// The blog's posts, newest first, numbered like a journal: a volume a year. The post's page, the list at /blog and the feed at /blog.atom all read their text here.
import { xml } from '#lib/posts/atom.ts';
import { NAME, SITE } from '#lib/view.ts';

export type Card = { title: string; text: string };
/** A work by someone else that a card relies on. The card's text names it by its place in the list, as in “in 1969.[2]”. */
export type Note = { text: string; url: string };
export type Slug = 'riemann-hypothesis' | 'gpt-and-claude' | 'a-year-of-ai-in-physics' | 'open-and-closed-models' | 'who-understands-ai-papers';
/** The rules an issue follows are in docs/blog.md. One issue: one story, told in order by its cards. `covers` is the period it reports on; `published` is the day it came out. */
export type Post = { slug: Slug; volume: number; issue: number; covers: string; published: string; title: string; finding: string; summary: string; cards: Record<string, Card>; notes?: Note[]; method: string; ai: string };

const MADE_BY_CLAUDE = 'Claude Opus 5.6 counted the papers, drew the pictures and wrote the text. Gemini suggested edits to the wording.';

export const RIEMANN = {
	slug: 'riemann-hypothesis',
	volume: 1,
	issue: 1,
	covers: '20 November to 14 December 2026',
	published: '2026-12-23',
	title: 'Two proofs of the Riemann hypothesis',
	finding: 'One of them uses a tool for studying matrix multiplication',
	summary: 'Levent Alpöge published the first on 20 November 2026, written with Claude. OpenAI published the second on 12 December, written by its own AI.',
	cards: {
		question: {
			title: 'Riemann made his guess in 1859',
			text: 'He guessed where the function below equals zero.[1] The answer tells us how evenly the prime numbers are spread.',
		},
		idea: {
			title: 'Both proofs of the Riemann hypothesis count every prime many times',
			text: 'If an error is too small to see, counting every prime many times makes it grow larger. Sergei Stepanov used this idea in 1969 to count points on curves.[2]',
		},
		claude: {
			title: 'Claude’s proof repeats one step about 1,000 times for the primes up to a million',
			text: 'The step is called a theta lift.[3] It turns one very symmetric function into another, and every lift counts the primes once more.[4]',
		},
		shorter: {
			title: 'Claude’s proof became 200 times shorter in five days',
			text: 'Printed on paper, the code of the first version would make a stack 31 metres high. The code from 25 November would make a stack 15 centimetres high.[5]',
		},
		openai: {
			title: 'OpenAI’s proof uses tensors, as in the study of matrix multiplication',
			text: 'Volker Strassen found a way to measure tensors in the 1980s, partly to learn how fast matrices can be multiplied.[6] OpenAI used his method for matrix multiplication in November,[7] and for primes in December.[8]',
		},
		checked: {
			title: 'Two mathematicians checked both proofs by computer',
			text: 'Andrew Sutherland at MIT[9] and Michael Rubinstein at the University of Waterloo[10] ran both proofs through programs that check every step. Neither found an error.',
		},
	},
	notes: [
		{ text: 'B. Riemann, Monatsber. Berliner Akad. (1859)', url: 'https://www.claymath.org/collections/riemanns-1859-manuscript/' },
		{ text: 'S. A. Stepanov, Math. USSR-Izv. 3, 1103 (1969)', url: 'https://doi.org/10.1070/IM1969v003n05ABEH000834' },
		{ text: 'L. Alpöge, alpo.ge/remark.pdf (2026)', url: 'https://alpo.ge/remark.pdf' },
		{ text: 'W. D. Banks, arXiv:2612.09198 (2026)', url: 'https://arxiv.org/abs/2612.09198' },
		{ text: 'A. Sutherland, math.mit.edu/~drew/shortgrh (2026)', url: 'https://math.mit.edu/~drew/shortgrh/' },
		{ text: 'V. Strassen, J. reine angew. Math. 384, 102 (1988)', url: 'https://doi.org/10.1515/crll.1988.384.102' },
		{ text: 'OpenAI, paper of 24 November 2026', url: `${SITE}/r/openai-math/The-matrix-multiplication-exponent-is-nine-fourths` },
		{ text: 'OpenAI, paper of 11 December 2026', url: `${SITE}/r/openai-math/The-extended-Riemann-hypothesis-for-Dedekind-zeta-functions` },
		{ text: 'math.mit.edu/~drew', url: 'https://math.mit.edu/~drew/' },
		{ text: 'math.uwaterloo.ca/~mrubinst', url: 'https://www.math.uwaterloo.ca/~mrubinst/' },
	],
	method: 'We read OpenAI’s paper, Levent Alpöge’s note on his proof with Claude and William Banks’s explanation of it. For primes up to X, the chain has about √X theta lifts. Sutherland counted 15,531,759 lines of code in Claude’s first version and 76,149 in the later one. A sheet is 0.1 mm thick and has 50 lines, on one side. Corrected on 23 December 2026: we first wrote 50 lines on each side.',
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
	summary: 'OpenAI makes GPT, and Anthropic makes Claude. We compared 1,221 quantum physics papers that mention only OpenAI with 532 that mention only Anthropic.',
	cards: {
		year: {
			title: 'All year, GPT was ahead for proofs and Claude was ahead for code',
			text: 'These are quantum physics papers. Both models are used more for proofs and code than they were early in the year.',
		},
		field: {
			title: 'In fundamental physics, GPT and Claude are used about equally for proofs',
			text: 'In this field too, Claude is used more for code. For proofs, the two numbers are too close to tell apart.',
		},
		both: {
			title: 'More physics papers now use both GPT and Claude',
			text: 'In January 7% of the papers that say they used AI named both. In December it is 33%.',
		},
	},
	method: 'arXiv papers of 2026, up to 21 December, that say how they used AI. Quantum physics is quant-ph. Fundamental physics is hep-th, with 375 papers for OpenAI and 199 for Claude. “Proofs” includes calculations, and “code” includes numerical work. A paper can report several uses. A program sorts them from the authors’ words. The last chart counts both fields. Bands and thin lines show 95% intervals.',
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
			title: 'Twice as many physics papers used AI in August as in July',
			text: 'In July 40 papers said they used AI, and in August 85 did. Papers that name the model GPT-5.6 went from 6 to 23.',
		},
		uses: {
			title: 'More physics papers use AI for calculations and proofs',
			text: 'Some papers say how they used AI. In the first half of the year, 39% of them used it for calculations, derivations or proofs. Since October, 63% have.',
		},
		both: {
			title: 'Four in ten physics papers with AI use both GPT and Claude',
			text: 'Of the December papers that say they used AI, 42% name both OpenAI, which makes GPT, and Anthropic, which makes Claude.',
		},
		unknown: {
			title: 'Few physics papers with AI have a proof that a computer can check',
			text: '1,288 papers this year say they used AI. We know of 15 with a proof in Lean, a language that lets a computer check every step.',
		},
	},
	method: 'arXiv papers in hep-th (particles, strings and gravity) of 2026, up to 21 December. Papers that used AI without saying so are missing. A program sorts the uses from the authors’ words, for 34, 90, 233 and 832 papers in the four quarters. Thin lines show 95% intervals. The 15 papers have code in Lean, a language for proofs.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const OPEN_MODELS = {
	slug: 'open-and-closed-models',
	volume: 1,
	issue: 4,
	covers: 'January to December 2026',
	published: '2026-12-23',
	title: 'Open and closed AI models in research',
	finding: 'Only 15 in 1,000 papers that used AI name an open model',
	summary: 'Anyone can download and run an open model. A closed model can only be used through the company that made it. We looked at which models 18,482 papers and proofs say they used.',
	cards: {
		makers: {
			title: 'Researchers name OpenAI, Anthropic and Google far more than any other company',
			text: 'Of the works that say they used AI, 66% name OpenAI, 43% Anthropic and 16% Google. DeepSeek, the first company on the list with open models, is named by under 1%.',
		},
		china: {
			title: 'The four open-model makers named most often are Chinese',
			text: 'They are DeepSeek, Moonshot (maker of Kimi), Alibaba (Qwen) and Zhipu (GLM).',
		},
		alongside: {
			title: 'Three in four works that name an open model also name a closed one',
			text: 'Of the 278 works that name an open model, 205 also name a model from OpenAI, Anthropic, Google or another maker of closed models.',
		},
		time: {
			title: 'On arXiv, the share of papers naming an open model has not grown',
			text: 'It stayed at about 2 to 3 in 100 all year. More papers named an open model, but the number of papers that used AI rose too.',
		},
		unknown: {
			title: 'One in seven works does not say whose model it used',
			text: 'These works say that they used AI, but not which company made it.',
		},
	},
	method: 'Delphi index records dated 2026, up to 23 December, that say they used AI, without AI companies’ own releases. A work can name several companies. Open means DeepSeek, Moonshot, Alibaba, Zhipu, MiniMax, Mistral, Meta, gpt-oss and Gemma, including some versions sold only as a service, so the open share is an upper limit. Some works only tested a model. The arXiv periods have 908, 2,028, 2,903 and 1,763 papers. Lines show 95% intervals.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const UNDERSTOOD = {
	slug: 'who-understands-ai-papers',
	volume: 1,
	issue: 5,
	covers: 'September to 21 December 2026',
	published: '2026-12-23',
	title: 'Who understands the AI papers?',
	finding: 'Authors say that nobody has understood one in three papers',
	summary: 'Hexagon is a website for papers written with AI. Authors say how much of a paper a person has checked and understood. Each sheet is 1 in 100 papers.',
	cards: {
		written: {
			title: 'Papers that nobody has understood were almost all written by AI alone',
			text: 'Hexagon also asks who wrote the paper. Of the papers that people and AI wrote together, only 2% have not been understood by anyone.',
		},
		people: {
			title: 'Most people never submit an AI paper that nobody has understood',
			text: 'Some people submit more than a hundred papers. So we also counted by person and team. 76% never submit a paper that nobody has understood, and 17% always do.',
		},
		growing: {
			title: 'The share of AI papers that nobody has understood is growing',
			text: 'It is also growing among papers written by AI alone, and among people who submit for the first time.',
		},
		checks: {
			title: 'Few of the papers that nobody has understood have been checked or cited',
			text: 'There are 2,401 such papers. 143 have a proof that a computer can check, and 469 are cited by another work.',
		},
	},
	method: 'All 7,466 papers on hexagonmath.org up to 21 December. The answers are the authors’ own. “Nobody” is Hexagon’s “none”: no part has been checked and understood by any human. “AI alone” means that no human author is claimed. The 1,744 people or teams are different author lists. September has 35 papers and is left out of the monthly chart. Proofs in Lean and citations are from the Delphi index on 23 December.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const POSTS: Post[] = [UNDERSTOOD, OPEN_MODELS, PHYSICS, GPT_AND_CLAUDE, RIEMANN];

export const postPath = (post: Post) => `/blog/${post.slug}`;
export const postIssue = (post: Post) => `Volume ${post.volume}, issue ${post.issue}`;
/** A text in parts: words, and the numbers of the notes between them. */
export const noteParts = (text: string): (string | number)[] => text.split(/\[(\d+)\]/).map((part, i) => (i % 2 ? Number(part) : part));
/** The first and last page of an issue: its cover and cards, one page each. Pages run on through a volume, as in a journal. */
export function postPages(post: Post): [first: number, last: number] {
	const pages = (p: Post) => 1 + Object.keys(p.cards).length;
	const before = POSTS.filter((p) => p.volume === post.volume && p.issue < post.issue).reduce((sum, p) => sum + pages(p), 0);
	return [before + 1, before + pages(post)];
}
/** The picture of one page, or the preview shown with a link; scripts/blog-cards.mjs makes both. */
export const postImage = (post: Post, page: number | 'share') => `${postPath(post)}/${page}.png`;
export const postDate = (post: Post) => new Intl.DateTimeFormat('en-GB', { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(post.published));

/** An issue for search engines, as schema.org describes one. */
export const blogPostJsonLd = (post: Post) => ({
	'@context': 'https://schema.org',
	'@type': 'BlogPosting',
	'@id': `${SITE}${postPath(post)}`,
	url: `${SITE}${postPath(post)}`,
	headline: post.title,
	alternativeHeadline: post.finding,
	description: post.summary,
	image: `${SITE}${postImage(post, 'share')}`,
	datePublished: post.published,
	inLanguage: 'en',
	isAccessibleForFree: true,
	citation: post.notes?.map((note) => note.url),
	author: { '@id': `${SITE}/#organization` },
	publisher: { '@id': `${SITE}/#organization` },
	isPartOf: { '@type': 'Blog', name: `${NAME} Blog`, url: `${SITE}/blog` },
});

/** The blog as an Atom feed (RFC 4287), with the full text of each post. */
export function blogAtom(posts: Post[]): string {
	const time = (post: Post) => `${post.published}T00:00:00Z`;
	const body = (post: Post) =>
		[`<p>${xml(`${postIssue(post)}, pages ${postPages(post).join('–')}. ${post.covers}.`)}</p><p><strong>${xml(post.finding)}.</strong> ${xml(post.summary)}</p>`, ...Object.values(post.cards).map((c) => `<h2>${xml(c.title)}</h2><p>${xml(c.text)}</p>`), ...(post.notes ?? []).map((note, i) => `<p>[${i + 1}] <a href="${xml(note.url)}">${xml(note.text)}</a></p>`), `<p>${xml(post.method)} ${xml(post.ai)}</p>`].join('');
	return `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>${xml(`${NAME} Blog`)}</title>
<id>${SITE}/blog</id>
<link rel="self" type="application/atom+xml" href="${SITE}/blog.atom"/>
<link rel="alternate" type="text/html" href="${SITE}/blog"/>
<icon>${SITE}/apple-icon</icon>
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
