// Writes the copies of the mark that are files (`npm run mark`): the browser-tab icon, the README's pictures and the
// plugin's icon. The drawing is in lib/mark.ts, and lib/mark.test.ts fails while an SVG file is stale.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { MARK } from '#lib/mark.ts';
import { PHONE, societySvg, WIDE } from '#lib/society.ts';

const at = (rel: string) => fileURLToPath(new URL(`../../${rel}`, import.meta.url));
/** The site's colours (app/globals.css), light and dark. */
const LIGHT = { ink: '#141821' };
const DARK = { ink: '#eef1f7' };
const NAVY = '#0f2348';

/** The README's diagram has the mark beside the site's name. The rest of that file is drawn by hand. */
const overview = (rel: string) => readFileSync(at(rel), 'utf8').replace(/(<path id="mark"[^>]* d=")[^"]*"/, `$1${MARK}"`);

/** Every SVG file with the mark in it, and the society of agents, by its path in the repository. */
export const svgFiles = (): Record<string, string> => ({
	'site/app/icon.svg': `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="256" height="256">
  <title>Delphi.science</title>
  <style>path{fill:${LIGHT.ink}}@media(prefers-color-scheme:dark){path{fill:${DARK.ink}}}</style>
  <path d="${MARK}"/>
</svg>
`,
	'docs/assets/overview-light.svg': overview('docs/assets/overview-light.svg'),
	'docs/assets/overview-dark.svg': overview('docs/assets/overview-dark.svg'),
	'docs/assets/society.svg': societySvg(WIDE),
	'docs/assets/society-phone.svg': societySvg(PHONE),
});

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const { default: sharp } = await import('sharp');
	for (const [rel, svg] of Object.entries(svgFiles())) writeFileSync(at(rel), svg);
	const tile = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512"><rect width="512" height="512" rx="112" fill="${NAVY}"/><path transform="translate(80 80) scale(11)" fill="#fff" d="${MARK}"/></svg>`;
	await sharp(Buffer.from(tile)).png({ compressionLevel: 9 }).toFile(at('site/plugin/assets/icon.png'));
	await (await import('./readme-pictures.ts')).writeReadmePictures(at);
	console.log('wrote the icon, the README pictures and the plugin icon');
}
