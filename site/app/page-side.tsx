import type { ReactNode } from 'react';
import { Icon, type IconName } from './glyph.tsx';

/** The side column of a page grid. On a narrow screen it folds behind `summary`. */
export function PageSide({ label, summary, className = 'page-side', children }: { label: string; summary: string; className?: string; children: ReactNode }) {
	return (
		<aside className={className} aria-label={label}>
			<details className="mobile-browse">
				<summary aria-controls="browse-filters">{summary}</summary>
			</details>
			<div id="browse-filters">{children}</div>
		</aside>
	);
}

export type SideLink = { href: string; label: string; n?: number; current?: boolean; title?: string; icon?: IconName };

/** One titled list of links in the side column, with counts aligned on the right. */
export function SideList({ title, links }: { title: string; links: SideLink[] }) {
	return (
		<section className="sidebar-section" aria-label={title}>
			<h2 className="sidebar-heading">{title}</h2>
			<ul className="sidebar-list">
				{links.map((l) => (
					<li key={l.href}>
						<a href={l.href} title={l.title} aria-current={l.current ? 'page' : undefined}>
							<span>{l.icon && <Icon name={l.icon} />}{l.label}</span>
							{l.n !== undefined && <span className="n">{l.n.toLocaleString('en')}</span>}
						</a>
					</li>
				))}
			</ul>
		</section>
	);
}
