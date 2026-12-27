import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import {
	authorProfileJsonLd, breadcrumbJsonLd, filterCard, forumTopicJsonLd, forumTopicMetadata,
	homeMetadata, missionsJsonLd, organizationProfileJsonLd, recordJsonLd, recordMetadata, reproductionsJsonLd, userProfileJsonLd,
} from './seo.ts';
import { CURATED_IS_FILTERS } from './sitemap.ts';
import { SITE } from '#lib/view.ts';

const paper = {
	id: 'app/Human-AI', source: 'app', title: 'Human–AI research', url: 'https://example.org/paper',
	summary: 'A paper written through human–AI collaboration.', authors: ['Ada Example', 'Research Lab'],
	published: '2026-12-20', origin: 'ai-generated', authorship: 'mixed', agent_ready: true,
	tags: ['agents'], doi: '10.1234/example', comments: 2, reviews: 1,
};

test('paper metadata links canonical HTML, JSON, text, Atom, Highwire, and Dublin Core formats', () => {
	const metadata = recordMetadata(paper, paper.id);
	assert.equal(metadata.alternates?.canonical, '/r/app/Human-AI');
	assert.equal(metadata.alternates?.types?.['text/plain'], '/r/app/Human-AI.txt');
	assert.equal(metadata.alternates?.types?.['application/json'], '/api/v1/records/app/Human-AI');
	assert.equal(metadata.other?.citation_doi, '10.1234/example');
	assert.equal(metadata.other?.citation_public_url, `${SITE}/r/app/Human-AI`);
	assert.equal(metadata.other?.['DC.title'], 'Human–AI research');
	assert.match(JSON.stringify(metadata.openGraph), /"type":"article"/);
	assert.match(JSON.stringify(metadata.twitter), /"card":"summary_large_image"/);

	const arxivMeta = recordMetadata({ ...paper, id: 'arxiv/2610.20058', source: 'arxiv', withdrawn: true }, 'arxiv/2610.20058');
	assert.equal(arxivMeta.other?.citation_arxiv_id, '2610.20058');
	assert.match(String(arxivMeta.description), /^\[Withdrawn\] /);

	const secondaryMeta = recordMetadata(
		{ ...paper, id: 'arxiv/2611.11049', source: 'arxiv' },
		'arxiv/2611.11049',
		{ canonicalId: 'app/APP-261217-0000' },
	);
	assert.equal(secondaryMeta.alternates?.canonical, '/r/app/APP-261217-0000');
	assert.equal(secondaryMeta.alternates?.types?.['text/plain'], '/r/arxiv/2611.11049.txt');
	assert.equal(secondaryMeta.openGraph?.url, '/r/arxiv/2611.11049');

	const softwareMeta = recordMetadata({ ...paper, source: 'github', category: 'library' }, 'github/example__project');
	assert.equal(softwareMeta.other?.citation_title, undefined);
	assert.equal(softwareMeta.other?.['DC.title'], 'Human–AI research');

	// Titles with GitHub $`…`$ math or inline code are cleaned and bypass Next.js title.template's $` replacement pitfall.
	const mathMeta = recordMetadata(
		{ ...paper, title: 'The Quasi-Riemann Hypothesis: $`\\Re s\\gt 7/8`$' },
		'openai-math/The-Quasi-Riemann-Hypothesis',
	);
	assert.deepEqual(mathMeta.title, 'The Quasi-Riemann Hypothesis: Re s > 7/8');
	assert.equal(mathMeta.other?.['DC.title'], 'The Quasi-Riemann Hypothesis: $\\Re s\\gt 7/8$');

	const codeTitleMeta = recordMetadata(
		{ ...paper, title: "Furstenberg's `times p, times q` conjectures" },
		'formal-conjectures/Arxiv__2303.01089__FurstenbergTimesPTimesQ',
	);
	assert.equal(codeTitleMeta.title, "Furstenberg's times p, times q conjectures");
});

test('paper structured data preserves AI provenance, organization links, responses, and forum linkage', () => {
	const data = recordJsonLd(
		{
			...paper,
			disputed: true,
			score: 5,
			discussion: [{ kind: 'web', author: 'Terence Tao', date: '2026-12-21', stance: 'questions', url: 'https://terrytao.wordpress.com/post', text: 'Step 3 has a gap.' }],
		},
		paper.id,
		[
			{ key: 'ada', name: 'Ada Example', kind: 'person', record_id: paper.id, position: 1 },
			{ key: 'lab', name: 'Research Lab', kind: 'organization', record_id: paper.id, position: 2 },
		],
		{
			asked: [{ id: 12, title: 'Clarifying Lemma 2', open: true }],
			cites: [{ cited_id: 'arxiv/2501.00001', title: 'Foundational Paper' }],
			reproductions: [{ outcome: 'discrepancy', verified: true, coverage: 'Table 2', discrepancy: 'Sign flip in Eq. 4', artifact_url: 'https://example.org/pr/1', updated_at: '2026-12-21T00:00:00Z' }],
			externalCitations: { count: 42, source: 'openalex', id: 'W1', url: 'https://openalex.org/W1', synced_at: '2026-12-21T00:00:00Z' },
		},
	);
	assert.equal(data['@type'], 'ScholarlyArticle');
	assert.equal(data.url, `${SITE}/r/app/Human-AI`);
	assert.equal(data.commentCount, 3);
	assert.equal(data.creativeWorkStatus, 'Debated');
	assert.equal(data.discussionUrl, `${SITE}/forum/12`);
	assert.deepEqual(data.author.map((author) => author['@type']), ['Person', 'Organization']);
	assert.equal('url' in data.author[0], false);
	assert.equal((data.author[1] as { url?: string }).url, `${SITE}/authors/lab`);
	assert.ok(data.keywords.includes('AI-generated research'));
	assert.ok(data.additionalProperty);
	assert.ok(data.additionalProperty.some((property) => property.value === 'mixed'));
	assert.ok(data.additionalProperty.some((property) => property.name === 'Reported numerical discrepancies' && property.value === 1));
	assert.ok(data.additionalProperty.some((property) => property.name === 'External scholarly citations (OpenAlex)' && property.value === 42));
	assert.ok(Array.isArray(data.comment) && data.comment.length === 2);
	assert.ok(Array.isArray(data.citation) && data.citation.length === 1);
	assert.equal((data.citation[0] as { url: string }).url, `${SITE}/r/arxiv/2501.00001`);
	assert.equal((data.publisher as { name: string }).name, 'agenticpapers.app');

	const formalLd = recordJsonLd(paper, paper.id, [], {
		reproductions: [{
			outcome: 'discrepancy', verified: true, coverage: '1/1 goals disproved in Lean 4',
			discrepancy: 'Disproved in Lean 4: Lemma 2', artifact_url: 'https://prove2.me/missions/m-1',
			updated_at: '2026-12-21T00:00:00Z',
			metrics: { kind: 'formal', platform: 'prove2me', platform_label: 'Prove2me', mission_status: 'Disproved' },
		}],
	});
	assert.ok(formalLd.additionalProperty?.some((p) => p.name === 'Formal Lean disproofs' && p.value === 1));
	assert.match(String((formalLd.comment as { name?: string }[])?.[0]?.name), /Formal verification \(Prove2me\): disproved \(Lean-checked\)/);
});

test('research software uses SoftwareSourceCode structured data', () => {
	const data = recordJsonLd({ ...paper, source: 'github', category: 'library', repo: 'https://github.com/example/project' }, 'github/example__project');
	assert.equal(data['@type'], 'SoftwareSourceCode');
	assert.ok('codeRepository' in data);
	assert.equal(data.codeRepository, 'https://github.com/example/project');
	assert.equal('abstract' in data, false);
});

test('datasets use Dataset structured data', () => {
	const data = recordJsonLd({ ...paper, source: 'zenodo', category: 'dataset', url: 'https://zenodo.org/records/12345' }, 'zenodo/12345');
	assert.equal(data['@type'], 'Dataset');
	assert.ok('abstract' in data);
	assert.equal('codeRepository' in data, false);
});

test('homepage metadata deduplicates feed=global and non-default sorts while indexing curated filters', () => {
	const root = homeMetadata({});
	assert.equal(root.alternates?.canonical, '/');
	assert.deepEqual(root.robots, { index: true, follow: true });
	// Google Search Console reads this tag on the homepage, and drops the site when it is gone.
	assert.equal(root.verification?.google, '4lSVem8uvjv6YXu4vnTNAosaCAKgll31-C9nk-OikOU');

	// feed=global and default sort=cited normalize back to /.
	const feedGlobal = homeMetadata({ feed: 'global', sort: 'cited', page: '1' });
	assert.equal(feedGlobal.alternates?.canonical, '/');
	assert.deepEqual(feedGlobal.robots, { index: true, follow: true });

	// Explicit default homepage query canonicalizes to / without duplicating it in the index.
	const explicitDefault = homeMetadata({ q: 'is:paper', sort: 'cited', span: '30d' });
	assert.equal(explicitDefault.alternates?.canonical, '/');
	assert.deepEqual(explicitDefault.robots, { index: false, follow: true });

	// The list of papers in the navigation, which is a page of its own.
	const papers = homeMetadata({ q: 'is:paper' });
	assert.equal(papers.title, 'Research papers');
	assert.equal(papers.alternates?.canonical, '/?q=is%3Apaper');
	assert.deepEqual(papers.robots, { index: true, follow: true });
	assert.deepEqual((papers.openGraph?.images as { url: string }[]).map((image) => image.url), ['/og/papers.png']);

	// Non-default sort and page > 1 stay crawlable (follow) without duplicating / in the index.
	assert.deepEqual(homeMetadata({ sort: 'newest' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ page: '2' }).robots, { index: false, follow: true });

	// Curated single-filter views get descriptive titles and are indexable on page 1.
	const srcView = homeMetadata({ q: 'source:openai-math' });
	assert.match(String(srcView.title), /OpenAI Math/);
	assert.equal(srcView.alternates?.canonical, '/?q=source%3Aopenai-math');
	assert.deepEqual(srcView.robots, { index: true, follow: true });

	const catView = homeMetadata({ q: 'cat:quant-ph' });
	assert.match(String(catView.title), /Quantum Physics/);
	assert.deepEqual(catView.robots, { index: true, follow: true });

	const useView = homeMetadata({ q: 'use:reasoning' });
	assert.match(String(useView.title), /calculation, derivation & proof/i);
	assert.equal(useView.alternates?.canonical, '/?q=use%3Areasoning');
	assert.deepEqual(useView.robots, { index: true, follow: true });

	const collView = homeMetadata({ q: 'collection:millennium' });
	assert.match(String(collView.title), /Millennium Prize Problems/);
	assert.deepEqual(collView.robots, { index: true, follow: true });

	const partialView = homeMetadata({ q: 'is:partial' });
	assert.match(String(partialView.title), /Partially solved research problems/);
	assert.deepEqual(partialView.robots, { index: true, follow: true });

	const checkerView = homeMetadata({ q: 'is:checker' });
	assert.match(String(checkerView.title), /automated checkers/i);
	assert.deepEqual(checkerView.robots, { index: true, follow: true });

	assert.deepEqual(homeMetadata({ q: 'use:unknown' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ q: 'collection:unknown' }).robots, { index: false, follow: true });

	// Arbitrary free-text search queries stay noindex, follow.
	assert.deepEqual(homeMetadata({ q: 'spin glass random' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ q: 'source:openai-math', sort: 'newest' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ sort: 'stars', span: '7d' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ span: '30d' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ q: 'cat:math', span: '7d' }).robots, { index: false, follow: true });
	assert.deepEqual(homeMetadata({ feed: 'mine' }).robots, { index: false, follow: false });
});

test('QAPage, ProfilePage, Missions, User profile, and BreadcrumbList structured data are valid', () => {
	const topic = {
		id: 7, title: 'Does Lemma 4 hold for n = 2?', voter: 'alice', agent: '', at: '2026-12-01T00:00:00Z', last_at: '2026-12-02T00:00:00Z',
		score: 4, accepted_id: 20, space: 'forum', section: 'results' as const,
		question: { id: 10, parent: null, voter: 'alice', agent: '', body: 'See **arxiv/2610.20058** for details.', revision: '1', review: false, at: '2026-12-01T00:00:00Z', score: 4, mentions: [] },
		answers: [
			{ id: 20, parent: null, voter: 'bob', agent: 'Claude Code', body: 'Yes, by induction.', revision: '1', review: false, at: '2026-12-02T00:00:00Z', score: 6, mentions: [], accepted: true },
			{ id: 21, parent: null, voter: 'carol', agent: '', body: 'Also follows from Theorem 1.', revision: '1', review: false, at: '2026-12-02T01:00:00Z', score: 2, mentions: [], accepted: false },
		],
	};
	const names = new Map([['alice', { name: 'Alice Smith', affiliation: '' }], ['bob', { name: 'Bob Jones', affiliation: '' }]]);
	const qaMeta = forumTopicMetadata(topic);
	assert.equal(qaMeta.alternates?.canonical, '/forum/7');
	assert.match(String(qaMeta.description), /arxiv\/2610\.20058/);

	const qaLd = forumTopicJsonLd(topic, names);
	assert.equal(qaLd['@type'], 'QAPage');
	const q = qaLd.mainEntity as Record<string, unknown>;
	assert.equal(q['@type'], 'Question');
	assert.equal(q.answerCount, 2);
	assert.equal((q.acceptedAnswer as Record<string, unknown>)['@type'], 'Answer');
	assert.equal((q.suggestedAnswer as unknown[]).length, 1);

	const authorLd = authorProfileJsonLd({
		key: 'ada-lovelace', name: 'Ada Lovelace', workCount: 3, citations: 12,
		coauthors: [{ key: 'charles-babbage', name: 'Charles Babbage', works: 2 }],
	});
	assert.equal(authorLd['@type'], 'ProfilePage');
	assert.equal((authorLd.mainEntity as Record<string, unknown>)['@type'], 'Person');

	const orgLd = organizationProfileJsonLd({
		key: 'claude', name: 'Claude', kind: 'software-agent', workCount: 5, citations: 9,
	});
	assert.equal((orgLd.mainEntity as Record<string, unknown>)['@type'], 'SoftwareApplication');

	const userLd = userProfileJsonLd('octocat', { name: 'Octo Cat', affiliation: 'MIT', bio: 'Math researcher.', url: 'https://octo.example', arxiv_id: '0000-0002-1825-0097' });
	assert.equal(userLd['@type'], 'ProfilePage');
	assert.ok(((userLd.mainEntity as { sameAs: string[] }).sameAs).some((u) => u.includes('orcid.org/0000-0002-1825-0097')));

	assert.equal(missionsJsonLd({ missions: [] })['@type'], 'CollectionPage');
	const reproductionsLd = reproductionsJsonLd({ reproductions: [], counts: { reproductions: 2, discrepancies: 1 } });
	assert.equal((reproductionsLd.hasPart as Record<string, unknown>)['@type'], 'Dataset');

	const crumbs = breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Forum', path: '/forum' }]);
	assert.equal(crumbs['@type'], 'BreadcrumbList');
	assert.equal((crumbs.itemListElement as unknown[]).length, 2);
});

test('a list made by one known filter has a link preview in its own words, and a free search does not', () => {
	const image = (q: string) => (homeMetadata({ q }).openGraph?.images as { url: string }[])[0].url;
	assert.equal(image('cat:math.NT'), '/og/list/cat%3Amath.NT');
	assert.equal(image('is:formalized'), '/og/list/is%3Aformalized');
	assert.equal(image('riemann'), '/og/search.png');
	assert.deepEqual(filterCard('source:openai-math'), { q: 'source:openai-math', title: 'OpenAI Math', line: 'Papers, formal proofs, and linked technical responses from OpenAI Math.' });
	assert.equal(filterCard('any words at all'), null);
	for (const flag of CURATED_IS_FILTERS) {
		const card = filterCard(`is:${flag}`);
		assert.ok(card && !card.line.includes('Delphi.science'), flag);
	}
});
