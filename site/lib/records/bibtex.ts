// Reads a BibTeX entry well enough to print it as a reference. Extracted bibliographies keep the entry as written.

export type BibEntry = { title: string; authors: string; venue: string; year: string };

/** The fields of one entry, by lower-case name. A value is in braces (which nest), in quotes, or bare. */
function fields(body: string): Record<string, string> {
	const out: Record<string, string> = {};
	const name = /([A-Za-z][\w-]*)\s*=\s*/g;
	let m: RegExpExecArray | null;
	while ((m = name.exec(body))) {
		let i = name.lastIndex;
		const open = body[i];
		let value = '';
		if (open === '{' || open === '"') {
			let depth = 0;
			for (i++; i < body.length; i++) {
				const c = body[i];
				if (c === '\\') { value += c + (body[++i] ?? ''); continue; }
				if (depth === 0 && c === (open === '{' ? '}' : '"')) break;
				if (c === '{') depth++;
				else if (c === '}') depth--;
				value += c;
			}
			i++;
		} else {
			const end = body.slice(i).search(/[,}]/);
			value = end < 0 ? body.slice(i) : body.slice(i, i + end);
			i += value.length;
		}
		out[m[1].toLowerCase()] ??= value.replace(/\s+/g, ' ').trim();
		name.lastIndex = i;
	}
	return out;
}

/** Drops the braces that protect capitals, except inside $…$, where they belong to the formula. */
const plain = (s = '') => s.split(/(\$[^$]*\$)/).map((part, i) => (i % 2 ? part : part.replace(/[{}]/g, '').replaceAll('--', '–'))).join('').trim();

/** "Ribet, Kenneth A." as "Kenneth A. Ribet"; the first three names of a long list. */
function names(s = '') {
	const all = plain(s).split(/\s+and\s+/).filter(Boolean).map((n) => (n.includes(',') ? n.split(',').reverse().map((x) => x.trim()).join(' ') : n));
	return all.length > 3 ? `${all.slice(0, 3).join(', ')} et al.` : all.join(', ');
}

/** The printable parts of a BibTeX entry, or null when `raw` is not one or names no title. */
export function parseBibtex(raw: string): BibEntry | null {
	const head = raw.match(/^\s*@\w+\s*\{[^,]*,/);
	if (!head) return null;
	const f = fields(raw.slice(head[0].length));
	if (!f.title) return null;
	return { title: plain(f.title), authors: names(f.author), venue: plain(f.journal ?? f.booktitle ?? f.publisher ?? f.howpublished), year: plain(f.year) };
}
