import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { svgFiles } from '../scripts/mark.ts';
import { MARK, TAB_MARK } from './mark.ts';
import { gate, INKS, PLACES, SCENE_FILES } from './scenes.ts';
import { NAME, TAGLINE } from './view.ts';

test('the files that npm run mark writes are up to date', () => {
	for (const [file, svg] of Object.entries(svgFiles())) {
		assert.equal(readFileSync(`../${file}`, 'utf8'), svg, file);
		assert.ok(svg.includes(MARK) || svg.includes(TAB_MARK) || file in SCENE_FILES, file);
	}
});

test('the logo of the site is the plugin\'s icon', () => {
	assert.ok(readFileSync('app/icon1.png').equals(readFileSync('plugin/assets/icon.png')));
});

test('the mark is drawn in one place', () => {
	for (const file of globSync('{app,lib}/**/*.{ts,tsx}')) {
		assert.ok(!readFileSync(file, 'utf8').includes(MARK.slice(0, 40)), file);
	}
});

test('the mark is one plain path', () => {
	for (const d of [MARK, TAB_MARK]) {
		assert.match(d, /^M[\d\s.,MLHVQhvlaqz-]+$/);
		assert.doesNotMatch(d, /\d\.\d{3}/);
	}
});

test('every scene is a whole drawing without words', () => {
	for (const [file, svg] of [...Object.entries(SCENE_FILES), ...Object.entries(PLACES).map(([page, { svg }]) => [page, svg(INKS.navy)]), ['gate', gate('paper', INKS.navy)]]) {
		assert.doesNotMatch(svg, /NaN|undefined|<text/, file);
		const ids = new Set([...svg.matchAll(/ id="(\w+)"/g)].map((m) => m[1]));
		for (const [, id] of svg.matchAll(/url\(#(\w+)\)/g)) assert.ok(ids.has(id), `${file}: ${id}`);
	}
	for (const page of Object.keys(PLACES)) {
		assert.ok(readFileSync(`app${page === '/' ? '' : page}/page.tsx`, 'utf8').includes(`<Place page="${page}" />`), page);
	}
});

test('the README has the title of the site, and its pictures are in the repository', () => {
	const readme = readFileSync('../README.md', 'utf8');
	assert.ok(readme.includes(`alt="${NAME}. ${TAGLINE}"`));
	const files = [...readme.matchAll(/(?:src|srcset)="(docs\/[^"]+)"/g)].map((m) => m[1]);
	assert.ok(files.length > 4);
	for (const file of files) assert.ok(existsSync(`../${file}`), file);
});

test('a phone shows the scene of the home page and leaves out the others', () => {
	const css = readFileSync('app/globals.css', 'utf8');
	const phone = css.split('@media ').find((block) => block.startsWith('(width < 40rem)') && block.includes('.place {'));
	assert.match(phone ?? '', /\n\t\.place \{ display: none; \}/);
	assert.match(phone ?? '', /\n\t\.welcome \.place \{ display: block;/);
	assert.match(readFileSync('app/page.tsx', 'utf8'), /<section className="welcome">[\s\S]*?<Place page="\/" \/>\s*<\/section>/);
});
