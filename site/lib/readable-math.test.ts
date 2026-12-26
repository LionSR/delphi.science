import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readableText } from './inline-text.ts';
import { mathToText } from './readable-math.ts';

test('mathematics in titles reads without TeX', () => {
	for (const [tex, text] of [
		['$\\Re s\\gt 7/8$', 'Re s > 7/8'],
		['$2^{o(n)}$', '2^(o(n))'],
		['$x^{2}+y_{10} \\leq \\frac{1}{2}$', 'x²+y₁₀ ≤ 1/2'],
		['$\\mathbb{R}^n \\to \\mathbb Z$', 'ℝⁿ → ℤ'],
		['\\(\\operatorname{SL}_2(\\mathbb{F}_p)\\)', 'SL₂(𝔽_p)'],
		['$\\left\\{ \\sqrt{x+1} \\right\\}$', '{ √(x+1) }'],
		['$\\frac{\\log N}{N^{1/2}}$', '(log N)/(N^(1/2))'],
		['$\\frac{ {a}+b}{\\mathrm{lcm}(a,b)}$', '(a+b)/(lcm(a,b))'],
		['$\\frac 1 2\\binom{2m}{m}$', '1/2(2m choose m)'],
		['$C^*$', 'C*'],
		['$\\sum_{m=1}^{n}a_m^2$', '∑ₘ₌₁ⁿ aₘ²'],
		['$\\sum_{m=1}^{n} a_m$', '∑ₘ₌₁ⁿ aₘ'],
		['$\\sum_{p}x_p$', '∑_p x_p'],
		['$\\mathcal N_1,\\dots,\\mathcal{N}_n$', 'N₁,…,Nₙ'],
		['$\\hat H \\mathbf\\alpha + \\mathcal {F}$', 'H α + F'],
		['${n \\choose k}\\to\\infty$', 'n choose k → ∞'],
	]) assert.equal(mathToText(tex), text);
	assert.equal(readableText('A $2^{n}$ bound for **SAT**, with a $500 prize'), 'A 2ⁿ bound for SAT, with a $500 prize');
	assert.equal(readableText('of the form$$n^2$$where'), 'of the form n² where');
	assert.equal(readableText('Two proofs of the Riemann hypothesis'), 'Two proofs of the Riemann hypothesis');
});
