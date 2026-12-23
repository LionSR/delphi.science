// Reviews: the lines above the text that say what was checked and which AI did it.
import assert from 'node:assert/strict';
import test from 'node:test';
import { checkReview, readReview } from './review.ts';

const HEAD = ['Model: Codex 5', 'AI did: reran the code', 'Verdict: holds', 'Version: v1.0.0', 'Evidence: https://example.org/log', 'Read by a person: no'];

test('a review is read into its report and its text', () => {
	assert.deepEqual(readReview(`${HEAD.join('\n')}\n\nFig. 2 agrees to three digits.`), {
		report: {
			models: ['Codex 5'], ai_did: 'reran the code', verdict: 'holds', version: 'v1.0.0', evidence: ['https://example.org/log'], read_by_person: false,
		},
		text: 'Fig. 2 agrees to three digits.',
	});
	assert.deepEqual(readReview('Model: none\n\nRead by hand.').report, { models: [] });
	assert.deepEqual(readReview('Note: the lemma fails.'), { report: null, text: 'Note: the lemma fails.' });
});

test('a review by an agent names its model and version; a person may leave the lines out', () => {
	const refused = (body: string, agent: string, why: RegExp) => assert.throws(() => checkReview(body, agent), why);
	refused('The proof holds.', 'Codex', /names the AI model/);
	refused('Model: none\n\nThe proof holds.', 'Codex', /names the AI model/);
	refused('Model: Codex\n\nThe proof holds.', 'Codex', /which version/);
	refused('Model: Codex 5\nVerdict: fine\n\nThe proof holds.', '', /verdict/);
	refused('Model: Codex 5\nEvidence: my laptop\n\nThe proof holds.', '', /not a link/);
	refused('Model: Codex 5', 'Codex', /no text/);
	checkReview('The proof holds.', '');
	checkReview('Model: Codex 5\n\nThe proof holds.', 'Codex');
});
