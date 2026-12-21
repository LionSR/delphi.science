import type { AuthorWorkScope } from '#lib/records/authors.ts';

export const AUTHOR_WORK_SCOPE_LABELS: Record<Exclude<AuthorWorkScope, ''>, string> = {
	'non-arxiv': 'AI and formal sources',
	'ai-generated': 'AI-generated works',
};

export const aiWorksLabel = (works: AuthorWorkScope = '') =>
	works === 'ai-generated' ? 'AI-generated works' : 'AI and formal sources';
