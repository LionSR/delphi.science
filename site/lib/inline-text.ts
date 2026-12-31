// Math-aware inline Markdown & LaTeX text renderer for titles, abstracts, excerpts, and summaries.
// Pure TypeScript (createElement) so node --test can exercise it without a JSX loader.
import { createElement, Fragment, type ReactNode } from 'react';
import { mathToText } from './readable-math.ts';

const CURRENCY_RE = /^\$(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w^_/\\])|\d+(?:\.\d+)?[kKmMbB](?!\w)|\d+(?:\.\d+)?\s+(?:prize|bounty|USD|reward|dollars?|million|billion|thousand)\b)/;
const LINK_URL_RE = /^(?:https?:\/\/|mailto:|\/|#)/i;
const LATEX_CMD_RE = /^\\(emph|textit|textbf|texttt|textrm|textsf|textsc|href|url)\{/;
const WORD_CHAR_RE = /[\p{L}\p{N}]/u;
const IDENT_CHAR_RE = /[\p{L}\p{N}/.-]/u;

const isEscaped = (s: string, at: number): boolean => {
	let count = 0;
	for (let i = at - 1; i >= 0 && s[i] === '\\'; i--) count++;
	return count % 2 === 1;
};

const LATEX_ACCENTS: Record<string, Record<string, string>> = {
	'`': { a: 'à', e: 'è', i: 'ì', o: 'ò', u: 'ù', A: 'À', E: 'È', I: 'Ì', O: 'Ò', U: 'Ù' },
	"'": { a: 'á', e: 'é', i: 'í', o: 'ó', u: 'ú', y: 'ý', c: 'ć', n: 'ń', s: 'ś', z: 'ź', A: 'Á', E: 'É', I: 'Í', O: 'Ó', U: 'Ú', Y: 'Ý', C: 'Ć', N: 'Ń', S: 'Ś', Z: 'Ź' },
	'^': { a: 'â', e: 'ê', i: 'î', o: 'ô', u: 'û', A: 'Â', E: 'Ê', I: 'Î', O: 'Ô', U: 'Û' },
	'"': { a: 'ä', e: 'ë', i: 'ï', o: 'ö', u: 'ü', y: 'ÿ', A: 'Ä', E: 'Ë', I: 'Ï', O: 'Ö', U: 'Ü' },
	'~': { a: 'ã', n: 'ñ', o: 'õ', A: 'Ã', N: 'Ñ', O: 'Õ' },
	'=': { a: 'ā', e: 'ē', i: 'ī', o: 'ō', u: 'ū', A: 'Ā', E: 'Ē', I: 'Ī', O: 'Ō', U: 'Ū' },
	H: { o: 'ő', u: 'ű', O: 'Ő', U: 'Ű' },
	v: { c: 'č', s: 'š', z: 'ž', r: 'ř', e: 'ě', n: 'ň', C: 'Č', S: 'Š', Z: 'Ž', R: 'Ř' },
	c: { c: 'ç', C: 'Ç', s: 'ş', S: 'Ş' },
};

/** Normalizes GitHub $`…`$ inline math, fenced ```math blocks, and strips stray ATX heading markers. */
export function normalizeInlineSource(s: unknown): string {
	return String(s ?? '')
		.replace(/```math[ \t]*\n([\s\S]*?)\n```/g, (_, m: string) => `$$${m.trim()}$$`)
		.replace(/\$`([^`]+)`\$/g, (_, m: string) => `$${m}$`)
		.replace(/(^|\n)#{1,6}[ \t]+(?=\S)/g, '$1');
}

/** Finds the end index (exclusive) of a math span starting at `start`, or -1 if unclosed / not math. */
function findMathEnd(s: string, start: number): number {
	if (s.startsWith('$$', start) && !isEscaped(s, start)) {
		for (let i = start + 2; i < s.length - 1; i++) {
			if (s[i] === '$' && s[i + 1] === '$' && !isEscaped(s, i)) return i + 2;
		}
		return -1;
	}
	if (s.startsWith('\\[', start) && !isEscaped(s, start)) {
		for (let i = start + 2; i < s.length - 1; i++) {
			if (s[i] === '\\' && s[i + 1] === ']' && !isEscaped(s, i)) return i + 2;
		}
		return -1;
	}
	if (s.startsWith('\\(', start) && !isEscaped(s, start)) {
		for (let i = start + 2; i < s.length - 1; i++) {
			if (s[i] === '\\' && s[i + 1] === ')' && !isEscaped(s, i)) return i + 2;
		}
		return -1;
	}
	if (s[start] === '$' && s[start + 1] !== '$' && !isEscaped(s, start)) {
		const slice = s.slice(start);
		const numericMath = /^\$\d[\d.,]*\$(?!\d)/.exec(slice);
		if (numericMath) return start + numericMath[0].length;
		if (CURRENCY_RE.test(slice)) return -1;
		const openHasSpace = /\s/.test(s[start + 1] ?? '');
		for (let i = start + 1; i < s.length; i++) {
			if (s[i] === '\n') return -1;
			if (s[i] === '$' && !isEscaped(s, i)) {
				if (s[i + 1] === '$') continue;
				// A closing $ cannot immediately precede a digit (as in `($1,000`) or follow space unless the opener did.
				if (/\d/.test(s[i + 1] ?? '')) continue;
				if (!openHasSpace && /\s/.test(s[i - 1] ?? '')) continue;
				if (i === start + 1) return -1;
				return i + 1;
			}
		}
		return -1;
	}
	return -1;
}

/** Returns the index of an unclosed math opener (`$`, `$$`, `\(`, `\[`) at the tail of `s`, or -1 if balanced. */
export function unclosedMathStart(s: string): number {
	let i = 0;
	while (i < s.length) {
		if ((s.startsWith('$$', i) || s.startsWith('\\[', i) || s.startsWith('\\(', i)) && !isEscaped(s, i)) {
			const end = findMathEnd(s, i);
			if (end < 0) return i;
			i = end;
			continue;
		}
		if (s[i] === '$' && !isEscaped(s, i)) {
			if (CURRENCY_RE.test(s.slice(i))) {
				i++;
				continue;
			}
			const end = findMathEnd(s, i);
			if (end < 0) {
				// Standalone currency like `$500` without a closing `$` is literal text, not unclosed math.
				if (/^\$\d/.test(s.slice(i)) && !/^\$\d[\d.,]*(?:\\|[_^{}=<>+\-*/])/.test(s.slice(i))) {
					i++;
					continue;
				}
				return i;
			}
			i = end;
			continue;
		}
		i++;
	}
	return -1;
}

/** Reads `{…}` starting at `openBrace` with balanced nested braces; returns `[inner, nextIndex]` or null. */
function readBraced(s: string, openBrace: number): [string, number] | null {
	if (s[openBrace] !== '{') return null;
	let depth = 0;
	for (let i = openBrace; i < s.length; i++) {
		if (s[i] === '\\' && i + 1 < s.length) {
			i++;
			continue;
		}
		if (s[i] === '{') depth++;
		else if (s[i] === '}') {
			depth--;
			if (depth === 0) return [s.slice(openBrace + 1, i), i + 1];
		}
	}
	return null;
}

/** Reads `[label](url)` starting at `start` (handling balanced parens in URLs); returns `[label, url, nextIndex]` or null. */
function readMarkdownLink(s: string, start: number): [string, string, number] | null {
	if (s[start] !== '[') return null;
	let bracketDepth = 0;
	let closeBracket = -1;
	for (let i = start; i < s.length; i++) {
		if (s[i] === '\\' && i + 1 < s.length) {
			i++;
			continue;
		}
		if (s[i] === '[') bracketDepth++;
		else if (s[i] === ']') {
			bracketDepth--;
			if (bracketDepth === 0) {
				closeBracket = i;
				break;
			}
		}
	}
	if (closeBracket < 0 || s[closeBracket + 1] !== '(') return null;
	let parenDepth = 0;
	let closeParen = -1;
	for (let i = closeBracket + 1; i < s.length; i++) {
		if (s[i] === '\\' && i + 1 < s.length) {
			i++;
			continue;
		}
		if (s[i] === '(') parenDepth++;
		else if (s[i] === ')') {
			parenDepth--;
			if (parenDepth === 0) {
				closeParen = i;
				break;
			}
		}
	}
	if (closeParen < 0) return null;
	const label = s.slice(start + 1, closeBracket);
	const url = s.slice(closeBracket + 2, closeParen).trim();
	if (!label || !LINK_URL_RE.test(url)) return null;
	return [label, url, closeParen + 1];
}

/** Whether a math span can start at `i`: `$`, `\(` or `\[`. */
const opensMath = (s: string, i: number) => (s[i] === '$' || (s[i] === '\\' && (s[i + 1] === '(' || s[i + 1] === '['))) && !isEscaped(s, i);

/** Finds closing `delim` (`**`, `__`, or `*`) outside math and code spans, starting at `from`. */
function findClosingDelim(s: string, from: number, delim: '**' | '__' | '*'): number {
	let i = from;
	while (i < s.length) {
		if (opensMath(s, i)) {
			const end = findMathEnd(s, i);
			if (end > 0) {
				i = end;
				continue;
			}
		}
		if (s[i] === '`' && s[i + 1] !== '`') {
			const close = s.indexOf('`', i + 1);
			if (close > i + 1) {
				i = close + 1;
				continue;
			}
		}
		if (s.startsWith(delim, i) && !isEscaped(s, i)) {
			const prev = s[i - 1] ?? '';
			const next = s[i + delim.length] ?? '';
			if (delim === '*') {
				if (prev !== '*' && next !== '*' && !/\s/.test(prev) && !WORD_CHAR_RE.test(next)) return i;
			} else if (delim === '__') {
				if (prev !== '_' && next !== '_' && !/\s/.test(prev) && !IDENT_CHAR_RE.test(next)) return i;
			} else {
				if (prev !== '*' && next !== '*' && (!/\s/.test(prev) || !WORD_CHAR_RE.test(next))) return i;
			}
		}
		i++;
	}
	return -1;
}

/** Typography tweaks for plain prose segments (outside math and code). */
function typographize(text: string): string {
	return text
		// A TeX dash between words, as in Leray--Hopf.
		.replace(/(?<=\p{L})--(?=\p{L})/gu, '–')
		// LaTeX non-breaking space tie, e.g. `R.~Clark` or `Theorem~1`.
		.replace(/(?<=[.\p{L}])~(?=\p{L}|\d)/gu, '\u00a0')
		// LaTeX text-mode accents: \`e, \'e, \"o, \^o, \~n, \={a}, \H{o}, \v{c}, \c{c}.
		.replace(/\\([`'^"~=])\{?([A-Za-z])\}?|\\([Hvc])\{([A-Za-z])\}/g, (full, a1: string, ch1: string, a2: string, ch2: string) => {
			const acc = a1 || a2;
			const ch = ch1 || ch2;
			return LATEX_ACCENTS[acc]?.[ch] ?? full;
		})
		// LaTeX double quotes ``word'' (or mismatched ``word") -> “word”.
		.replace(/``([^`'\n"]+)(?:''|")/g, '“$1”');
}

type Token =
	| { kind: 'text'; value: string }
	| { kind: 'math'; value: string }
	| { kind: 'currency-dollar' }
	| { kind: 'code'; value: string }
	| { kind: 'strong'; children: Token[] }
	| { kind: 'em'; children: Token[] };

function tokenize(s: string, depth = 0): Token[] {
	const tokens: Token[] = [];
	let buf = '';
	const flush = () => {
		if (!buf) return;
		tokens.push({ kind: 'text', value: typographize(buf) });
		buf = '';
	};

	let i = 0;
	while (i < s.length) {
		// 1. Math spans: preserved verbatim for MathJax.
		if (opensMath(s, i)) {
			const end = findMathEnd(s, i);
			if (end > 0) {
				flush();
				tokens.push({ kind: 'math', value: s.slice(i, end) });
				i = end;
				continue;
			}
			// Standalone currency `$500` / `$1,000`: keep `$` out of MathJax's pairing scanner.
			if (s[i] === '$' && (CURRENCY_RE.test(s.slice(i)) || /^\$\d/.test(s.slice(i)))) {
				flush();
				tokens.push({ kind: 'currency-dollar' });
				i++;
				continue;
			}
		}

		// 2. LaTeX double quotes ``…'' or ``…" (must precede single-backtick code).
		if (s.startsWith('``', i)) {
			const endQuotes = /^``([^`\n"]+)(?:''|")/.exec(s.slice(i));
			if (endQuotes) {
				buf += `“${endQuotes[1]}”`;
				i += endQuotes[0].length;
				continue;
			}
		}

		// 3. Inline code `…`
		if (s[i] === '`' && s[i + 1] !== '`' && !isEscaped(s, i)) {
			const close = s.indexOf('`', i + 1);
			if (close > i + 1 && !s.slice(i + 1, close).includes('\n')) {
				flush();
				tokens.push({ kind: 'code', value: s.slice(i + 1, close) });
				i = close + 1;
				continue;
			}
		}

		// 4. LaTeX text-mode commands (\emph{…}, \textbf{…}, \texttt{…}, \href{url}{label}, etc.)
		if (s[i] === '\\' && !isEscaped(s, i)) {
			const cmd = LATEX_CMD_RE.exec(s.slice(i));
			if (cmd) {
				const name = cmd[1];
				const first = readBraced(s, i + name.length + 1);
				if (first) {
					const [arg1, after1] = first;
					if (name === 'href') {
						const second = readBraced(s, after1);
						if (second) {
							flush();
							tokens.push(...tokenize(second[0], depth + 1));
							i = second[1];
							continue;
						}
					} else if (name === 'texttt' || name === 'url') {
						flush();
						tokens.push({ kind: 'code', value: arg1 });
						i = after1;
						continue;
					} else if (name === 'textbf') {
						flush();
						tokens.push({ kind: 'strong', children: depth < 4 ? tokenize(arg1, depth + 1) : [{ kind: 'text', value: arg1 }] });
						i = after1;
						continue;
					} else if (name === 'emph' || name === 'textit') {
						flush();
						tokens.push({ kind: 'em', children: depth < 4 ? tokenize(arg1, depth + 1) : [{ kind: 'text', value: arg1 }] });
						i = after1;
						continue;
					} else {
						flush();
						tokens.push(...(depth < 4 ? tokenize(arg1, depth + 1) : [{ kind: 'text' as const, value: arg1 }]));
						i = after1;
						continue;
					}
				}
			}
		}

		// 5. Markdown links [label](url) -> render label (never emits nested <a> inside title links).
		if (s[i] === '[' && !isEscaped(s, i)) {
			const link = readMarkdownLink(s, i);
			if (link) {
				flush();
				tokens.push(...(depth < 4 ? tokenize(link[0], depth + 1) : [{ kind: 'text' as const, value: link[0] }]));
				i = link[2];
				continue;
			}
		}

		// 6. Bold **…** (including `** … **` with interior spaces when not an infix operator like `y**(1/m)`) and word-bounded __…__
		if (
			depth < 4 &&
			s.startsWith('**', i) &&
			!isEscaped(s, i) &&
			s[i - 1] !== '*' &&
			s[i + 2] !== '*' &&
			!(WORD_CHAR_RE.test(s[i - 1] ?? '') && /\s/.test(s[i + 2] ?? ''))
		) {
			const close = findClosingDelim(s, i + 2, '**');
			if (close > i + 2) {
				const inner = s.slice(i + 2, close).trim();
				if (inner) {
					flush();
					tokens.push({ kind: 'strong', children: tokenize(inner, depth + 1) });
					i = close + 2;
					continue;
				}
			}
		}
		if (
			depth < 4 &&
			s.startsWith('__', i) &&
			!isEscaped(s, i) &&
			!IDENT_CHAR_RE.test(s[i - 1] ?? '') &&
			!/\s/.test(s[i + 2] ?? '') &&
			s[i + 2] !== '_'
		) {
			const close = findClosingDelim(s, i + 2, '__');
			if (close > i + 2) {
				flush();
				tokens.push({ kind: 'strong', children: tokenize(s.slice(i + 2, close), depth + 1) });
				i = close + 2;
				continue;
			}
		}

		// 7. Italic *…*
		if (
			depth < 4 &&
			s[i] === '*' &&
			s[i + 1] !== '*' &&
			!isEscaped(s, i) &&
			!WORD_CHAR_RE.test(s[i - 1] ?? '') &&
			!/\s/.test(s[i + 1] ?? '')
		) {
			const close = findClosingDelim(s, i + 1, '*');
			if (close > i + 1) {
				flush();
				tokens.push({ kind: 'em', children: tokenize(s.slice(i + 1, close), depth + 1) });
				i = close + 1;
				continue;
			}
		}

		buf += s[i];
		i++;
	}

	flush();
	return tokens;
}

function renderTokens(tokens: Token[], keyPrefix = ''): ReactNode[] {
	return tokens.map((tok, idx) => {
		const key = `${keyPrefix}${idx}`;
		switch (tok.kind) {
			case 'text':
			case 'math':
				return tok.value;
			case 'currency-dollar':
				return createElement('span', { key, className: 'tex2jax_ignore' }, '$');
			case 'code':
				return createElement('code', { key }, tok.value);
			case 'strong':
				return createElement('strong', { key }, ...renderTokens(tok.children, `${key}-`));
			case 'em':
				return createElement('em', { key }, ...renderTokens(tok.children, `${key}-`));
		}
	});
}

function tokensToPlain(tokens: Token[], math = (tex: string) => tex): string {
	return tokens.map((tok) => {
		switch (tok.kind) {
			case 'math':
				return math(tok.value);
			case 'text':
			case 'code':
				return tok.value;
			case 'currency-dollar':
				return '$';
			case 'strong':
			case 'em':
				return tokensToPlain(tok.children, math);
		}
	}).join('');
}

/** Renders inline Markdown and LaTeX text commands while keeping TeX math verbatim for MathJax.
 * Returns a plain string when no inline markup or currency dollar needs element wrappers. */
export function inlineText(s: unknown): ReactNode {
	const raw = normalizeInlineSource(s);
	if (!raw) return '';
	const tokens = tokenize(raw);
	if (tokens.every((t) => t.kind === 'text' || t.kind === 'math')) {
		return tokens.map((t) => (t as { value: string }).value).join('');
	}
	return createElement(Fragment, null, ...renderTokens(tokens));
}

/** Strips inline Markdown and LaTeX text commands to clean plain text (for <title>, OG, JSON-LD, meta tags). */
export function plainText(s: unknown): string {
	const raw = normalizeInlineSource(s);
	if (!raw) return '';
	return tokensToPlain(tokenize(raw)).replace(/\s+/g, ' ').trim();
}

/** Plain text for people to read where nothing typesets TeX: page titles, search results and link previews. */
export const readableText = (s: unknown): string => tokensToPlain(tokenize(normalizeInlineSource(s)), (tex) => {
	const text = mathToText(tex);
	return /^(?:\$\$|\\\[)/.test(tex) ? ` ${text} ` : text;
}).replace(/\s+/g, ' ').trim();
