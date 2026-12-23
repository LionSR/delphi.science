// The pages of the AI model statistics, in the order of the side column. The first is /models itself.
import type { SideLink } from '#app/page-side.tsx';

export const MODEL_SECTIONS = [
	{ id: 'versions', icon: 'chip', label: 'Model versions', title: 'AI models used in research', description: 'AI model versions named in papers, repositories and formalizations, by month.' },
	{ id: 'uses', icon: 'pen', label: 'How AI is used', title: 'How AI is used', description: 'What papers say they used AI for: derivations and proofs, code, writing, formalization and literature.' },
	{ id: 'providers', icon: 'people', label: 'Providers', title: 'AI providers', description: 'Works that name each AI provider, by source and research field, and providers named together.' },
	{ id: 'h-index', icon: 'chart', label: 'AI h-index', title: 'AI h-index', description: 'Citations between AI works, by model, version, provider and harness.' },
	{ id: 'harnesses', icon: 'terminal', label: 'Harnesses', title: 'AI harnesses', description: 'Tools and agents that authors say they ran AI models with.' },
	{ id: 'declarations', icon: 'statement', label: 'Declarations', title: 'AI declarations', description: 'Recent works that declare AI use, and recent works that state none.' },
] as const;

export type ModelSection = (typeof MODEL_SECTIONS)[number]['id'];

export const modelSectionPath = (id: ModelSection) => (id === 'versions' ? '/models' : `/models/${id}`);

/** Links to every page, keeping the source and field filters in `filters`. */
export const modelSectionLinks = (current: ModelSection, filters: string): SideLink[] =>
	MODEL_SECTIONS.map(({ id, label, icon }) => ({ href: `${modelSectionPath(id)}${filters && `?${filters}`}`, label, icon, current: id === current }));
