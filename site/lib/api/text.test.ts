import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { showText } from './text.ts';

test('showText preserves linked response titles/excerpts, linked record titles, and problem statements', () => {
	const recordText = showText({
		id: 'openai-math/Demo',
		title: 'Demo Theorem',
		summary: 'Main abstract.',
		discussion: [{
			date: '2026-10-19',
			stance: 'questions',
			author: 'Terence Tao',
			url: 'https://terrytao.wordpress.com/post',
			title: 'Notes on Lemma 2',
			quote: 'The bound in Lemma 2 misses a logarithmic factor.',
		}],
		formalized_by: [{ id: 'palomar/PAL-1', title: 'Lean formalization of Theorem 1' }],
	});
	assert.match(recordText, /Discussion: 2026-10-19 questions Terence Tao https:\/\/terrytao\.wordpress\.com\/post — "Notes on Lemma 2" — The bound in Lemma 2 misses a logarithmic factor\./);
	assert.match(recordText, /Formalized-by: palomar\/PAL-1 — Lean formalization of Theorem 1/);
	assert.match(recordText, /\n\nMain abstract\.\n$/);

	const problemText = showText({
		id: 'iqoqi-oqp/demo',
		title: 'Open Quantum Problem',
		problem: { status: 'open', statement: 'Does every PPT entangled state satisfy the bound?' },
	});
	assert.match(problemText, /Problem: status=open/);
	assert.doesNotMatch(problemText, /Problem:.*statement=/);
	assert.match(problemText, /\n\nDoes every PPT entangled state satisfy the bound\?\n$/);

	const postText = showText({ id: 'forum/1/2', revision: '3', voter: 'alice', body: 'Line 1\nLine 2' });
	assert.equal(postText, 'Id: forum/1/2\nRevision: 3\nVoter: alice\n\nLine 1\nLine 2\n');
});
