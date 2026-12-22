import { original, source } from '#lib/view.ts';
import { Icon } from './glyph.tsx';

/** Where a work was published, as one link to the original: an arXiv paper by its number, a plain web page by its host. */
export function SourceLink({ record }: { record: Record<string, unknown> }) {
	const from = original(record), tag = source(record.source);
	if (!from) return <a href={tag.href} title={tag.title}>{tag.name}</a>;
	const name = record.source === 'web' ? from.host : record.source === 'arxiv' ? String(record.id).replace('arxiv/', 'arXiv:') : tag.name;
	return <a className="source-link" href={from.href} rel="external" title={from.href}>{name}<Icon name="out" /></a>;
}
