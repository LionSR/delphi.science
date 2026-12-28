import type { ReactNode } from 'react';
import { n } from './activity/format.ts';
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

const Links = ({ links }: { links: SideLink[] }) => (
	<ul className="sidebar-list">
		{links.map((l) => (
			<li key={l.href}>
				<a href={l.href} title={l.title} aria-current={l.current ? 'page' : undefined}>
					<span>{l.icon && <Icon name={l.icon} />}{l.label}</span>
					{l.n !== undefined && <span className="n">{n(l.n)}</span>}
				</a>
			</li>
		))}
	</ul>
);

/** Links that stay folded behind their label and a count. */
export const SideMore = ({ label, n: total, links }: { label: string; n: number; links: SideLink[] }) => (
	<details className="sidebar-more">
		<summary>{label} ({n(total)})</summary>
		<Links links={links} />
	</details>
);

/** One titled list of links in the side column, with counts aligned on the right. Links after the first `shown` are folded. */
export function SideList({ title, links, shown = links.length }: { title: string; links: SideLink[]; shown?: number }) {
	const more = links.slice(shown);
	return (
		<section className="sidebar-section" aria-label={title}>
			<h2 className="sidebar-heading">{title}</h2>
			<Links links={links.slice(0, shown)} />
			{more.length > 0 && <SideMore label={`More ${title.toLowerCase()}`} n={more.length} links={more} />}
		</section>
	);
}
