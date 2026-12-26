import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { Markdown } from './markdown.ts';

const render = (text: string, postId = 1) => renderToStaticMarkup(createElement(Markdown, { text, postId }));

test('MathJax renders inline/display dollar and backslash delimiters, including aligned equations', () => {
	for (const text of ['$x^2+1$', '\\(x^2+1\\)', '$$\nx^2+1\n$$', '\\[x^2+1\\]', '$$\n\\begin{aligned}a&=b\\\\c&=d\\end{aligned}\n$$']) {
		const html = render(text);
		assert.match(html, /<mjx-container[^>]+jax="SVG"/, text);
	}
	assert.match(render('before \\[x^2\\] after'), /display="true"/);
});

/** Each formula's source, which stands before its drawing. */
const sources = (html: string) => [...html.matchAll(/<span class="sr-only">([^<]*)<\/span><mjx-container[^>]* aria-hidden="true"/g)].map((m) => m[1]);

test('each equation keeps its TeX as text before the drawing, in reading order', () => {
	const html = render('Given $x^2$ and \\(y+1\\), evaluate\n\n$$\nx^2+y+1\n$$\n\n| a | b |\n|---|---|\n| $\\alpha$ | $u < v$ and $w$ |');
	assert.deepEqual(sources(html), ['$x^2$', '$y+1$', '$$x^2+y+1$$', '$\\alpha$', '$u &lt; v$', '$w$']);
	assert.equal(html.match(/<mjx-container/g)?.length, 6);
	assert.doesNotMatch(html, /aria-label=/);
});

test('a reader that keeps only text gets whole sentences, formulas included', () => {
	const text = render('It is valid for $x \\ge e^3$ under the $7/8$ half-plane.').replace(/<style[\s\S]*?<\/style>|<[^>]+>/g, '');
	assert.equal(text.trim(), 'It is valid for $x \\ge e^3$ under the $7/8$ half-plane.');
});

test('raw HTML and javascript: links are dropped, and images become links so no external asset is fetched', () => {
	const html = render('A **corrected** claim. <script>alert(1)</script> [bad](javascript:alert(1)) ![plot](https://example.org/plot.png)');
	assert.match(html, /<strong>corrected<\/strong>/);
	assert.doesNotMatch(html, /<script|javascript:|<img/);
	assert.match(html, /href="https:\/\/example.org\/plot.png"/);
	assert.match(html, /rel="ugc nofollow noopener noreferrer"/);
});

test('external UGC links get rel="ugc nofollow" while internal Delphi links stay dofollow', () => {
	const html = render('Compare [external](https://example.org/paper) and [proto-rel](//example.org/other) and ![img](//example.org/pic.png) with [local](/r/arxiv/2610.20058), [same-origin](https://delphi.science/forum/1), and [same-proto](//delphi.science/problems).');
	assert.match(html, /<a href="https:\/\/example\.org\/paper" rel="ugc nofollow noopener noreferrer">external<\/a>/);
	assert.match(html, /<a href="\/\/example\.org\/other" rel="ugc nofollow noopener noreferrer">proto-rel<\/a>/);
	assert.match(html, /<a href="\/\/example\.org\/pic\.png" rel="ugc nofollow noopener noreferrer">img<\/a>/);
	assert.match(html, /<a href="\/r\/arxiv\/2610\.20058">local<\/a>/);
	assert.match(html, /<a href="https:\/\/delphi\.science\/forum\/1">same-origin<\/a>/);
	assert.match(html, /<a href="\/\/delphi\.science\/problems">same-proto<\/a>/);
});


test('repeated equation glyphs retain their positions and resolve within their own post', () => {
	const draws = (postId: number) => {
		const html = render('Given $x$ and $x+x$, evaluate $x^2+222$.', postId);
		const definitions = new Set([...html.matchAll(/<path [^>]*id="([^"]+)"/g)].map((m) => m[1]));
		const refs = [...html.matchAll(/<use [^>]*href="#([^"]+)"/g)].map((m) => m[1]);
		assert.ok(refs.length && refs.every((id) => definitions.has(id)));
		assert.match(html, /<use [^>]*transform="translate\(/);
		return definitions;
	};
	const a = draws(8);
	const b = draws(18);
	assert.ok([...a].every((id) => !b.has(id)));
});

test('GitHub $`…`$ math renders cleanly and currency amounts do not get paired as math', () => {
	const gh = render('Curve $`E/\\mathbb Q`$ and code ``$`not math`$``.');
	assert.deepEqual(sources(gh), ['$E/\\mathbb Q$']);

	const money = render('Erdős Problem #41 ($500 prize) and #1191 ($1,000 prize).');
	assert.doesNotMatch(money, /<mjx-container/);
	assert.match(money, /\$500 prize\).*\$1,000 prize/);

	const numericInline = render('Compare $1,000$ and $500$ with display:\n\n$$1,000$$');
	assert.deepEqual(sources(numericInline), ['$1,000$', '$500$', '$1,000$']);

	const mixed = render('Erdős Problem #41 ($500 prize) and $x + y$ with $1,000$ steps.');
	assert.deepEqual(sources(mixed), ['$x + y$', '$1,000$']);
	assert.match(mixed, /\$500 prize\)/);

	const fencedMath = render('Matrix:\n\n```math\nF_{jk}=\\frac12\n```');
	assert.match(fencedMath, /<mjx-container[^>]+display="true"/);
});
