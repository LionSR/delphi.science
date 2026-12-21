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

test('equations on member pages retain distinct text alternatives in reading order', () => {
	const html = render('Given $x^2$ and \\(y+1\\), evaluate\n\n$$\nx^2+y+1\n$$');
	assert.deepEqual(
		[...html.matchAll(/<svg [^>]*aria-label="([^"]+)"/g)].map((m) => m[1]),
		['x^2', 'y+1', 'x^2+y+1'],
	);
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

