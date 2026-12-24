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
		summary: 'Does every PPT entangled state…',
		problem: { status: 'open', statement: 'Does every PPT entangled state satisfy the full unabridged bound for all local dimensions d?' },
	});
	assert.match(problemText, /Problem: status=open/);
	assert.doesNotMatch(problemText, /Problem:.*statement=/);
	assert.doesNotMatch(problemText, /^Summary:/m);
	assert.match(problemText, /\n\nDoes every PPT entangled state satisfy the full unabridged bound for all local dimensions d\?\n$/);

	const distinctSummaryProblem = showText({
		id: 'tnlean/demo',
		title: 'PEPS Gap Problem',
		summary: 'Short editorial overview.',
		problem: { status: 'open', statement: 'Full technical statement of the spectral gap conjecture.' },
	});
	assert.match(distinctSummaryProblem, /^Summary: Short editorial overview\.$/m);
	assert.match(distinctSummaryProblem, /\n\nFull technical statement of the spectral gap conjecture\.\n$/);

	const postText = showText({ id: 'forum/1/2', revision: '3', voter: 'alice', body: 'Line 1\nLine 2' });
	assert.equal(postText, 'Id: forum/1/2\nRevision: 3\nVoter: alice\n\nLine 1\nLine 2\n');

	const masterText = showText({
		id: 'app/APP-261217-0000',
		title: 'Bridging Gaps',
		summary: 'Abstract.',
		work: {
			master_entry: 'app/APP-261217-0000',
			title: 'Bridging Gaps',
			is_master: true,
			relation: 'primary',
			members: [
				{ id: 'app/APP-261217-0000', title: 'Bridging Gaps', source: 'app', relation: 'primary', url: 'https://agenticpapers.app/papers/APP-261217-0000/', published: '2026-12-17', category: 'research' },
				{ id: 'arxiv/2611.11049', title: 'Bridging Gaps', source: 'arxiv', relation: 'version', url: 'https://arxiv.org/abs/2611.11049', published: '2026-11-08', category: 'research' },
				{ id: 'web/kitp__gaps-talk', title: 'KITP Talk on Gaps', source: 'web', relation: 'talk', url: 'https://online.kitp.ucsb.edu/talk', published: '2026-12-20', category: 'talk' },
			],
		},
	});
	assert.doesNotMatch(masterText, /^Master-entry:/m);
	assert.match(masterText, /^Also-as: arxiv\/2611\.11049 \[version\] — Bridging Gaps https:\/\/arxiv\.org\/abs\/2611\.11049$/m);
	assert.match(masterText, /^Talk: web\/kitp__gaps-talk \(2026-12-20\) — KITP Talk on Gaps https:\/\/online\.kitp\.ucsb\.edu\/talk$/m);

	const secondaryText = showText({
		id: 'arxiv/2611.11049',
		title: 'Bridging Gaps',
		summary: 'Abstract.',
		work: {
			master_entry: 'app/APP-261217-0000',
			title: 'Bridging Gaps',
			is_master: false,
			relation: 'version',
			members: [
				{ id: 'app/APP-261217-0000', title: 'Bridging Gaps', source: 'app', relation: 'primary', url: 'https://agenticpapers.app/papers/APP-261217-0000/', published: '2026-12-17', category: 'research' },
				{ id: 'arxiv/2611.11049', title: 'Bridging Gaps', source: 'arxiv', relation: 'version', url: 'https://arxiv.org/abs/2611.11049', published: '2026-11-08', category: 'research' },
			],
		},
	});
	assert.match(secondaryText, /^Master-entry: app\/APP-261217-0000 — Bridging Gaps \(version\)$/m);
	assert.match(secondaryText, /^Also-as: app\/APP-261217-0000 \[primary\]/m);
});
