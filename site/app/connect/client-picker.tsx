'use client';
// A row of clients by their marks, and the steps for the one chosen. The choice is the address's fragment, so it can be linked.
import { useEffect, useState, type ReactNode } from 'react';

export type Client = { id: string; name: string; way: string; mark: ReactNode; panel: ReactNode };

/** Addresses that pages and agent guides already publish for parts of the old page. */
const ALIASES: Record<string, string> = { plugins: 'claude-code', 'gemini-cli': 'gemini', 'cursor-config': 'cursor', 'vscode-config': 'vscode', 'workbuddy-config': 'workbuddy' };

export function ClientPicker({ clients }: { clients: Client[] }) {
	const [chosen, setChosen] = useState(clients[0].id);
	useEffect(() => {
		const follow = () => {
			const hash = location.hash.slice(1);
			const id = ALIASES[hash] ?? hash;
			if (!clients.some((c) => c.id === id)) return;
			setChosen(id);
			// An alias names no element, so the browser has not scrolled to it.
			if (id !== hash) requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView());
		};
		follow();
		addEventListener('hashchange', follow);
		return () => removeEventListener('hashchange', follow);
	}, [clients]);
	return (
		<>
			<nav className="client-tiles" aria-label="Choose your app">
				{clients.map((c) => (
					<a key={c.id} href={'#' + c.id} aria-current={c.id === chosen ? 'true' : undefined} onClick={() => setChosen(c.id)}>
						{c.mark}
						<strong>{c.name}</strong>
						<span>{c.way}</span>
					</a>
				))}
			</nav>
			{clients.map((c) => (
				<section key={c.id} id={c.id} className="client-panel" hidden={c.id !== chosen}>{c.panel}</section>
			))}
			<noscript><style>{'.client-panel[hidden] { display: block; }'}</style></noscript>
		</>
	);
}
