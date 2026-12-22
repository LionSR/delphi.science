// The subjects of the index as a tree, in arXiv's order of names: division, archive, subject class.
import { DIVISIONS, subjectName } from './taxonomy.ts';

export type SubjectCount = { division: string; subject: string; n: number };
export type SubjectNode = { key: string; name: string; n: number; children: SubjectNode[] };

const byCount = (a: SubjectNode, b: SubjectNode) => b.n - a.n || a.key.localeCompare(b.key);
const total = (nodes: SubjectNode[]) => nodes.reduce((n, node) => n + node.n, 0);

/** Largest first. An archive with several classes becomes a level of its own, unless it is the whole division. */
export function subjectTree(rows: SubjectCount[]): SubjectNode[] {
	return DIVISIONS.filter((d) => d.key !== 'other').flatMap((division) => {
		const all = rows.filter((r) => r.division === division.key);
		if (!all.length) return [];
		const archives = new Map<string, SubjectNode[]>();
		for (const { subject, n } of all) {
			if (!subject || subject === division.key) continue;
			const archive = subject.split('.')[0];
			archives.set(archive, [...(archives.get(archive) ?? []), { key: subject, name: subjectName(subject), n, children: [] }]);
		}
		const children = [...archives].flatMap(([archive, nodes]) => {
			if (nodes.length === 1 || division.prefixes.length === 1) return nodes;
			return [{ key: archive, name: subjectName(archive), n: total(nodes), children: nodes.filter((s) => s.key !== archive).sort(byCount) }];
		});
		return [{ key: division.key, name: division.name, n: all.reduce((n, r) => n + r.n, 0), children: children.sort(byCount) }];
	}).sort(byCount);
}

/** The nodes from the top down to the subject with this code, in any case; empty when the index has none. */
export function subjectPath(nodes: SubjectNode[], code: string): SubjectNode[] {
	for (const node of nodes) {
		if (node.key.toLowerCase() === code.toLowerCase()) return [node];
		const below = subjectPath(node.children, code);
		if (below.length) return [node, ...below];
	}
	return [];
}
