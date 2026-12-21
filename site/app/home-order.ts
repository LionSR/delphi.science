// The homepage's primary orders as tabs: top this week, most cited, most starred, and newest
// (plus relevance when a text search is ordered by relevance), alongside a publication time-span picker
// for ranking views (most starred, most cited, score, mentions, responded). Switching keeps the query
// and starts at page 1. Plain createElement, so lib/home-order.test.ts runs without a JSX build.
import { createElement } from 'react';
import { pageHref } from '#lib/pager.ts';
import { TIME_SPANS, type TimeSpan } from '#lib/records/query.ts';

const SPAN_SORTS = new Set(['stars', 'cited', 'score', 'mentions', 'responded']);

const href = (q: string, sort: string, feed: string, span = '') => pageHref('/', { feed, q, sort, span });

export function HomeOrder({ q, sort, span = '', feed = '' }: { q: string; sort: string; span?: TimeSpan; feed?: string }) {
	const keepSpan = (nextSort: string) => (SPAN_SORTS.has(nextSort) || nextSort === 'relevance' ? span : '');
	return createElement('nav', { className: 'tabs home-order', 'aria-label': 'Order results' },
		sort === 'relevance' && q.trim()
			? createElement('a', { href: href(q, 'relevance', feed, keepSpan('relevance')), 'aria-current': 'page' }, 'Relevance')
			: null,
		createElement('a', { href: href(q, 'week', feed, keepSpan('week')), 'aria-current': sort === 'week' ? 'page' : undefined }, 'Top this week'),
		createElement('a', { href: href(q, 'cited', feed, keepSpan('cited')), 'aria-current': sort === 'cited' ? 'page' : undefined }, 'Most cited'),
		createElement('a', { href: href(q, 'stars', feed, keepSpan('stars')), 'aria-current': sort === 'stars' ? 'page' : undefined }, 'Most starred'),
		createElement('a', { href: href(q, 'newest', feed, keepSpan('newest')), 'aria-current': sort === 'newest' ? 'page' : undefined }, 'Newest'),
	);
}

export function HomeTimeSpan({
	q,
	sort,
	sortParam,
	span = '',
	feed = '',
}: {
	q: string;
	sort: string;
	sortParam?: string;
	span?: TimeSpan;
	feed?: string;
}) {
	if (!span && !SPAN_SORTS.has(sort)) return null;
	const targetSort = sortParam ?? sort;
	return createElement(
		'nav',
		{ className: 'tabs subtabs home-span', 'aria-label': 'Publication time span' },
		createElement('span', { className: 'home-span-label' }, 'Published'),
		...TIME_SPANS.map((option) => createElement(
			'a',
			{
				key: option.key || 'all',
				href: href(q, targetSort, feed, option.key),
				'aria-current': span === option.key ? 'page' : undefined,
			},
			option.short,
		)),
	);
}
