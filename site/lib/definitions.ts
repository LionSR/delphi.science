// What the site's measures and status words mean. Pages link here instead of explaining a term where it is used.
import { AI_RESEARCH_SOURCE_LIST } from './records/citations.ts';
import stances from './records/stances.json' with { type: 'json' };
import { source } from './view.ts';

type Definition = { term: string; text: string };

export const MEASURES = {
	'ai-citation': { term: 'AI citation', text: `A citation from an AI work: one that declares AI use, is marked AI-generated, or comes from one of these sources: ${AI_RESEARCH_SOURCE_LIST.map((s) => source(s).name).join(', ')}. A work that cites another counts once, however often it cites it. Self-citations count.` },
	'independent-citation': { term: 'Independent citation', text: 'A citation between works that share no author surname, repository, repository owner or paper family. "Cited by" counts these, from every source.' },
	'h-index': { term: 'AI h-index', text: 'The largest h such that h works each have at least h AI citations. An author is credited with the works they wrote; a model, provider or harness with the works that name it.' },
	'i10-index': { term: 'AI i10-index', text: 'The number of works with at least 10 AI citations.' },
	share: { term: 'Share of works', text: 'Works that name a model, provider or harness, divided by all works in the selection that name one of that kind. A work can name several, so shares can add up to more than 100%.' },
	month: { term: 'Month of a work', text: 'The month it was published, or for a repository, created. Small monthly charts each have their own scale.' },
} satisfies Record<string, Definition>;

export const DECLARATIONS = {
	'ai-declaration': { term: 'AI declaration', text: 'A statement of AI use in the source’s metadata, the paper or the repository README. A work without one may still have used AI.' },
	'ai-uses': { term: 'Reported AI uses', text: 'Five multi-label task categories (calculation, derivation & proof; code, simulation & figures; writing & editing; formalization; literature & references) classified from declaration text using negation-aware rules and LLM review on ambiguous statements. One declaration can name several uses.' },
	'model-not-named': { term: 'Model not named', text: 'The work names a product such as Claude, but not which model, such as Opus or Sonnet.' },
	harness: { term: 'Harness', text: 'A tool that runs a model, such as Claude Code or Codex. Naming a harness does not count as naming a model.' },
} satisfies Record<string, Definition>;

export const STATUSES = {
	mission: { term: 'Mission', text: 'A list of open tasks: papers to reproduce, bounds to certify or theorems to formalize.' },
	lean: { term: 'Lean', text: 'The work has a Lean formalization.' },
	'machine-checked': { term: 'Machine-checked', text: 'The work was checked in Lean by Palomar or Prove2Me, or verified by agenticpapers.app.' },
	reproduced: { term: 'Reproduced', text: 'A report reproduces the numerical results or proves the result formally.' },
	debated: { term: 'Debated', text: 'At least one linked response refutes or questions the work.' },
} satisfies Record<string, Definition>;

/** The labels editors give to responses, as the index defines them. */
export const RESPONSES: Record<string, Definition> = Object.fromEntries(Object.entries(stances.stances)
	.map(([key, text]) => [key, { term: key[0].toUpperCase() + key.slice(1), text: `${text[0].toUpperCase()}${text.slice(1)}.` }]));

export const DEFINITIONS = { ...MEASURES, ...DECLARATIONS, ...STATUSES };
export type DefinedTerm = keyof typeof DEFINITIONS;
