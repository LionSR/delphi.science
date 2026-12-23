import { Icon, type IconName } from '#app/glyph.tsx';
import { STANCES } from '#lib/view.ts';

const STANCE_ICON: Record<string, IconName> = { refutes: 'cross', questions: 'question', confirms: 'check', solves: 'check' };

/** Whether a response makes a technical claim about the work. A plain reaction, or no label, does not. */
export const claims = (stance?: string | null): stance is string => Boolean(stance && stance !== 'reacts');

const PLURAL: Record<string, string> = { refutes: 'refute', questions: 'question', confirms: 'confirm', simplifies: 'simplify', extends: 'extend', solves: 'solve' };

/** What a response does to the work, in one word, or how many do so. A plain reaction carries no label. */
export const Stance = ({ stance, n }: { stance?: string | null; n?: number }) => (claims(stance)
	? <span className={`stance ${stance}`} title={STANCES[stance]}>{STANCE_ICON[stance] && <Icon name={STANCE_ICON[stance]} />}{n === undefined ? stance : `${n} ${n === 1 ? stance : PLURAL[stance] ?? stance}`}</span>
	: null);
