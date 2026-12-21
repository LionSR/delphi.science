// Community- and agent-proposed citation/dependency claims and structured reproduction submissions.
// Proposals pass the fail-closed moderation gate before storage. When backed by a public evidence_url anchored to
// citing_id that deterministically references cited_id, they verify and promote synchronously on submit; otherwise
// they remain recorded as pending for `indexer/citations.py verify-proposals` or reviewer confirmation.
import type { Db } from '#lib/db.ts';
import { NotFoundError, QueryError } from '#lib/errors.ts';
import { refuseKeys, type Voter } from '#lib/accounts/keys.ts';
import { screen, type Moderator } from '#lib/moderation/moderate.ts';
import { boundedPublicText } from '#lib/moderation/source-fetch.ts';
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
	status: 'verified' | 'proposed' | 'already_cited' | 'already_proposed';
	id?: number;
	citing_id: string;
	cited_id: string;
	relation: CitationRelation;
	message: string;
};

export type RecordMeta = {
	id: string;
	source: string;
	authors: string;
	family: string;
	url: string;
	repo: string;
	repo_owner: string;
	doi: string;
	published: string | null;
	mission_urls: string[];
};

export type EvidenceVerdict = {
	verified: boolean;
	deterministic: boolean;
	method: string;
	eligible: boolean;
	evidence_snippet: string;
	checked_at: string;
};

export type EvidenceFetcher = (url: string) => Promise<{ status: number; text: string; url: string } | null>;
export type EvidenceVerifier = (citing: RecordMeta, cited: RecordMeta, evidenceUrl: string) => Promise<EvidenceVerdict>;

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

function ghRepoOf(urlOrId: string): string {
	const s = (urlOrId ?? '').trim();
	if (!s) return '';
	if (s.startsWith('github/')) {
		const parts = s.slice(7).split('__');
		return parts.length >= 2 ? `${parts[0]}/${parts.slice(1).join('__')}`.toLowerCase() : '';
	}
	const m = s.match(/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)/i);
	return m ? m[1].replace(/\.git$/i, '').toLowerCase() : '';
}

function repoOwnerOf(url: string, explicit: string): string {
	if (explicit) return explicit.toLowerCase();
	const repo = ghRepoOf(url);
	return repo ? repo.split('/', 1)[0] : '';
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

function normalizePrefixPath(pathname: string): string {
	const clean = pathname.replace(/\/+$/, '');
	return clean || '/';
}

const SHARED_ANCHOR_HOSTS = new Set(['github.com', 'raw.githubusercontent.com', 'api.github.com', 'gitlab.com', 'arxiv.org', 'doi.org', 'zenodo.org', 'huggingface.co']);
const TRUSTED_GH_ASSOCIATIONS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR']);

/** Parses a GitHub URL into its owner/repo and optional subpath (when pointing to a `/tree/<ref>/<subpath>` or `/blob/<ref>/<subpath>` directory/file in a monorepo). */
function parseGitHubLocation(rawUrl: string): { repo: string; subpath: string } | null {
	let u: URL;
	try { u = new URL(rawUrl); } catch { return null; }
	const host = u.hostname.toLowerCase();
	const parts = u.pathname.split('/').filter(Boolean);
	if (host === 'github.com' && parts.length >= 2) {
		const repo = `${parts[0]}/${parts[1].replace(/\.git$/i, '')}`.toLowerCase();
		if (parts.length === 2) return { repo, subpath: '' };
		if ((parts[2] === 'tree' || parts[2] === 'blob') && parts.length >= 5) {
			return { repo, subpath: parts.slice(4).join('/').toLowerCase() };
		}
		return null;
	}
	if (host === 'raw.githubusercontent.com' && parts.length >= 4) {
		return { repo: `${parts[0]}/${parts[1]}`.toLowerCase(), subpath: parts.slice(3).join('/').toLowerCase() };
	}
	return null;
}

/** Checks that `evidenceUrl` belongs to the citing record's own repository, paper subdirectory, or dedicated mission site (preventing spoofing with the cited paper's own URL or a sibling paper in a monorepo). */
export function isEvidenceAnchoredToCiting(citing: RecordMeta, evidenceUrl: string): boolean {
	let ev: URL;
	try { ev = new URL(evidenceUrl); } catch { return false; }
	if (ev.protocol !== 'https:') return false;
	const host = ev.hostname.toLowerCase();
	const evPath = normalizePrefixPath(ev.pathname).toLowerCase();

	// Repository-wide anchoring applies only to repository records (`github`/`lean`) or records whose dedicated `repo` URL is a repository root.
	const dedicatedRepo = (citing.source === 'github' || citing.source === 'lean')
		? (ghRepoOf(citing.id) || ghRepoOf(citing.repo) || ghRepoOf(citing.url))
		: (() => {
			const loc = citing.repo ? parseGitHubLocation(citing.repo) : null;
			return loc && !loc.subpath ? loc.repo : '';
		})();

	if (dedicatedRepo) {
		if (host === 'github.com' || host === 'raw.githubusercontent.com') {
			if (evPath === `/${dedicatedRepo}` || evPath.startsWith(`/${dedicatedRepo}/`)) return true;
		}
		if (host === 'api.github.com') {
			if (evPath === `/repos/${dedicatedRepo}` || evPath.startsWith(`/repos/${dedicatedRepo}/`)) return true;
		}
	}

	// For monorepo paper records (e.g. openai-math preprints under github.com/openai/math/tree/main/preprints/<paper>),
	// restrict GitHub blob/raw evidence strictly to that paper's own subdirectory.
	for (const srcUrl of [citing.url, citing.repo]) {
		const loc = srcUrl ? parseGitHubLocation(srcUrl) : null;
		if (!loc || !loc.subpath) continue;
		const evLoc = parseGitHubLocation(evidenceUrl);
		if (evLoc && evLoc.repo === loc.repo && (evLoc.subpath === loc.subpath || evLoc.subpath.startsWith(`${loc.subpath}/`))) {
			return true;
		}
	}

	if (citing.source === 'arxiv' && citing.id.startsWith('arxiv/')) {
		const aid = citing.id.slice(6).replace(/v\d+$/i, '').toLowerCase();
		if (host === 'arxiv.org' && new RegExp(`^/(?:abs|html)/${escapeRe(aid)}(?:v\\d+)?(?:/|$)`).test(evPath)) return true;
	}

	const anchorUrls = [citing.url, ...citing.mission_urls].filter(Boolean);
	for (const raw of anchorUrls) {
		let base: URL;
		try { base = new URL(raw); } catch { continue; }
		if (base.protocol !== 'https:' || base.hostname.toLowerCase() !== host) continue;
		const basePath = normalizePrefixPath(base.pathname).toLowerCase();
		if (basePath === '/' && !SHARED_ANCHOR_HOSTS.has(host)) return true;
		if (evPath === basePath || evPath.startsWith(`${basePath}/`)) return true;
		// For dedicated mission sub-sites such as https://sirui-lu.com/gaussianx/benchmarks/queue/, anchor at the project root (/gaussianx),
		// never loosening shared hosting domains like github.com/<owner>.
		const firstSeg = basePath.split('/').filter(Boolean)[0];
		if (firstSeg && !SHARED_ANCHOR_HOSTS.has(host) && citing.mission_urls.includes(raw) && (evPath === `/${firstSeg}` || evPath.startsWith(`/${firstSeg}/`))) return true;
	}
	return false;
}

/** Converts GitHub blob/PR/commit/repo URLs into machine-readable raw or GitHub API fetch targets. */
export function evidenceFetchTargets(evidenceUrl: string): Array<{ url: string; kind: 'raw' | 'gh_pr' | 'gh_comment' | 'gh_commit' | 'gh_repo' | 'web' }> {
	let parsed: URL;
	try { parsed = new URL(evidenceUrl); } catch { return []; }
	if (parsed.protocol !== 'https:') return [];
	const host = parsed.hostname.toLowerCase();
	const parts = parsed.pathname.split('/').filter(Boolean);

	if (host === 'github.com' && parts.length >= 2) {
		const [owner, repo, sub, ...rest] = parts;
		if (sub === 'blob' && rest.length >= 2) {
			return [{ url: `https://raw.githubusercontent.com/${owner}/${repo}/${rest.join('/')}`, kind: 'raw' }];
		}
		if (sub === 'pull' && rest[0] && /^\d+$/.test(rest[0])) {
			const targets: Array<{ url: string; kind: 'raw' | 'gh_pr' | 'gh_comment' | 'gh_commit' | 'gh_repo' | 'web' }> = [];
			const commentMatch = parsed.hash.match(/^#issuecomment-(\d+)$/i);
			if (commentMatch) {
				targets.push({ url: `https://api.github.com/repos/${owner}/${repo}/issues/comments/${commentMatch[1]}`, kind: 'gh_comment' });
			}
			targets.push({ url: `https://api.github.com/repos/${owner}/${repo}/pulls/${rest[0]}`, kind: 'gh_pr' });
			return targets;
		}
		if (sub === 'commit' && rest[0] && /^[0-9a-f]{7,40}$/i.test(rest[0])) {
			return [{ url: `https://api.github.com/repos/${owner}/${repo}/commits/${rest[0]}`, kind: 'gh_commit' }];
		}
		if (!sub) {
			return [{ url: `https://api.github.com/repos/${owner}/${repo}`, kind: 'gh_repo' }];
		}
	}
	return [{ url: parsed.origin + parsed.pathname + parsed.search, kind: host === 'raw.githubusercontent.com' ? 'raw' : 'web' }];
}

function escapeRe(s: string): string {
	return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function extractGitHubApiText(kind: 'gh_pr' | 'gh_comment' | 'gh_commit' | 'gh_repo', rawText: string): { text: string; repoMeta?: Record<string, unknown> } {
	try {
		const data = JSON.parse(rawText) as Record<string, unknown>;
		if (kind === 'gh_pr') {
			// Require upstream acceptance (merged PR) or trusted repository maintainer authorship so outsider unmerged PRs cannot auto-verify.
			const assoc = String(data.author_association ?? '').toUpperCase();
			const trusted = Boolean(data.merged || data.merged_at) || TRUSTED_GH_ASSOCIATIONS.has(assoc);
			if (!trusted) return { text: '' };
			return { text: [data.title, data.body, data.html_url].filter((x) => typeof x === 'string').join('\n') };
		}
		if (kind === 'gh_comment') {
			const assoc = String(data.author_association ?? '').toUpperCase();
			if (!TRUSTED_GH_ASSOCIATIONS.has(assoc)) return { text: '' };
			return { text: [data.body, data.html_url].filter((x) => typeof x === 'string').join('\n') };
		}
		if (kind === 'gh_commit') {
			const commit = (data.commit && typeof data.commit === 'object' ? data.commit : {}) as Record<string, unknown>;
			const files = Array.isArray(data.files)
				? (data.files as Array<Record<string, unknown>>).flatMap((f) => [f.filename, f.patch]).filter((x) => typeof x === 'string')
				: [];
			return { text: [commit.message, ...files].filter((x) => typeof x === 'string').join('\n') };
		}
		if (kind === 'gh_repo') {
			return { text: [data.description, data.homepage, data.full_name].filter((x) => typeof x === 'string').join('\n'), repoMeta: data };
		}
	} catch {
		return { text: '' };
	}
	return { text: '' };
}

/** Matches `indexer/software_citations.py::is_diverged_fork`: rejects unchanged mirror forks whose push timestamp does not exceed both creation and parent push timestamps. */
export function isDivergedFork(meta: Record<string, unknown>): boolean {
	if (!meta.fork) return true;
	const pushed = String(meta.pushed_at ?? '');
	const created = String(meta.created_at ?? '');
	const parent = (meta.parent && typeof meta.parent === 'object' ? meta.parent : {}) as Record<string, unknown>;
	const parentPushed = String(parent.pushed_at ?? '');
	if (!pushed) return false;
	if (parentPushed && pushed <= parentPushed) return false;
	if (created && pushed <= created) return false;
	return true;
}

/** Deterministically verifies whether `evidenceUrl` is anchored to `citing` and explicitly references `cited`. */
export async function verifyEvidence(
	citing: RecordMeta,
	cited: RecordMeta,
	evidenceUrl: string,
	fetchText: EvidenceFetcher = (u) => boundedPublicText(u),
): Promise<EvidenceVerdict> {
	const today = new Date().toISOString().slice(0, 10);
	if (!evidenceUrl) {
		return { verified: false, deterministic: false, method: 'no_evidence_url', eligible: true, evidence_snippet: 'No evidence URL provided.', checked_at: today };
	}
	if (!isEvidenceAnchoredToCiting(citing, evidenceUrl)) {
		return {
			verified: false, deterministic: false, method: 'unanchored_evidence_url', eligible: true,
			evidence_snippet: `Evidence URL must live under ${citing.id}'s repository, paper, or documented mission site for automatic verification.`,
			checked_at: today,
		};
	}

	const citedRepo = ghRepoOf(cited.repo) || ghRepoOf(cited.url) || ghRepoOf(cited.id);
	const citedDoi = cited.doi.trim().toLowerCase();
	const citedUrl = cited.url.trim().replace(/\/+$/, '').toLowerCase();
	const citedSuffix = cited.id.includes('/') ? cited.id.slice(cited.id.indexOf('/') + 1).toLowerCase() : cited.id.toLowerCase();
	const needles: Array<[string, RegExp | null]> = [
		['doi', citedDoi ? new RegExp(`(?<![a-z0-9])${escapeRe(citedDoi)}(?![a-z0-9_.-])`, 'i') : null],
		['github_repo', citedRepo ? new RegExp(`(?<![a-z0-9_.-])github\\.com/${escapeRe(citedRepo)}(?:\\.git)?(?![a-z0-9_.-])`, 'i') : null],
		['url', citedUrl ? new RegExp(`(?<![a-z0-9])${escapeRe(citedUrl)}(?:v\\d+)?(?![a-z0-9_.-])`, 'i') : null],
		['record_id', new RegExp(`(?<![a-z0-9/_.-])${escapeRe(cited.id.toLowerCase())}(?![a-z0-9_.-])`, 'i')],
		['arxiv_or_id', ['arxiv', 'hexagon', 'aixiv-online', 'palomar', 'app'].includes(cited.source) && citedSuffix.length >= 8
			? new RegExp(`(?<![a-z0-9])${escapeRe(citedSuffix)}(?:v\\d+)?(?![a-z0-9])`, 'i')
			: null],
	];

	for (const target of evidenceFetchTargets(evidenceUrl)) {
		const res = await fetchText(target.url);
		if (!res || res.status !== 200 || !res.text) continue;
		let text = res.text;
		let repoMeta: Record<string, unknown> | undefined;
		if (target.kind === 'gh_pr' || target.kind === 'gh_comment' || target.kind === 'gh_commit' || target.kind === 'gh_repo') {
			const extracted = extractGitHubApiText(target.kind, res.text);
			text = extracted.text;
			repoMeta = extracted.repoMeta;
		}
		if (repoMeta && citedRepo) {
			const parentObj = (repoMeta.parent ?? repoMeta.template_repository) as Record<string, unknown> | undefined;
			const parentFull = String(parentObj?.full_name ?? '').toLowerCase();
			if (parentFull && parentFull === citedRepo) {
				const diverged = isDivergedFork(repoMeta);
				return {
					verified: true, deterministic: true, method: 'github_fork', eligible: diverged,
					evidence_snippet: `GitHub parent repository matches ${parentFull} (diverged=${diverged}).`,
					checked_at: today,
				};
			}
		}
		if (!text) continue;
		for (const [kind, pattern] of needles) {
			if (!pattern) continue;
			const m = pattern.exec(text);
			if (m) {
				const snippet = text.slice(Math.max(0, m.index - 60), m.index + m[0].length + 120).replace(/\s+/g, ' ').trim().slice(0, 280);
				return {
					verified: true, deterministic: true, method: `evidence_${kind}`, eligible: true,
					evidence_snippet: snippet, checked_at: today,
				};
			}
		}
	}

	return {
		verified: false, deterministic: false, method: 'evidence_no_match', eligible: true,
		evidence_snippet: 'Fetched evidence URL did not contain a trusted deterministic identifier (DOI, arXiv/APP ID, record ID, or GitHub URL) for the target record.',
		checked_at: today,
	};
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

	const hasReproDetails = relation === 'reproduces' && Boolean(coverage || discrepancy || compute || runtime || input.outcome);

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
		const sameGroup = sameGroupRecords(citingMeta, citedMeta);
		await db.query(
			`INSERT INTO open_index.citations
			   (citing_key, citing_id, citing_source, cited_id, relation, same_group, eligible, evidence_url, extractor, confidence, context, cited_at)
			 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'proposal+auto', 1.0, $9, $10)
			 ON CONFLICT (citing_key, cited_id, relation) DO UPDATE SET
			   eligible = excluded.eligible,
			   evidence_url = coalesce(nullif(excluded.evidence_url, ''), open_index.citations.evidence_url)`,
			[
				citingId, citingId, citingMeta.source, citedId, relation,
				sameGroup, verdict?.eligible ?? true, evidenceUrl,
				(note || verdict?.evidence_snippet || '').slice(0, 280),
				citingMeta.published,
			],
		);
	}

	// If this is a reproduction claim with structured details, also record a reproduction entry for side-by-side comparison.
	if (hasReproDetails) {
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
			[citedId, citingId, libraryId ?? citingId, evidenceUrl, coverage, outcome, discrepancy, compute, runtime, JSON.stringify(verdict ? { verification: verdict } : {}), voter.login, voter.agent, autoVerified],
		);
	}

	if (autoVerified) {
		return {
			status: 'verified', ...(proposalId !== undefined ? { id: proposalId } : {}), citing_id: citingId, cited_id: citedId, relation,
			message: `Verified against upstream evidence (${verdict!.method}) and added ${citingId} -[${relation}]-> ${citedId} to the index.`,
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
