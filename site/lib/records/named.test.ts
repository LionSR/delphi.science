import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { idQuery, pathOf } from './named.ts';

test('an id or a link in another spelling is read as its path', () => {
	for (const [path, names] of Object.entries({
		'arxiv/2610.20058': ['2610.20058', 'arXiv:2610.20058v2', 'arXiv: 2610.20058', 'arxiv/2610.20058v1', 'https://arxiv.org/abs/2610.20058', 'https:/arxiv.org/abs/2610.20058', 'https://arxiv.org/pdf/2610.20058v2.pdf',
			'10.48550/arXiv.2610.20058', 'https://doi.org/10.48550/arXiv.2610.20058', 'https://delphi.science/r/arxiv/2610.20058?tab=x#y', 'www.delphi.science/r/arxiv/2610.20058.txt', 'https://delphi.science/api/v1/records/arxiv/2610.20058', 'r/arxiv/2610.20058'],
		'arxiv/hep-th/9711200': ['hep-th/9711200', 'https://arxiv.org/abs/hep-th/9711200v3', 'https://delphi.science/r/arxiv/hep-th%2F9711200'],
		'arxiv/math/0309136': ['math.GT/0309136', 'arXiv:math/0309136'],
		'arxiv/2610.20058/citations': ['arXiv:2610.20058/citations'],
		'iacr/2026__100': ['https://eprint.iacr.org/2026/100', 'iacr:2026/100'],
		'zenodo/25228193': ['10.5281/zenodo.25228193', 'https://zenodo.org/records/25228193'],
		'github/LionSR__gaussianx': ['https://github.com/LionSR/gaussianx', 'github/LionSR/gaussianx'],
		'forum/12': ['https://delphi.science/forum/12'],
	})) {
		for (const name of names) assert.equal(pathOf(name), path, name);
		assert.equal(pathOf(path), null, `${path} is a path already`);
	}
});

test('anything else is left as it is', () => {
	for (const text of ['', 'me', 'forum', 'arxiv', 'zenodo/1234567', 'forum/1234567', 'arxiv/2610.20058/481', 'github/LionSR__gaussianx/481', 'ws/team/12', 'missions/LionSR/gaussianx', 'LionSR/gaussianx', 'https://github.com/openai/math/tree/main/preprints/x', 'https://example.org/x', '10.1103/PhysRevLett.1.1', 'spin glass', 'cat:math']) assert.equal(pathOf(text), null, text);
});

test('a search for an id or a link alone asks for that record', () => {
	assert.equal(idQuery(' arXiv:2610.20058 '), 'id:"arxiv/2610.20058"');
	assert.equal(idQuery('zenodo/1234567'), 'id:"zenodo/1234567"');
	for (const q of ['', 'spin glass', 'and/or', 'cat:math', 'arXiv:2610.20058 primes', '"arxiv/2610.20058"', 'https://delphi.science/forum/12', 'https://example.org/x']) assert.equal(idQuery(q), null, q);
});
