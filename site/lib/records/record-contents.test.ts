import { strict as assert } from 'node:assert';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { recordContents } from '#app/record-contents.ts';

const none = { reproductions: 0, talks: 0, responses: 0, citedBy: 0, references: 0, posts: 0, mentions: 0 };
const labels = (counts: Partial<typeof none>) => recordContents({ ...none, ...counts }).map((e) => `${e.label} ${e.n}`);

test('a paper that nobody has written about still leads to the place to write and to the message for an agent', () => {
	assert.deepEqual(labels({}), ['Write a comment or review 0', 'Review it with your agent 0']);
	assert.deepEqual(labels({ responses: 32, citedBy: 126, references: 45 }), ['Responses 32', 'Cited by 126', 'References 45', 'Write a comment or review 0', 'Review it with your agent 0']);
});

test('with posts the entry has the name of the section and their number, and empty parts stay out', () => {
	assert.deepEqual(labels({ reproductions: 1, posts: 3, mentions: 2 }), ['Verification 1', 'Comments and reviews 3', 'Review it with your agent 0', 'Mentioned in notes 2']);
	assert.equal(recordContents({ ...none, posts: 3 })[0].href, '#comments');
});

test('every entry leads to a part of the page, and none of those parts is folded away', () => {
	const app = new URL('../../app/', import.meta.url);
	const source = readdirSync(app).filter((f) => /^record-.*\.tsx$/.test(f)).map((f) => readFileSync(new URL(f, app), 'utf8')).join('\n');
	const all = recordContents({ reproductions: 1, talks: 1, responses: 1, citedBy: 1, references: 1, posts: 1, mentions: 1 });
	for (const { href } of all) assert.match(source, new RegExp(`<(section|h3) id="${href.slice(1)}"`), href);
});
