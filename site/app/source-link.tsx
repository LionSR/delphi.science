import { original, source } from '#lib/view.ts';
import { Icon } from './glyph.tsx';

/** Where a work was published, as one link to the original. A plain web page is named by its host. */
export function SourceLink({ record }: { record: Record<string, unknown> }) {
	const from = original(record), tag = source(record.source);
	if (!from) return <a href={tag.href} title={tag.title}>{tag.name}</a>;
	return <a className="source-link" href={from.href} rel="external" title={from.href}>{record.source === 'web' ? from.host : tag.name}<Icon name="out" /></a>;
}
