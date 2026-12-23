// Reads a submitted link's metadata from its source (arXiv, GitHub, DOI, Zenodo, or a public web page),
// following the harvester's rules in sources.py so ids match what `index.py add` stores.
import { isBlockedHost, publicWebTarget, readPublicWeb, RetrievalError, webKey, type SourceTransport } from '#lib/moderation/source-fetch.ts';
import { check, type Entry, type Item } from '#lib/api/schema.ts';
import { decodeEntities, truncate, xmlTags } from '#lib/view.ts';
import { divisionOf, isNamedSubject } from './taxonomy.ts';
import blocklist from './blocklist.json' with { type: 'json' };

export class NotFound extends Error {}

// General developer tooling, packaging, sandbox, build-system, and single-author AI paper-mill GitHub owners/repos (shared via blocklist.json).
const BLOCKED_GH_OWNERS = new Set([...blocklist.dev_infra_owners, ...blocklist.venue_github_owners]);
const BLOCKED_GH_REPOS = new Set([...blocklist.dev_infra_repos, ...blocklist.blocked_lean_repos]);

function isBlockedGithubRepo(link: string): boolean {
	const m = link.match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?(?:[/?#].*)?$/i)
		?? link.match(/^(?!10\.\d)([\w.-]+)\/([\w.-]+)$/);
	if (!m) return false;
	const owner = m[1].toLowerCase();
	const repo = `${owner}/${m[2].toLowerCase()}`;
	return BLOCKED_GH_OWNERS.has(owner) || BLOCKED_GH_REPOS.has(repo);
}

// Mostly-pseudoscience or single-author AI paper-mill venues (blocklist.json) and blocked GitHub accounts/repos.
const BLOCKED_VENUE_META_RE = new RegExp(`\\b(?:${blocklist.venue_metadata_patterns.join('|')})\\b`, 'i');

export function blocked(link: string) {
	const url = link.trim();
	if (isBlockedGithubRepo(url)) return true;
	let host = '';
	try { host = new URL(url.includes('://') ? url : `https://${url}`).hostname.toLowerCase(); } catch { return false; }
	return isBlockedHost(host);
}

/** Rejects cross-deposits (e.g. Zenodo records or DOIs) minted by blocked single-author AI paper factories. */
export function blockedMetadata(entry: { url?: string; repo?: string; title?: string; authors?: unknown; summary?: string }): boolean {
	if (entry.url && blocked(entry.url)) return true;
	if (entry.repo && blocked(entry.repo)) return true;
	const authors = Array.isArray(entry.authors) ? entry.authors.join(' ; ') : String(entry.authors ?? '');
	return BLOCKED_VENUE_META_RE.test(authors)
		|| BLOCKED_VENUE_META_RE.test(entry.summary ?? '')
		|| BLOCKED_VENUE_META_RE.test(entry.title ?? '');
}

const USER_AGENT = 'delphi/0.1 (+https://github.com/LionSR/delphi.science; metadata only)';
const SUMMARY_CHARS = 600;

// GitHub-looking links the harvester reads with its own adapters.
const DAILY = [
	/^(?:https?:\/\/)?github\.com\/SakanaAI\/AI-Scientist\/(?:blob|tree)\/main\/example_papers\//i,
	/^(?:https?:\/\/)?github\.com\/openai\/math\/(?:blob|tree)\/main\/preprints\//i,
	/^(?:https?:\/\/)?github\.com\/anthropics\/crypto-notes\/(?:blob|tree)\/[^/]+\/notes\/\d{6}-/i,
	/^(?:https?:\/\/)?github\.com\/google-research\/google-research\/(?:blob|tree)\/[^/]+\/cogentic_research_papers\//i,
	/^(?:https?:\/\/)?github\.com\/yang-mills-group\//i,
	/^(?:https?:\/\/)?github\.com\/[\w.-]+\/[\w.-]+\/blob\/[^/]+\/(?:[\w./-]+?\/)?formalization\.yaml$/i,
];

// read gets the key, a fetch function for the source's API, the original link, and a transport for public web pages.
type Source = { name: string; patterns: RegExp[]; key?: (m: RegExpMatchArray) => string;
	read: (key: string, get: Get, link: string, transport?: SourceTransport) => Promise<Entry> };
type Get = (url: string, accept?: string) => Promise<Response>;

// ---- Text cleanup, as in sources.py ----

const clean = (text: unknown) => decodeEntities(String(text ?? '').replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
const summarize = (text: unknown) => truncate(clean(text), SUMMARY_CHARS);
const isoDate = (text: unknown) => String(text ?? '').match(/(\d{4})[-/](\d{2})[-/](\d{2})/)?.slice(1).join('-') ?? '';
const MINOR = new Set(['a', 'an', 'and', 'as', 'at', 'by', 'for', 'from', 'in', 'of', 'on', 'or', 'the', 'to', 'via', 'with']);
/** Turns an all-lowercase slug like `riemann-hypothesis` into `Riemann Hypothesis`; keeps mixed-case names like `nanoGPT` as-is. */
const repoTitle = (name: string) => {
	const words = name.replace(/[-_]+/g, ' ').trim();
	if (words !== words.toLowerCase()) return words;
	return words.split(' ').map((w, i) => (i > 0 && MINOR.has(w) ? w : w.slice(0, 1).toUpperCase() + w.slice(1))).join(' ');
};
const subject = (domain: string) => (isNamedSubject(domain) ? { subject: domain, division: divisionOf(domain) } : {});

// Drops missing fields (index.py _drop_empty).
function dropEmpty<T extends Record<string, unknown>>(o: T): T {
	for (const [k, v] of Object.entries(o)) if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) delete o[k];
	return o;
}

/** A source's fields as a schema-checked entry. */
function entry(source: string, key: string, f: Omit<Entry, 'key' | 'source'>): Entry {
	if (!clean(f.title)) throw new NotFound(`${source}/${key} has no title`);
	const e = dropEmpty({ key, source, ...f });
	check('Entry', e, `${source}/${key}`);
	return e;
}

const BOOKKEEPING = new Set(['key', 'added', 'added_by', 'refreshed', 'updated', 'version', 'license']);

/** The record served for an entry not labelled yet (index.py to_item). */
export function itemOf(e: Entry): Item {
	const fields = Object.fromEntries(Object.entries(e).filter(([k]) => !BOOKKEEPING.has(k)));
	const out = dropEmpty({
		id: `${e.source}/${e.key}`,
		...fields,
		tags: e.tags && [...new Set(e.tags)].slice(0, 10),
		category: e.source === 'github' || e.source === 'lean' || (e.source === 'zenodo' && e.domain === 'software')
			? 'library' : e.source === 'zenodo' && e.domain === 'dataset' ? 'dataset' : 'research',
		disputed: e.problem?.disputed || undefined,
		...subject(e.domain ?? ''),
	});
	check('Record', out, out.id);
	return out;
}

/** Lightweight zero-dep parser for common top-level CITATION.cff fields (title, doi, abstract, authors). */
export function parseCitationCff(text: string): { title?: string; authors?: string[]; doi?: string; summary?: string } {
	const unquote = (s: string) => s.trim().replace(/^(['"])([\s\S]*)\1$/, '$2').trim();
	const lines = text.split(/\r?\n/);
	let title = '', doi = '', summary = '';
	const authors: string[] = [];
	let inAuthors = false;
	let cur: Record<string, string> | null = null;
	const flushAuthor = () => {
		if (!cur) return;
		const full = cur.name || [cur['given-names'], cur['name-particle'], cur['family-names'], cur['name-suffix']].filter(Boolean).join(' ');
		if (clean(full)) authors.push(clean(full));
		cur = null;
	};
	for (const raw of lines) {
		if (/^\s*#/.test(raw) || !raw.trim()) continue;
		const top = raw.match(/^([a-zA-Z0-9_-]+):\s*(.*)$/);
		if (top) {
			flushAuthor();
			const [, key, val] = top;
			inAuthors = key === 'authors';
			if (key === 'title' && val && !title) title = clean(unquote(val));
			else if (key === 'doi' && val && !doi) doi = unquote(val).replace(/^https?:\/\/doi\.org\//i, '');
			else if (key === 'abstract' && val && !/^[\|>][-+]?$/.test(val.trim()) && !summary) summary = summarize(unquote(val));
			continue;
		}
		if (inAuthors) {
			const item = raw.match(/^\s*-\s*([a-zA-Z0-9_-]+):\s*(.*)$/);
			if (item) {
				flushAuthor();
				cur = { [item[1]]: unquote(item[2]) };
			} else if (cur) {
				const kv = raw.match(/^\s+([a-zA-Z0-9_-]+):\s*(.*)$/);
				if (kv) cur[kv[1]] = unquote(kv[2]);
			}
		}
	}
	flushAuthor();
	return { ...(title ? { title } : {}), ...(authors.length ? { authors } : {}), ...(doi ? { doi } : {}), ...(summary ? { summary } : {}) };
}

// ---- The sources ----

const SOURCES: Source[] = [
	{
		name: 'arxiv',
		patterns: [/^(?:https?:\/\/)?(?:www\.)?arxiv\.org\/(?:abs|pdf|html)\/([\w./-]+?)(?:v\d+)?(?:\.pdf)?\/?$/, /^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$/],
		async read(key, get) {
			const feed = await (await get(`https://export.arxiv.org/api/query?id_list=${encodeURIComponent(key)}`)).text();
			const e = xmlTags(feed, 'entry').find((x) => xmlTags(x, 'title').length);
			if (!e) throw new NotFound(`arXiv:${key}`);
			const id = (xmlTags(e, 'id')[0] ?? '').trim().split('/abs/').pop()!.replace(/v\d+$/, '');
			const domain = e.match(/<arxiv:primary_category[^>]*term="([^"]+)"/)?.[1] ?? '';
			return entry('arxiv', id, {
				url: `https://arxiv.org/abs/${id}`, title: clean(xmlTags(e, 'title')[0]),
				authors: xmlTags(e, 'author').map((a) => clean(xmlTags(a, 'name')[0])).filter(Boolean), summary: summarize(xmlTags(e, 'summary')[0]), domain,
				tags: [...e.matchAll(/<category[^>]*term="([^"]+)"/g)].map((m) => m[1]), published: isoDate(xmlTags(e, 'published')[0]),
			});
		},
	},
	{
		name: 'iacr',
		patterns: [/^(?:https?:\/\/)?(?:www\.)?eprint\.iacr\.org\/(\d{4}\/\d+)(?:\.pdf)?\/?$/i, /^(?:iacr|eprint):(\d{4}\/\d+)$/i],
		key: (m) => m[1].replace('/', '__'),
		async read(key, get) {
			const ep = key.replace('__', '/');
			const xml = await (await get(`https://eprint.iacr.org/oai?verb=GetRecord&metadataPrefix=oai_dc&identifier=${encodeURIComponent(`oai:eprint.iacr.org:${ep}`)}`)).text();
			const err = xml.match(/<error\s+code="([^"]+)"[^>]*>([\s\S]*?)<\/error>/i);
			if (err) {
				if (err[1] === 'idDoesNotExist') throw new NotFound(`iacr/${key}`);
				throw new Error(`IACR OAI-PMH error (${err[1]}): ${clean(err[2])}`);
			}
			const rec = xmlTags(xml, 'record')[0] ?? '';
			if (!rec || /<header\b[^>]*status="deleted"/i.test(rec)) throw new NotFound(`iacr/${key}`);
			const dates = xmlTags(rec, 'dc:date').map((d) => d.trim()).filter(Boolean).sort();
			const tags = [...new Set(xmlTags(rec, 'dc:subject').map((s) => clean(s)).filter(Boolean))].slice(0, 12);
			const license = xmlTags(rec, 'dc:rights').map((s) => clean(s)).find(Boolean) ?? '';
			return entry('iacr', key, {
				url: `https://eprint.iacr.org/${ep}`,
				pdf: `https://eprint.iacr.org/${ep}.pdf`,
				title: clean(xmlTags(rec, 'dc:title').join(' ')),
				authors: xmlTags(rec, 'dc:creator').map((a) => clean(a)).filter(Boolean),
				summary: summarize(xmlTags(rec, 'dc:description').join(' ')),
				domain: 'cs.CR',
				tags,
				published: isoDate(dates[0] ?? ''),
				updated: isoDate(dates.at(-1) ?? ''),
				...(license ? { license } : {}),
			});
		},
	},
	{
		name: 'aixiv-online',
		patterns: [/^(?:https?:\/\/)?(?:www\.)?aixiv\.online\/(?:abs|pdf|api\/v1\/papers)\/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?\/?$/i, /^aixiv-online:(\d{4}\.\d{4,5})(?:v\d+)?$/i],
		async read(key, get) {
			const d = await (await get(`https://aixiv.online/api/v1/papers/${encodeURIComponent(key)}`, 'application/json')).json();
			if (d.kind !== 'native') {
				throw new Error('This aiXiv entry is mirrored from another archive; submit the original arXiv, Hexagon, or Zenodo link instead.');
			}
			const aid = String(d.aixiv_id || key).replace(/v\d+$/i, '');
			const repoObj = d.repository && typeof d.repository === 'object' ? d.repository as { url?: string; verified?: boolean } : null;
			const rawRepo = typeof repoObj?.url === 'string' ? repoObj.url.trim() : '';
			const repoUrl = /^https?:\/\//i.test(rawRepo) ? rawRepo : '';
			const proc = d.ai_process && typeof d.ai_process === 'object' ? d.ai_process as { models?: string; contribution_level?: string } : null;
			const rawModels = typeof proc?.models === 'string' ? proc.models.split(',').map((s) => clean(s)).filter(Boolean) : [];
			const nonModels = /^(?:python|lean(?:\s|$)|mathlib(?:\s|$)|julia|mathematica|sage|sagemath|rust|c\+\+|coq|isabelle)/i;
			const aiModels = rawModels.filter((m) => !nonModels.test(m)).slice(0, 10);
			const hasLean = rawModels.some((m) => /\blean\b/i.test(m)) || Boolean(d.lean_formalization);
			const contrib = clean(proc?.contribution_level);
			const isAiGen = ['ai-authored', 'ai-discovered', 'ai-derived'].includes(contrib.toLowerCase());
			const verMatch = String(d.latest_version ?? '').match(/(\d+)/);
			const tags = [
				...(Array.isArray(d.categories) ? d.categories.map((c: unknown) => clean(c)).filter(Boolean) : []),
				...(typeof d.msc_class === 'string' && clean(d.msc_class) ? [`msc:${clean(d.msc_class)}`] : []),
			];
			return entry('aixiv-online', aid, {
				url: clean(d.url) || `https://aixiv.online/abs/${aid}`,
				pdf: clean(d.pdf_url) || `https://aixiv.online/pdf/${aid}`,
				...(repoUrl ? { repo: repoUrl } : {}),
				title: clean(d.title),
				authors: Array.isArray(d.authors) ? d.authors.map((a: unknown) => clean(a)).filter(Boolean) : [],
				summary: summarize(d.abstract),
				domain: clean(d.primary_category),
				tags: [...new Set(tags)].slice(0, 12),
				published: isoDate(d.published),
				updated: isoDate(d.updated_at),
				...(verMatch ? { version: Number(verMatch[1]) } : {}),
				...(clean(d.license) ? { license: clean(d.license) } : {}),
				...(aiModels.length ? { ai_models: aiModels } : {}),
				...(contrib ? { authorship: contrib } : {}),
				...(isAiGen ? { origin: 'ai-generated' } : {}),
				...(hasLean ? { formalized: true } : {}),
				...(d.withdrawn ? { withdrawn: true } : {}),
			});
		},
	},
	{
		name: 'zenodo',
		patterns: [/^(?:https?:\/\/)?zenodo\.org\/(?:records?|doi\/10\.5281\/zenodo\.)\/?(\d+)/, /^(?:https?:\/\/doi\.org\/)?10\.5281\/zenodo\.(\d+)$/],
		async read(key, get) {
			const d = await (await get(`https://zenodo.org/api/records/${key}`, 'application/json')).json();
			const m = d.metadata ?? {};
			return entry('zenodo', String(d.id), {
				url: d.links?.self_html ?? `https://zenodo.org/records/${d.id}`, title: clean(m.title),
				authors: (m.creators ?? []).map((c: { name?: string }) => clean(c.name)).filter(Boolean), summary: summarize(m.description),
				tags: m.keywords ?? [], domain: m.resource_type?.type ?? '', published: isoDate(m.publication_date),
			});
		},
	},
	{
		name: 'github',
		patterns: [/^(?:https?:\/\/)?github\.com\/([\w.-]+\/[\w.-]+?)(?:\.git)?(?:\/.*)?$/, /^(?!10\.\d)([\w.-]+\/[\w.-]+)$/],
		key: (m) => m[1].replace('/', '__'),
		async read(key, get) {
			const d = await (await get(`https://api.github.com/repos/${key.replace('__', '/')}`, 'application/vnd.github+json')).json();
			if (d.private) throw new NotFound(key);
			const files = await get(`https://api.github.com/repos/${d.full_name}/contents/`, 'application/vnd.github+json')
				.then(async (r) => new Set<string>((await r.json()).map((f: { name: string }) => f.name)), () => new Set<string>());
			const branch = String(d.default_branch || 'main');
			const cff: ReturnType<typeof parseCitationCff> = files.has('CITATION.cff')
				? await get(`https://raw.githubusercontent.com/${d.full_name}/${branch}/CITATION.cff`, 'text/plain')
					.then(async (r) => parseCitationCff(await r.text()), () => ({}))
				: {};
			const manifestFile = files.has('reproduction.yaml') ? 'reproduction.yaml' : files.has('mission.yaml') ? 'mission.yaml' : '';
			const isLean = files.has('lakefile.toml') || files.has('lakefile.lean') || String(d.language ?? '').toLowerCase() === 'lean';
			const forkOf = String(d.parent?.full_name || d.template_repository?.full_name || '');
			const repoOwner = String(d.owner?.login || '').toLowerCase();
			return entry('github', d.full_name.replace('/', '__'), {
				url: d.html_url, repo: d.html_url,
				title: cff.title || repoTitle(String(d.name)),
				authors: cff.authors?.length ? cff.authors : [d.owner?.login],
				summary: summarize(d.description) || cff.summary,
				tags: d.topics ?? [], published: isoDate(d.created_at), stars: d.stargazers_count ?? 0,
				agent_ready: files.has('AGENTS.md') || files.has('CLAUDE.md') || Boolean(manifestFile),
				citation_cff: files.has('CITATION.cff'),
				...(isLean ? { formalized: true } : {}),
				...(cff.doi ? { doi: cff.doi } : {}),
				...(forkOf ? { fork_of: forkOf } : {}),
				...(repoOwner ? { repo_owner: repoOwner } : {}),
				...(manifestFile ? { reproduction_manifest: manifestFile } : {}),
			});
		},
	},
	{
		name: 'doi',
		patterns: [/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:)?(10\.\d{4,9}\/\S+)$/],
		key: (m) => m[1].replaceAll('/', '__'),
		async read(key, get) {
			const doi = key.replaceAll('__', '/');
			const d = await (await get(`https://doi.org/${encodeURI(doi)}`, 'application/vnd.citationstyles.csl+json')).json();
			const parts: number[] = d.issued?.['date-parts']?.[0] ?? [];
			return entry('doi', key, {
				url: `https://doi.org/${doi}`, title: clean(Array.isArray(d.title) ? d.title[0] : d.title),
				authors: (d.author ?? []).map((a: { given?: string; family?: string; literal?: string }) => clean(`${a.given ?? ''} ${a.family ?? ''}`) || clean(a.literal)),
				summary: summarize(d.abstract), domain: d.type ?? '',
				published: parts.length === 3 ? parts.map((p) => String(p).padStart(2, '0')).join('-') : '',
			});
		},
	},
];

// Any other public HTTPS page, keyed by its canonical URL (sources.py Web).
const WEB: Source = {
	name: 'web',
	patterns: [],
	async read(_key, _get, link, transport) {
		try {
			const e = await readPublicWeb(link.trim(), transport);
			check('Entry', e, `web/${e.key}`);
			return e;
		} catch (error) {
			if (error instanceof RetrievalError && error.status === 'not_found') throw new NotFound(link);
			throw error;
		}
	},
};

/** The record id a link would have, if the site reads its source; null if it does not. */
export function detect(link: string): { source: Source; key: string } | null {
	const url = link.trim();
	if (DAILY.some((p) => p.test(url))) return null;
	for (const source of SOURCES) {
		for (const p of source.patterns) {
			const m = url.match(p);
			if (m) return { source, key: source.key ? source.key(m) : m[1] };
		}
	}
	try {
		const { canonical } = publicWebTarget(url);
		return { source: WEB, key: webKey(canonical) };
	} catch { return null; }
}

/** Whether the input could be a link or a bare id: one word of at most 2,000 characters. */
export const looksLikeLink = (link: string) => /^\S{1,2000}$/.test(link.trim());

/** Reads the record's entry from its source. Throws NotFound when it does not exist or is not public. */
export async function resolve(link: string, fetcher: typeof fetch = fetch, webTransport?: SourceTransport): Promise<Entry | null> {
	const hit = detect(link);
	if (!hit) return null;
	const get: Get = async (url, accept) => {
		const headers: Record<string, string> = { 'User-Agent': USER_AGENT, ...(accept ? { Accept: accept } : {}) };
		if (url.startsWith('https://api.github.com/') && process.env.GITHUB_TOKEN) headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;
		const r = await fetcher(url, { headers, redirect: 'follow', signal: AbortSignal.timeout(15000) });
		if (r.status === 404 || r.status === 410) throw new NotFound(url);
		if (!r.ok) throw new Error(`HTTP ${r.status} from ${new URL(url).host}`);
		return r;
	};
	return hit.source.read(hit.key, get, link, webTransport);
}
