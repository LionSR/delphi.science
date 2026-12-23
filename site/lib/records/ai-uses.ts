// Canonical multi-label AI use categories (shared across search query parsing, sidebar, /models, and badges).

export type AiUseId = 'reasoning' | 'code' | 'writing' | 'formalization' | 'literature';

export type AiUseMeta = {
	id: AiUseId;
	label: string;
	shortLabel: string;
	description: string;
	aliases: readonly string[];
};

export const AI_USES: readonly AiUseMeta[] = [
	{
		id: 'reasoning',
		label: 'Calculation, derivation & proof',
		shortLabel: 'Derivation & proof',
		description: 'Mathematical derivations, calculations, proofs, verification, or brainstorming.',
		aliases: ['math', 'proof', 'proofs', 'derivation', 'derivations', 'calculation', 'calculations', 'derive', 'verify'],
	},
	{
		id: 'code',
		label: 'Code, simulation & figures',
		shortLabel: 'Code & figures',
		description: 'Writing or debugging code, numerical simulations, experiments, plotting, and diagrams.',
		aliases: ['coding', 'programming', 'software', 'scripts', 'figures', 'figure', 'plots', 'plotting', 'diagrams', 'simulation'],
	},
	{
		id: 'writing',
		label: 'Writing & editing',
		shortLabel: 'Writing & editing',
		description: 'Drafting, copyediting, language polishing, LaTeX formatting, or translation.',
		aliases: ['editing', 'edit', 'polish', 'polishing', 'drafting', 'latex', 'prose', 'text', 'grammar'],
	},
	{
		id: 'formalization',
		label: 'Formalization (Lean / proof assistants)',
		shortLabel: 'Formalization',
		description: 'Formalizing definitions, theorems, or proofs in Lean, Isabelle, Coq/Rocq, or Agda.',
		aliases: ['formal', 'lean', 'lean4', 'isabelle', 'coq', 'rocq', 'agda', 'mathlib'],
	},
	{
		id: 'literature',
		label: 'Literature & references',
		shortLabel: 'Literature',
		description: 'Literature search, related-work surveys, and bibliography checking.',
		aliases: ['lit', 'survey', 'references', 'citations', 'bibliography'],
	},
];

const BY_ID = new Map<string, AiUseMeta>(AI_USES.map((u) => [u.id, u]));
const BY_ALIAS = new Map<string, AiUseId>(
	AI_USES.flatMap((u) => [[u.id, u.id] as const, ...u.aliases.map((a) => [a, u.id] as const)]),
);

export const AI_USE_IDS: readonly AiUseId[] = AI_USES.map((u) => u.id);

export function aiUseInfo(id: string): AiUseMeta | undefined {
	return BY_ID.get(id.trim().toLowerCase());
}

export function resolveAiUseQuery(raw: string): AiUseId | null {
	return BY_ALIAS.get(raw.trim().toLowerCase()) ?? null;
}
