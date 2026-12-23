import assert from 'node:assert/strict';
import { test } from 'node:test';
import { abstractParagraph, excerpt, publishedWhen } from '#lib/view.ts';

const long = 'We regard the result as a major advance and give a readable account of its first part. '.repeat(3);

test('excerpt: citation commands become […], and a cut text ends at a whole word outside a formula', () => {
	assert.equal(excerpt('OpenAI~\\cite{A} has announced a proof.'), 'OpenAI […] has announced a proof.');
	assert.equal(excerpt(`${long}We construct a flow t`), `${long}We construct a flow…`);
	assert.equal(excerpt(`${long}It is unbounded as $t\\uparrow…`), `${long}It is unbounded as…`);
	assert.equal(excerpt(`${long}It ends here.`), `${long}It ends here.`);
	assert.equal(excerpt('for the future of intellectual labor'), 'for the future of intellectual labor');
	assert.equal(excerpt('The prize is \\$1m'), 'The prize is \\$1m');
	assert.equal(excerpt(`${long}Runs in worst-case time \\[ L_q[1/2,\\sqrt{12}]…`), `${long}Runs in worst-case time…`);
	assert.equal(excerpt(`${long}Satisfying \\(\\widetilde M = \\widetilde{M'}\\), and \\(\\Phi^4_3…`), `${long}Satisfying \\(\\widetilde M = \\widetilde{M'}\\), and…`);
	assert.equal(excerpt('Erdős Problem #41 ($500 prize) and #1191 ($1,000 prize).'), 'Erdős Problem #41 ($500 prize) and #1191 ($1,000 prize).');
	assert.equal(
		excerpt('A Costas array is a permutation matrix whose displacement vectors are distinct. Order $32$ is unresolved. The…'),
		'A Costas array is a permutation matrix whose displacement vectors are distinct. Order $32$ is unresolved.',
	);
	assert.equal(
		excerpt('The interval $\\{1,\\ldots,N\\}$ is the smallest positive interval admitting the family. For positive…'),
		'The interval $\\{1,\\ldots,N\\}$ is the smallest positive interval admitting the family.',
	);
});

test('abstractParagraph: preserves complete long paragraphs ending in formulas while cleaning truncated ones', () => {
	const endingInFormula = `${long}The final bound is $x + y$`;
	assert.equal(abstractParagraph(endingInFormula), endingInFormula);
	const endingInDisplay = `${long}This holds for every integer $$\\sum_{k=1}^n k = \\frac{n(n+1)}{2}$$`;
	assert.equal(abstractParagraph(endingInDisplay), endingInDisplay);
	assert.equal(abstractParagraph(`${long}It is unbounded as $t\\uparrow…`), `${long}It is unbounded as…`);
	assert.equal(
		abstractParagraph('A Costas array is a permutation matrix whose displacement vectors are distinct. Order $32$ is unresolved. The…'),
		'A Costas array is a permutation matrix whose displacement vectors are distinct. Order $32$ is unresolved.',
	);
});

test('publishedWhen: the time in UTC when the source gives one, else the date', () => {
	assert.equal(publishedWhen({ published: '2026-12-21', published_at: '2026-12-21T00:08:45Z' }), 'Dec 21, 2026, 00:08 UTC');
	assert.equal(publishedWhen({ published: '2026-12-21' }), 'Dec 21, 2026');
	assert.equal(publishedWhen({}), '');
});
