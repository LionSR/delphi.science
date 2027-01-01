// Citations tables, triggers, is:cited filter, and sort=cited ranking on PGlite.
import { strict as assert } from 'node:assert';
import { before, describe, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { get, getWithCitations, QUERY_HELP, search } from './query.ts';
import { pathText } from '#lib/api/text.ts';
import { comment } from '#lib/posts/comments.ts';
import { citationNetwork } from './activity.ts';
import { recordAuthorLinks } from './authors.ts';
import { rebuildAuthorDirectory, refreshAuthorDirectory } from './author-refresh.ts';
import { getRecordPage, emptyCitationHistory } from './detail.ts';
import {
	citationsOf,
	citationsWithHistory,
	externalCitingLabel,
	externalCitingUrl,
	libraryReproductionsOf,
	recordCitationFields,
	shortAuthors,
	visibleCitationContext,
} from './citations.ts';
import { evidenceFetchTargets, isDivergedFork, isEvidenceAnchoredToCiting, proposeCitation, verifyEvidence, type EvidenceFetcher } from './proposals.ts';
import { parseCitationCff } from './resolve.ts';
import { type Moderator } from '#lib/moderation/moderate.ts';
import { load, type Item } from './load.ts';
import { migratedDb } from '#lib/testing.ts';

const yes: Moderator = async () => ({ decision: 'ACCEPT', reason: 'Test fixture only.', verification_needed: false });

const FIXTURE: Item[] = [
	{ id: 'hexagon/2612.03822', source: 'hexagon', title: 'Absolute arithmetic geometry and the Frobenius flow', authors: ['A.-A. Le Blanc'], url: 'https://hexagonmath.org/abs/2612.03822', published: '2026-12-10', category: 'research' },
	{ id: 'hexagon/2612.04969', source: 'hexagon', title: 'Integral p-adic Hodge follow-up', authors: ['B. Researcher'], url: 'https://hexagonmath.org/abs/2612.04969', published: '2026-12-18', category: 'research' },
	{ id: 'palomar/PALOMAR-2026-12-20-000113', source: 'palomar', title: 'Formalization of Frobenius flow', authors: ['J. Formalizer'], url: 'https://data.palomar-registry.org/entries/PALOMAR-2026-12-20-000113', published: '2026-12-20', category: 'research', formalized: true, verified: true },
	{ id: 'openai-math/Example-Result', source: 'openai-math', title: 'Example OpenAI math result', authors: ['OpenAI'], url: 'https://github.com/openai/math/tree/main/preprints/Example-Result', published: '2026-10-05', category: 'research', origin: 'ai-generated' },
	{ id: 'openai-math/Followup-Result', source: 'openai-math', title: 'Follow-up OpenAI math result', authors: ['OpenAI'], url: 'https://github.com/openai/math/tree/main/preprints/Followup-Result', published: '2026-10-12', category: 'research', origin: 'ai-generated' },
	{ id: 'github/LionSR__TNLean', source: 'github', title: 'TNLean: Tensor-Network Theory in Lean 4', authors: ['Sirui Lu'], url: 'https://github.com/LionSR/TNLean', repo: 'https://github.com/LionSR/TNLean', published: '2026-02-07', category: 'library', formalized: true, stars: 52 },
];

describe('citations schema and sorting', () => {
	let db: PGlite;
	before(async () => {
		db = await migratedDb();
		assert.equal(await load(db, FIXTURE), FIXTURE.length);
	});

	test('triggers maintain independent vs total counts, sort=cited, and is:cited', async () => {
		// Store raw extracted references (one resolved, one pending/unresolved).
		await db.query(
			`INSERT INTO open_index.record_references
			   (citing_id, ref_index, raw_text, parsed, target_id, resolved_id, relation, extractor, match_method)
			 VALUES
			   ('hexagon/2612.04969', 0, 'Le Blanc (2026) hexagon:2612.03822v1', '{"mathlakeId":"2612.03822v1"}', 'hexagon/2612.03822', 'hexagon/2612.03822', 'cites', 'hexagon_api', 'id'),
			   ('hexagon/2612.04969', 1, 'Stacks Project', '{"url":"https://stacks.math.columbia.edu/tag/08P5"}', NULL, NULL, 'cites', 'hexagon_api', NULL)`,
		);

		// Two independent citations + one external citation for hexagon/2612.03822.
		// One same-group citation for openai-math/Example-Result (must not inflate citations_count).
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, cited_at)
			 VALUES
			   ('hexagon/2612.04969', 'hexagon/2612.04969', 'hexagon', 'hexagon/2612.03822', 'cites', false, 'hexagon_api', '2026-12-18'),
			   ('palomar/PALOMAR-2026-12-20-000113', 'palomar/PALOMAR-2026-12-20-000113', 'palomar', 'hexagon/2612.03822', 'formalizes', false, 'palomar_api', '2026-12-20'),
			   ('palomar/PALOMAR-2026-12-20-000113', 'palomar/PALOMAR-2026-12-20-000113', 'palomar', 'hexagon/2612.03822', 'cites', false, 'palomar_api', '2026-12-20'),
			   ('arxiv/2612.99999', NULL, 'arxiv', 'hexagon/2612.03822', 'cites', false, 'arxiv_html', '2026-12-19'),
			   ('openai-math/Followup-Result', 'openai-math/Followup-Result', 'openai-math', 'openai-math/Example-Result', 'cites', true, 'bibtex', '2026-10-12'),
			   ('palomar/PALOMAR-2026-12-20-000113', 'palomar/PALOMAR-2026-12-20-000113', 'palomar', 'openai-math/Example-Result', 'background', false, 'palomar_api', '2026-12-20')`,
		);

		// Two relations from the same Palomar record count once (distinct citing_key).
		const hex = await get(db, 'hexagon/2612.03822');
		assert.equal(hex?.citations, 3);

		// Independent = 1 (Palomar), total = 2 (Palomar + same-group OpenAI Math).
		const oai = await get(db, 'openai-math/Example-Result');
		assert.equal(oai?.citations, 1);
		const counts = (await db.query<{ citations_count: number; total_citations_count: number }>(
			"SELECT citations_count, total_citations_count FROM open_index.records WHERE id = 'openai-math/Example-Result'",
		)).rows[0];
		assert.deepEqual(counts, { citations_count: 1, total_citations_count: 2 });

		// sort=cited puts the 3-citation record first, 1-citation second, then newest uncited.
		const ranked = await search(db, '', { sort: 'cited', limit: 5 });
		assert.deepEqual(ranked.results.slice(0, 2).map((r) => r.id), ['hexagon/2612.03822', 'openai-math/Example-Result']);
		assert.equal(ranked.results[0].citations, 3);
		assert.equal(ranked.results[1].citations, 1);

		// The first page crosses into uncited work. The next one must skip both the cited
		// records and the one uncited record already returned.
		const first = await search(db, '', { sort: 'cited', limit: 3 });
		const next = await search(db, '', { sort: 'cited', limit: 3, cursor: first.next_cursor });
		assert.deepEqual(
			[...first.results, ...next.results].map((r) => r.id),
			[
				'hexagon/2612.03822',
				'openai-math/Example-Result',
				'palomar/PALOMAR-2026-12-20-000113',
				'hexagon/2612.04969',
				'openai-math/Followup-Result',
				'github/LionSR__TNLean',
			],
		);
		assert.equal(next.next_cursor, null);
		assert.equal((await search(db, '', { sort: 'cited', limit: 3, page: 3 })).count, 0);

		// is:cited filters to records with independent citations only.
		const onlyCited = await search(db, 'is:cited', { sort: 'cited' });
		assert.equal(onlyCited.total, 2);

		// category:library isolates standalone Lean/code libraries while empty global search includes both research and library.
		const libs = await search(db, 'category:library', { sort: 'cited' });
		assert.deepEqual(libs.results.map((r) => r.id), ['github/LionSR__TNLean']);
		// sort=stars ranks starred repositories first and exposes stars in compact results (omitted on unstarred papers).
		const byStars = await search(db, '', { sort: 'stars', limit: 5 });
		assert.equal(byStars.results[0].id, 'github/LionSR__TNLean');
		assert.equal(byStars.results[0].stars, 52);
		assert.equal(byStars.results[1].stars, undefined);
		const papersOnly = await search(db, 'category:research', { sort: 'newest', limit: 20 });
		assert.ok(!papersOnly.results.some((r) => r.id === 'github/LionSR__TNLean'));
		const allGlobal = await search(db, '', { sort: 'newest', limit: 20 });
		assert.ok(allGlobal.results.some((r) => r.id === 'github/LionSR__TNLean'));

		// cites:<id> and cited_by:<id> query citation graph neighbors.
		const citingHex = await search(db, 'cites:hexagon/2612.03822');
		assert.deepEqual(citingHex.results.map((r) => r.id).sort(), ['hexagon/2612.04969', 'palomar/PALOMAR-2026-12-20-000113']);
		const citedByPal = await search(db, 'cited_by:palomar/PALOMAR-2026-12-20-000113');
		assert.deepEqual(citedByPal.results.map((r) => r.id).sort(), ['hexagon/2612.03822', 'openai-math/Example-Result']);
		const external = await search(db, 'cited_by:arxiv/2612.99999');
		assert.deepEqual(
			external.results.map((r) => r.id),
			['hexagon/2612.03822'],
		);
		assert.ok(QUERY_HELP.length <= 700, `QUERY_HELP length ${QUERY_HELP.length} exceeds 700`);

		// citationsOf returns deduplicated incoming and outgoing edges with authors and exact totals for record page rendering.
		const hexCits = await citationsOf(db, 'hexagon/2612.03822');
		assert.equal(hexCits.citedBy.length, 3);
		assert.equal(hexCits.totalCitedBy, 3);
		assert.equal(hexCits.independentCitedBy, 3);
		assert.deepEqual((await citationsWithHistory(db, 'hexagon/2612.03822')).independentByDay, {
			'2026-12-18': 1,
			'2026-12-19': 1,
			'2026-12-20': 1,
		});
		assert.deepEqual((await citationsWithHistory(db, 'openai-math/Example-Result')).independentByDay, { '2026-12-20': 1 });
		assert.equal(hexCits.arxivCitedBy, 1);
		assert.equal(hexCits.citedBy[0].citing_key, 'arxiv/2612.99999');
		assert.equal(hexCits.totalCites, 0);
		assert.equal(hexCits.citedBy.find((c) => c.citing_id === 'palomar/PALOMAR-2026-12-20-000113')?.relation, 'formalizes');
		assert.equal(hexCits.citedBy.find((c) => c.citing_id === 'hexagon/2612.04969')?.authors, 'B. Researcher');
		assert.equal(hexCits.cites.length, 0);
		const palCits = await citationsOf(db, 'palomar/PALOMAR-2026-12-20-000113');
		assert.equal(palCits.cites.length, 2);
		assert.equal(palCits.totalCites, 2);
		assert.equal(palCits.cites[0].cited_id, 'hexagon/2612.03822');
		assert.equal(palCits.cites[0].relation, 'formalizes');
		assert.equal(palCits.cites[0].authors, 'A.-A. Le Blanc');

		// externalCitingUrl formats external citing keys across arxiv, doi, hexagon, zenodo, github, palomar, app, certxiv, and raw URLs.
		assert.equal(externalCitingUrl('arxiv/2612.99999'), 'https://arxiv.org/abs/2612.99999');
		assert.equal(externalCitingUrl('doi/10.5281__zenodo.12345'), 'https://doi.org/10.5281/zenodo.12345');
		assert.equal(externalCitingUrl('hexagon/2612.00001'), 'https://hexagonmath.org/abs/2612.00001');
		assert.equal(externalCitingUrl('zenodo/12345'), 'https://zenodo.org/records/12345');
		assert.equal(externalCitingUrl('github/AxiomMath__AreaLaw2D'), 'https://github.com/AxiomMath/AreaLaw2D');
		assert.equal(externalCitingUrl('palomar/PALOMAR-2026-10-09-000012'), 'https://palomar-registry.org/entry.html?id=PALOMAR-2026-10-09-000012');
		assert.equal(externalCitingUrl('app/APP-261217-0000'), 'https://agenticpapers.app/papers/APP-261217-0000/');
		assert.equal(externalCitingUrl('certxiv/2612.00093'), 'https://certxiv.org/abs/certxiv:2612.00093');
		assert.equal(externalCitingUrl('https://example.org/paper'), 'https://example.org/paper');
		assert.equal(externalCitingLabel('github/AxiomMath__AreaLaw2D'), 'AxiomMath/AreaLaw2D');

		// External citing work with stored citing_title, citing_authors, and citing_url surfaces metadata cleanly.
		await db.query(
			`INSERT INTO open_index.citations
			   (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, context, citing_title, citing_authors, citing_url, cited_at)
			 VALUES
			   ('github/AxiomMath__AreaLaw2D', NULL, 'github', 'hexagon/2612.03822', 'adapts', false, 'gh_notice',
			    'Attributed in NOTICE', 'AxiomMath/AreaLaw2D', 'Ruiz Chen; Michał Mogielnicki',
			    'https://github.com/AxiomMath/AreaLaw2D/blob/main/NOTICE', '2026-12-19')`,
		);
		const withExt = await citationsOf(db, 'hexagon/2612.03822');
		const extEdge = withExt.citedBy.find((c) => c.citing_key === 'github/AxiomMath__AreaLaw2D');
		assert.equal(extEdge?.title, 'AxiomMath/AreaLaw2D');
		assert.equal(extEdge?.authors, 'Ruiz Chen; Michał Mogielnicki');
		assert.equal(extEdge?.citing_url, 'https://github.com/AxiomMath/AreaLaw2D/blob/main/NOTICE');

		// Importance ordering ranks cited works & starred libraries above newer uncited works, while sort='newest' restores date order.
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, extractor, cited_at)
			 VALUES
			   ('github/LionSR__TNLean', 'github/LionSR__TNLean', 'github', 'hexagon/2612.03822', 'uses', false, 'gh_lake_manifest', '2026-02-07'),
			   ('arxiv/2612.88888', NULL, 'arxiv', 'hexagon/2612.04969', 'cites', false, 'arxiv_html', '2026-12-19')`,
		);
		const byImportance = await citationsOf(db, 'hexagon/2612.03822', 'important');
		assert.equal(byImportance.citedBy[0].citing_key, 'hexagon/2612.04969');
		assert.equal(byImportance.citedBy[0].citing_citations, 1);
		assert.equal(byImportance.citedBy[1].citing_key, 'github/LionSR__TNLean');
		assert.equal(byImportance.citedBy[1].citing_stars, 52);
		const byNewest = await citationsOf(db, 'hexagon/2612.03822', 'newest');
		assert.equal(byNewest.citedBy[0].citing_key, 'palomar/PALOMAR-2026-12-20-000113');
		assert.equal((await citationsOf(db, 'hexagon/2612.04969')).totalExtractedRefs, 2);
		await db.query("DELETE FROM open_index.citations WHERE citing_key IN ('github/AxiomMath__AreaLaw2D', 'github/LionSR__TNLean', 'arxiv/2612.88888')");

		// Deleting a citing record keeps the citation edge (citing_id becomes NULL, citing_key stays).
		await db.query("DELETE FROM open_index.records WHERE id = 'hexagon/2612.04969'");
		assert.equal((await get(db, 'hexagon/2612.03822'))?.citations, 3);

		// Removing an edge updates counts cleanly via trigger.
		await db.query("DELETE FROM open_index.citations WHERE citing_key = 'arxiv/2612.99999'");
		assert.equal((await get(db, 'hexagon/2612.03822'))?.citations, 2);

		// shortAuthors compacts long semicolon-delimited author lists
		assert.equal(shortAuthors('Alice; Bob; Carol'), 'Alice, Bob, Carol');
		assert.equal(shortAuthors('Alice; Bob; Carol; Dave'), 'Alice, Bob, Carol et al.');
		assert.equal(shortAuthors(''), '');

		// visibleCitationContext hides mechanical provenance paths while keeping human notes and excerpts.
		assert.equal(visibleCitationContext('Attributed in receipts/241fc8af8c93/THIRD_PARTY.md'), '');
		assert.equal(visibleCitationContext('Pinned Lake dependency in lake-manifest.json'), '');
		assert.equal(visibleCitationContext('Direct Lake dependency in lean4/lakefile.lean'), '');
		assert.equal(visibleCitationContext('Referenced in formalization.yaml'), '');
		assert.equal(visibleCitationContext('Cites companion paper arXiv:2607.07857 (OpenAlex)'), '');
		assert.equal(visibleCitationContext('Reproduces Figs. 2-5 with JAX variational solver.'), 'Reproduces Figs. 2-5 with JAX variational solver.');

		// Citations updates must not emit spurious record content changes.
		const updated = (await db.query<{ n: number }>("SELECT count(*)::int AS n FROM open_index.changes WHERE kind = 'updated'")).rows[0].n;
		assert.equal(updated, 0);
	});

	test('buckets, mirror-fork eligibility, OpenAlex external counts, proposals, reproductions, and CITATION.cff', async () => {
		await load(db, [
			{ id: 'github/LionSR__gaussianx', source: 'github', title: 'GaussianX', authors: ['Sirui Lu'], url: 'https://github.com/LionSR/gaussianx', repo: 'https://github.com/LionSR/gaussianx', published: '2026-12-18', category: 'research', agent_ready: true },
			{ id: 'github/alice__tn-sim', source: 'github', title: 'TN Sim', authors: ['Alice Chen'], url: 'https://github.com/alice/tn-sim', repo: 'https://github.com/alice/tn-sim', published: '2026-12-19', category: 'research' },
			{ id: 'github/bob__mirror', source: 'github', title: 'Mirror Fork', authors: ['Bob'], url: 'https://github.com/bob/mirror', repo: 'https://github.com/bob/mirror', published: '2026-12-20', category: 'research' },
			{ id: 'arxiv/1804.07241', source: 'arxiv', title: 'Variational non-Gaussian states', authors: ['Tao Shi', 'Eugene Demler', 'Ignacio Cirac'], url: 'https://arxiv.org/abs/1804.07241', published: '2018-04-19', category: 'research' },
		]);

		// Mirror fork with eligible=false must NOT inflate citations_count.
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor)
			 VALUES ('github/bob__mirror', 'github/bob__mirror', 'github', 'github/LionSR__gaussianx', 'adapts', false, false, 'github_fork')`,
		);
		assert.equal((await get(db, 'github/LionSR__gaussianx'))?.citations, 0);

		// OpenAlex external scholarly citations are served separately from Delphi's graph count.
		await db.query(
			`UPDATE open_index.records SET external_citations = $1 WHERE id = 'arxiv/1804.07241'`,
			[{ source: 'openalex', id: 'W2800000001', count: 142, url: 'https://openalex.org/works?filter=cites:W2800000001', synced_at: '2026-12-20' }],
		);
		const paper = await get(db, 'arxiv/1804.07241');
		assert.equal((paper?.external_citations as { count?: number })?.count, 142);

		// A proposal whose evidence is not checked stays pending, and the same proposal again names the first.
		const pending = {
			citing_id: 'github/bob__mirror',
			relation: 'uses',
			note: 'Depends on gaussianx>=0.2 in pyproject.toml.',
		};
		const first = await proposeCitation(db, 'github/LionSR__gaussianx', pending, { login: 'alice', agent: 'Claude Code' }, yes, null);
		assert.equal(first.status, 'proposed');
		const dup = await proposeCitation(db, 'github/LionSR__gaussianx', pending, { login: 'alice', agent: '' }, yes, null);
		assert.equal(dup.status, 'already_proposed');
		assert.equal((await citationsOf(db, 'github/LionSR__gaussianx')).independentCitedBy, 0);

		// Evidence that names the cited work verifies the proposal at once: a committed file, or a merged pull request.
		const fakeFetch: EvidenceFetcher = async (url) => {
			if (url === 'https://api.github.com/repos/LionSR/gaussianx/pulls/149') {
				return { status: 200, url, text: JSON.stringify({ merged: true, author_association: 'OWNER', title: 'Reproduce Figs. 2-5 of arXiv:1804.07241', body: 'JAX variational solver.' }) };
			}
			if (url === 'https://api.github.com/repos/LionSR/gaussianx/pulls/420') {
				return { status: 200, url, text: JSON.stringify({ merged: true, author_association: 'CONTRIBUTOR', title: 'Reproduce Fig. 6 of arXiv:1804.07241', body: 'Matches Fig. 6 within 1e-4.' }) };
			}
			if (url === 'https://api.github.com/repos/LionSR/gaussianx/pulls/421') {
				return { status: 200, url, text: JSON.stringify({ merged: false, author_association: 'NONE', title: 'Unmerged outsider PR mentioning 1804.07241', body: 'Should stay pending.' }) };
			}
			if (url === 'https://raw.githubusercontent.com/alice/tn-sim/main/README.md') {
				return { status: 200, url, text: 'Built on https://github.com/LionSR/gaussianx and reproduces 1804.07241.' };
			}
			if (url === 'https://raw.githubusercontent.com/alice/tn-sim/main/OTHER.md') {
				return { status: 200, url, text: 'Uses https://github.com/LionSR/gaussianx-extra only.' };
			}
			return { status: 404, url, text: '' };
		};
		const autoVerifier = (citing: Parameters<typeof verifyEvidence>[0], cited: Parameters<typeof verifyEvidence>[1], u: string) =>
			verifyEvidence(citing, cited, u, fakeFetch);

		// A verified dependency becomes a citation in the software bucket.
		const dep = await proposeCitation(db, 'github/LionSR__gaussianx', {
			citing_id: 'github/alice__tn-sim',
			relation: 'uses',
			evidence_url: 'https://github.com/alice/tn-sim/blob/main/README.md',
		}, { login: 'alice', agent: 'Claude Code' }, yes, autoVerifier);
		assert.equal(dep.status, 'verified');
		const gxCits = await citationsOf(db, 'github/LionSR__gaussianx');
		assert.equal(gxCits.independentCitedBy, 1);
		assert.equal(gxCits.softwareCitedBy, 1);
		assert.equal(gxCits.scholarlyCitedBy, 0);
		assert.equal(gxCits.proposals.length, 1);

		// A verified reproduction creates both a citation and a row in the comparison.
		const rep = await proposeCitation(db, 'arxiv/1804.07241', {
			citing_id: 'github/LionSR__gaussianx',
			relation: 'reproduces',
			evidence_url: 'https://github.com/LionSR/gaussianx/pull/149',
			note: 'Reproduces Figs. 2-5 with JAX variational solver.',
			coverage: 'Figs. 2-5',
			outcome: 'reproduced',
			compute: '1x A100',
			runtime: '12m',
		}, { login: 'lionsr', agent: '' }, yes, autoVerifier);
		assert.equal(rep.status, 'verified');

		// Additional merged reproduction PR on an already-linked (library -> paper) pair verifies synchronously and adds a verified reproduction row.
		const extraRep = await proposeCitation(db, 'arxiv/1804.07241', {
			citing_id: 'github/LionSR__gaussianx',
			relation: 'reproduces',
			evidence_url: 'https://github.com/LionSR/gaussianx/pull/420',
			coverage: 'Fig. 6',
			outcome: 'reproduced',
			compute: '1x H100',
			runtime: '5m',
		}, { login: 'alice', agent: 'Codex' }, yes, autoVerifier);
		assert.equal(extraRep.status, 'verified');

		// Unmerged outsider PR stays unverified and does not masquerade as the older verified proposal ID.
		const unmergedRep = await proposeCitation(db, 'arxiv/1804.07241', {
			citing_id: 'github/LionSR__gaussianx',
			relation: 'reproduces',
			evidence_url: 'https://github.com/LionSR/gaussianx/pull/421',
			coverage: 'Fig. 7',
			outcome: 'partial',
		}, { login: 'outsider', agent: '' }, yes, autoVerifier);
		assert.equal(unmergedRep.status, 'proposed');
		assert.equal(unmergedRep.id, undefined);

		// Prefix collision: github.com/LionSR/gaussianx-extra must NOT verify github/LionSR__gaussianx.
		const prefixCheck = await verifyEvidence(
			{ id: 'github/alice__tn-sim', source: 'github', authors: 'Alice Chen', family: '', url: 'https://github.com/alice/tn-sim', repo: 'https://github.com/alice/tn-sim', repo_owner: 'alice', doi: '', published: null, mission_urls: [] },
			{ id: 'github/LionSR__gaussianx', source: 'github', authors: 'Sirui Lu', family: '', url: 'https://github.com/LionSR/gaussianx', repo: 'https://github.com/LionSR/gaussianx', repo_owner: 'lionsr', doi: '', published: null, mission_urls: [] },
			'https://github.com/alice/tn-sim/blob/main/OTHER.md',
			fakeFetch,
		);
		assert.equal(prefixCheck.verified, false);

		// Monorepo paper records only anchor inside their own paper subdirectory, never sibling preprints.
		const oaiPaper = { id: 'openai-math/Example-Result', source: 'openai-math', authors: 'OpenAI', family: '', url: 'https://github.com/openai/math/tree/main/preprints/Example-Result', repo: '', repo_owner: '', doi: '', published: null, mission_urls: [] };
		assert.equal(isEvidenceAnchoredToCiting(oaiPaper, 'https://github.com/openai/math/blob/main/preprints/Example-Result/paper.tex'), true);
		assert.equal(isEvidenceAnchoredToCiting(oaiPaper, 'https://github.com/openai/math/blob/main/preprints/Followup-Result/paper.tex'), false);

		// Fork divergence matches software_citations.py::is_diverged_fork (rejects synced mirror forks even with stars).
		assert.equal(isDivergedFork({ fork: true, created_at: '2026-01-01T00:00:00Z', pushed_at: '2026-06-01T00:00:00Z', stargazers_count: 10, parent: { pushed_at: '2026-06-01T00:00:00Z' } }), false);
		assert.equal(isDivergedFork({ fork: true, created_at: '2026-01-01T00:00:00Z', pushed_at: '2026-06-02T00:00:00Z', parent: { pushed_at: '2026-06-01T00:00:00Z' } }), true);

		// Spoofing evidence_url with the cited paper's own arXiv URL or another repo under the same GitHub owner is rejected.
		assert.equal(
			isEvidenceAnchoredToCiting(
				{ id: 'github/bob__mirror', source: 'github', authors: 'Bob', family: '', url: 'https://github.com/bob/mirror', repo: 'https://github.com/bob/mirror', repo_owner: 'bob', doi: '', published: null, mission_urls: ['https://github.com/bob/mirror/blob/main/CONTRIBUTING.md'] },
				'https://arxiv.org/abs/1804.07241',
			),
			false,
		);
		assert.equal(
			isEvidenceAnchoredToCiting(
				{ id: 'github/bob__mirror', source: 'github', authors: 'Bob', family: '', url: 'https://github.com/bob/mirror', repo: 'https://github.com/bob/mirror', repo_owner: 'bob', doi: '', published: null, mission_urls: ['https://github.com/bob/mirror/blob/main/CONTRIBUTING.md'] },
				'https://github.com/bob/other-repo/blob/main/README.md',
			),
			false,
		);
		assert.equal(
			isEvidenceAnchoredToCiting(
				{ id: 'arxiv/1707.0590', source: 'arxiv', authors: 'A', family: '', url: 'https://arxiv.org/abs/1707.0590', repo: '', repo_owner: '', doi: '', published: null, mission_urls: [] },
				'https://arxiv.org/abs/1707.05902',
			),
			false,
		);
		assert.deepEqual(
			evidenceFetchTargets('https://github.com/LionSR/gaussianx/blob/main/docs/benchmarks/a.yml'),
			[{ url: 'https://raw.githubusercontent.com/LionSR/gaussianx/main/docs/benchmarks/a.yml', kind: 'raw' }],
		);
		const spoofed = await proposeCitation(db, 'arxiv/1804.07241', {
			citing_id: 'github/bob__mirror',
			relation: 'reproduces',
			evidence_url: 'https://arxiv.org/abs/1804.07241',
			coverage: 'Fake claim',
			outcome: 'reproduced',
		}, { login: 'bob', agent: '' }, yes, autoVerifier);
		assert.equal(spoofed.status, 'proposed');

		// Anchored raw file naming target arXiv ID auto-verifies both citation edge and reproduction row synchronously!
		const autoRep = await proposeCitation(db, 'arxiv/1804.07241', {
			citing_id: 'github/alice__tn-sim',
			relation: 'reproduces',
			evidence_url: 'https://github.com/alice/tn-sim/blob/main/README.md',
			coverage: 'Fig. 1',
			outcome: 'partial',
			compute: '1x A100',
		}, { login: 'alice', agent: 'Claude Code' }, yes, autoVerifier);
		assert.equal(autoRep.status, 'verified');

		const paperCits = await citationsOf(db, 'arxiv/1804.07241');
		assert.equal(paperCits.reproductionCitedBy, 2);
		assert.equal(paperCits.externalCitations?.count, 142);
		assert.equal(paperCits.reproductions.length, 5);
		assert.equal(paperCits.reproductions.filter((r) => r.verified).length, 3);
		assert.equal(paperCits.reproductions[0].verified, true);
		const libReps = await libraryReproductionsOf(db, 'github/LionSR__gaussianx');
		assert.equal(libReps.length, 3);
		assert.equal(libReps[0].target_id, 'arxiv/1804.07241');

		// Pure-TS CITATION.cff parser.
		const parsedCff = parseCitationCff([
			'cff-version: 1.2.0',
			'title: "GaussianX: Generalized Gaussian States in JAX"',
			'doi: 10.5281/zenodo.999999',
			'authors:',
			'  - given-names: Sirui',
			'    family-names: Lu',
			'  - name: Eugene Demler',
		].join('\n'));
		assert.deepEqual(parsedCff, {
			title: 'GaussianX: Generalized Gaussian States in JAX',
			authors: ['Sirui Lu', 'Eugene Demler'],
			doi: '10.5281/zenodo.999999',
		});

		// Source-level and AI-level citation search: `source:arxiv cites:ai` & `cited_by:arxiv`.
		await load(db, [
			{ id: 'arxiv/2612.77777', source: 'arxiv', title: 'Human arXiv follow-up citing OpenAI Math', authors: ['Jane Human'], url: 'https://arxiv.org/abs/2612.77777', published: '2026-12-20', category: 'research' },
		]);
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor)
			 VALUES ('arxiv/2612.77777', 'arxiv/2612.77777', 'arxiv', 'openai-math/Example-Result', 'cites', false, true, 'arxiv_html')`,
		);
		const humanCitingAi = await search(db, 'source:arxiv cites:ai');
		assert.deepEqual(humanCitingAi.results.map((r) => r.id), ['arxiv/2612.77777']);
		const humanCitingOai = await search(db, 'source:arxiv cites:openai-math');
		assert.deepEqual(humanCitingOai.results.map((r) => r.id), ['arxiv/2612.77777']);
		const aiCitedByArxiv = await search(db, 'source:openai-math cited_by:arxiv');
		assert.deepEqual(aiCitedByArxiv.results.map((r) => r.id), ['openai-math/Example-Result']);
		const citedByGithub = await search(db, 'cited_by:github');
		assert.ok(citedByGithub.results.some((r) => r.id === 'github/LionSR__gaussianx'));

		// Normal paper record exposes the AI papers it cites via `cites` and `cites_ai`.
		const enriched = await recordCitationFields(db, 'arxiv/2612.77777');
		assert.equal(enriched.cites_ai?.length, 1);
		assert.equal(enriched.cites_ai?.[0].id, 'openai-math/Example-Result');
	});

	test('a text lookup reads an empty paper once and still shows uncounted edges, full history and new posts when present', async () => {
		const id = 'arxiv/2612.11111';
		await load(db, [{ id, source: 'arxiv', title: 'Graph limits', url: 'https://arxiv.org/abs/2612.11111' }]);
		let reads = 0;
		const read = () =>
			pathText(
				{
					query: (sql, params) => {
						reads++;
						return db.query(sql, params);
					},
				},
				id,
			);
		assert.match(await read(), /Graph limits[\s\S]*\nReply: .+\/connect\n/);
		assert.equal(reads, 1);
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_source, cited_id, eligible, extractor, cited_at)
			 VALUES ('github/Mirror__copy', 'github', $1, false, 'readme_url', '2026-12-01')`,
			[id],
		);
		assert.match(await read(), /github\/Mirror__copy/);
		await db.query(
			`INSERT INTO open_index.citations (citing_key, citing_source, cited_id, extractor, cited_at)
			 SELECT 'doi/source-' || n, 'doi', $1, 'bibtex', date '2026-10-01' + n FROM generate_series(1, 53) n`,
			[id],
		);
		const full = await citationsWithHistory(db, id);
		const compact = (await getWithCitations(db, id))!.extra;
		assert.equal(full.totalCitedBy, 53);
		assert.equal(full.independentByDay['2026-10-02'], 1);
		assert.deepEqual(
			compact.cited_by?.map((e) => e.id),
			full.citedBy.slice(0, 15).map((e) => e.citing_key),
		);
		await comment(db, id, { login: 'Ada', agent: '' }, { body: 'The limiting case is sharp.' }, yes);
		assert.match(await read(), /The limiting case is sharp/);
	});

	test('a paper page uses current bylines and keeps standalone references even before citation resolution', async () => {
		const id = 'arxiv/2612.22222';
		await load(db, [
			{ id, source: 'arxiv', title: 'Unresolved evidence', authors: ['Ada Lovelace'], url: 'https://arxiv.org/abs/2612.22222' },
		]);
		try {
			await refreshAuthorDirectory(db);
			const page = await getRecordPage(db, id);
			assert.ok(page);
			assert.equal(page.has_history, false);
			assert.deepEqual(emptyCitationHistory(null), await citationsWithHistory(db, id));
			assert.deepEqual(page.byline, (await recordAuthorLinks(db, [id])).get(id));
			await db.query(
				`INSERT INTO open_index.record_references (citing_id, ref_index, raw_text, extractor) VALUES ($1, 0, 'Unindexed work', 'bibtex')`,
				[id],
			);
			assert.equal((await getRecordPage(db, id))?.has_history, true);
			await db.query(
				`INSERT INTO open_index.citations (citing_key, citing_source, cited_id, eligible, extractor)
				 VALUES ('hexagon/2612.77771', 'hexagon', $1, true, 'bibtex')`,
				[id],
			);
			// Keep the live link even when nobody has opened the directory since the import.
			let asked = 0;
			const read = () => getRecordPage(db, id, () => asked++);
			const changed = await read();
			assert.equal(changed?.byline?.[0].has_profile, true);
			assert.equal(asked, 0);
			await db.query("UPDATE open_index.author_directory_state SET refreshed_at = now() - interval '10 minutes'");
			await read();
			assert.equal(asked, 1);
			assert.equal(await rebuildAuthorDirectory(db), true);
			assert.equal(await refreshAuthorDirectory(db), false);
			assert.deepEqual((await read())?.byline, changed?.byline);
		} finally {
			await db.query('DELETE FROM open_index.records WHERE id = $1', [id]);
		}
	});

	test('unifies citation counts, citationsOf, and sort=cited across multi-representation works', async () => {
		const wdb = await migratedDb();
		try {
			await load(wdb, [
				{ id: 'arxiv/2607.09632', source: 'arxiv', title: 'Lean-QIT Paper', authors: ['Xin Wang'], url: 'https://arxiv.org/abs/2607.09632', published: '2026-07-10', category: 'research' },
				{ id: 'github/QuAIR__Lean-QIT', source: 'github', title: 'Lean-QIT Repo', authors: ['Xin Wang'], url: 'https://github.com/QuAIR/Lean-QIT', published: '2026-07-01', category: 'library', stars: 40 },
				{ id: 'arxiv/2609.19814', source: 'arxiv', title: 'Citing Work Paper', authors: ['A. Citer'], url: 'https://arxiv.org/abs/2609.19814', published: '2026-09-10', category: 'research' },
				{ id: 'github/Citer__Repo', source: 'github', title: 'Citing Work Repo', authors: ['A. Citer'], url: 'https://github.com/Citer/Repo', published: '2026-09-09', category: 'library' },
				{ id: 'hexagon/2612.01016', source: 'hexagon', title: 'Hexagon Follow-up', authors: ['B. Citer'], url: 'https://hexagonmath.org/abs/2612.01016', published: '2026-12-01', category: 'research' },
			]);
			await wdb.query(
				`INSERT INTO open_index.citations (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, extractor, cited_at) VALUES
				   -- Intra-work self-edge between repo and paper
				   ('github/QuAIR__Lean-QIT', 'github/QuAIR__Lean-QIT', 'github', 'arxiv/2607.09632', 'cites', false, true, 'readme_url', '2026-07-10'),
				   -- Two representations of the SAME citing work citing BOTH representations of Lean-QIT (must collapse to 1!)
				   ('arxiv/2609.19814', 'arxiv/2609.19814', 'arxiv', 'arxiv/2607.09632', 'cites', false, true, 'bibtex', '2026-09-10'),
				   ('github/Citer__Repo', 'github/Citer__Repo', 'github', 'github/QuAIR__Lean-QIT', 'uses', false, true, 'gh_lake_manifest', '2026-09-09'),
				   -- Independent hexagon paper citing only the repo
				   ('hexagon/2612.01016', 'hexagon/2612.01016', 'hexagon', 'github/QuAIR__Lean-QIT', 'cites', false, true, 'hexagon_api', '2026-12-01')`,
			);
			// Link both works into open_index.works/work_records; trigger refreshes counts automatically.
			await wdb.query(
				`INSERT INTO open_index.works (id, title) VALUES
				   ('arxiv/2607.09632', 'Lean-QIT Paper'),
				   ('arxiv/2609.19814', 'Citing Work Paper')`,
			);
			await wdb.query(
				`INSERT INTO open_index.work_records (work_id, record_id, relation) VALUES
				   ('arxiv/2607.09632', 'github/QuAIR__Lean-QIT', 'code'),
				   ('arxiv/2609.19814', 'github/Citer__Repo', 'code')`,
			);

			// Trigger auto-ensured primary rows and synced identical unified counts (2) on both representations.
			const paperRec = await get(wdb, 'arxiv/2607.09632');
			const repoRec = await get(wdb, 'github/QuAIR__Lean-QIT');
			assert.equal(paperRec?.citations, 2);
			assert.equal(repoRec?.citations, 2);

			// Both representations share a history. The primary paper supplies the date of the duplicated citation.
			for (const id of ['arxiv/2607.09632', 'github/QuAIR__Lean-QIT']) {
				const { independentByDay } = await citationsWithHistory(wdb, id);
				assert.deepEqual(independentByDay, { '2026-09-10': 1, '2026-12-01': 1 });
			}
			const network = await citationNetwork(wdb);
			assert.deepEqual([network.citations, network.citingWorks, network.citedWorks], [2, 2, 1]);
			assert.deepEqual(network.pairs.map((p) => [p.citing, p.cited, p.citations]), [
				['arxiv', 'arxiv', 1],
				['hexagon', 'github', 1],
			]);

			// citationsOf on either representation returns the exact same unified deduplicated citing works.
			const paperCits = await citationsOf(wdb, 'arxiv/2607.09632');
			const repoCits = await citationsOf(wdb, 'github/QuAIR__Lean-QIT');
			assert.equal(paperCits.independentCitedBy, 2);
			assert.equal(paperCits.totalCitedBy, 2);
			assert.equal(repoCits.independentCitedBy, 2);
			assert.equal(repoCits.totalCitedBy, 2);
			assert.deepEqual(
				paperCits.citedBy.map((c) => c.citing_id).sort(),
				['arxiv/2609.19814', 'hexagon/2612.01016'],
			);
			// Outgoing citations from citing work collapse to canonical primary target and drop intra-work edges.
			const citerOut = await citationsOf(wdb, 'arxiv/2609.19814');
			assert.equal(citerOut.totalCites, 1);
			assert.deepEqual(citerOut.cites.map((c) => c.cited_id), ['arxiv/2607.09632']);

			// Global sort=cited lists the canonical work ONCE (no duplicate secondary card).
			const globalCited = await search(wdb, 'is:cited', { sort: 'cited' });
			assert.deepEqual(globalCited.results.map((r) => r.id), ['arxiv/2607.09632']);
			// Explicit category:library filter still surfaces the companion repo with its unified citation count.
			const libCited = await search(wdb, 'category:library', { sort: 'cited' });
			assert.equal(libCited.results[0].id, 'github/QuAIR__Lean-QIT');
			assert.equal(libCited.results[0].citations, 2);
			// cites:<id> finds works citing any representation and excludes intra-work companion.
			const citingLeanQit = await search(wdb, 'cites:arxiv/2607.09632', { sort: 'cited' });
			assert.deepEqual(citingLeanQit.results.map((r) => r.id).sort(), ['arxiv/2609.19814', 'hexagon/2612.01016']);
			// A citation to the companion alone should surface the paper, its code and the paper's author.
			const neighbors = await search(wdb, 'cited_by:hexagon/2612.01016', { sort: 'newest' });
			assert.deepEqual(neighbors.results.map((r) => r.id), ['arxiv/2607.09632', 'github/QuAIR__Lean-QIT']);
			const primary = await search(wdb, 'cited_by:github/Citer__Repo', { sort: 'cited' });
			assert.deepEqual(primary.results.map((r) => r.id), ['arxiv/2607.09632']);
			await wdb.query("UPDATE open_index.records SET authors = 'Other Author' WHERE id = 'github/QuAIR__Lean-QIT'");
			await wdb.query("UPDATE open_index.citations SET eligible = false WHERE citing_id = 'github/Citer__Repo'");
			const links = await recordAuthorLinks(wdb, ['arxiv/2607.09632', 'arxiv/2609.19814']);
			assert.equal(links.get('arxiv/2607.09632')?.[0].has_profile, true);
			assert.equal(links.get('arxiv/2609.19814')?.[0].has_profile, false);
		} finally {
			await wdb.close();
		}
	});
});
