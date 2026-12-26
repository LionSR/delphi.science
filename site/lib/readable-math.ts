// TeX mathematics as a line of Unicode, for the places that cannot typeset it: page titles, search results and link previews.
const SYMBOLS: Record<string, string> = {
	alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', vartheta: 'ϑ', iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', upsilon: 'υ', phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
	Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
	le: '≤', leq: '≤', leqslant: '≤', ge: '≥', geq: '≥', geqslant: '≥', lt: '<', gt: '>', ne: '≠', neq: '≠', ll: '≪', gg: '≫', approx: '≈', sim: '∼', simeq: '≃', cong: '≅', equiv: '≡', propto: '∝', lesssim: '≲', gtrsim: '≳',
	to: '→', rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', mapsto: '↦', hookrightarrow: '↪', Rightarrow: '⇒', Leftrightarrow: '⇔', iff: '⇔', implies: '⇒',
	in: '∈', notin: '∉', subset: '⊂', subseteq: '⊆', supset: '⊃', cup: '∪', cap: '∩', setminus: '∖', emptyset: '∅', varnothing: '∅', forall: '∀', exists: '∃', neg: '¬', wedge: '∧', vee: '∨', mid: '∣',
	sum: '∑', prod: '∏', int: '∫', partial: '∂', nabla: '∇', infty: '∞', times: '×', otimes: '⊗', oplus: '⊕', boxtimes: '⊠', cdot: '·', circ: '∘', pm: '±', mp: '∓', ast: '∗', star: '⋆', dagger: '†', perp: '⊥', parallel: '∥',
	ldots: '…', dots: '…', cdots: '⋯', Re: 'Re', Im: 'Im', ell: 'ℓ', hbar: 'ℏ', aleph: 'ℵ', langle: '⟨', rangle: '⟩', lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉', prime: '′', lvert: '|', rvert: '|', lVert: '‖', rVert: '‖', quad: ' ', qquad: ' ',
};
/** Set between spaces, as TeX sets a relation. */
const RELATION = /^[≤≥<>≠≪≫≈∼≃≅≡∝≲≳→←↔↦↪⇒⇔∈∉⊂⊆⊃]$/;
const DOUBLE_STRUCK: Record<string, string> = { C: 'ℂ', E: '𝔼', F: '𝔽', H: 'ℍ', N: 'ℕ', P: 'ℙ', Q: 'ℚ', R: 'ℝ', T: '𝕋', Z: 'ℤ' };
const RAISED: Record<string, string> = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '+': '⁺', '-': '⁻', '−': '⁻', '=': '⁼', '(': '⁽', ')': '⁾', n: 'ⁿ', i: 'ⁱ' };
const LOWERED: Record<string, string> = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉', '+': '₊', '-': '₋', '−': '₋', '=': '₌', '(': '₍', ')': '₎', i: 'ᵢ', j: 'ⱼ', n: 'ₙ', m: 'ₘ', k: 'ₖ' };

/** A script in Unicode where every character has one, otherwise after its ^ or _ and in brackets when long. */
function script(mark: '^' | '_', body: string): string {
	const text = body.trim();
	const table = mark === '^' ? RAISED : LOWERED;
	const chars = [...text];
	if (chars.every((c) => c in table)) return chars.map((c) => table[c]).join('');
	if (mark === '^' && /^[*∗⋆†′]+$/.test(text)) return text.replaceAll('∗', '*');
	return chars.length > 1 ? `${mark}(${text})` : mark + text;
}

/** `$\zeta(1/2+it) \le t^{\varepsilon}$` as "ζ(1/2+it) ≤ t^ε". Commands it does not know keep their name. */
export function mathToText(tex: string): string {
	let s = tex.replace(/^(?:\$\$?|\\\(|\\\[)|(?:\$\$?|\\\)|\\\])$/g, '')
		.replace(/\\(?:left|right|big|Big|bigg|Bigg|displaystyle|textstyle|limits|nolimits)(?![A-Za-z])/g, '')
		.replace(/\\[,;:! ]|~/g, ' ')
		.replace(/\\([{}])/g, (_, brace: string) => (brace === '{' ? '\u0001' : '\u0002'))
		.replace(/\\\|/g, '‖')
		.replace(/\\mathbb\s*(?:\{([A-Z])\}|([A-Z]))/g, (_, a?: string, b?: string) => DOUBLE_STRUCK[(a ?? b)!] ?? (a ?? b)!)
		.replace(/\\[dt]?frac\s*([A-Za-z\d])\s*([A-Za-z\d])/g, '$1/$2')
		// A font or an accent on one letter, as in \mathcal N. With braces it is read below.
		.replace(/\\(?:math(?:cal|frak|scr|rm|bf|sf|it|tt|bb)|boldsymbol|bm|(?:wide)?(?:hat|tilde)|bar|vec|dot|ddot)(?![A-Za-z])\s*(?!\s*\{)/g, '')
		.replace(/\\([A-Za-z]+)(\s*)/g, (full, name: string, space: string) => {
			if (!Object.hasOwn(SYMBOLS, name)) return full;
			return RELATION.test(SYMBOLS[name]) ? ` ${SYMBOLS[name]} ` : SYMBOLS[name] + space;
		});
	// From the innermost braces outwards. Other commands and bare braces go last, so that a fraction keeps both its arguments.
	for (let before = ''; before !== s;) {
		before = s;
		s = s.replace(/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (_, a: string, b: string) => [a, b].map((x) => (/^[\p{L}\p{N}]*$/u.test(x.trim()) ? x.trim() : `(${x.trim()})`)).join('/'))
			.replace(/\\[dt]?binom\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, '($1 choose $2)')
			.replace(/\\sqrt\s*\{([^{}]*)\}/g, (_, x: string) => (/^[\p{L}\p{N}]*$/u.test(x) ? `√${x}` : `√(${x})`))
			.replace(/([_^])\s*\{([^{}]*)\}/g, (_, mark: '^' | '_', body: string) => script(mark, body))
			.replace(/\\(?![dt]?(?:frac|binom))[A-Za-z]+\*?\s*\{([^{}]*)\}/g, '$1');
		if (before === s) s = s.replace(/\{([^{}]*)\}/, '$1');
	}
	return s.replace(/([_^])([\p{L}\p{N}*∗⋆†′])/gu, (_, mark: '^' | '_', body: string) => script(mark, body))
		// A sum stands apart from its first term.
		.replace(/([∑∏∫](?:[\u00b2\u00b3\u00b9\u1d62\u2070-\u209c\u2c7c]|[_^](?:\([^()]*\)|[\p{L}\p{N}]))+)(?=[\p{L}(])(?![\u1d62\u2070-\u209c\u2c7c])/gu, '$1 ')
		.replace(/\\([A-Za-z]+)/g, '$1').replace(/\u0001/g, '{').replace(/\u0002/g, '}').replace(/\s+/g, ' ').trim();
}
