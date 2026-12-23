// The mark beside the site's name and the pictures beside the titles, drawn in lib/mark.ts and lib/scenes.ts.
import { MARK, MARK_LINE } from '#lib/mark.ts';
import { INKS, PLACES, type PlacePath } from '#lib/scenes.ts';

export function Logo() {
	return <svg className="logo" aria-hidden="true" viewBox="0 0 32 32"><path d={MARK} stroke="currentColor" {...MARK_LINE} /></svg>;
}

/** The place of Delphi that a page has, at the right of its title. Phones leave it out. */
export function Place({ page }: { page: PlacePath }) {
	const { label, svg } = PLACES[page];
	return <div className="place" role="img" aria-label={label} dangerouslySetInnerHTML={{ __html: svg(INKS.page) }} />;
}
