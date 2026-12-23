// The icon beside a source, a problem collection or a mission says what kind of thing it holds.
import type { MissionKind } from '#lib/records/missions.ts';
import { divisionOf } from '#lib/records/taxonomy.ts';
import { type IconName, isIcon } from './glyph.tsx';

const SOURCES: Record<string, IconName> = {
	app: 'chip', 'openai-math': 'chip', 'anthropic-science': 'chip', 'anthropic-crypto-notes': 'chip', cogentic: 'chip',
	'ai-scientist': 'chip', clawxiv: 'chip', aixiv: 'chip', 'aixiv-online': 'chip', aivixra: 'chip', jaigp: 'chip',
	palomar: 'lean', lean: 'lean', 'formal-conjectures': 'lean', tnlean: 'lean',
	unsolvedmath: 'problem', 'open-problem-garden': 'problem',
	'yang-mills-group': 'physics', 'iqoqi-oqp': 'physics', 'physics-commons': 'physics', 'physics-open-problems': 'physics',
	'open-quantum-problems': 'physics', qiqc: 'physics', iamp: 'physics',
	github: 'code', huggingface: 'data', doi: 'link', web: 'out',
};
/** Sources not listed here (arXiv, IACR, Zenodo, …) hold papers. */
export const sourceIcon = (id: string): IconName => SOURCES[id] ?? 'paper';

const COLLECTIONS: Record<string, IconName> = {
	oberwolfach: 'people', aim: 'people', amr: 'people', darpa: 'people', mathoverflow: 'response', millennium: 'trophy',
	green: 'person', smale: 'person', hilbert: 'person', landau: 'person', litt: 'person', guy: 'person',
	'tao-optimization-constants': 'person', 'hardy-littlewood': 'person',
	'tnlean-peps': 'lean', 'tnlean-many-body': 'lean', 'physics-commons-tasks': 'physics', oeis: 'list',
};
/** Named lists and notebooks not listed here are books. */
export const collectionIcon = (slug: string): IconName => COLLECTIONS[slug] ?? 'book';

const MISSIONS: Record<MissionKind, IconName> = { reproduction: 'check', certification: 'statement', formalization: 'lean', benchmark: 'chart', research: 'flask' };
export const missionIcon = (kind: MissionKind = 'reproduction'): IconName => MISSIONS[kind];

const FILTERS: Record<string, IconName> = {
	'ai-generated': 'chip', 'ai-acknowledged': 'statement', 'ai-declared': 'statement', 'no-ai-declared': 'none', 'no-ai-disclosure': 'none', 'multi-model': 'several',
	'agent-ready': 'terminal', discussed: 'response', disputed: 'question', challenged: 'question', debated: 'question', formalized: 'lean', experimental: 'flask',
	verified: 'check', prove2me: 'check', problem: 'problem', partial: 'part', 'claimed-solved': 'part', checker: 'terminal', prize: 'trophy', mission: 'flag',
	reproduced: 'check', discrepancy: 'alert', disproved: 'cross',
};
/** The icon of the list that one filter makes, such as is:formalized or cat:math.NT. */
export function filterIcon(q: string): IconName {
	const [kind, value = ''] = q.split(':');
	if (kind === 'is') return FILTERS[value] ?? 'paper';
	if (kind === 'source') return sourceIcon(value);
	if (kind === 'collection') return collectionIcon(value);
	if (kind === 'use') return 'pen';
	if (kind === 'lang' || kind === 'tool') return 'code';
	const field = divisionOf(value);
	return isIcon(field) ? field : 'paper';
}
