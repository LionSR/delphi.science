import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { svgFiles } from '../scripts/mark.ts';
import { MARK, SCENE, society, TEMPLE } from './mark.ts';

test('the files with the mark in them are up to date (npm run mark)', () => {
	for (const [file, svg] of Object.entries(svgFiles())) {
		assert.equal(readFileSync(`../${file}`, 'utf8'), svg, file);
		assert.ok(svg.includes(MARK) || svg.includes(SCENE.temple), file);
	}
});

test('the mark is drawn in one place', () => {
	for (const file of globSync('{app,lib}/**/*.{ts,tsx}')) {
		assert.ok(!readFileSync(file, 'utf8').includes(MARK.slice(0, 40)), file);
	}
});

test('the drawings are plain paths inside their frames', () => {
	for (const d of [MARK, TEMPLE, SCENE.temple, SCENE.inside, society(['apapapa'], 30, 17).path]) {
		assert.match(d, /^M[\d\s.,MLHVQhvlaz-]+z$/);
		assert.doesNotMatch(d, /NaN|undefined/);
	}
});

test('the society has a space between every two figures of a row', () => {
	const { width, height, bays } = society(['apap', 'papa'], 28, 14);
	assert.deepEqual(bays.map((b) => b.x), [20, 48, 76, 20, 48, 76]);
	assert.ok(bays.every((b) => b.x < width && b.y < height));
	assert.ok(bays[3].y > bays[0].y);
});

test('the pictures that the README shows are in the repository', () => {
	const files = [...readFileSync('../README.md', 'utf8').matchAll(/(?:src|srcset)="(docs\/[^"]+)"/g)].map((m) => m[1]);
	assert.ok(files.length > 4);
	for (const file of files) assert.ok(existsSync(`../${file}`), file);
});
