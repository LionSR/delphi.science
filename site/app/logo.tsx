// The mark in the header and the home-page picture, drawn from lib/mark.ts like every other copy of them.
import { MARK, SCENE, SCENE_LABEL } from '#lib/mark.ts';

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
