import { Fragment, type ReactNode } from 'react';

export type BreadcrumbItem = { label: ReactNode; href?: string };

/** Shared breadcrumb trail rooted at Home; the last item is marked as the current page. */
export function Breadcrumbs({ items }: { items: BreadcrumbItem[] }) {
	const trail: BreadcrumbItem[] = [{ label: 'Home', href: '/' }, ...items];
	return (
		<nav className="breadcrumbs" aria-label="Breadcrumb">
			{trail.map((item, i) => {
				const last = i === trail.length - 1;
				return (
					<Fragment key={item.href ?? i}>
						{i > 0 && <span aria-hidden="true">/</span>}
						{!last && item.href ? <a href={item.href}>{item.label}</a> : <span aria-current={last ? 'page' : undefined}>{item.label}</span>}
					</Fragment>
				);
			})}
		</nav>
	);
}
