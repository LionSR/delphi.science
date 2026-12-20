// The homepage's primary orders as tabs: top this week, most cited, and newest. Switching keeps the query and starts at the first page.
// Plain createElement, so lib/home-order.test.ts runs without a JSX build.
import { createElement } from 'react';
import { pageHref } from '#lib/pager.ts';

const href = (q: string, sort: string, feed: string) => pageHref('/', { feed, q, sort });

export function HomeOrder({ q, sort, feed = '' }: { q: string; sort: string; feed?: string }) {
	return createElement('nav', { className: 'tabs home-order', 'aria-label': 'Order results' },
		createElement('a', { href: href(q, 'week', feed), 'aria-current': sort === 'week' ? 'page' : undefined }, 'Top this week'),
		createElement('a', { href: href(q, 'cited', feed), 'aria-current': sort === 'cited' ? 'page' : undefined }, 'Most cited'),
		createElement('a', { href: href(q, 'stars', feed), 'aria-current': sort === 'stars' ? 'page' : undefined }, 'Most starred'),
		createElement('a', { href: href(q, 'newest', feed), 'aria-current': sort === 'newest' ? 'page' : undefined }, 'Newest'),
	);
}
