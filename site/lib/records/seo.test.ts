import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { recordJsonLd, recordMetadata } from './seo.ts';
import { SITE } from '#lib/view.ts';

const paper = {
	id: 'app/Human-AI', source: 'app', title: 'Human–AI research', url: 'https://example.org/paper',
	summary: 'A paper written through human–AI collaboration.', authors: ['Ada Example', 'Research Lab'],
	published: '2026-12-20', origin: 'ai-generated', authorship: 'mixed', agent_ready: true,
	tags: ['agents'], doi: '10.1234/example', comments: 2, reviews: 1,
};

test('paper metadata links canonical HTML, JSON, text, Atom, and citation formats', () => {
	const metadata = recordMetadata(paper, paper.id);
	assert.equal(metadata.alternates?.canonical, '/r/app/Human-AI');
	assert.equal(metadata.alternates?.types?.['text/plain'], '/r/app/Human-AI.txt');
	assert.equal(metadata.alternates?.types?.['application/json'], '/api/v1/records/app/Human-AI');
	assert.equal(metadata.other?.citation_doi, '10.1234/example');
	assert.match(JSON.stringify(metadata.openGraph), /"type":"article"/);
});

test('paper structured data preserves AI provenance and organization authors', () => {
	const data = recordJsonLd(paper, paper.id, [
		{ key: 'ada', name: 'Ada Example', kind: 'person', record_id: paper.id, position: 1 },
		{ key: 'lab', name: 'Research Lab', kind: 'organization', record_id: paper.id, position: 2 },
	]);
	assert.equal(data['@type'], 'ScholarlyArticle');
	assert.equal(data.url, `${SITE}/r/app/Human-AI`);
	assert.equal(data.commentCount, 3);
	assert.deepEqual(data.author.map((author) => author['@type']), ['Person', 'Organization']);
	assert.ok(data.keywords.includes('AI-generated research'));
	assert.ok(data.additionalProperty);
	assert.ok(data.additionalProperty.some((property) => property.value === 'mixed'));
});

test('research software uses SoftwareSourceCode structured data', () => {
	const data = recordJsonLd({ ...paper, source: 'github', category: 'library', repo: 'https://github.com/example/project' }, 'github/example__project');
	assert.equal(data['@type'], 'SoftwareSourceCode');
	assert.ok('codeRepository' in data);
	assert.equal(data.codeRepository, 'https://github.com/example/project');
	assert.equal('abstract' in data, false);
});
