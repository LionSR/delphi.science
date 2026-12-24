import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { load } from './load.ts';
import { QUERY_HELP, search } from './query.ts';
import {
	canonicalResponseKey,
	feedResponses,
	formatCompactCount,
	formatDuration,
	inferResponseType,
	listResponses,
	normalizeResponseCategory,
	priorityClaims,
	resolveResponseTypeQuery,
	responseQualityScore,
	responseStream,
	targetMatchesCategory,
	youtubeEmbedUrl,
	youtubeStartSeconds,
	youtubeVideoId,
	youtubeWatchUrl,
} from './responses.ts';
import { getTool } from '#lib/api/mcp-tools.ts';
import { migratedDb } from '#lib/testing.ts';
import { hasPriorityClaim, priorityDisputed } from '#lib/view.ts';

test('inferResponseType classifies talks, workshops, blogs, papers, forum threads, and posts', () => {
	assert.equal(inferResponseType({ kind: 'web', url: 'https://www.youtube.com/watch?v=f2EMyFdd5Qs' }), 'talk');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://youtu.be/5kNVdGQa7pI' }), 'talk');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://online.kitp.ucsb.edu/online/physicsai-m26/lu/' }), 'talk');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://scgp.stonybrook.edu/video_portal/video.php?id=7936' }), 'talk');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://online.kitp.ucsb.edu/online/physicsai-m26/' }), 'workshop');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://scgp.stonybrook.edu/archives/49084' }), 'workshop');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://terrytao.wordpress.com/2026/07/03/a-digestion-of-unit-distance-constructions/' }), 'blog');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://web.stanford.edu/~qren18/blog/s4pc/' }), 'blog');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://arxiv.org/abs/2612.32240' }), 'paper');
	assert.equal(inferResponseType({ kind: 'web', url: 'https://mathoverflow.net/questions/519718/example' }), 'forum');
	assert.equal(inferResponseType({ kind: 'x', url: 'https://x.com/example/status/1' }), 'post');
	assert.equal(inferResponseType({ kind: 'web', type: 'workshop', url: 'https://example.org/event' }), 'workshop');
});

test('resolveResponseTypeQuery handles canonical names and aliases', () => {
	assert.equal(resolveResponseTypeQuery('talk'), 'talk');
	assert.equal(resolveResponseTypeQuery('talks'), 'talk');
	assert.equal(resolveResponseTypeQuery('video'), 'talk');
	assert.equal(resolveResponseTypeQuery('lecture'), 'talk');
	assert.equal(resolveResponseTypeQuery('workshop'), 'workshop');
	assert.equal(resolveResponseTypeQuery('conference'), 'workshop');
	assert.equal(resolveResponseTypeQuery('blog'), 'blog');
	assert.equal(resolveResponseTypeQuery('essay'), 'blog');
	assert.equal(resolveResponseTypeQuery('unknown'), null);
});

test('youtubeVideoId and embed/watch URL helpers handle watch, short, live, embed, and timestamps', () => {
	assert.equal(youtubeVideoId('https://www.youtube.com/watch?v=f2EMyFdd5Qs'), 'f2EMyFdd5Qs');
	assert.equal(youtubeVideoId('https://youtu.be/5kNVdGQa7pI?t=1m30s'), '5kNVdGQa7pI');
	assert.equal(youtubeVideoId('https://m.youtube.com/watch?v=YcDPWzjuG7A&list=PLM8ckIxI86jg'), 'YcDPWzjuG7A');
	assert.equal(youtubeVideoId('https://www.youtube.com/live/uMrZxpr8gWE'), 'uMrZxpr8gWE');
	assert.equal(youtubeVideoId('https://www.youtube-nocookie.com/embed/ZYI3rejibNM'), 'ZYI3rejibNM');
	assert.equal(youtubeVideoId('https://online.kitp.ucsb.edu/online/physicsai-m26/lu/'), null);
	assert.equal(youtubeStartSeconds('https://youtu.be/5kNVdGQa7pI?t=1m30s'), 90);
	assert.equal(youtubeStartSeconds('https://www.youtube.com/watch?v=f2EMyFdd5Qs&t=42'), 42);
	assert.equal(youtubeWatchUrl('5kNVdGQa7pI', 90), 'https://www.youtube.com/watch?v=5kNVdGQa7pI&t=90s');
	assert.equal(youtubeEmbedUrl('5kNVdGQa7pI', 90), 'https://www.youtube-nocookie.com/embed/5kNVdGQa7pI?autoplay=1&rel=0&start=90');
});

test('response: search filter and responses/* MCP/CLI paths work end-to-end', async () => {
	assert.ok(QUERY_HELP.length <= 700, `QUERY_HELP length ${QUERY_HELP.length} exceeds 700`);
	const pg = await migratedDb();
	await load(pg, [
		{
			id: 'openai-math/Test-Paper-A',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'Test Paper A',
			url: 'https://github.com/openai/math/tree/main/preprints/Test-Paper-A',
			published: '2026-11-01',
			category: 'research',
			discussion: [
				{
					kind: 'web',
					type: 'talk',
					url: 'https://www.youtube.com/watch?v=f2EMyFdd5Qs',
					title: 'Digestion Talk A',
					author: 'Ashay Burungale',
					site: 'IAS',
					date: '2026-12-11',
					stance: 'confirms',
				},
				{
					kind: 'web',
					type: 'workshop',
					url: 'https://online.kitp.ucsb.edu/online/physicsai-m26/',
					title: 'KITP AI for Physics Workshop',
					author: 'KITP',
					site: 'KITP Online',
					date: '2026-10-19',
					stance: 'reacts',
				},
			],
		},
		{
			id: 'openai-math/Test-Paper-B',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'Test Paper B',
			url: 'https://github.com/openai/math/tree/main/preprints/Test-Paper-B',
			published: '2026-11-02',
			category: 'research',
			discussion: [
				{
					kind: 'web',
					url: 'https://sophie.huiberts.me/blog/2026/hirsch/',
					title: 'Blog Digest B',
					author: 'Sophie Huiberts',
					site: 'sophie.huiberts.me',
					date: '2026-11-27',
					stance: 'reacts',
				},
			],
		},
	]);

	const talks = await search(pg, 'response:talk');
	assert.deepEqual(talks.results.map((r) => r.id), ['openai-math/Test-Paper-A']);

	const workshops = await search(pg, 'response:conference');
	assert.deepEqual(workshops.results.map((r) => r.id), ['openai-math/Test-Paper-A']);

	const blogs = await search(pg, 'is:ai-generated response:blog');
	assert.deepEqual(blogs.results.map((r) => r.id), ['openai-math/Test-Paper-B']);

	const listed = await listResponses(pg, { type: 'talk' });
	assert.equal(listed.counts.talk, 1);
	assert.equal(listed.counts.workshop, 1);
	assert.equal(listed.counts.blog, 1);
	assert.equal(listed.items.length, 1);
	assert.equal(listed.items[0].author, 'Ashay Burungale');

	const talkPath = await getTool(pg, { id: 'responses/talks' }, null, 'mcp') as unknown as { id: string; body: string };
	assert.equal(talkPath.id, 'responses/talks');
	assert.match(talkPath.body, /openai-math\/Test-Paper-A\ttalk\t2026-12-11\tconfirms\tAshay Burungale/);

	const rec = await getTool(pg, { id: 'openai-math/Test-Paper-A' }, null, 'mcp') as unknown as { discussion: { type: string }[] };
	assert.deepEqual(rec.discussion.map((d) => d.type), ['talk', 'workshop']);

	const previews = new Map(await feedResponses(pg, ['openai-math/Test-Paper-A', 'openai-math/Test-Paper-B'], 'workshop'));
	const previewA = previews.get('openai-math/Test-Paper-A')!;
	assert.equal(previewA.total, 2);
	assert.equal(previewA.items[0].type, 'workshop');
	assert.equal(previewA.items[1].youtubeId, 'f2EMyFdd5Qs');

	const stream = await responseStream(pg, { type: 'talk', aiOnly: true });
	assert.equal(stream.total, 1);
	assert.equal(stream.counts.talk, 1);
	assert.equal(stream.counts.workshop, 1);
	assert.equal(stream.items[0].youtubeId, 'f2EMyFdd5Qs');
	assert.equal(stream.items[0].targets[0].id, 'openai-math/Test-Paper-A');
});

test('responseStream preserves URL path case and per-target stances on mixed assessments', async () => {
	const pg = await migratedDb();
	await load(pg, [
		{
			id: 'openai-math/Case-A',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'Case A',
			url: 'https://github.com/openai/math/tree/main/preprints/Case-A',
			published: '2026-12-01',
			category: 'research',
			discussion: [
				{ kind: 'web', type: 'blog', url: 'https://Example.org/Commentary', title: 'Upper', author: 'A', date: '2026-12-10', stance: 'confirms' },
				{ kind: 'web', type: 'blog', url: 'https://shared.example/post', title: 'Shared', author: 'B', date: '2026-12-11', stance: 'confirms' },
			],
		},
		{
			id: 'openai-math/Case-B',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'Case B',
			url: 'https://github.com/openai/math/tree/main/preprints/Case-B',
			published: '2026-12-01',
			category: 'research',
			discussion: [
				{ kind: 'web', type: 'blog', url: 'https://example.org/commentary', title: 'Lower', author: 'A', date: '2026-12-10', stance: 'reacts' },
				{ kind: 'web', type: 'blog', url: 'https://shared.example/post', title: 'Shared', author: 'B', date: '2026-12-11', stance: 'refutes' },
			],
		},
	]);

	const stream = await responseStream(pg, { type: 'blog' });
	// Uppercase /Commentary and lowercase /commentary remain distinct; shared post is grouped once.
	assert.equal(stream.total, 3);
	const shared = stream.items.find((i) => i.url === 'https://shared.example/post')!;
	assert.equal(shared.stance, '');
	assert.deepEqual(shared.targets.map((t) => [t.id, t.stance]), [
		['openai-math/Case-A', 'confirms'],
		['openai-math/Case-B', 'refutes'],
	]);
});

test('response collections, objective quality ranking, and collection MCP paths work end-to-end', async () => {
	assert.equal(canonicalResponseKey('https://youtu.be/f2EMyFdd5Qs?t=30'), 'yt:f2EMyFdd5Qs');
	assert.equal(canonicalResponseKey('https://WWW.Example.org/Path/'), 'https://example.org/Path');
	assert.equal(formatDuration(4414), '1:13:34');
	assert.equal(formatDuration(670), '11:10');
	assert.equal(formatCompactCount(14250), '14.3K');
	assert.equal(formatCompactCount(1250000), '1.3M');

	const pg = await migratedDb();
	await load(pg, [
		{
			id: 'openai-math/Collection-Paper',
			source: 'openai-math',
			origin: 'ai-generated',
			title: 'Collection Paper',
			url: 'https://github.com/openai/math/tree/main/preprints/Collection-Paper',
			published: '2026-12-01',
			category: 'research',
			discussion: [
				{
					kind: 'web',
					type: 'talk',
					url: 'https://www.youtube.com/watch?v=f2EMyFdd5Qs',
					title: 'IAS Deep Dive',
					author: 'Ashay Burungale',
					site: 'IAS',
					date: '2026-12-10',
					stance: 'confirms',
					duration: 4200,
					views: 8500,
					likes: 320,
				},
				{
					kind: 'web',
					type: 'talk',
					url: 'https://www.youtube.com/watch?v=uMrZxpr8gWE',
					title: 'Terence Tao Live Reading',
					author: 'Terence Tao',
					site: 'YouTube',
					date: '2026-12-12',
					stance: 'reacts',
					duration: 2400,
					views: 64000,
					likes: 2800,
				},
				{
					kind: 'x',
					type: 'post',
					url: 'https://x.com/someone/status/123',
					author: 'Someone',
					date: '2026-12-15',
					stance: 'reacts',
				},
			],
		},
	]);

	// Quality ranking puts deep institutional/mathematician talks ahead of bare X posts even when X is newer.
	const byTop = await responseStream(pg, { sort: 'top' });
	assert.equal(byTop.items[0].youtubeId, 'f2EMyFdd5Qs');
	assert.ok(byTop.items[0].qualityScore > byTop.items[2].qualityScore);
	assert.equal(byTop.items[2].type, 'post');
	assert.equal(byTop.collectionCounts.ias, 1);
	assert.equal(byTop.collectionCounts['terence-tao'], 1);
	assert.equal(byTop.stanceCounts.confirms, 1);
	assert.equal(byTop.stanceCounts.reacts, 2);

	const byDeep = await responseStream(pg, { sort: 'deep' });
	assert.equal(byDeep.items[0].youtubeId, 'f2EMyFdd5Qs');

	// A span counts back from today by the response's date.
	const newest = (await responseStream(pg, { sort: 'newest' })).items[0].date;
	const lastDay = await responseStream(pg, { span: '1d', now: new Date(newest.slice(0, 10) + 'T12:00:00Z') });
	assert.ok(lastDay.total > 0 && lastDay.total < byTop.total);
	assert.ok(lastDay.items.every((item) => item.date.slice(0, 10) >= newest.slice(0, 8)));
	assert.equal(lastDay.counts.total, lastDay.total);
	assert.equal((await responseStream(pg, { span: '7d', now: new Date('2000-01-01') })).total, byTop.total);

	const byViewed = await responseStream(pg, { sort: 'viewed' });
	assert.equal(byViewed.items[0].youtubeId, 'uMrZxpr8gWE');

	const taoOnly = await responseStream(pg, { collection: 'terence-tao' });
	assert.equal(taoOnly.total, 1);
	assert.equal(taoOnly.items[0].youtubeId, 'uMrZxpr8gWE');

	assert.ok(responseQualityScore({
		type: 'blog',
		url: 'https://www.nature.com/articles/d41586-026-00001-x',
		stance: 'reacts',
		quote: 'A detailed Nature report examining the formal verification and reception of the proof.',
		collections: [],
		targets: [{ stance: 'reacts', origin: 'ai-generated' }],
	}) > responseQualityScore({
		type: 'post',
		url: 'https://x.com/example/status/1',
		stance: 'reacts',
		quote: '',
		collections: [],
		targets: [{ stance: 'reacts', origin: 'ai-generated' }],
	}));

	// MCP/CLI collection paths.
	const cols = await getTool(pg, { id: 'responses/collections' }, null, 'mcp') as unknown as { id: string; body: string };
	assert.equal(cols.id, 'responses/collections');
	assert.match(cols.body, /responses\/collection\/terence-tao\tperson\t1/);
	assert.match(cols.body, /responses\/collection\/ias\tseries\t1/);

	const iasCol = await getTool(pg, { id: 'responses/collection/ias' }, null, 'mcp') as unknown as { id: string; body: string };
	assert.equal(iasCol.id, 'responses/collection/ias');
	assert.match(iasCol.body, /openai-math\/Collection-Paper\ttalk\t2026-12-10\tconfirms\t1:10:00\tAshay Burungale/);
});

test('priority stance, is:priority-disputed filter, priorityClaims loader, and responses/priority path', async () => {
	const pg = await migratedDb();
	try {
		// Empty state returns cleanly.
		const empty = await priorityClaims(pg);
		assert.equal(empty.total, 0);
		assert.deepEqual(empty.items, []);
		assert.deepEqual(empty.sources, []);

		await load(pg, [
			{
				id: 'openai-math/Priority-Only',
				source: 'openai-math',
				origin: 'ai-generated',
				title: 'Priority Only Paper',
				url: 'https://github.com/openai/math/tree/main/preprints/Priority-Only',
				published: '2026-10-05',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						url: 'https://example.org/earlier-proof',
						title: 'Earlier proof posted in 2024',
						author: 'Jane Researcher',
						site: 'example.org',
						date: '2026-10-12',
						stance: 'priority',
						text: 'This theorem appeared in Section 3 of our 2024 preprint.',
					},
				],
				reception: {
					text: 'An earlier 2024 preprint proved the same bound.',
					written: '2026-10-15',
					links: ['https://example.org/earlier-proof'],
					reviewed_by: 'editor',
				},
			},
			{
				id: 'anthropic-crypto/Priority-And-Disputed',
				source: 'anthropic-crypto',
				origin: 'ai-generated',
				title: 'Priority And Disputed Paper',
				url: 'https://github.com/anthropics/crypto-notes/blob/main/paper.pdf',
				published: '2026-11-01',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						url: 'https://example.org/gap-note',
						title: 'Gap in Lemma 2',
						author: 'Bob Reviewer',
						site: 'example.org',
						date: '2026-11-05',
						stance: 'questions',
						text: 'Lemma 2 omits the boundary case.',
					},
					{
						kind: 'web',
						url: 'https://eprint.iacr.org/2025/999',
						title: 'Prior IACR ePrint',
						author: 'Carol Crypt',
						site: 'IACR ePrint',
						date: '2026-11-10',
						stance: 'priority',
						text: 'The same reduction was published in ePrint 2025/999.',
					},
				],
			},
			{
				id: 'arxiv/2612.00001',
				source: 'arxiv',
				title: 'Plain Confirmed Paper',
				url: 'https://arxiv.org/abs/2612.00001',
				published: '2026-12-01',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						url: 'https://example.org/confirm',
						title: 'Independent check',
						author: 'Dan Checker',
						site: 'example.org',
						date: '2026-12-02',
						stance: 'confirms',
					},
				],
			},
		]);

		// is:priority-disputed and alias is:priority match both priority records, never the confirms-only paper.
		const byFlag = await search(pg, 'is:priority-disputed', { sort: 'newest' });
		assert.deepEqual(byFlag.results.map((r) => r.id), ['anthropic-crypto/Priority-And-Disputed', 'openai-math/Priority-Only']);
		assert.equal(byFlag.results[0].priority_disputed, true);
		assert.equal(byFlag.results[1].priority_disputed, true);
		assert.equal(hasPriorityClaim(byFlag.results[0]), true);

		const byAlias = await search(pg, 'is:priority', { sort: 'newest' });
		assert.deepEqual(byAlias.results.map((r) => r.id), ['anthropic-crypto/Priority-And-Disputed', 'openai-math/Priority-Only']);

		// is:disputed does NOT falsely match the priority-only record.
		const disputed = await search(pg, 'is:disputed');
		assert.deepEqual(disputed.results.map((r) => r.id), ['anthropic-crypto/Priority-And-Disputed']);

		// Confirms-only record omits priority_disputed.
		const plain = await search(pg, 'source:arxiv');
		assert.equal(plain.results[0].priority_disputed, undefined);
		assert.equal(hasPriorityClaim(plain.results[0]), false);
		assert.equal(priorityDisputed([{ stance: 'questions' }]), false);
		assert.equal(priorityDisputed([{ stance: 'priority' }]), true);

		// priorityClaims loader sorts newest claim first and supports source filtering.
		const loaded = await priorityClaims(pg);
		assert.equal(loaded.total, 2);
		assert.deepEqual(loaded.items.map((r) => r.id), ['anthropic-crypto/Priority-And-Disputed', 'openai-math/Priority-Only']);
		assert.equal(loaded.items[1].reception?.text, 'An earlier 2024 preprint proved the same bound.');
		assert.deepEqual(loaded.items[0].claims.map((c) => c.author), ['Carol Crypt']);
		assert.equal(loaded.sources.length, 2);

		const filtered = await priorityClaims(pg, { source: 'openai-math' });
		assert.equal(filtered.total, 1);
		assert.equal(filtered.items[0].id, 'openai-math/Priority-Only');
		assert.equal(filtered.sources.length, 2);

		// responseStream counts priority separately from disputed.
		const stream = await responseStream(pg, { stance: 'priority' });
		assert.equal(stream.total, 2);
		assert.equal(stream.stanceCounts.priority, 2);
		assert.equal(stream.stanceCounts.disputed, 1);

		// MCP/CLI responses/priority path.
		const pathRes = await getTool(pg, { id: 'responses/priority' }, null, 'mcp') as unknown as { id: string; body: string };
		assert.equal(pathRes.id, 'responses/priority');
		assert.match(pathRes.body, /openai-math\/Priority-Only\topenai-math\t2026-10-12\tJane Researcher/);
		assert.match(pathRes.body, /anthropic-crypto\/Priority-And-Disputed\tanthropic-crypto\t2026-11-10\tCarol Crypt/);
	} finally {
		await pg.close();
	}
});

test('response categories: target subject/division, cat filtering, divisionCounts/subjectCounts, and responses/cat/*', async () => {
	assert.equal(normalizeResponseCategory('cs.cr'), 'cs.CR');
	assert.equal(normalizeResponseCategory('MATH.NT'), 'math.NT');
	assert.equal(normalizeResponseCategory('physics'), 'physics');
	assert.equal(normalizeResponseCategory('cond-mat'), 'cond-mat');
	assert.equal(normalizeResponseCategory('q-fin'), 'q-fin');
	assert.equal(normalizeResponseCategory('bogus-cat'), '');

	assert.equal(targetMatchesCategory({ subject: 'quant-ph', division: 'physics' }, 'physics'), true);
	assert.equal(targetMatchesCategory({ subject: 'hep-th', division: 'physics' }, 'hep'), true);
	assert.equal(targetMatchesCategory({ subject: 'cond-mat.str-el', division: 'physics' }, 'cond-mat'), true);
	assert.equal(targetMatchesCategory({ subject: 'cond-mat.str-el', division: 'physics' }, 'cond-mat.str-el'), true);
	assert.equal(targetMatchesCategory({ subject: 'cs.CR', division: 'cs' }, 'cs.CR'), true);
	assert.equal(targetMatchesCategory({ subject: 'cs.CR', division: 'cs' }, 'cs.CC'), false);
	assert.equal(targetMatchesCategory({ subject: 'q-fin.PR', division: 'econ' }, 'q-fin'), true);
	assert.equal(targetMatchesCategory({ subject: 'q-fin.PR', division: 'econ' }, 'econ'), true);
	assert.equal(targetMatchesCategory({ subject: 'econ.EM', division: 'econ' }, 'q-fin'), false);
	assert.equal(targetMatchesCategory({ subject: '', division: '' }, 'other'), true);

	const pg = await migratedDb();
	try {
		await load(pg, [
			{
				id: 'anthropic-crypto-notes/Note-1',
				source: 'anthropic-crypto-notes',
				origin: 'ai-generated',
				title: 'Crypto Note 1',
				url: 'https://github.com/anthropics/crypto/1',
				published: '2026-12-20',
				subject: 'cs.CR',
				division: 'cs',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						type: 'blog',
						url: 'https://symbolic.example/crypto-digest',
						title: 'Crypto Digest',
						author: 'Symbolic Software',
						date: '2026-12-24',
						stance: 'reacts',
					},
				],
			},
			{
				id: 'anthropic-crypto-notes/Note-2',
				source: 'anthropic-crypto-notes',
				origin: 'ai-generated',
				title: 'Crypto Note 2',
				url: 'https://github.com/anthropics/crypto/2',
				published: '2026-12-21',
				subject: 'cs.CR',
				division: 'cs',
				category: 'research',
				discussion: [
					// Same URL targeting two cs.CR papers must count once in subjectCounts['cs.CR'] and divisionCounts.cs.
					{
						kind: 'web',
						type: 'blog',
						url: 'https://symbolic.example/crypto-digest',
						title: 'Crypto Digest',
						author: 'Symbolic Software',
						date: '2026-12-24',
						stance: 'reacts',
					},
				],
			},
			{
				id: 'arxiv/2612.11111',
				source: 'arxiv',
				title: 'Prime Gaps Paper',
				url: 'https://arxiv.org/abs/2612.11111',
				published: '2026-12-18',
				subject: 'math.NT',
				division: 'math',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						type: 'talk',
						url: 'https://www.youtube.com/watch?v=f2EMyFdd5Qs',
						title: 'Number Theory Talk',
						author: 'Lecturer',
						date: '2026-12-24',
						stance: 'confirms',
					},
					{
						kind: 'web',
						type: 'blog',
						url: 'https://survey.example/nt-and-cm',
						title: 'Cross-field Survey',
						author: 'Surveyor',
						date: '2026-12-24',
						stance: 'priority',
					},
				],
			},
			{
				id: 'arxiv/2612.22222',
				source: 'arxiv',
				title: 'Correlated Electrons Note',
				url: 'https://arxiv.org/abs/2612.22222',
				published: '2026-12-19',
				subject: 'cond-mat.str-el',
				division: 'physics',
				category: 'research',
				discussion: [
					// Same URL targeting math.NT + cond-mat.str-el counts in both divisions & subjects.
					{
						kind: 'web',
						type: 'blog',
						url: 'https://survey.example/nt-and-cm',
						title: 'Cross-field Survey',
						author: 'Surveyor',
						date: '2026-12-24',
						stance: 'priority',
					},
				],
			},
			{
				id: 'arxiv/2612.33333',
				source: 'arxiv',
				title: 'Quantum Error Correction',
				url: 'https://arxiv.org/abs/2612.33333',
				published: '2026-12-20',
				subject: 'quant-ph',
				category: 'research',
				discussion: [
					{
						kind: 'web',
						type: 'blog',
						url: 'https://phys.example/qec-post',
						title: 'QEC Review',
						author: 'Physicist',
						date: '2026-12-23',
						stance: 'extends',
					},
				],
			},
		]);

		// Unfiltered counts deduplicate per response entry across multiple targets.
		const all = await responseStream(pg, { sort: 'newest' });
		assert.equal(all.total, 4);
		assert.equal(all.categoryTotal, 4);
		assert.deepEqual(all.divisionCounts, { cs: 1, math: 2, physics: 2 });
		assert.deepEqual(all.subjectCounts, { 'cs.CR': 1, 'math.NT': 2, 'cond-mat.str-el': 1, 'quant-ph': 1 });

		// Targets expose subject and inferred division (even when division column was omitted on load).
		const qec = all.items.find((i) => i.url === 'https://phys.example/qec-post')!;
		assert.equal(qec.targets[0].subject, 'quant-ph');
		assert.equal(qec.targets[0].division, 'physics');

		// Filter by exact arXiv category (case-insensitive).
		const cr = await responseStream(pg, { cat: 'cs.cr' });
		assert.equal(cr.total, 1);
		assert.equal(cr.items[0].url, 'https://symbolic.example/crypto-digest');
		assert.equal(cr.items[0].targets.length, 2);
		assert.ok(cr.items[0].targets.every((t) => t.subject === 'cs.CR' && t.division === 'cs'));
		// divisionCounts & subjectCounts exclude cat itself so the sidebar still shows all available fields.
		assert.equal(cr.categoryTotal, 4);
		assert.deepEqual(cr.divisionCounts, { cs: 1, math: 2, physics: 2 });
		assert.equal(cr.counts.blog, 1);
		assert.equal(cr.counts.talk, 0);

		// Filter by division includes subjects with inferred division.
		const physics = await responseStream(pg, { cat: 'physics' });
		assert.equal(physics.total, 2);
		assert.deepEqual(physics.items.map((i) => i.url).sort(), [
			'https://phys.example/qec-post',
			'https://survey.example/nt-and-cm',
		]);

		// Filter by arXiv group prefix (cond-mat matches cond-mat.str-el, not quant-ph).
		const condMat = await responseStream(pg, { cat: 'cond-mat' });
		assert.equal(condMat.total, 1);
		assert.equal(condMat.items[0].url, 'https://survey.example/nt-and-cm');

		// Other active filters (e.g. type='blog') narrow divisionCounts & subjectCounts.
		const blogsInMath = await responseStream(pg, { type: 'blog', cat: 'math.NT' });
		assert.equal(blogsInMath.total, 1);
		assert.equal(blogsInMath.categoryTotal, 3);
		assert.deepEqual(blogsInMath.divisionCounts, { cs: 1, math: 1, physics: 2 });
		assert.deepEqual(blogsInMath.subjectCounts, { 'cs.CR': 1, 'math.NT': 1, 'cond-mat.str-el': 1, 'quant-ph': 1 });

		// priorityClaims returns subject and division.
		const prio = await priorityClaims(pg);
		assert.equal(prio.total, 2);
		assert.deepEqual(prio.items.map((i) => [i.id, i.subject, i.division]).sort(), [
			['arxiv/2612.11111', 'math.NT', 'math'],
			['arxiv/2612.22222', 'cond-mat.str-el', 'physics'],
		]);

		// listResponses and MCP/CLI responses/cat/* path filter cleanly.
		const listedCr = await listResponses(pg, { cat: 'cs.cr' });
		assert.equal(listedCr.items.length, 2);
		assert.ok(listedCr.items.every((i) => i.subject === 'cs.CR' && i.division === 'cs'));

		const listedPhys = await listResponses(pg, { cat: 'physics' });
		assert.equal(listedPhys.items.length, 2);
		assert.deepEqual(listedPhys.items.map((i) => i.subject).sort(), ['cond-mat.str-el', 'quant-ph']);

		const catPath = await getTool(pg, { id: 'responses/cat/cs.cr' }, null, 'mcp') as unknown as { id: string; body: string; page: string };
		assert.equal(catPath.id, 'responses/cat/cs.CR');
		assert.match(catPath.page, /\/responses\?cat=cs\.CR$/);
		assert.match(catPath.body, /anthropic-crypto-notes\/Note-1\tblog\t2026-12-24\treacts\tSymbolic Software.*\tcs\.CR/);

		await assert.rejects(() => getTool(pg, { id: 'responses/cat/not-a-category' }, null, 'mcp'), /no responses\/cat\/not-a-category/);
	} finally {
		await pg.close();
	}
});
