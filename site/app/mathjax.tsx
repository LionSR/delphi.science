'use client';

import Script from 'next/script';
import { useEffect, useState } from 'react';

// Titles and abstracts use inline TeX ($…$); GitHub's $`…`$ is rewritten to $…$ before rendering.
const MATHJAX = `window.MathJax = {
 loader: { load: ['ui/safe'] },
 tex: { inlineMath: [['$', '$'], ['\\\\(', '\\\\)']], processEscapes: true },
 options: { ignoreHtmlClass: 'tex2jax_ignore|mathjax_ignore', safeOptions: {
  allow: { URLs: 'safe', classes: 'none', cssIDs: 'none', styles: 'none' },
  safeProtocols: { http: true, https: true, file: false, javascript: false, data: false }
 } }
};`;

// MathJax also handles escaped dollars, standalone environments and equation references.
// Look for starts rather than pairs, since an equation can span several text nodes.
const TEX = /\$|\\(?:\(|\[|begin\s*\{|(?:eq)?ref\s*\{)/;

function hasTeX(node: Node) {
	const text = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
	let current: Node | null = node.nodeType === Node.TEXT_NODE ? node : text.nextNode();
	while (current) {
		if (
			TEX.test(current.nodeValue ?? '') &&
			!current.parentElement?.closest('script,style,pre,code,textarea,mjx-container,.tex2jax_ignore,.mathjax_ignore')
		)
			return true;
		current = text.nextNode();
	}
	return false;
}

export function MathJax() {
	const [needed, setNeeded] = useState(false);
	useEffect(() => {
		const main = document.querySelector('main');
		if (!main) return;
		if (hasTeX(main)) {
			setNeeded(true);
			return;
		}
		// A streamed page or client navigation can add the first equation later.
		const observer = new MutationObserver((changes) => {
			for (const change of changes) {
				const nodes = change.type === 'characterData' ? [change.target] : Array.from(change.addedNodes);
				if (nodes.some(hasTeX)) {
					observer.disconnect();
					setNeeded(true);
					break;
				}
			}
		});
		observer.observe(main, { childList: true, subtree: true, characterData: true });
		return () => observer.disconnect();
	}, []);

	if (!needed) return null;
	return (
		<>
			<Script id="mathjax-config" strategy="afterInteractive">
				{MATHJAX}
			</Script>
			<Script src="https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-chtml.js" strategy="afterInteractive" />
		</>
	);
}
