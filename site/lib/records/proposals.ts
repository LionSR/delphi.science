// Community- and agent-proposed citation/dependency claims and structured reproduction submissions.
// Proposals pass the fail-closed moderation gate before storage. When backed by a public evidence_url anchored to
// citing_id that deterministically references cited_id, they verify and promote synchronously on submit; otherwise
// they remain recorded as pending for `indexer/citations.py verify-proposals` or reviewer confirmation.
import type { Db } from '#lib/db.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';
import { screen, type Moderator } from '#lib/moderation/moderate.ts';
import { NAMED } from './query.ts';
import {
	evidenceFetchTargets,
	isDivergedFork,
	isEvidenceAnchoredToCiting,
	sameGroupRecords,
	verifyEvidence,
	type EvidenceFetcher,
	type EvidenceVerdict,
	type EvidenceVerifier,
	type RecordMeta,
} from './proposal-evidence.ts';

export {
	evidenceFetchTargets,
	isDivergedFork,
	isEvidenceAnchoredToCiting,
	verifyEvidence,
	type EvidenceFetcher,
	type EvidenceVerdict,
	type EvidenceVerifier,
	type RecordMeta,
};

export const CITATION_RELATIONS = ['cites', 'formalizes', 'implements', 'adapts', 'extends', 'uses', 'reproduces', 'background'] as const;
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
	status: 'verified' | 'proposed' | 'already_cited' | 'already_proposed';
	id?: number;
	citing_id: string;
	cited_id: string;
	relation: CitationRelation;
	message: string;
};

const MAX_NOTE = 1000;
const MAX_URL = 500;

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

function parseProposalFields(input: ProposalInput) {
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
	const hasReproDetails = relation === 'reproduces' && Boolean(coverage || discrepancy || compute || runtime || input.outcome);
	return { relation, evidenceUrl, note, coverage, discrepancy, compute, runtime, outcome, hasReproDetails };
}

async function resolveLiveId(db: Db, rawId: string): Promise<string | null> {
	const id = rawId.trim();
	if (!id) return null;
	return (await db.query<{ id: string }>(`SELECT r.id FROM open_index.records r WHERE r.id = ${NAMED} AND NOT r.gone`, [id])).rows[0]?.id ?? null;
}

async function loadRecordMeta(db: Db, ids: string[]): Promise<Map<string, RecordMeta>> {
	const { rows } = await db.query<{
		id: string; source: string; authors: string; family: string; url: string;
		repo: string; repo_owner: string; doi: string; published: string | null;
		queue_url: string; protocol_url: string; contribute_url: string;
	}>(
		`SELECT id, source, coalesce(authors, '') AS authors, coalesce(family, '') AS family, url,
		        coalesce(record->>'repo', '') AS repo, coalesce(record->>'repo_owner', '') AS repo_owner,
		        coalesce(record->>'doi', '') AS doi, to_char(published, 'YYYY-MM-DD') AS published,
		        coalesce(record->'mission'->>'queue_url', '') AS queue_url,
		        coalesce(record->'mission'->>'protocol_url', '') AS protocol_url,
		        coalesce(record->'mission'->>'contribute_url', '') AS contribute_url
		 FROM open_index.records WHERE id = ANY($1)`,
		[ids],
	);
	const map = new Map<string, RecordMeta>();
	for (const r of rows) {
		map.set(r.id, {
			id: r.id, source: r.source, authors: r.authors, family: r.family, url: r.url,
			repo: r.repo, repo_owner: r.repo_owner, doi: r.doi, published: r.published,
			mission_urls: [r.queue_url, r.protocol_url, r.contribute_url].filter(Boolean),
		});
	}
	return map;
}

async function upsertVerifiedCitationEdge(
	db: Db,
	edge: {
		citingId: string;
		citingSource: string;
		citedId: string;
		relation: string;
		sameGroup: boolean;
		eligible: boolean;
		evidenceUrl: string;
		extractor: 'proposal+auto' | 'proposal+human';
		context: string;
		citedAt: string | null;
	},
): Promise<void> {
	await db.query(
		`INSERT INTO open_index.citations
		   (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
		 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 1.0, $10, $11)
		 ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
		   eligible = excluded.eligible,
		   evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url)`,
		[
			edge.citingId, edge.citingId, edge.citingSource, edge.citedId, edge.relation,
			edge.sameGroup, edge.eligible, edge.evidenceUrl, edge.extractor,
			edge.context.slice(0, 280), edge.citedAt,
		],
	);
}

async function upsertCommunityReproduction(
	db: Db,
	repro: {
		citedId: string;
		citingId: string;
		libraryId: string | null;
		evidenceUrl: string;
		coverage: string;
		outcome: ReproductionOutcome;
		discrepancy: string;
		compute: string;
		runtime: string;
		verdict: EvidenceVerdict | null;
		voter: Voter;
		verified: boolean;
	},
): Promise<void> {
	await db.query(
		`INSERT INTO open_index.reproductions
		   (target_id, source_record_id, library_id, artifact_url, coverage, outcome, discrepancy, compute, runtime, metrics, source_kind, submitted_by, agent, verified)
		 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, 'community', $11, $12, $13)
		 ON CONFLICT (target_id, coalesce(source_record_id, ''), artifact_url) DO UPDATE SET
		   library_id = coalesce(excluded.library_id, open_index.reproductions.library_id),
		   coverage = coalesce(nullif(excluded.coverage, ''), open_index.reproductions.coverage),
		   outcome = excluded.outcome,
		   discrepancy = coalesce(nullif(excluded.discrepancy, ''), open_index.reproductions.discrepancy),
		   compute = coalesce(nullif(excluded.compute, ''), open_index.reproductions.compute),
		   runtime = coalesce(nullif(excluded.runtime, ''), open_index.reproductions.runtime),
		   metrics = open_index.reproductions.metrics || excluded.metrics,
		   verified = open_index.reproductions.verified OR excluded.verified,
		   updated_at = now()`,
		[
			repro.citedId, repro.citingId, repro.libraryId ?? repro.citingId, repro.evidenceUrl,
			repro.coverage, repro.outcome, repro.discrepancy, repro.compute, repro.runtime,
			JSON.stringify(repro.verdict ? { verification: repro.verdict } : {}),
			repro.voter.login, repro.voter.agent, repro.verified,
		],
	);
}

/** Submits a moderated citation/dependency/reproduction claim linking citing_id -> citedId, auto-verifying synchronously when deterministic upstream evidence is supplied. */
export async function proposeCitation(
	db: Db,
	rawCitedId: string,
	input: ProposalInput,
	voter: Voter,
	moderate?: Moderator,
	verify?: EvidenceVerifier | null,
): Promise<ProposalResult> {
	const citedId = await resolveLiveId(db, rawCitedId);
	if (!citedId) throw new NotFoundError(`no record ${JSON.stringify(rawCitedId)}`, 'Use an indexed record ID.');
	const citingId = await resolveLiveId(db, input.citing_id ?? '');
	if (!citingId) throw new QueryError(`citing_id ${JSON.stringify(input.citing_id ?? '')} is not an indexed record`, 'Submit the citing paper or GitHub repository first via /submit or post records.');
	if (citingId === citedId) throw new QueryError('a record cannot cite itself', 'Provide a different citing_id.');

	const { relation, evidenceUrl, note, coverage, discrepancy, compute, runtime, outcome, hasReproDetails } = parseProposalFields(input);
	const libraryId = input.library_id?.trim() ? await resolveLiveId(db, input.library_id) : null;

	const combined = [evidenceUrl, note, coverage, discrepancy, compute, runtime].filter(Boolean).join('\n');
	await refuseKeys(db, combined);

	// Check if edge or active proposal already exists. For `reproduces`, allow additional distinct artifact_url reports
	// (e.g. a new community PR covering additional figures) without colliding on citation_proposals_active_unique.
	const existingEdge = (await db.query<{ citing_key: string }>(
		'SELECT citing_key FROM open_index.citations WHERE citing_key = $1 AND cited_id = $2 AND relation = $3 LIMIT 1',
		[citingId, citedId, relation],
	)).rows[0];
	const existingProposal = (await db.query<{ id: string }>(
		"SELECT id::text AS id FROM open_index.citation_proposals WHERE citing_id = $1 AND cited_id = $2 AND relation = $3 AND status IN ('pending', 'verified') LIMIT 1",
		[citingId, citedId, relation],
	)).rows[0];
	const existingRepro = hasReproDetails && evidenceUrl
		? (await db.query<{ id: string }>(
			"SELECT id::text AS id FROM open_index.reproductions WHERE target_id = $1 AND coalesce(source_record_id, '') = $2 AND artifact_url = $3 LIMIT 1",
			[citedId, citingId, evidenceUrl],
		)).rows[0]
		: undefined;
	const isAdditionalRepro = Boolean(hasReproDetails && evidenceUrl && !existingRepro && (existingEdge || existingProposal));

	if (existingEdge && !isAdditionalRepro) {
		return { status: 'already_cited', citing_id: citingId, cited_id: citedId, relation, message: `${citingId} already ${relation} ${citedId}.` };
	}
	if (existingProposal && !isAdditionalRepro) {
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

	// Run deterministic evidence verification synchronously when an evidence_url is supplied (unless explicitly disabled).
	const verifier = verify === undefined
		? (process.env.DELPHI_OFFLINE_VERIFY === '1' ? null : verifyEvidence)
		: verify;
	const metaMap = await loadRecordMeta(db, [citingId, citedId]);
	const citingMeta = metaMap.get(citingId);
	const citedMeta = metaMap.get(citedId);
	let verdict: EvidenceVerdict | null = null;
	if (verifier && evidenceUrl && citingMeta && citedMeta) {
		verdict = await verifier(citingMeta, citedMeta, evidenceUrl);
	}
	const autoVerified = Boolean(verdict?.verified && verdict?.deterministic);

	let proposalId: number | undefined;
	if (!existingProposal) {
		const inserted = (await db.query<{ id: string }>(
			`INSERT INTO open_index.citation_proposals
			   (citing_id, cited_id, relation, evidence_url, note, proposed_by, agent, status, verification, reviewed_by, reviewed_at)
			 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, CASE WHEN $8 = 'verified' THEN now() ELSE NULL END)
			 RETURNING id::text AS id`,
			[
				citingId, citedId, relation, evidenceUrl, note, voter.login, voter.agent,
				autoVerified ? 'verified' : 'pending',
				JSON.stringify(verdict ?? {}),
				autoVerified ? 'delphi-auto' : '',
			],
		)).rows[0];
		proposalId = Number(inserted.id);
	} else if (autoVerified) {
		await db.query(
			`UPDATE open_index.citation_proposals
			 SET status = 'verified', verification = $1::jsonb, reviewed_by = 'delphi-auto', reviewed_at = now()
			 WHERE id = $2 AND status = 'pending'`,
			[JSON.stringify(verdict ?? {}), Number(existingProposal.id)],
		);
	}

	if (autoVerified && citingMeta && citedMeta) {
		await upsertVerifiedCitationEdge(db, {
			citingId,
			citingSource: citingMeta.source,
			citedId,
			relation,
			sameGroup: sameGroupRecords(citingMeta, citedMeta),
			eligible: verdict?.eligible ?? true,
			evidenceUrl,
			extractor: 'proposal+auto',
			context: note || verdict?.evidence_snippet || '',
			citedAt: citingMeta.published,
		});
	}

	// If this is a reproduction claim with structured details, also record a reproduction entry for side-by-side comparison.
	if (hasReproDetails) {
		await upsertCommunityReproduction(db, {
			citedId, citingId, libraryId, evidenceUrl, coverage, outcome, discrepancy, compute, runtime, verdict, voter,
			verified: autoVerified,
		});
	}

	if (autoVerified) {
		return {
			status: 'verified', ...(proposalId !== undefined ? { id: proposalId } : {}), citing_id: citingId, cited_id: citedId, relation,
			message: `Verified against source evidence and linked ${citingId} (${relation}) to ${citedId}.`,
		};
	}

	return {
		status: 'proposed', ...(proposalId !== undefined ? { id: proposalId } : {}), citing_id: citingId, cited_id: citedId, relation,
		message: proposalId !== undefined
			? `Proposal #${proposalId} recorded for verification (${citingId} -> ${citedId}).`
			: `Additional reproduction artifact recorded as unverified (${citingId} -> ${citedId}); link a merged PR or committed file anchored to ${citingId} naming ${citedId} to verify automatically.`,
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
		const metaMap = await loadRecordMeta(db, [row.citing_id, row.cited_id]);
		const citing = metaMap.get(row.citing_id);
		const cited = metaMap.get(row.cited_id);
		await upsertVerifiedCitationEdge(db, {
			citingId: row.citing_id,
			citingSource: citing?.source ?? row.citing_id.split('/')[0],
			citedId: row.cited_id,
			relation: row.relation,
			sameGroup: Boolean(citing && cited && sameGroupRecords(citing, cited)),
			eligible: opts.eligible ?? true,
			evidenceUrl: row.evidence_url,
			extractor: 'proposal+human',
			context: row.note,
			citedAt: citing?.published ?? null,
		});
		if (row.relation === 'reproduces') {
			await db.query(
				'UPDATE open_index.reproductions SET verified = true, updated_at = now() WHERE target_id = $1 AND source_record_id = $2',
				[row.cited_id, row.citing_id],
			);
		}
	}

	return { id: Number(row.id), status: decision, citing_id: row.citing_id, cited_id: row.cited_id, relation: row.relation };
}
