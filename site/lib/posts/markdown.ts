// Renders untrusted forum Markdown: sanitized, then TeX typeset to SVG by MathJax with a fixed package list.
// Raw HTML is skipped and images become links.
import { createElement } from 'react';
import type { Element, Root } from 'hast';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import remarkParse from 'remark-parse';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import rehypeMathjax from 'rehype-mathjax/svg';
import { unified } from 'unified';
import { SITE } from '#lib/view.ts';

const SITE_ORIGIN = new URL(SITE).origin;

/** True for third-party web URLs (including protocol-relative //host); internal and same-origin Delphi links stay dofollow. */
function isExternalHref(href: string | undefined): boolean {
	if (!href) return false;
	try {
		const url = new URL(href, SITE);
		return (url.protocol === 'http:' || url.protocol === 'https:') && url.origin !== SITE_ORIGIN;
	} catch {
		return true;
	}
}

type Node = {
	type: string;
	value?: string;
	tagName?: string;
	properties?: Record<string, unknown>;
	data?: Record<string, unknown>;
	position?: { start: { offset?: number }; end: { offset?: number } };
	children?: Node[];
};
const VERBATIM = ['code', 'inlineCode', 'html', 'definition', 'image', 'imageReference', 'math', 'inlineMath'];
type Prepared = { markdown: string; tokens: { marker: string; value: string; display: boolean }[] };

const mathParser = unified().use(remarkParse).use(remarkGfm).use(remarkMath).freeze();

/** Replaces \\(…\\) and \\[…\\] math with markers, outside code, URLs and escaped backslashes. */
function prepareMath(text: string): Prepared {
	if (!text.includes('\\(') && !text.includes('\\[')) return { markdown: text, tokens: [] };
	const tree = mathParser.parse(text) as Node;
	const protectedRanges: [number, number][] = [];
	function visit(node: Node) {
		const start = node.position?.start.offset;
		const end = node.position?.end.offset;
		if (start !== undefined && end !== undefined) {
			if (VERBATIM.includes(node.type)) {
				protectedRanges.push([start, end]);
				return;
			}
			if (node.type === 'link' || node.type === 'linkReference') {
				// An autolink is protected whole; a [label](url) only after its label.
				if (!text.startsWith('[', start)) {
					protectedRanges.push([start, end]);
					return;
				}
				const labelEnd = node.children?.at(-1)?.position?.end.offset;
				if (labelEnd !== undefined) protectedRanges.push([labelEnd, end]);
			}
		}
		for (const child of node.children ?? []) visit(child);
	}
	visit(tree);
	const protectedAt = (at: number) => protectedRanges.some(([start, end]) => start <= at && at < end);
	const escaped = (at: number) => {
		let count = 0;
		while (at > 0 && text[--at] === '\\') count++;
		return count % 2 === 1;
	};
	let out = '';
	let prefix = 'ORIbackslashMathToken';
	while (text.includes(prefix)) prefix += 'Z';
	const tokens: Prepared['tokens'] = [];
	for (let i = 0; i < text.length; i++) {
		if (text[i] !== '\\' || escaped(i) || protectedAt(i) || !['(', '['].includes(text[i + 1])) {
			out += text[i];
			continue;
		}
		const display = text[i + 1] === '[';
		const close = display ? ']' : ')';
		let end = i + 2;
		for (; end < text.length; end++) if (text[end] === '\\' && text[end + 1] === close && !escaped(end) && !protectedAt(end)) break;
		if (end === text.length || protectedRanges.some(([start]) => i < start && start < end)) {
			out += text[i];
			continue;
		}
		const marker = `${prefix}${tokens.length}END`;
		tokens.push({ marker, value: text.slice(i + 2, end), display });
		out += marker;
		i = end + 1;
	}
	return { markdown: out, tokens };
}

/** Turns the markers back into math nodes (not $ strings, so literal dollars and containers stay intact). */
function restoreBackslashMath(prepared: Prepared) {
	return (tree: Node) => {
		if (!prepared.tokens.length) return;
		const tokenPattern = new RegExp(prepared.tokens.map((t) => t.marker).join('|'), 'g');
		const byMarker = new Map(prepared.tokens.map((t) => [t.marker, t]));
		function mathNode(value: string, display: boolean): Node {
			const code = { type: 'element', tagName: 'code', properties: { className: ['language-math', display ? 'math-display' : 'math-inline'] }, children: [{ type: 'text', value }] };
			return { type: display ? 'math' : 'inlineMath', value, data: display ? { hName: 'pre', hChildren: [code] }
				: { hName: 'code', hProperties: code.properties, hChildren: code.children } };
		}
		function walk(parent: Node) {
			if (!parent.children) return;
			parent.children = parent.children.flatMap((child): Node[] => {
				if (child.type !== 'text' || !child.value) { walk(child); return [child]; }
				const parts: Node[] = [];
				let at = 0;
				for (const match of child.value.matchAll(tokenPattern)) {
					if (match.index > at) parts.push({ type: 'text', value: child.value.slice(at, match.index) });
					const token = byMarker.get(match[0])!;
					parts.push(mathNode(token.value, token.display && parent.type === 'paragraph'));
					at = match.index + match[0].length;
				}
				if (!parts.length) return [child];
				if (at < child.value.length) parts.push({ type: 'text', value: child.value.slice(at) });
				return parts;
			});
			parent.children = parent.children.flatMap((child): Node[] => {
				if (child.type !== 'paragraph' || !child.children?.some((n) => n.type === 'math')) return [child];
				// Display math splits its paragraph.
				const blocks: Node[] = [];
				let inline: Node[] = [];
				const flush = () => {
					if (inline.length) blocks.push({ type: 'paragraph', children: inline });
					inline = [];
				};
				for (const node of child.children) {
					if (node.type === 'math') {
						flush();
						blocks.push(node);
					} else inline.push(node);
				}
				flush();
				return blocks;
			});
		}
		walk(tree);
	};
}

/** Prefixes MathJax ids per post, so a \\ref cannot resolve to an equation in another post. */
function namespaceMathIds(namespace: string) {
	return (tree: Node) => {
		const hex = (value: string) => Array.from(new TextEncoder().encode(value), (b) => b.toString(16).padStart(2, '0')).join('');
		const prefix = `ori-math-${hex(namespace)}-`;
		const ids = new Map<string, string>();
		function visit(node: Node, inside: boolean, action: (node: Node) => void) {
			const math = inside || node.tagName === 'mjx-container';
			if (math) action(node);
			for (const child of node.children ?? []) visit(child, math, action);
		}
		visit(tree, false, (node) => {
			const id = node.properties?.id;
			if (typeof id === 'string') ids.set(id, prefix + hex(id));
		});
		// Keep one drawing of each repeated glyph in this post. Only reference bare
		// paths so a transform or style on the first occurrence cannot leak to another.
		const glyphs = new Map<string, Record<string, unknown>>();
		let serial = 0;
		visit(tree, false, (node) => {
			const props = node.properties;
			if (!props) return;
			if (typeof props.id === 'string') props.id = ids.get(props.id)!;
			for (const name of ['href', 'xLinkHref']) {
				const value = props[name];
				if (typeof value !== 'string' || !value.startsWith('#')) continue;
				let id = value.slice(1);
				try {
					id = decodeURIComponent(id);
				} catch { /* keep it as written */ }
				props[name] = `#${ids.get(id) ?? `${prefix}unresolved-${hex(id)}`}`;
			}
			if (node.tagName !== 'path' || typeof props.d !== 'string' || props.d.length < 64 || props.id) return;
			const source = glyphs.get(props.d);
			if (source) {
				source.id ??= `${prefix}g${serial++}`;
				node.tagName = 'use';
				props.href = `#${source.id}`;
				delete props.d;
			} else if (Object.keys(props).every((key) => key === 'd' || key === 'dataC' || key === 'data-c')) {
				glyphs.set(props.d, props);
			}
		});
	};
}

const sanitize = {
	...defaultSchema,
	attributes: {
		...defaultSchema.attributes,
		code: [...(defaultSchema.attributes?.code ?? []), ['className', /^language-./, 'math-inline', 'math-display']],
	},
};

const mathjax: Parameters<typeof rehypeMathjax>[0] = {
	tex: {
		packages: ['base', 'ams', 'newcommand', 'noerrors', 'noundefined'],
		maxMacros: 1000,
		maxBuffer: 8192,
		tags: 'none',
		useLabelIds: false,
		processRefs: false,
		processEnvironments: false,
	},
	svg: { fontCache: 'none' },
};

/** MathJax replaces each code or pre node with an SVG container in the same position.
 * Keep the author's TeX as a text alternative when no speech label is available. */
function labeledMath() {
	const render = rehypeMathjax(mathjax);
	return (...args: Parameters<typeof render>) => {
		const formulas: { parent: Element | Root; index: number; tex: string }[] = [];
		function collect(parent: Element | Root) {
			parent.children.forEach((child, index) => {
				if (child.type !== 'element') return;
				const code = child.tagName === 'pre' ? child.children[0] : child;
				if (code?.type === 'element' && Array.isArray(code.properties.className) && code.properties.className.includes('language-math')) {
					const tex = code.children.filter((node) => node.type === 'text').map((node) => node.value).join('').trim();
					if (tex) formulas.push({ parent, index, tex });
				} else collect(child);
			});
		}
		collect(args[0]);
		render(...args);
		for (const { parent, index, tex } of formulas) {
			const container = parent.children[index];
			if (container?.type !== 'element' || container.tagName !== 'mjx-container') continue;
			const svg = container.children.find((node) => node.type === 'element' && node.tagName === 'svg');
			if (svg?.type === 'element' && !svg.properties.ariaLabelledBy) svg.properties.ariaLabel ??= tex;
		}
	};
}

export function Markdown({ text, postId }: { text: string; postId: number }) {
	const prepared = prepareMath(text);
	return createElement('div', { className: 'markdown tex2jax_ignore' }, createElement(ReactMarkdown, {
		skipHtml: true,
		remarkPlugins: [remarkGfm, remarkMath, [restoreBackslashMath, prepared]],
		rehypePlugins: [[rehypeSanitize, sanitize], labeledMath, [namespaceMathIds, String(postId)]],
		components: {
			// External links in user-generated posts carry rel="ugc nofollow" while internal links pass link equity.
			a: ({ href, children }) => createElement(
				'a',
				{
					href,
					...(isExternalHref(href) ? { rel: 'ugc nofollow noopener noreferrer' } : {}),
				},
				children,
			),
			// Images become links, so the page never fetches third-party images.
			img: ({ src, alt }) => typeof src === 'string' && src
				? createElement('a', { href: src, rel: isExternalHref(src) ? 'ugc nofollow noopener noreferrer' : 'noopener noreferrer' }, alt || 'Image')
				: createElement('span', null, alt),
		},
	}, prepared.markdown));
}
