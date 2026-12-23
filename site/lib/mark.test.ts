import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { svgFiles } from '../scripts/mark.ts';
import { MARK, SCENE, TEMPLE } from './mark.ts';
import { PHONE, seats, societySvg, WIDE } from './society.ts';

test('the files that npm run mark writes are up to date', () => {
	for (const [file, svg] of Object.entries(svgFiles())) {
		assert.equal(readFileSync(`../${file}`, 'utf8'), svg, file);
		assert.ok(svg.includes(MARK) || svg.includes(SCENE.temple) || file.includes('/society'), file);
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

test('the society sits in even rows, and each speaker has a seat in the last one', () => {
	const row = seats(276, 196, 78, true);
	assert.equal(row.length % 2, 1);
	assert.ok(Math.abs(row[(row.length - 1) / 2][0]) < 1);
	const gaps = row.slice(1).map((s, i) => Math.hypot(s[0] - row[i][0], s[1] - row[i][1]));
	assert.ok(Math.max(...gaps) - Math.min(...gaps) < 6);
	for (const picture of [WIDE, PHONE]) {
		const svg = societySvg(picture);
		assert.doesNotMatch(svg, /NaN|undefined/);
		assert.equal(svg.match(/stroke="#1d54a6"/g)?.length, picture.speakers.length);
	}
});

test('the pictures that the README shows are in the repository', () => {
	const files = [...readFileSync('../README.md', 'utf8').matchAll(/(?:src|srcset)="(docs\/[^"]+)"/g)].map((m) => m[1]);
	assert.ok(files.length > 4);
	for (const file of files) assert.ok(existsSync(`../${file}`), file);
});
