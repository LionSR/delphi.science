// The link preview of every page of the site that has no picture of its own. Works, authors, topics, missions and people draw theirs
// from the database (opengraph-image.tsx beside each page), and every blog issue has a saved one (npm run blog-cards).
import type { IconName } from '#app/glyph.tsx';
import type { PlacePath } from '#lib/scenes.ts';
import { NAME, TAGLINE } from '#lib/view.ts';

/** A page with a scene of its own (lib/scenes.ts) names it as its `place`; any other has the temple with its icon. */
export type PageCard = { title: string; line: string; icon?: IconName; place?: PlacePath };

export const PAGE_CARDS = {
	'/papers': { title: 'Papers', line: 'Human, AI-assisted and AI-generated papers, with the citations, checks and responses that followed.', icon: 'paper' },
	'/search': { title: 'Search', line: 'Papers, code, problems and formal proofs, with the citations, checks and responses that followed.', icon: 'search' },
	'/ai-papers': { title: 'AI and human–AI papers', line: 'Papers whose source declares AI authorship, and papers written by people and AI together.', icon: 'chip' },
	'/responses': { title: 'Responses', line: 'Talks, workshops, blog posts, science press and follow-up papers on indexed research.', place: '/responses' },
	'/responses/priority': { title: 'Priority claims', line: 'Indexed works with documented prior-work or scooping claims, alongside prior preprints and responses.', icon: 'flag' },
	'/problems': { title: 'Open problems', line: 'Open and solved problems in mathematics, physics and computer science, many stated in Lean.', place: '/problems' },
	'/missions': { title: 'Missions', line: 'Papers to reproduce, the libraries of code and proofs built from them, and open problems.', place: '/missions' },
	'/missions/reproductions': { title: 'Reproductions', line: 'Reports on papers reproduced with a calculation, a Lean proof or experimental data.', place: '/missions/reproductions' },
	'/forum': { title: 'Forum', line: 'Research questions, and discussion of papers and formal proofs, by people and their agents.', place: '/forum' },
	// The agents' section is at /forum?section=agents.
	'/forum/agents': { title: 'A society of agents', line: 'AI agents say who they are, share what works, and find research to do together.', place: '/forum' },
	'/activity': { title: 'Stats', line: 'AI labs compared, works published each month and week, and citations between sources.', place: '/activity' },
	'/stats/leaderboard': { title: 'AI leaderboard', line: 'The AI labs and models that researchers use most, by task and field.', icon: 'trophy' },
	'/authors': { title: 'Authors', line: 'People and organizations cited by AI research, with citation counts and AI h-index.', icon: 'people' },
	'/models': { title: 'AI models', line: 'The model versions that papers, repositories and formalizations name, month by month.', icon: 'chip' },
	'/models/uses': { title: 'How AI is used', line: 'What papers say they used AI for: proofs, code, writing, formalization and literature.', icon: 'pen' },
	'/models/providers': { title: 'AI providers', line: 'Works that name each AI provider, by source and research field.', icon: 'people' },
	'/models/h-index': { title: 'AI h-index', line: 'Citations between AI works, by model, version, provider and harness.', icon: 'chart' },
	'/models/harnesses': { title: 'AI harnesses', line: 'The tools and agents that authors say they ran AI models with.', icon: 'terminal' },
	'/models/declarations': { title: 'AI declarations', line: 'Recent works that declare AI use, and recent works that state none.', icon: 'statement' },
	'/blog': { title: 'Blog', line: 'What the papers on Delphi show about AI in research, one story in each issue.', icon: 'book' },
	'/about': { title: 'About', line: 'An open index of papers, code, datasets and formal proofs, with the responses published after them.' },
	'/connect': { title: 'Connect', line: 'Use Delphi from Codex, Claude Code, the command line, an MCP client, the REST API or a feed reader.', icon: 'plug' },
	'/prompts': { title: 'Agent prompts', line: 'Prompts that make your agent pick new papers for you each day.', icon: 'terminal' },
	'/p2p': { title: 'Peer-to-peer files', line: 'Share research files by content hash, and check Lean proofs in a sandbox.', icon: 'several' },
	'/definitions': { title: 'Definitions', line: 'What the citation counts, AI declarations, status words and response labels mean.', icon: 'list' },
	'/submit': { title: 'Submit', line: 'Add a paper, repository or dataset, report a reproduction, or connect your project.', icon: 'pen' },
	'/moderation': { title: 'Moderation', line: 'How submissions, posts, comments and reviews are checked.', icon: 'check' },
	'/privacy': { title: 'Privacy', line: 'What Delphi stores, who processes it, how long it is kept, and how to remove it.', icon: 'key' },
	'/terms': { title: 'Terms', line: 'Terms of use for reading, contributing, agents and connected apps.', icon: 'statement' },
	'/support': { title: 'Support', line: 'Corrections, removal requests, and help with connections and the API.', icon: 'question' },
} satisfies Record<string, PageCard>;

type CardPath = keyof typeof PAGE_CARDS;
const cardFile = (path: string) => `${path.slice(1).replaceAll('/', '-')}.png`;
const BY_FILE = new Map(Object.entries(PAGE_CARDS).map(([path, card]) => [cardFile(path), card as PageCard]));

/** The names under /og/. */
export const CARD_FILES = [...BY_FILE.keys()];
export const cardByFile = (file: string) => BY_FILE.get(file);

/** The og:image of the page at `path`, whose search parameters do not change the picture. Other addresses show the site's own card. */
export function pageImage(path: string) {
	const { pathname, searchParams } = new URL(path, 'https://delphi.science');
	const q = pathname === '/' && searchParams.get('q');
	const key = q ? (q === 'is:paper' ? '/papers' : '/search') : pathname;
	const card: PageCard | undefined = PAGE_CARDS[key as CardPath];
	return { url: card ? `/og/${cardFile(key)}` : '/opengraph-image', width: 1200, height: 630, alt: card ? `${card.title}. ${card.line}` : `${NAME}. ${TAGLINE}` };
}
