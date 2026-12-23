// The mark in the header, the home-page picture and the pictures of the places, drawn in lib/mark.ts and lib/scenes.ts.
import { MARK, SCENE, SCENE_LABEL } from '#lib/mark.ts';
import { PLACE_SIZE, PLACES, type PlacePath } from '#lib/scenes.ts';

export function Logo() {
	return <svg className="logo" aria-hidden="true" viewBox="0 0 32 32" fill="currentColor"><path d={MARK} /></svg>;
}

export function Hero() {
	return (
		<svg className="hero" role="img" aria-label={SCENE_LABEL} viewBox="0 0 72 36" fill="currentColor">
			<path d={SCENE.temple} />
			<path d={SCENE.inside} className="hero-inside" />
		</svg>
	);
}

/** The place of Delphi that a page has, at the right of its title. Phones leave it out. */
export function Place({ page }: { page: PlacePath }) {
	const { file, label } = PLACES[page];
	return <img className="place" src={`/places/${file}.svg`} alt={label} {...PLACE_SIZE} />;
}
