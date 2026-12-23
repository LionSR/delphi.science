import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { svgFiles } from '../scripts/mark.ts';
import { MARK, SCENE, TEMPLE } from './mark.ts';
import { PLACES, SCENE_FILES } from './scenes.ts';

test('the files that npm run mark writes are up to date', () => {
	for (const [file, svg] of Object.entries(svgFiles())) {
		assert.equal(readFileSync(`../${file}`, 'utf8'), svg, file);
		assert.ok(svg.includes(MARK) || file in SCENE_FILES, file);
	}
});

test('the mark is drawn in one place', () => {
	for (const file of globSync('{app,lib}/**/*.{ts,tsx}')) {
		assert.ok(!readFileSync(file, 'utf8').includes(MARK.slice(0, 40)), file);
	}
});

test('the drawings are plain paths inside their frames', () => {
	for (const d of [MARK, TEMPLE, SCENE.temple, SCENE.inside]) {
		assert.match(d, /^M[\d\s.,MLHVQhvlaz-]+z$/);
		assert.doesNotMatch(d, /NaN|undefined/);
	}
});

test('every scene is a whole drawing without words', () => {
	for (const [file, svg] of Object.entries(SCENE_FILES)) {
		assert.doesNotMatch(svg, /NaN|undefined|<text/, file);
		const ids = new Set([...svg.matchAll(/ id="(\w+)"/g)].map((m) => m[1]));
		for (const [, id] of svg.matchAll(/url\(#(\w+)\)/g)) assert.ok(ids.has(id), `${file}: ${id}`);
	}
	for (const [page, { file }] of Object.entries(PLACES)) {
		assert.ok(existsSync(`public/places/${file}.svg`), page);
		assert.ok(readFileSync(`app${page}/page.tsx`, 'utf8').includes(`<Place page="${page}" />`), page);
	}
});

test('the pictures that the README shows are in the repository', () => {
	const files = [...readFileSync('../README.md', 'utf8').matchAll(/(?:src|srcset)="(docs\/[^"]+)"/g)].map((m) => m[1]);
	assert.ok(files.length > 4);
	for (const file of files) assert.ok(existsSync(`../${file}`), file);
});
