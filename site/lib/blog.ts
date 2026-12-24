// The blog's posts, newest first, numbered like a journal: a volume a year. The post's page, the list at /blog and the feed at /blog.atom all read their text here.
import { xml } from '#lib/posts/atom.ts';
import { NAME, SITE } from '#lib/view.ts';

export type Card = { title: string; text: string };
/** A work by someone else that a card relies on. The card's text names it by its place in the list, as in “in 1969.[2]”. */
export type Note = { text: string; url: string };
export type Slug = 'riemann-hypothesis' | 'gpt-and-claude' | 'a-year-of-ai-in-physics' | 'open-and-closed-models' | 'who-understands-ai-papers' | 'thanking-ai' | 'what-ai-papers-cite' | 'wanted-in-physics' | 'new-model-same-lab' | 'year-of-the-conjecture';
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
			title: 'In December, four in ten physics papers with AI name both GPT and Claude',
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
			text: 'Of the 2,401 papers that nobody has understood, AI alone wrote 2,357. Of the papers that people and AI wrote together, nobody has understood 2%.',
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

export const THANKS = {
	slug: 'thanking-ai',
	volume: 1,
	issue: 6,
	covers: 'January to December 2026',
	published: '2026-12-23',
	title: 'How physicists thank AI',
	finding: 'One paper calls Claude and GPT “diligent and unusually responsive students”',
	summary: 'This year 5,723 physics papers on arXiv say they used AI. Here are the words of eight of them, and of one that used none.',
	cards: {
		lesson: {
			title: 'ChatGPT taught the authors of one paper some number theory',
			text: '“We acknowledge ChatGPT 5.4 Thinking for teaching us about cyclotomic polynomials and related number theory”[1]',
		},
		minutes: {
			title: 'Physicists spent days on a calculation that AI did in minutes',
			text: '“Astonishingly, with appropriate prompting, the calculations that took us days to do could be independently computed by these AI models in minutes.”[2]',
		},
		stopped: {
			title: 'GPT stopped early, and an author told it to try again',
			text: '“It found a two-qubit bound and then politely stopped. I replied, ‘I believe you gave up too quickly and you will succeed.’” The first full proof came about three hours later.[3]',
		},
		forty: {
			title: 'Forty copies of GPT found the main idea of a proof',
			text: '“The core proof idea was discovered by 40 instances of GPT 6 Astra Pro working collaboratively over the span of several days.”[4]',
		},
		rewrite: {
			title: 'One author rewrote ChatGPT’s draft word by word and still saved time',
			text: 'The draft mixed unrelated ideas. “I had to rewrite it word by word, but honestly speaking, it does save me a lots of time in writing this paper.”[5]',
		},
		title: {
			title: 'Claude suggested the title of a paper, and the authors liked it',
			text: '“We would also like to declare that the title of the manuscript was suggested by Claude and we liked it!”[6]',
		},
		report: {
			title: 'ChatGPT reviewed a paper and found a gap and many typos',
			text: '“We had ChatGPT Astra generate a referee report on the first arxiv version of this paper, and implemented some of its suggestions.” One result was proved only in a special case.[7]',
		},
		people: {
			title: 'One paper says it was written by people, for people',
			text: '“This paper was written by humans for a human readership; no LLM was involved at any stage of this work.”[8]',
		},
	},
	notes: [
		{ text: 'S. Zhou and A. Lucas, arXiv:2608.07696 (2026)', url: 'https://arxiv.org/abs/2608.07696' },
		{ text: 'W. Ahmed and J. Naskar, arXiv:2610.13667 (2026)', url: 'https://arxiv.org/abs/2610.13667' },
		{ text: 'J. Pauwels, arXiv:2608.29734 (2026)', url: 'https://arxiv.org/abs/2608.29734' },
		{ text: 'A. Schmidhuber and A. Zlokapa, arXiv:2610.06807 (2026)', url: 'https://arxiv.org/abs/2610.06807' },
		{ text: 'W.-M. Zhang, arXiv:2609.18593 (2026)', url: 'https://arxiv.org/abs/2609.18593' },
		{ text: 'A. Das and S. Ul Islam, arXiv:2612.17264 (2026)', url: 'https://arxiv.org/abs/2612.17264' },
		{ text: 'B. Jurčo and others, arXiv:2606.30965 (2026)', url: 'https://arxiv.org/abs/2606.30965' },
		{ text: 'S. Carrozza and others, arXiv:2610.12271 (2026)', url: 'https://arxiv.org/abs/2610.12271' },
	],
	method: 'We chose the quotes by hand and checked them in the papers. The one on the cover is from arXiv:2609.40174. They are not a sample of all physics papers. The count covers physics and mathematical physics on arXiv up to 23 December and misses papers whose statement we did not find. The drawings are not of the authors.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const CITED = {
	slug: 'what-ai-papers-cite',
	volume: 1,
	issue: 7,
	covers: 'January to December 2026',
	published: '2026-12-23',
	title: 'What AI papers cite',
	finding: 'Almost half of their arXiv citations go to papers from this year',
	summary: 'We looked at 5,746 papers written by AI and their 17,912 citations of arXiv papers. Each book is 1 in 100 citations.',
	cards: {
		years: {
			title: 'AI papers cite papers from every year since arXiv began in 1991',
			text: 'A taller book means more citations of papers from that year. The year 2026 is left out here. It would be 11 times as tall as 2025.',
		},
		arb: {
			title: 'The older paper cited most by AI papers is about computing with error bounds',
			text: 'It describes Arb, a program that keeps track of rounding errors, so that its numbers can be used in a proof.[1] Of 1,308 teams, 58 cited it. Each stamp is one team.',
		},
		shelf: {
			title: 'AI papers also cite a geometry course that Grothendieck taught in the 1960s',
			text: 'Alexander Grothendieck’s course went on arXiv in 2002.[2] It is the second most cited older paper. Each dot is one team.',
		},
		quantum: {
			title: 'AI papers still cite three quantum papers from the spring of 1996',
			text: 'Two of them give tests for entanglement.[3][4] The third is Lov Grover’s fast quantum search.[5] Each circle is one team.',
		},
	},
	notes: [
		{ text: 'F. Johansson, arXiv:1611.02831 (2016)', url: 'https://arxiv.org/abs/1611.02831' },
		{ text: 'A. Grothendieck and M. Raynaud, arXiv:math/0206203 (2002)', url: 'https://arxiv.org/abs/math/0206203' },
		{ text: 'A. Peres, arXiv:quant-ph/9604005 (1996)', url: 'https://arxiv.org/abs/quant-ph/9604005' },
		{ text: 'M. Horodecki and others, arXiv:quant-ph/9605038 (1996)', url: 'https://arxiv.org/abs/quant-ph/9605038' },
		{ text: 'L. K. Grover, arXiv:quant-ph/9605043 (1996)', url: 'https://arxiv.org/abs/quant-ph/9605043' },
	],
	method: 'Papers of which the source says that AI wrote them, most of them from Hexagon and most of them in mathematics, up to 23 December. We count citations of arXiv papers that are not marked as written by AI, and leave out citations by the same authors. Books and journals are not counted. “Older” means before 2026. A team is a list of authors. We rank by teams because some teams submit hundreds of papers.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const WANTED = {
	slug: 'wanted-in-physics',
	volume: 1,
	issue: 8,
	covers: '1876 to December 2026',
	published: '2026-12-23',
	title: 'Wanted in physics',
	finding: 'Three lists have 3,476 physics problems that are still open',
	summary: 'The longest list was made by OpenRSI, a project that lets AI agents work on open problems in physics.',
	cards: {
		solved: {
			title: 'One in 100 physics problems on these lists is marked as solved',
			text: 'Of 6,150 problems, 63 are marked as solved and 2,611 as partly solved. Each sheet is 1 in 100 problems.',
		},
		dates: {
			title: 'Most open problems on the longest list were posed in the 2020s',
			text: 'OpenRSI’s list gives a year for 2,603 open problems. The oldest is from 1876: why does time only run forward?',
		},
		monopole: {
			title: 'Physicists have looked for a magnet with only one pole since 1931',
			text: 'If you cut a magnet in two, each half has a north and a south pole. Paul Dirac showed in 1931 that quantum physics allows a single pole.[1]',
		},
		superconductor: {
			title: 'No confirmed superconductor works in a warm room at normal pressure',
			text: 'A superconductor carries electricity without loss. In March 2026 a team in Houston reported one that works at −122 °C, 18 degrees warmer than the record of 1993.[2]',
		},
		proton: {
			title: 'Nobody has ever seen a proton fall apart',
			text: 'Some theories say that protons decay. For 22 years the Super-Kamiokande detector in Japan looked for one likely kind of decay and saw no sign of it.[3]',
		},
		glow: {
			title: 'The glow of a black hole like the Sun is too cold to see',
			text: 'Stephen Hawking calculated in 1974 that black holes give off heat.[4] A black hole as heavy as the Sun would be far colder than the space around it.',
		},
	},
	notes: [
		{ text: 'P. A. M. Dirac, Proc. R. Soc. Lond. A 133, 60 (1931)', url: 'https://doi.org/10.1098/rspa.1931.0130' },
		{ text: 'Physics 19, 37 (2026)', url: 'https://physics.aps.org/articles/v19/37' },
		{ text: 'Super-Kamiokande, arXiv:2010.16098 (2020)', url: 'https://arxiv.org/abs/2010.16098' },
		{ text: 'S. W. Hawking, Nature 248, 30 (1974)', url: 'https://doi.org/10.1038/248030a0' },
	],
	method: 'OpenRSI’s Physics Commons, Open Quantum Problems and the IQOQI list on 23 December, with the status and year each list gives. The chart by year covers the 2,603 open problems of Physics Commons that have one; recent problems are easier to find. The proton limit is for decay into a positron and a pion. No other group has confirmed the superconductor of 2026 yet.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const MODELS_AND_LABS = {
	slug: 'new-model-same-lab',
	volume: 1,
	issue: 9,
	covers: 'February to December 2026',
	published: '2026-12-24',
	title: 'New model, same lab',
	finding: 'Half of the research teams replaced all their AI models this autumn, and 2 in 100 replaced the lab',
	summary: 'We compared two papers by the same team: one from September or October, and one from after 17 November 2026.',
	cards: {
		waves: {
			title: 'GPT-6 and GPT-6.2 each became the GPT that papers name most in about four weeks',
			text: 'GPT-6 came out in early September and GPT-6.2 in mid-November. Each line is the share of arXiv papers with GPT that name one generation, week by week. A paper can name several.',
		},
		labs: {
			title: 'Only 4 of 182 research teams changed from OpenAI to Anthropic or back',
			text: '79 of the teams name exact models in both papers, and 43 of those replaced every model. Of the 43, 26 kept the same labs, 17 added or dropped one, and none changed from one to the other.',
		},
		routes: {
			title: 'Six papers with Andrew Strominger name only OpenAI. Five with Cumrun Vafa mix two labs',
			text: 'These five winners of major prizes have at least five papers that name a lab. One stop is one paper. The choice may be a co-author’s: two authors of the first Strominger paper work at OpenAI.',
		},
		change: {
			title: 'An exception: papers with Ashoke Sen went from ChatGPT to Claude',
			text: 'The paper from May names ChatGPT, and the two from October name both.[1] Sen wrote the one from November alone. The latest also names only Claude.[2]',
		},
		alone: {
			title: 'Edward Witten had help from Claude, and Patrick Hayden from Gemini',
			text: 'Witten,[3] Lichtman,[4] Hayden[5] and Schwartz[6] wrote alone, so the choice was theirs. Of 2,046 papers by one author since September, 78% name OpenAI, 47% Anthropic and 8% Google. Some name several.',
		},
	},
	notes: [
		{ text: 'R. Mahajan, A. Sen, arXiv:2610.02306', url: 'https://arxiv.org/abs/2610.02306' },
		{ text: 'P. Paul et al., arXiv:2612.35619', url: 'https://arxiv.org/abs/2612.35619' },
		{ text: 'arXiv:2611.05051', url: 'https://arxiv.org/abs/2611.05051' },
		{ text: 'arXiv:2611.28392', url: 'https://arxiv.org/abs/2611.28392' },
		{ text: 'arXiv:2611.21749', url: 'https://arxiv.org/abs/2611.21749' },
		{ text: 'arXiv:2610.36128', url: 'https://arxiv.org/abs/2610.36128' },
	],
	method: 'We read which AI the authors say they used in arXiv papers up to 22 December 2026. GPT-5 means every version before 6, GPT-6 includes 6.1, and GPT-6.2 includes 6.3. A team is one list of authors with a paper in both periods. We matched people by name and read every statement we quote or draw for them. The prizes are the Nobel, Fields, Abel, Wolf and Breakthrough Prizes.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const CONJECTURES = {
	slug: 'year-of-the-conjecture',
	volume: 1,
	issue: 10,
	covers: 'January to December 2026',
	published: '2026-12-24',
	title: 'The year of the conjecture',
	finding: 'One in eight maths abstracts in December mentions a conjecture, up from one in seventeen in January',
	summary: 'A conjecture is a statement that mathematicians expect to be true but have not proved. We searched more than 72,000 abstracts on arXiv.',
	cards: {
		names: {
			title: 'This year’s abstracts name more than a thousand different conjectures',
			text: 'No single famous problem explains the rise. The Hodge conjecture is named most, in only 22 of the 2,131 abstracts that call a conjecture by a name. Each stroke is one abstract.',
		},
		fields: {
			title: 'Of six large fields, conjectures spread most in combinatorics',
			text: 'From the first half of 2026 to October–December, the share of abstracts in combinatorics rose from 17% to 28%, and in algebraic geometry from 12% to 18%. In number theory it hardly changed.',
		},
		disproofs: {
			title: 'One in seven maths abstracts with a conjecture also mentions a counterexample or a disproof',
			text: 'That is the share from October to December. In the first half of the year it was one in ten. A single counterexample is enough to show that a conjecture is false.',
		},
		writers: {
			title: 'Almost half of the maths papers by OpenAI’s AI mention a conjecture',
			text: 'Hexagon is an archive for papers written by AI. On arXiv, papers that say they used AI mention conjectures twice as often as the others. But the others changed too: from 6% in January to 12% in December.',
		},
		lean: {
			title: 'About one in six papers by AI on a conjecture comes with code for a proof checker',
			text: 'Since September, OpenAI and Hexagon have published 828 papers by AI with a conjecture in the title. For 129 there is code in Lean, a program that checks proofs step by step. The code may cover only part of a proof.',
		},
	},
	method: 'Mathematics papers in Delphi up to 22 December 2026, by first submission. We searched abstracts for “conjecture”, “counterexample”, “disprove” and “refute”; a few use a counterexample only as a step in a proof. Papers by AI are OpenAI’s and Hexagon’s since September. A name is the capitalised words before “conjecture”, so a few conjectures count twice under two spellings. The topic was suggested by S. Machado’s count of conjectures in journal titles; all numbers here are our own.',
	ai: MADE_BY_CLAUDE,
} satisfies Post;

export const POSTS: Post[] = [CONJECTURES, MODELS_AND_LABS, WANTED, CITED, THANKS, UNDERSTOOD, OPEN_MODELS, PHYSICS, GPT_AND_CLAUDE, RIEMANN];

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
