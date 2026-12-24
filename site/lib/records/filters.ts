// The one-click filters beside the list of works. Each is an is: search.
export type Filter = { flag: string; label: string; icon: string; aliases?: string[] };

export const FILTER_GROUPS: { title: string; filters: Filter[] }[] = [
	{ title: 'Type', filters: [
		{ flag: 'paper', label: 'Papers', icon: 'paper' },
		{ flag: 'problem', label: 'Problems', icon: 'problem' },
		{ flag: 'library', label: 'Software', icon: 'code' },
	] },
	{ title: 'Evidence', filters: [
		{ flag: 'formalized', label: 'Lean formalization', icon: 'lean' },
		{ flag: 'reproduced', label: 'Reproduced', icon: 'check' },
		{ flag: 'disputed', label: 'Debated', icon: 'question', aliases: ['debated', 'challenged'] },
		{ flag: 'priority-disputed', label: 'Priority claim', icon: 'flag', aliases: ['priority'] },
		{ flag: 'experimental', label: 'Experiment', icon: 'flask' },
	] },
	{ title: 'AI use', filters: [
		{ flag: 'ai-generated', label: 'AI-generated', icon: 'chip' },
		{ flag: 'ai-declared', label: 'Declares AI use', icon: 'statement', aliases: ['ai-acknowledged'] },
		{ flag: 'multi-model', label: 'Several providers', icon: 'several' },
		{ flag: 'no-ai-declared', label: 'States no AI use', icon: 'none' },
	] },
];

/** The filter a whole query stands for, if it is one of these. */
export function filterOf(q: string): Filter | undefined {
	const flag = /^is:([a-z-]+)$/i.exec(q.trim())?.[1].toLowerCase();
	return flag ? FILTER_GROUPS.flatMap((g) => g.filters).find((f) => f.flag === flag || f.aliases?.includes(flag)) : undefined;
}
