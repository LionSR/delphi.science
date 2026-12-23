import assert from 'node:assert/strict';
import { globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { svgFiles } from '../scripts/mark.ts';
import { MARK, SCENE, TEMPLE } from './mark.ts';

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
	for (const d of [MARK, TEMPLE, SCENE.temple, SCENE.inside]) {
		assert.match(d, /^M[\d\s.,MLHVQhvlaz-]+z$/);
		assert.doesNotMatch(d, /NaN|undefined/);
	}
});
