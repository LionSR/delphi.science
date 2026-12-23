// Curated collections of digestion talks, lecture series, and workshop videos (by mathematician or seminar series).
import type { IconName } from '#app/glyph.tsx';

export type ResponseCollection = {
	slug: string;
	title: string;
	shortTitle: string;
	kind: 'person' | 'series';
	icon: IconName;
	description: string;
	url?: string;
	match: (entry: { url: string; author: string; site: string; title: string; series?: string }) => boolean;
};

const low = (s: string | undefined) => (s ?? '').toLowerCase();

export const RESPONSE_COLLECTIONS: readonly ResponseCollection[] = [
	// ---- Mathematician channels & lecture series ----
	{
		slug: 'terence-tao',
		title: 'Terence Tao — Live Paper Readings & Lectures',
		shortTitle: 'Terence Tao',
		kind: 'person',
		icon: 'person',
		description: 'Live-streamed proof readings, IPAM lectures, and digestions of AI-generated mathematical manuscripts by Terence Tao.',
		url: 'https://www.youtube.com/@TerenceTao27',
		match: (e) => low(e.series).includes('terence tao') || (low(e.author).includes('terence tao') && /youtu/i.test(e.url)),
	},
	{
		slug: 'thomas-bloom',
		title: 'Thomas Bloom — Live AI Paper Readings',
		shortTitle: 'Thomas Bloom',
		kind: 'person',
		icon: 'person',
		description: 'Long-form live reading sessions by Thomas Bloom (Erdős Problems) working line by line through AI-generated proofs.',
		url: 'https://www.youtube.com/channel/UCHz2CYs2CjEIiBui0rGe73Q',
		match: (e) => low(e.series).includes('thomas bloom') || (low(e.author).includes('thomas bloom') && /youtu/i.test(e.url)),
	},
	{
		slug: 'kristaps-balodis',
		title: 'Kristaps Balodis (K-Theory) — Tensor Geometry & Number Theory',
		shortTitle: 'Kristaps Balodis',
		kind: 'person',
		icon: 'person',
		description: 'Multi-part technical walkthroughs of arithmetic tensor geometry, the asymptotic spectrum of tensors, and abc proofs.',
		url: 'https://www.youtube.com/channel/UCRXC6M65qiFlHaXGDNC--VA',
		match: (e) => low(e.author).includes('balodis') || low(e.series) === 'k-theory',
	},
	{
		slug: 'alvaro-lozano-robledo',
		title: 'Álvaro Lozano-Robledo — Number Theory Digests',
		shortTitle: 'Álvaro Lozano-Robledo',
		kind: 'person',
		icon: 'person',
		description: 'Explainers, interviews (including Robin Zhang at IHES), and updates on AI proofs in number theory (RH, GRH, abc, BSD).',
		url: 'https://www.youtube.com/@mathandcobb',
		match: (e) => low(e.series).includes('lozano-robledo') || low(e.author).includes('lozano-robledo') || low(e.site).includes('lozano-robledo'),
	},
	{
		slug: 'ryan-odonnell',
		title: "Ryan O'Donnell (CMU) — Complexity Lectures",
		shortTitle: "Ryan O'Donnell",
		kind: 'person',
		icon: 'person',
		description: 'Carnegie Mellon graduate complexity theory lectures digesting AI proofs on ETH and circuit lower bounds.',
		url: 'https://www.youtube.com/channel/UCWnu2XymDtORV--qG2uG5eQ',
		match: (e) => low(e.series).includes("o'donnell") || low(e.author).includes("o'donnell"),
	},
	{
		slug: 'samuel-alexander',
		title: 'Samuel Allen Alexander — Proof Walkthroughs',
		shortTitle: 'Samuel Alexander',
		kind: 'person',
		icon: 'person',
		description: 'Commentary and walkthroughs on OpenAI and Anthropic mathematics proofs, expositions, and community verification hubs.',
		url: 'https://www.youtube.com/results?search_query=Samuel+Allen+Alexander+math',
		match: (e) => low(e.author).includes('samuel allen alexander') || low(e.series).includes('samuel allen alexander'),
	},

	// ---- Institute seminars & workshop series ----
	{
		slug: 'ias',
		title: "IAS Princeton — OpenAI's 722 Manuscripts & Seminars",
		shortTitle: 'IAS Princeton',
		kind: 'series',
		icon: 'people',
		description: 'Institute for Advanced Study seminar on OpenAI’s 722 manuscripts, CS/Discrete Math talks, and QFT/math lectures.',
		url: 'https://www.youtube.com/playlist?list=PLM8ckIxI86jg',
		match: (e) => /\bias\b/i.test(e.series ?? '') || low(e.site) === 'ias' || low(e.site).includes('institute for advanced study') || low(e.series).includes('institute for advanced study'),
	},
	{
		slug: 'harvard-cmsa',
		title: 'Harvard CMSA — AI for the Working Mathematician & MPL',
		shortTitle: 'Harvard CMSA',
		kind: 'series',
		icon: 'people',
		description: 'Harvard Center of Mathematical Sciences and Applications seminars on AI-assisted math, fluid singularities, and Yang–Mills.',
		url: 'https://www.youtube.com/@harvardcmsa7486',
		match: (e) => low(e.series).includes('cmsa') || low(e.series).includes('mathematical picture language') || low(e.site).includes('harvard cmsa'),
	},
	{
		slug: 'kitp-physicsai',
		title: 'KITP — Intermediate-Scale AI for Physics',
		shortTitle: 'KITP Physics & AI',
		kind: 'series',
		icon: 'people',
		description: 'Rapid Response Workshop at the Kavli Institute for Theoretical Physics (UCSB) examining AI proofs in physics.',
		url: 'https://online.kitp.ucsb.edu/online/physicsai-m26/',
		match: (e) => low(e.series).includes('kitp') || /online\.kitp\.ucsb\.edu\/online\/physicsai-m26/i.test(e.url),
	},
	{
		slug: 'scgp',
		title: 'SCGP Stony Brook — Math, Physics, and AI',
		shortTitle: 'SCGP Stony Brook',
		kind: 'series',
		icon: 'people',
		description: 'Simons Center for Geometry and Physics symposium and colloquia on conjectures, proofs, and understanding in the age of AI.',
		url: 'https://scgp.stonybrook.edu/archives/49084',
		match: (e) => low(e.series).includes('scgp') || /scgp\.stonybrook\.edu/i.test(e.url),
	},
	{
		slug: 'mpim-bonn',
		title: 'MPIM Bonn & MPI MiS Leipzig — AI4Math Seminars',
		shortTitle: 'MPIM Bonn & Leipzig',
		kind: 'series',
		icon: 'people',
		description: 'Max Planck Institute for Mathematics (Bonn) weekly Math & AI seminar and MPI MiS Leipzig AI4Math workshop.',
		url: 'https://www.mis.mpg.de/events/series/ai4math-workshop',
		match: (e) => low(e.series).includes('mpim bonn') || low(e.series).includes('mpi mis') || /challeckdube\.github\.io|mis\.mpg\.de\/events/i.test(e.url),
	},
	{
		slug: 'simons',
		title: 'Simons Institute & Simons Foundation',
		shortTitle: 'Simons Institute',
		kind: 'series',
		icon: 'people',
		description: 'Talks and working groups from the Simons Institute for the Theory of Computing (Berkeley) and Simons Foundation.',
		url: 'https://simons.berkeley.edu/tcs-age-ai',
		match: (e) => low(e.series).includes('simons') || low(e.site).includes('simons institute') || low(e.site).includes('simons foundation') || /simons\.berkeley\.edu|simonsfoundation\.org/i.test(e.url),
	},
	{
		slug: 'nyu-courant',
		title: 'NYU Courant — Mathematics in the Age of AI',
		shortTitle: 'NYU Courant',
		kind: 'series',
		icon: 'people',
		description: 'NYU Courant seminars, fluids workshop, and CS theory lectures digesting recent AI proofs.',
		url: 'https://math.nyu.edu/dynamic/calendars/seminars/mathematics-in-the-age-of-ai/',
		match: (e) => low(e.series).includes('courant') || low(e.site).includes('courant') || low(e.site).includes('nyu physics') || /math\.nyu\.edu|fluidsai2026/i.test(e.url),
	},
	{
		slug: 'oxford-math',
		title: 'Oxford Mathematics — Conversations & Lectures on AI',
		shortTitle: 'Oxford Mathematics',
		kind: 'series',
		icon: 'people',
		description: 'Oxford Mathematical Institute conversations (Ben Green, James Maynard, Alison Etheridge, Ulrike Tillmann) and public lectures.',
		url: 'https://www.maths.ox.ac.uk/node/86322',
		match: (e) => low(e.series).includes('oxford mathematics') || /maths\.ox\.ac\.uk/i.test(e.url),
	},
	{
		slug: 'smf-miam',
		title: 'SMF Séminaire MIAM — Math & IA à Midi',
		shortTitle: 'SMF MIAM (France)',
		kind: 'series',
		icon: 'people',
		description: 'Société Mathématique de France bi-monthly online seminar and INSMI panels on generative AI in mathematics.',
		url: 'https://smf.emath.fr/actualites-smf/seminaire-miam',
		match: (e) => low(e.series).includes('smf') || low(e.series).includes('miam') || /smf\.emath\.fr/i.test(e.url),
	},
	{
		slug: 'impan-warsaw',
		title: 'IMPAN Warsaw — Mathematics and AI Seminar',
		shortTitle: 'IMPAN Warsaw',
		kind: 'series',
		icon: 'people',
		description: 'Institute of Mathematics of the Polish Academy of Sciences seminar digesting OpenAI and Anthropic 2026 proofs.',
		url: 'https://mathandai.impan.pl/',
		match: (e) => low(e.series).includes('impan') || /mathandai\.impan\.pl/i.test(e.url),
	},
	{
		slug: 'ipam-ucla',
		title: 'IPAM UCLA — AI for Math & Physics',
		shortTitle: 'IPAM UCLA',
		kind: 'series',
		icon: 'people',
		description: 'Institute for Pure and Applied Mathematics (UCLA) conferences and lectures on AI-accelerated math and physics.',
		url: 'https://www.ipam.ucla.edu/programs/special-events-and-conferences/accelerating-math-and-theoretical-physics-with-ai/?tab=schedule',
		match: (e) => low(e.series).includes('ipam') || /ipam\.ucla\.edu/i.test(e.url),
	},
	{
		slug: 'first-proof',
		title: 'First Proof — ICARM & Harvard Webinars',
		shortTitle: 'First Proof',
		kind: 'series',
		icon: 'people',
		description: 'First Proof benchmark webinars, panels, and batch-result discussions with CMU ICARM, Harvard Math, and MoMath.',
		url: 'https://1stproof.org/',
		match: (e) => low(e.series).includes('first proof') || /1stproof\.org|icarm\.io/i.test(e.url),
	},
	{
		slug: 'seed-seminar',
		title: 'Seed Seminar of Mathematics and Physics (Paris)',
		shortTitle: 'Seed Seminar Paris',
		kind: 'series',
		icon: 'people',
		description: 'CNRS / IHP / IHES seminar trimester on AI and the future of mathematics and physics.',
		url: 'https://www.youtube.com/channel/UCFHIbgMuNF8MNdEhDgAul9g',
		match: (e) => low(e.series).includes('seed seminar'),
	},
	{
		slug: 'numberphile',
		title: 'Numberphile — Mathematicians on 2026 AI Proofs',
		shortTitle: 'Numberphile',
		kind: 'series',
		icon: 'video',
		description: 'Interviews with James Maynard, Jon Keating, Martin Bridson, Tristan Buckmaster, Tony Padilla, David Eisenbud, and Daniel Litt.',
		url: 'https://www.youtube.com/@numberphile',
		match: (e) => low(e.series).includes('numberphile') || low(e.site).includes('numberphile'),
	},
	{
		slug: 'science-press',
		title: 'Science Press — Nature, Science & Quanta',
		shortTitle: 'Nature / Quanta / Press',
		kind: 'series',
		icon: 'book',
		description: 'Reporting and analysis from Nature, Science, Quanta Magazine, Scientific American, MIT Technology Review, and society publications.',
		match: (e) => /nature\.com|science\.org|quantamagazine\.org|scientificamerican\.com|technologyreview\.com|newscientist\.com|ams\.org|siam\.org|physics\.aps\.org|cerncourier\.com/i.test(e.url) || /\b(nature|quanta|science magazine|scientific american|mit technology review)\b/i.test(e.site),
	},
];

const BY_SLUG = new Map<string, ResponseCollection>(RESPONSE_COLLECTIONS.map((c) => [c.slug, c]));

export function responseCollectionBySlug(slug: string | undefined): ResponseCollection | undefined {
	return slug ? BY_SLUG.get(slug.trim().toLowerCase()) : undefined;
}

export function responseCollectionsFor(entry: { url: string; author: string; site: string; title: string; series?: string }): string[] {
	return RESPONSE_COLLECTIONS.filter((c) => c.match(entry)).map((c) => c.slug);
}
