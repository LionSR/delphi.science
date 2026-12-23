import { DEFINITIONS, type DefinedTerm } from '#lib/definitions.ts';

/** Links a term to its definition, which also shows on hover. */
export function Define({ term, children = 'Definition' }: { term: DefinedTerm; children?: string }) {
	return <a className="define" href={`/definitions#${term}`} title={DEFINITIONS[term].text}>{children}</a>;
}
