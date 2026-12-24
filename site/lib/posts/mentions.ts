// Extracts and normalizes record mentions (bare IDs, URLs, and shorthand identifiers) from post and vote-note text.
import { pathOf } from '#lib/records/named.ts';
import { decodeSegment } from '#lib/view.ts';

const URL_RE = /https?:\/\/[^\s<>"'()[\]{}]+/g;
const ARXIV_PREFIX_RE = /\barxiv:\s*(\d{4}\.\d{4,5}|[a-z][a-z0-9-]*(?:\.[a-z-]+)?\/\d{7})(?:v\d+)?\b/gi;
const ARXIV_DOI_RE = /\b10\.48550\/arxiv\.(\d{4}\.\d{4,5}|[a-z][a-z0-9-]*(?:\.[a-z-]+)?\/\d{7})(?:v\d+)?\b/gi;
const IACR_PREFIX_RE = /\b(?:eprint|iacr):\s*(\d{4})\/(\d+)\b/gi;
const OLD_ARXIV_BARE_RE = /\barxiv\/([a-z][a-z0-9-]*(?:\.[a-z-]+)?\/\d{7})(?:v\d+)?\b/gi;
const ID_RE = /\b[a-z][a-z0-9-]*\/[^\s<>"'()[\]{},;/]+/g;

const stripUrlTrailing = (s: string) => s.replace(/[.,;:!?`]+$/, '');
const stripIdTrailing = (s: string) => s.replace(/[.:!?`*]+$/, '');

/** Normalizes an arXiv identifier (new YYMM.NNNNN or legacy archive[.sub]/NNNNNNN) to `arxiv/<id>`. */
function canonicalArxivId(raw: string): string | null {
	const clean = raw.trim().replace(/\.pdf$/i, '').replace(/v\d+$/i, '');
	if (/^\d{4}\.\d{4,5}$/.test(clean)) return `arxiv/${clean}`;
	const sub = clean.match(/^([a-z][a-z0-9-]*)\.[a-z-]+\/(\d{7})$/i);
	if (sub) return `arxiv/${sub[1].toLowerCase()}/${sub[2]}`;
	const old = clean.match(/^([a-z][a-z0-9-]*)\/(\d{7})$/i);
	if (old) return `arxiv/${old[1].toLowerCase()}/${old[2]}`;
	return null;
}

/** Maps a stripped HTTP(S) URL (without trailing punctuation) to its canonical Delphi record ID(s). */
function normalizeMentionUrl(rawUrl: string): string[] {
	const base = rawUrl.replace(/[?#].*$/, '').replace(/\/+$/, '');
	const arxiv = base.match(/^https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf|html)\/([\w./-]+)$/i);
	if (arxiv) {
		const id = canonicalArxivId(arxiv[1]);
		return id ? [id] : [];
	}
	const iacr = base.match(/^https?:\/\/(?:www\.)?eprint\.iacr\.org\/(\d{4})\/(\d+)(?:\.pdf)?$/i);
	if (iacr) return [`iacr/${iacr[1]}__${iacr[2]}`];
	const hexagon = base.match(/^https?:\/\/(?:www\.)?hexagonmath\.org\/(?:abs|pdf)\/([\w.-]+)$/i);
	if (hexagon) return [`hexagon/${hexagon[1].replace(/\.pdf$/i, '').replace(/v\d+$/i, '')}`];
	const aixiv = base.match(/^https?:\/\/(?:www\.)?aixiv\.online\/(?:abs|pdf)\/([\w.-]+)$/i);
	if (aixiv) return [`aixiv-online/${aixiv[1].replace(/\.pdf$/i, '').replace(/v\d+$/i, '')}`];
	const cryptoNote = base.match(/^https?:\/\/(?:www\.)?github\.com\/anthropics\/crypto-notes\/(?:tree|blob)\/[^/]+\/notes\/([^/?#]+)(?:\/.*)?$/i);
	if (cryptoNote) {
		const folder = decodeSegment(cryptoNote[1]);
		return folder && folder !== '.' && folder !== '..' ? [`anthropic-crypto-notes/${folder}`] : [];
	}
	if (/^https?:\/\/(?:www\.)?delphi\.science(?:\/|$)/i.test(base)) {
		const rec = base.match(/^https?:\/\/(?:www\.)?delphi\.science\/(?:r|id)\/([^/?#]+)\/([^?#]+)$/i);
		if (!rec) return [];
		const prefix = decodeSegment(rec[1]);
		const suffix = decodeSegment(rec[2]).replace(/\.txt$/i, '');
		if (!prefix || !suffix || suffix.endsWith('/citations')) return [];
		const out = new Set<string>([`${prefix}/${suffix}`]);
		if (prefix === 'arxiv') {
			const norm = canonicalArxivId(suffix);
			if (norm) out.add(norm);
		} else if (prefix === 'doi' && suffix.includes('/')) {
			out.add(`doi/${suffix.replaceAll('/', '__')}`);
		}
		return [...out];
	}
	const doi = base.match(/^https?:\/\/(?:dx\.)?doi\.org\/(10\.\S+)$/i);
	if (doi) {
		const value = decodeSegment(doi[1]);
		const arxivDoi = value.match(/^10\.48550\/arxiv\.(.+)$/i);
		if (arxivDoi) {
			const id = canonicalArxivId(arxivDoi[1]);
			return id ? [id] : [];
		}
		const zenodoDoi = value.match(/^10\.5281\/zenodo\.(\d+)$/i);
		if (zenodoDoi) return [`zenodo/${zenodoDoi[1]}`];
		const encoded = `doi/${value.replaceAll('/', '__')}`;
		const lower = encoded.toLowerCase();
		return lower === encoded ? [encoded] : [encoded, lower];
	}
	const other = pathOf(base);
	return other ? [other] : [];
}

/** Extracts candidate Delphi record IDs and raw URLs referenced in `body`. */
export function extractMentionTargets(body: string): { ids: string[]; urls: string[] } {
	const ids = new Set<string>();
	const urls = new Set<string>();

	for (const m of body.matchAll(URL_RE)) {
		const url = stripUrlTrailing(m[0]);
		if (!url) continue;
		urls.add(url);
		const base = url.replace(/[?#].*$/, '').replace(/\/+$/, '');
		if (base && base !== url) urls.add(base);
		for (const id of normalizeMentionUrl(url)) ids.add(id);
	}
	for (const m of body.matchAll(ARXIV_PREFIX_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) ids.add(id);
	}
	for (const m of body.matchAll(ARXIV_DOI_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) ids.add(id);
	}
	for (const m of body.matchAll(IACR_PREFIX_RE)) ids.add(`iacr/${m[1]}__${m[2]}`);
	for (const m of body.matchAll(OLD_ARXIV_BARE_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) ids.add(id);
	}
	for (const m of body.matchAll(ID_RE)) {
		const id = stripIdTrailing(m[0]);
		if (!id) continue;
		const after = body.slice(m.index + id.length);
		if (id.startsWith('arxiv/') && /^\/\d{7}\b/.test(after)) continue;
		ids.add(id);
	}
	return { ids: [...ids], urls: [...urls] };
}

export type MentionSpan = { start: number; end: number; raw: string; ids: string[]; urls: string[] };

/** Non-overlapping mention spans in `body`, sorted by position, for inline auto-linking of trusted-checked records. */
export function mentionSpans(body: string): MentionSpan[] {
	const candidates: MentionSpan[] = [];
	const push = (start: number, raw: string, ids: string[], urls: string[] = []) => {
		if (!raw || (!ids.length && !urls.length)) return;
		candidates.push({ start, end: start + raw.length, raw, ids, urls });
	};
	for (const m of body.matchAll(URL_RE)) {
		const raw = stripUrlTrailing(m[0]);
		if (!raw) continue;
		const base = raw.replace(/[?#].*$/, '').replace(/\/+$/, '');
		const urls = base && base !== raw ? [raw, base] : [raw];
		push(m.index, raw, normalizeMentionUrl(raw), urls);
	}
	for (const m of body.matchAll(ARXIV_PREFIX_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) push(m.index, m[0], [id]);
	}
	for (const m of body.matchAll(ARXIV_DOI_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) push(m.index, m[0], [id]);
	}
	for (const m of body.matchAll(IACR_PREFIX_RE)) push(m.index, m[0], [`iacr/${m[1]}__${m[2]}`]);
	for (const m of body.matchAll(OLD_ARXIV_BARE_RE)) {
		const id = canonicalArxivId(m[1]);
		if (id) push(m.index, m[0], [id]);
	}
	for (const m of body.matchAll(ID_RE)) {
		const raw = stripIdTrailing(m[0]);
		if (raw) push(m.index, raw, [raw]);
	}
	// Earlier start wins; on ties, longer span wins (so URLs and legacy arXiv IDs beat inner fragments).
	candidates.sort((a, b) => a.start - b.start || b.end - a.end);
	const out: MentionSpan[] = [];
	let cursor = 0;
	for (const span of candidates) {
		if (span.start < cursor) continue;
		out.push(span);
		cursor = span.end;
	}
	return out;
}
