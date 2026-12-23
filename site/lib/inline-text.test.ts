import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { inlineText, plainText } from './inline-text.ts';

const html = (text: string) => renderToStaticMarkup(createElement('span', null, inlineText(text)));

test('inlineText renders Markdown emphasis, bold, code, links, and strips heading prefixes while keeping math intact', () => {
	assert.equal(
		html("Furstenberg's `times p, times q` conjectures"),
		'<span>Furstenberg&#x27;s <code>times p, times q</code> conjectures</span>',
	);
	assert.equal(
		html('**Recovered question.** If \\(X\\) is smooth, compare **\\(\\Delta\\)-resolutions.**'),
		'<span><strong>Recovered question.</strong> If \\(X\\) is smooth, compare <strong>\\(\\Delta\\)-resolutions.</strong></span>',
	);
	assert.equal(
		html('## Plain-Language Summary Atlas of **Euclid’s *Elements*, Books I–IX** (**275 propositions**)'),
		'<span>Plain-Language Summary Atlas of <strong>Euclid’s <em>Elements</em>, Books I–IX</strong> (<strong>275 propositions</strong>)</span>',
	);
	assert.equal(
		html('Knowing *what* a feature responds to and *Truly Subquadratic 3SUM*.'),
		'<span>Knowing <em>what</em> a feature responds to and <em>Truly Subquadratic 3SUM</em>.</span>',
	);
	assert.equal(
		html('Use `--cluster` and `reproduce_1801_05825.py` with [the queue](https://example.org/q).'),
		'<span>Use <code>--cluster</code> and <code>reproduce_1801_05825.py</code> with the queue.</span>',
	);
});

test('inlineText converts LaTeX text commands, GitHub math, quotes, and en-dashes without breaking math or identifiers', () => {
	assert.equal(
		html('Accounting \\emph{only} for CO$_2$ in \\texttt{arXiv:2612.12347} and ``kroneckerien\'\'.'),
		'<span>Accounting <em>only</em> for CO$_2$ in <code>arXiv:2612.12347</code> and “kroneckerien”.</span>',
	);
	assert.equal(
		html('The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $`\\Re s\\gt 7/8`$'),
		'<span>The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $\\Re s\\gt 7/8$</span>',
	);
	assert.equal(
		html('The rainbow Turán number $\\mathrm{ex}^*_k(n, H)$ and $\\pi^*_k(H)$ for Leray--Hopf.'),
		'<span>The rainbow Turán number $\\mathrm{ex}^*_k(n, H)$ and $\\pi^*_k(H)$ for Leray–Hopf.</span>',
	);
	// Identifiers with underscores and C*-algebras must stay plain text.
	assert.equal(
		html('github/LionSR__gaussianx and github/org__repo on C*-algebras with L_1, L_infty'),
		'<span>github/LionSR__gaussianx and github/org__repo on C*-algebras with L_1, L_infty</span>',
	);
});

test('inlineText isolates currency dollars so MathJax does not pair them as inline math', () => {
	assert.equal(
		html('Erdős Problem #41 ($500 prize) and #1191 ($1,000 prize) with $1 - 3 \\times 10^{-5}$'),
		'<span>Erdős Problem #41 (<span class="tex2jax_ignore">$</span>500 prize) and #1191 (<span class="tex2jax_ignore">$</span>1,000 prize) with $1 - 3 \\times 10^{-5}$</span>',
	);
});

test('plainText strips Markdown and LaTeX text commands while keeping hyphens, math, and inequalities', () => {
	assert.equal(
		plainText("Furstenberg's `times p, times q` conjectures"),
		"Furstenberg's times p, times q conjectures",
	);
	assert.equal(
		plainText('The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $`\\Re s\\gt 7/8`$'),
		'The Quasi-Riemann Hypothesis: A Zero-Free Half-Plane $\\Re s\\gt 7/8$',
	);
	assert.equal(
		plainText('## Summary: **human-AI** study of $C_{18} < 4.979$ and \\emph{3-SAT}'),
		'Summary: human-AI study of $C_{18} < 4.979$ and 3-SAT',
	);
	assert.equal(
		plainText('**Winding number forces universal synchronisation**'),
		'Winding number forces universal synchronisation',
	);
	assert.equal(
		plainText('** Spaced bold title **'),
		'Spaced bold title',
	);
	assert.equal(
		plainText('Calculating the floor of y**(1/m)'),
		'Calculating the floor of y**(1/m)',
	);
	assert.equal(
		plainText("\\textbf{A \\textit{b}-Mass Function in Melrose's \\textit{b}-Geometry} (D\\`ebes-Deschamps, R.~Clark)"),
		"A b-Mass Function in Melrose's b-Geometry (Dèbes-Deschamps, R. Clark)",
	);
	assert.equal(
		html('Transform\n\n```math\nF_{jk}=\\tfrac12\n```'),
		'<span>Transform\n\n$$F_{jk}=\\tfrac12$$</span>',
	);
});
