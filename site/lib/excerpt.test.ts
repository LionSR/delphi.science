import assert from 'node:assert/strict';
import { test } from 'node:test';
import { excerpt, publishedWhen } from '#lib/view.ts';

const long = 'We regard the result as a major advance and give a readable account of its first part. '.repeat(3);

test('excerpt: citation commands become […], and a cut text ends at a whole word outside a formula', () => {
	assert.equal(excerpt('OpenAI~\\cite{A} has announced a proof.'), 'OpenAI […] has announced a proof.');
	assert.equal(excerpt(`${long}We construct a flow t`), `${long}We construct a flow…`);
	assert.equal(excerpt(`${long}It is unbounded as $t\\uparrow…`), `${long}It is unbounded as…`);
	assert.equal(excerpt(`${long}It ends here.`), `${long}It ends here.`);
	assert.equal(excerpt('for the future of intellectual labor'), 'for the future of intellectual labor');
	assert.equal(excerpt('The prize is \\$1m'), 'The prize is \\$1m');
});

test('publishedWhen: the time in UTC when the source gives one, else the date', () => {
	assert.equal(publishedWhen({ published: '2026-12-21', published_at: '2026-12-21T00:08:45Z' }), 'Dec 21, 2026, 00:08 UTC');
	assert.equal(publishedWhen({ published: '2026-12-21' }), 'Dec 21, 2026');
	assert.equal(publishedWhen({}), '');
});
