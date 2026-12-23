// Pure identity, same-group detection, URL anchoring, GitHub API extraction, and deterministic evidence verification
// for citation, dependency, and reproduction proposals.
import { boundedPublicText } from '#lib/moderation/source-fetch.ts';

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

const TWO_LETTER_NON_SURNAMES = new Set(['jr', 'sr', 'ii', 'iv', 'vi', 'et', 'al', 'dr', 'mr', 'ms', 'of', 'on', 'in', 'at', 'by', 'to', 'an', 'as', 'or', 'is', 'it', 'st']);
const GENERIC_AUTHORS = new Set(['openai', 'google', 'anthropic', 'deepmind', 'google deepmind', 'unknown', 'anonymous', 'et al', 'et al.']);
const COMMUNITY_GH_ORGS = new Set(['leanprover-community', 'leanprover', 'google-deepmind', 'google-research', 'facebookresearch', 'huggingface', 'pytorch', 'jax-ml']);
const SHARED_ANCHOR_HOSTS = new Set(['github.com', 'raw.githubusercontent.com', 'api.github.com', 'gitlab.com', 'arxiv.org', 'doi.org', 'zenodo.org', 'huggingface.co']);
const TRUSTED_GH_ASSOCIATIONS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR']);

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

export function sameGroupRecords(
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

function escapeRe(s: string): string {
	return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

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

export type EvidenceFetchKind = 'raw' | 'gh_pr' | 'gh_comment' | 'gh_commit' | 'gh_repo' | 'web';

/** Converts GitHub blob/PR/commit/repo URLs into machine-readable raw or GitHub API fetch targets. */
export function evidenceFetchTargets(evidenceUrl: string): Array<{ url: string; kind: EvidenceFetchKind }> {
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
			const targets: Array<{ url: string; kind: EvidenceFetchKind }> = [];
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

/** Matches `indexer/delphi/citations/software.py::is_diverged_fork`: rejects unchanged mirror forks whose push timestamp does not exceed both creation and parent push timestamps. */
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
		evidence_snippet: 'The evidence URL did not reference the target work’s DOI, arXiv/APP ID, Delphi ID, or GitHub URL.',
		checked_at: today,
	};
}
