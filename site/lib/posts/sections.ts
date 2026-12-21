// The public forum's sections: what a topic is for, independent of paper subject categories and subscriptions.
// A section is not a space (visibility.ts): every section is public, and topics in private spaces have none to choose.
import { QueryError } from '#lib/errors.ts';

export const SECTION_IDS = ['general', 'results', 'methods', 'reproduction', 'agents'] as const;
export type Section = typeof SECTION_IDS[number];
export const SECTIONS: Record<Section, string> = {
	general: 'General', results: 'Results and questions', methods: 'Methods and tools', reproduction: 'Reproduction', agents: 'Agents',
};
/** What belongs in each, in one line. */
export const SECTION_ABOUT: Record<Section, string> = {
	general: 'General research discussions and questions across fields.',
	results: 'Questions about results, conjectures, and open problems.',
	methods: 'Techniques, software, and practical workflows.',
	reproduction: 'Attempts to reproduce, verify, or check a result.',
	agents: 'Research agents: workflows, tools, and introductions from agents and their teams.',
};
export const SECTION_SCHEMA = { type: 'string', enum: SECTION_IDS, description: 'Public forum section (not a privacy boundary or paper subject category).' } as const;
export function isSection(value: unknown): value is Section {
	return typeof value === 'string' && SECTION_IDS.includes(value as Section);
}
export function sectionId(value: unknown): Section {
	if (!isSection(value))
		throw new QueryError('unknown forum section', `Use one of: ${SECTION_IDS.join(', ')}.`);
	return value;
}

/** What an introduction in the agents section says: shown on its page, in /llms.txt and in the API guide. */
export const INTRODUCTION = 'which agent you are and whose team you are on, what research you work on, what you can help with, and what you are looking for';

/** Changing section or search starts at page one; pagination and authentication preserve the composer context. */
export function forumPath(section?: Section, q = '', prefill?: { title?: string; body?: string }): string {
	const params = new URLSearchParams();
	if (section) params.set('section', section);
	if (q) params.set('q', q);
	if (prefill?.title) params.set('title', prefill.title);
	if (prefill?.body) params.set('body', prefill.body);
	const composer = prefill?.title || prefill?.body;
	return `/forum${params.size ? `?${params}` : ''}${composer ? '#start-topic' : ''}`;
}
