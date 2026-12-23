// The icon beside a source, a problem collection or a mission says what kind of thing it holds.
import type { MissionKind } from '#lib/records/missions.ts';
import type { IconName } from './glyph.tsx';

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
