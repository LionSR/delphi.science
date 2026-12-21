// Lay out both margins on one linear scale. Only the space *between* sources is reserved for labels.
import type { CitationPair } from '#lib/records/activity.ts';

export type Side = 'citing' | 'cited';
export type Node = { sources: string[]; total: number; top: number; height: number };
export type Band = { citing: Node; cited: Node; count: number; path: string; top: number; height: number };

export function flowDiagram(pairs: Pick<CitationPair, Side | 'citations'>[]) {
	const total = pairs.reduce((n, pair) => n + pair.citations, 0);
	// Keep the full set in the table. Combine the small sources at each margin separately.
	function margin(side: Side) {
		const counts = new Map<string, number>();
		for (const pair of pairs) counts.set(pair[side], (counts.get(pair[side]) ?? 0) + pair.citations);
		const ranked = [...counts].sort(([a, x], [b, y]) => y - x || a.localeCompare(b, 'en'));
		const keys = ranked.map(([key]) => key);
		const groups = keys.slice(0, keys.length > 7 ? 6 : 7).map((key) => [key]);
		if (keys.length > 7) groups.push(keys.slice(6));
		return groups.map((sources) => ({
			sources,
			total: sources.reduce((n, key) => n + counts.get(key)!, 0),
			top: 0,
			height: 0,
		}));
	}
	const citing = margin('citing'),
		cited = margin('cited');
	const rows = Math.max(citing.length, cited.length);
	const gap = 46;
	const ink = Math.min(164, rows * 32);
	const height = gap * rows + ink;
	const scale = total ? ink / total : 0;
	for (const nodes of [citing, cited]) {
		let used = 0;
		nodes.forEach((node, i) => {
			node.top = ((i + 0.5) * gap * rows) / nodes.length + used;
			node.height = node.total * scale;
			used += node.height;
		});
	}

	// Stack outgoing bands in destination order and incoming bands in origin order.
	const bands: Band[] = [];
	const right = cited.map((node) => node.top);
	for (const from of citing) {
		let y = from.top;
		cited.forEach((to, i) => {
			const count = pairs.reduce(
				(n, p) => n + (from.sources.includes(p.citing) && to.sources.includes(p.cited) ? p.citations : 0),
				0,
			);
			if (!count) return;
			const h = count * scale;
			const end = right[i];
			const path = `M0 ${y} C180 ${y} 220 ${end} 400 ${end} v${h} C220 ${end + h} 180 ${y + h} 0 ${y + h} Z`;
			bands.push({ citing: from, cited: to, count, path, top: (y + end) / 2, height: h });
			y += h;
			right[i] += h;
		});
	}
	return { citing, cited, bands, height };
}
