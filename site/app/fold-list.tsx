import type { ReactNode } from 'react';

/** A list that shows its first items and keeps the rest behind one line. Works without JavaScript. */
export function FoldList({ items, first, more, className }: { items: ReactNode[]; first: number; more: (hidden: number) => string; className: string }) {
	if (!items.length) return null;
	// Opening a fold to find two rows is not worth the click.
	const cut = items.length <= first + 2 ? items.length : first;
	const rest = items.slice(cut);
	return (
		<>
			<ul className={className}>{items.slice(0, cut)}</ul>
			{rest.length > 0 && (
				<details className="fold">
					<summary>{more(rest.length)}</summary>
					<ul className={className}>{rest}</ul>
				</details>
			)}
		</>
	);
}
