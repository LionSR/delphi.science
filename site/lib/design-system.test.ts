// The parts of docs/design-system.md that a machine can check.
import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { CARD_FILES, cardByFile, PAGE_CARDS, pageImage } from './og-cards.ts';
import { PAGES } from './records/sitemap.ts';

const sheets = globSync('app/**/*.css').map((file) => ({ file, css: readFileSync(file, 'utf8') }));

test('stylesheets change only at the four agreed widths', () => {
	const widths = sheets.flatMap(({ file, css }) => [...css.matchAll(/@media[^{]*?\(([^()]*width[^()]*)\)/g)].map((m) => ({ file, query: m[1] })));
	assert.ok(widths.length > 10);
	for (const { file, query } of widths) assert.match(query, /^width (?:<|>=) (?:60|54|40|30)rem$/, `${file}: ${query}`);
});

test('every custom property a stylesheet reads is set somewhere', () => {
	const code = [...sheets.map(({ css }) => css), ...globSync('app/**/*.tsx').map((file) => readFileSync(file, 'utf8'))].join('\n');
	const set = new Set([...code.matchAll(/(--[a-z][\w-]*)['"]?\s*[:\]]/g)].map((m) => m[1]));
	for (const { file, css } of sheets) {
		for (const [, name] of css.matchAll(/var\((--[\w-]+)\)/g)) assert.ok(set.has(name), `${file}: ${name}`);
	}
});

test('space and not a rule separates the entries of a list', () => {
	for (const { file, css } of sheets) {
		for (const [rule, selector] of css.matchAll(/^([^@{}\n]*(?:\bli|\.item|-item|-card|\.comment|\.post|-task))(?::[\w-]+)? \{[^}]*border-(?:top|bottom): 1px[^}]*\}/gm)) assert.fail(`${file}: ${selector.trim()}: ${rule}`);
	}
});

test('a fallback with the measurements of the serif stands in until the web font arrives', () => {
	const css = readFileSync('app/globals.css', 'utf8');
	assert.match(css, /--serif: 'STIX Two Text Variable', 'STIX Two Text', 'STIX Two Fallback',/);
	const faces = [...css.matchAll(/@font-face \{ font-family: 'STIX Two Fallback';[^}]*\}/g)].map((m) => m[0]);
	assert.equal(faces.length, 3); // text, titles and italics
	for (const face of faces) for (const name of ['size-adjust', 'ascent-override', 'descent-override', 'line-gap-override']) assert.match(face, new RegExp(`${name}: [\\d.]+%`), name);
});

test('every page in the sitemap has a link preview of its own', () => {
	for (const path of PAGES) {
		if (path === '' || path.startsWith('/blog/')) continue;
		const { url, alt } = pageImage(path);
		assert.match(url, /^\/og\/[a-z0-9-]+\.png$/, path);
		assert.ok(cardByFile(url.slice('/og/'.length)), path);
		assert.ok(alt.length > 20);
	}
	assert.equal(new Set(CARD_FILES).size, Object.keys(PAGE_CARDS).length);
	assert.equal(pageImage('/?q=is%3Apaper').url, '/og/papers.png');
	assert.equal(pageImage('/?q=riemann').url, '/og/search.png');
	assert.equal(pageImage('/').url, '/opengraph-image');
	assert.equal(pageImage('/no-such-page').url, '/opengraph-image');
	assert.equal(cardByFile('nope.png'), undefined);
});

test('a page that says it draws its own picture has one', () => {
	for (const page of ['app/r/[prefix]/[suffix]', 'app/forum/[id]', 'app/authors/[name]', 'app/u/[login]', 'app/missions/[slug]']) {
		assert.ok(existsSync(`${page}/opengraph-image.tsx`), page);
	}
});
