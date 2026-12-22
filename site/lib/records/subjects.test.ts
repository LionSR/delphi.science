import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { subjectPath, subjectTree } from './subjects.ts';

test('subjects nest as on arXiv: division, archive, class', () => {
	const tree = subjectTree([
		{ division: 'math', subject: 'math.NT', n: 5 },
		{ division: 'math', subject: 'math-ph', n: 7 },
		{ division: 'math', subject: '', n: 1 },
		{ division: 'physics', subject: 'quant-ph', n: 9 },
		{ division: 'physics', subject: 'cond-mat', n: 2 },
		{ division: 'physics', subject: 'cond-mat.str-el', n: 3 },
		{ division: 'other', subject: 'other', n: 4 },
	]);
	const outline = (nodes: typeof tree): unknown[] => nodes.map((s) => (s.children.length ? [s.key, s.n, outline(s.children)] : [s.key, s.n]));
	assert.deepEqual(outline(tree), [
		['physics', 14, [['quant-ph', 9], ['cond-mat', 5, [['cond-mat.str-el', 3]]]]],
		['math', 13, [['math-ph', 7], ['math.NT', 5]]],
	]);
	assert.deepEqual(subjectPath(tree, 'COND-MAT.str-el').map((s) => s.key), ['physics', 'cond-mat', 'cond-mat.str-el']);
	assert.deepEqual(subjectPath(tree, 'math.XX'), []);
});
