// People and agents name a paper by its arXiv number, a DOI, a link, or its address on this site. pathOf reads those as the
// path the thing has here, without asking the database or the source. A DOI or a web page may be listed under another id, so
// those are left alone, except the DOIs of arXiv and Zenodo.
import prefixes from './prefixes.json' with { type: 'json' };

/** The links and short names of the sources whose id is in the link: patterns with the id first, and how it is stored. */
export const LINKS: Record<'arxiv' | 'iacr' | 'aixiv-online' | 'zenodo', { patterns: RegExp[]; key?: (m: RegExpMatchArray) => string }> = {
	arxiv: {
		patterns: [/^(?:https?:\/\/)?(?:www\.)?arxiv\.org\/(?:abs|pdf|html)\/([\w./-]+?)(?:v\d+)?(?:\.pdf)?\/?$/, /^(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$/],
	},
	iacr: {
		patterns: [/^(?:https?:\/\/)?(?:www\.)?eprint\.iacr\.org\/(\d{4}\/\d+)(?:\.pdf)?\/?$/i, /^(?:iacr|eprint):(\d{4}\/\d+)$/i],
		key: (m) => m[1].replace('/', '__'),
	},
	'aixiv-online': {
		patterns: [/^(?:https?:\/\/)?(?:www\.)?aixiv\.online\/(?:abs|pdf|api\/v1\/papers)\/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?\/?$/i, /^aixiv-online:(\d{4}\.\d{4,5})(?:v\d+)?$/i],
	},
	zenodo: {
		patterns: [/^(?:https?:\/\/)?zenodo\.org\/(?:records?|doi\/10\.5281\/zenodo\.)\/?(\d+)/, /^(?:https?:\/\/doi\.org\/)?10\.5281\/zenodo\.(\d+)$/],
	},
};

// Until 2007 an arXiv id was the archive and seven digits. Other sources number their records in the same way (zenodo/1234567).
const ARCHIVES = 'acc-phys|adap-org|alg-geom|ao-sci|astro-ph|atom-ph|bayes-an|chao-dyn|chem-ph|cmp-lg|comp-gas|cond-mat|cs|dg-ga|funct-an|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math|math-ph|mtrl-th|nlin|nucl-ex|nucl-th|patt-sol|physics|plasm-ph|q-alg|q-bio|quant-ph|solv-int|supr-con';
const ARXIV = new RegExp(`^(?:arxiv[:/]\\s*)?(?:(\\d{4}\\.\\d{4,5})|(${ARCHIVES})(?:\\.[a-z]{2})?(/\\d{7}))(?:v\\d+)?$`, 'i');
const HERE = /^(?:https?:\/\/)?(?:www\.)?delphi\.science\/+([^?#]*)/i;

const decoded = (text: string) => { try { return decodeURIComponent(text); } catch { return text; } };

/** The path that `text` names in another spelling: arXiv:2610.20058v2, https://arxiv.org/abs/2610.20058, a page of this
 * site. Null when it is a path already, or names nothing this function knows. */
export function pathOf(text: string): string | null {
	// A URL that was itself sent as a path arrives with one slash after the colon.
	const given = text.trim().replace(/^(https?):\/+/i, '$1://');
	const cited = given.endsWith('/citations') ? pathOf(given.slice(0, -'/citations'.length)) : null;
	if (cited) return `${cited}/citations`;
	const here = given.match(HERE)?.[1] ?? (given.startsWith('r/') ? given : null);
	if (here !== null) {
		const path = decoded(here).replace(/^(?:r|txt|id|api\/v1\/(?:records|get))\//, '').replace(/\/+$/, '').replace(/\.txt$/, '');
		return pathOf(path) ?? path;
	}
	const name = given.replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/i, '').replace(/^10\.48550\/arxiv\./i, 'arxiv:');
	const arxiv = name.match(ARXIV);
	if (arxiv) return other(given, `arxiv/${arxiv[1] ?? `${arxiv[2].toLowerCase()}${arxiv[3]}`}`);
	// The repository itself. A file in it may be a record of its own.
	const repo = name.match(/^(?:(?:https?:\/\/)?(?:www\.)?github\.com|github)\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/i);
	if (repo && !repo[1].includes('__')) return `github/${repo[1]}__${repo[2]}`;
	for (const [source, { patterns, key }] of Object.entries(LINKS)) {
		const m = patterns.map((p) => name.match(p)).find(Boolean);
		if (m) return `${source}/${key ? key(m) : m[1]}`;
	}
	return null;
}
const other = (given: string, path: string) => (path === given ? null : path);

/** The query that finds the one record `q` names, when it is an id or a link and nothing else; null for any other query. */
export function idQuery(q: string): string | null {
	const path = pathOf(q) ?? q.trim();
	return /^[^\s"]+$/.test(path) && path.includes('/') && path.split('/')[0] in prefixes.prefixes && !path.endsWith('/citations') ? `id:"${path}"` : null;
}
