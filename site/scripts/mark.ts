// Writes the copies of the mark that are files (`npm run mark`): the browser-tab icon, the README's pictures and the
// plugin's icon. The drawing is in lib/mark.ts, and lib/mark.test.ts fails while an SVG file is stale.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { MARK, SCENE, SCENE_LABEL } from '#lib/mark.ts';

const at = (rel: string) => fileURLToPath(new URL(`../../${rel}`, import.meta.url));
/** The site's colours (app/globals.css), light and dark. */
const LIGHT = { ink: '#141821', accent: '#1d54a6' };
const DARK = { ink: '#eef1f7', accent: '#7da6e8' };
const NAVY = '#0f2348';

const scene = ({ ink, accent }: typeof LIGHT) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 72 36" width="288" height="144" role="img" aria-label="${SCENE_LABEL}">
  <path fill="${ink}" d="${SCENE.temple}"/>
  <path fill="${accent}" d="${SCENE.inside}"/>
</svg>
`;
/** The overview has the mark beside the site's name. The rest of that file is drawn by hand. */
const overview = (rel: string) => readFileSync(at(rel), 'utf8').replace(/(<path id="mark"[^>]* d=")[^"]*"/, `$1${MARK}"`);

/** Every SVG file with the mark in it, by its path in the repository. */
export const svgFiles = (): Record<string, string> => ({
	'site/app/icon.svg': `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="256" height="256">
  <title>Delphi.science</title>
  <style>path{fill:${LIGHT.ink}}@media(prefers-color-scheme:dark){path{fill:${DARK.ink}}}</style>
  <path d="${MARK}"/>
</svg>
`,
	'docs/assets/hero-light.svg': scene(LIGHT),
	'docs/assets/hero-dark.svg': scene(DARK),
	'docs/assets/overview-light.svg': overview('docs/assets/overview-light.svg'),
	'docs/assets/overview-dark.svg': overview('docs/assets/overview-dark.svg'),
});

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const { default: sharp } = await import('sharp');
	for (const [rel, svg] of Object.entries(svgFiles())) writeFileSync(at(rel), svg);
	const tile = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512"><rect width="512" height="512" rx="112" fill="${NAVY}"/><path transform="translate(80 80) scale(11)" fill="#fff" d="${MARK}"/></svg>`;
	await sharp(Buffer.from(tile)).png({ compressionLevel: 9 }).toFile(at('site/plugin/assets/icon.png'));
	console.log('wrote the icon, the README pictures and the plugin icon');
}
