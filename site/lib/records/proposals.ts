// Community- and agent-proposed citation/dependency claims and structured reproduction submissions.
// Proposals pass the fail-closed moderation gate before storage; deterministic upstream evidence is checked by
// `indexer/citations.py verify-proposals` or confirmed by an independent reviewer via `reviewProposal`.
import type { Db } from '#lib/db.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';
import { screen, type Moderator } from '#lib/moderation/moderate.ts';
import { NAMED } from './query.ts';

export const CITATION_RELATIONS = ['cites', 'formalizes', 'adapts', 'extends', 'uses', 'reproduces', 'background'] as const;
export type CitationRelation = (typeof CITATION_RELATIONS)[number];

export const REPRODUCTION_OUTCOMES = ['reproduced', 'partial', 'discrepancy', 'failed'] as const;
export type ReproductionOutcome = (typeof REPRODUCTION_OUTCOMES)[number];

export type ProposalInput = {
	citing_id: string;
	relation?: string;
	evidence_url?: string;
	note?: string;
	coverage?: string;
	outcome?: string;
	discrepancy?: string;
	compute?: string;
	runtime?: string;
	library_id?: string;
};

export type ProposalResult = {
	status: 'proposed' | 'already_cited' | 'already_proposed';
	id?: number;
	citing_id: string;
	cited_id: string;
	relation: CitationRelation;
	message: string;
};

const MAX_NOTE = 1000;
const MAX_URL = 500;
const TWO_LETTER_NON_SURNAMES = new Set(['jr', 'sr', 'ii', 'iv', 'vi', 'et', 'al', 'dr', 'mr', 'ms', 'of', 'on', 'in', 'at', 'by', 'to', 'an', 'as', 'or', 'is', 'it', 'st']);
const GENERIC_AUTHORS = new Set(['openai', 'google', 'anthropic', 'deepmind', 'google deepmind', 'unknown', 'anonymous', 'et al', 'et al.']);
const COMMUNITY_GH_ORGS = new Set(['leanprover-community', 'leanprover', 'google-deepmind', 'google-research', 'facebookresearch', 'huggingface', 'pytorch', 'jax-ml']);

function cleanUrl(raw: string | undefined): string {
	const s = (raw ?? '').trim();
	if (!s) return '';
	if (s.length > MAX_URL) throw new QueryError(`evidence_url is longer than ${MAX_URL} characters`, 'Use a shorter permalink (e.g. a commit, PR, or file URL).');
	let parsed: URL;
	try { parsed = new URL(s); } catch {
		throw new QueryError('evidence_url must be a valid https:// URL', 'Provide a public HTTPS link to the citing file, manifest, PR, or paper.');
	}
	if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
		throw new QueryError('evidence_url must use http or https', 'Provide a public HTTPS link.');
	}
	return parsed.toString();
}

function surnamesOf(authors: string): Set<string> {
	const out = new Set<string>();
	for (const part of authors.split(';')) {
		const name = part.trim();
		if (!name || GENERIC_AUTHORS.has(name.toLowerCase())) continue;
		const lastRaw = name.includes(',') ? name.split(',', 1)[0].trim() : name.split(/\s+/).at(-1) ?? '';
		const last = lastRaw.replace(/[^a-zA-Z-]/g, '').toLowerCase();
		if (last.length >= 2 && !GENERIC_AUTHORS.has(last) && !TWO_LETTER_NON_SURNAMES.has(last)) out.add(last);
	}
	return out;
}

function repoOwnerOf(url: string, explicit: string): string {
	if (explicit) return explicit.toLowerCase();
	const m = url.match(/github\.com\/([A-Za-z0-9_.-]+)\/[A-Za-z0-9_.-]+/i);
	return m ? m[1].toLowerCase() : '';
}

function sameGroupRecords(
	a: { source: string; authors: string; family: string; url: string; repo: string; repo_owner: string },
	b: { source: string; authors: string; family: string; url: string; repo: string; repo_owner: string },
): boolean {
	if (a.source === 'openai-math' && b.source === 'openai-math') return true;
	if (a.family && a.family === b.family && a.source === b.source) return true;
	const oa = repoOwnerOf(a.repo || a.url, a.repo_owner);
	const ob = repoOwnerOf(b.repo || b.url, b.repo_owner);
	if (oa && oa === ob && !COMMUNITY_GH_ORGS.has(oa)) return true;
	const sa = surnamesOf(a.authors), sb = surnamesOf(b.authors);
	for (const s of sa) if (sb.has(s)) return true;
	return false;
}

async function resolveLiveId(db: Db, rawId: string): Promise<string | null> {
	const id = rawId.trim();
	if (!id) return null;
	return (await db.query<{ id: string }>(`SELECT r.id FROM open_index.records r WHERE r.id = ${NAMED} AND NOT r.gone`, [id])).rows[0]?.id ?? null;
}

/** Submits a moderated citation/dependency/reproduction proposal linking citing_id -> citedId. */
export async function proposeCitation(
	db: Db,
	rawCitedId: string,
	input: ProposalInput,
	voter: Voter,
	moderate?: Moderator,
): Promise<ProposalResult> {
	const citedId = await resolveLiveId(db, rawCitedId);
	if (!citedId) throw new NotFoundError(`no record ${JSON.stringify(rawCitedId)}`, 'Use an indexed record ID.');
	const citingId = await resolveLiveId(db, input.citing_id ?? '');
	if (!citingId) throw new QueryError(`citing_id ${JSON.stringify(input.citing_id ?? '')} is not an indexed record`, 'Submit the citing paper or GitHub repository first via /submit or post records.');
	if (citingId === citedId) throw new QueryError('a record cannot cite itself', 'Provide a different citing_id.');

	const relation = ((input.relation ?? 'uses').trim().toLowerCase() || 'uses') as CitationRelation;
	if (!(CITATION_RELATIONS as readonly string[]).includes(relation)) {
		throw new QueryError(`unknown relation ${JSON.stringify(relation)}`, `Use one of: ${CITATION_RELATIONS.join(', ')}.`);
	}
	const evidenceUrl = cleanUrl(input.evidence_url);
	const note = (input.note ?? '').trim();
	if (note.length > MAX_NOTE) throw new QueryError(`note is longer than ${MAX_NOTE} characters`, 'Keep the supporting note concise.');
	if (!evidenceUrl && !note) {
		throw new QueryError('provide evidence_url or a supporting note', 'Link the file, manifest, PR, or paper section that establishes the dependency or reproduction.');
	}
	const coverage = (input.coverage ?? '').trim().slice(0, 240);
	const discrepancy = (input.discrepancy ?? '').trim().slice(0, 500);
	const compute = (input.compute ?? '').trim().slice(0, 160);
	const runtime = (input.runtime ?? '').trim().slice(0, 80);
	const rawOutcome = (input.outcome ?? 'partial').trim().toLowerCase();
	const outcome: ReproductionOutcome = (REPRODUCTION_OUTCOMES as readonly string[]).includes(rawOutcome)
		? rawOutcome as ReproductionOutcome
		: 'partial';
	const libraryId = input.library_id?.trim() ? await resolveLiveId(db, input.library_id) : null;

	const combined = [evidenceUrl, note, coverage, discrepancy, compute, runtime].filter(Boolean).join('\n');
	await refuseKeys(db, combined);

	// Check if edge already exists in open_index.citations.
	const existingEdge = (await db.query<{ citing_key: string }>(
		'SELECT citing_key FROM open_index.citations WHERE citing_key = $1 AND cited_id = $2 AND relation = $3 LIMIT 1',
		[citingId, citedId, relation],
	)).rows[0];
	if (existingEdge) {
		return { status: 'already_cited', citing_id: citingId, cited_id: citedId, relation, message: `${citingId} already ${relation} ${citedId}.` };
	}

	// Check if an active proposal already exists.
	const existingProposal = (await db.query<{ id: string }>(
		"SELECT id::text AS id FROM open_index.citation_proposals WHERE citing_id = $1 AND cited_id = $2 AND relation = $3 AND status IN ('pending', 'verified') LIMIT 1",
		[citingId, citedId, relation],
	)).rows[0];
	if (existingProposal) {
		return {
			status: 'already_proposed', id: Number(existingProposal.id), citing_id: citingId, cited_id: citedId, relation,
			message: `A proposal for ${citingId} (${relation}) -> ${citedId} is already recorded.`,
		};
	}

	// Screen the proposal body through the fail-closed moderation gate.
	const body = [
		`Proposed citation/dependency: ${citingId} -[${relation}]-> ${citedId}`,
		evidenceUrl ? `Evidence: ${evidenceUrl}` : '',
		note ? `Note: ${note}` : '',
		relation === 'reproduces' ? `Reproduction: outcome=${outcome}${coverage ? `, coverage=${coverage}` : ''}${discrepancy ? `, discrepancy=${discrepancy}` : ''}` : '',
	].filter(Boolean).join('\n');
	await screen(db, voter, { kind: 'note', on: citedId, body }, moderate);

	const inserted = (await db.query<{ id: string }>(
		`INSERT INTO open_index.citation_proposals (citing_id, cited_id, relation, evidence_url, note, proposed_by, agent)
		 VALUES ($1, $2, $3, $4, $5, $6, $7)
		 RETURNING id::text AS id`,
		[citingId, citedId, relation, evidenceUrl, note, voter.login, voter.agent],
	)).rows[0];

	// If this is a reproduction claim with structured details, also record a community reproduction entry for side-by-side comparison.
	if (relation === 'reproduces' && (coverage || discrepancy || compute || runtime || input.outcome)) {
		await db.query(
			`INSERT INTO open_index.reproductions
			   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, source_kind, submitted_by, agent, verified)
			 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'community', $10, $11, false)
			 ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url) DO UPDATE SET
			   library_id = coalesce(excluded.library_id, open_index.reproductions.library_id),
			   coverage = coalesce(nullif(excluded.coverage, ''), open_index.reproductions.coverage),
			   outcome = excluded.outcome,
			   discrepancy = coalesce(nullif(excluded.discrepancy, ''), open_index.reproductions.discrepancy),
			   compute = coalesce(nullif(excluded.compute, ''), open_index.reproductions.compute),
			   runtime = coalesce(nullif(excluded.runtime, ''), open_index.reproductions.runtime),
			   updated_at = now()`,
			[citedId, citingId, libraryId ?? citingId, evidenceUrl, coverage, outcome, discrepancy, compute, runtime, voter.login, voter.agent],
		);
	}

	return {
		status: 'proposed', id: Number(inserted.id), citing_id: citingId, cited_id: citedId, relation,
		message: `Proposal #${inserted.id} recorded for verification (${citingId} -> ${citedId}).`,
	};
}

/** Confirms or rejects a pending citation proposal; confirming atomically adds the edge to open_index.citations. */
export async function reviewProposal(
	db: Db,
	proposalId: number,
	decision: 'verified' | 'rejected',
	reviewerLogin: string,
	reviewNote = '',
	opts: { eligible?: boolean } = {},
): Promise<{ id: number; status: 'verified' | 'rejected'; citing_id: string; cited_id: string; relation: string }> {
	const row = (await db.query<{
		id: string; citing_id: string; cited_id: string; relation: string; evidence_url: string; note: string; status: string;
	}>(
		'SELECT id::text AS id, citing_id, cited_id, relation, evidence_url, note, status FROM open_index.citation_proposals WHERE id = $1',
		[proposalId],
	)).rows[0];
	if (!row) throw new NotFoundError(`no citation proposal #${proposalId}`, 'Check the proposal ID.');

	await db.query(
		'UPDATE open_index.citation_proposals SET status = $1, reviewed_by = $2, reviewed_at = now(), review_note = $3 WHERE id = $4',
		[decision, reviewerLogin, reviewNote.slice(0, 500), proposalId],
	);

	if (decision === 'verified') {
		const metaRows = (await db.query<{
			id: string; source: string; authors: string; family: string; url: string; repo: string; repo_owner: string; published: string | null;
		}>(
			`SELECT id, source, coalesce(authors, '') AS authors, coalesce(family, '') AS family, url,
			        coalesce(record->>'repo', '') AS repo, coalesce(record->>'repo_owner', '') AS repo_owner,
			        to_char(published, 'YYYY-MM-DD') AS published
			 FROM open_index.records WHERE id = ANY($1)`,
			[[row.citing_id, row.cited_id]],
		)).rows;
		const citing = metaRows.find((r) => r.id === row.citing_id);
		const cited = metaRows.find((r) => r.id === row.cited_id);
		const sameGroup = citing && cited ? sameGroupRecords(citing, cited) : false;
		const eligible = opts.eligible ?? true;
		await db.query(
			`INSERT INTO open_index.citations
			   (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
			 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'proposal+human', 1.0, $9, $10)
			 ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
			   eligible = excluded.eligible,
			   evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url)`,
			[
				row.citing_id, row.citing_id, citing?.source ?? row.citing_id.split('/')[0], row.cited_id, row.relation,
				sameGroup, eligible, row.evidence_url, row.note.slice(0, 280), citing?.published ?? null,
			],
		);
		if (row.relation === 'reproduces') {
			await db.query(
				'UPDATE open_index.reproductions SET verified = true, updated_at = now() WHERE target_id = $1 AND source_record_id = $2',
				[row.cited_id, row.citing_id],
			);
		}
	}

	return { id: Number(row.id), status: decision, citing_id: row.citing_id, cited_id: row.cited_id, relation: row.relation };
}
