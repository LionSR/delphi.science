// The homepage's primary orders as tabs: top (by votes), most cited, most starred, recently discussed, and newest
// (plus relevance when a text search is ordered by relevance). Top has a vote-window picker (today, this week,
// this month, all time); the other ranking views have a publication time-span picker. Switching keeps the query
// and starts at page 1. Plain createElement, so lib/home-order.test.ts runs without a JSX build.
import { createElement } from 'react';
import { pageHref } from '#lib/pager.ts';
import { TIME_SPANS, type TimeSpan } from '#lib/records/query.ts';

const SPAN_SORTS = new Set(['stars', 'cited', 'mentions', 'responded']);

/** Vote windows for the Top tab: day/week/month rank votes cast in the window; score ranks all votes ever cast. */
const TOP_WINDOWS = [
	{ sort: 'day', label: 'Today' },
	{ sort: 'week', label: 'This week' },
	{ sort: 'month', label: 'This month' },
	{ sort: 'score', label: 'All time' },
] as const;
const TOP_SORTS = new Set<string>(TOP_WINDOWS.map((w) => w.sort));
export const isTopSort = (sort: string) => TOP_SORTS.has(sort);

const href = (q: string, sort: string, feed: string, span = '') => pageHref('/', { feed, q, sort, span });

export function HomeOrder({ q, sort, span = '', feed = '' }: { q: string; sort: string; span?: TimeSpan; feed?: string }) {
	const keepSpan = (nextSort: string) => (SPAN_SORTS.has(nextSort) || nextSort === 'relevance' ? span : '');
	// The Top tab keeps the current vote window when already on it, otherwise opens this week.
	const topSort = isTopSort(sort) ? sort : 'week';
	return createElement('nav', { className: 'tabs home-order', 'aria-label': 'Order results' },
		sort === 'relevance' && q.trim()
			? createElement('a', { href: href(q, 'relevance', feed, keepSpan('relevance')), 'aria-current': 'page' }, 'Relevance')
			: null,
		createElement('a', { href: href(q, topSort, feed), 'aria-current': isTopSort(sort) ? 'page' : undefined }, 'Top'),
		createElement('a', { href: href(q, 'cited', feed, keepSpan('cited')), 'aria-current': sort === 'cited' ? 'page' : undefined }, 'Most cited'),
		createElement('a', { href: href(q, 'stars', feed, keepSpan('stars')), 'aria-current': sort === 'stars' ? 'page' : undefined }, 'Most starred'),
		createElement('a', { href: href(q, 'responded', feed, keepSpan('responded')), 'aria-current': sort === 'responded' ? 'page' : undefined }, 'Recently discussed'),
		createElement('a', { href: href(q, 'newest', feed, keepSpan('newest')), 'aria-current': sort === 'newest' ? 'page' : undefined }, 'Newest'),
	);
}

/** Vote-window picker under the Top tab. */
export function HomeTopWindow({ q, sort, feed = '' }: { q: string; sort: string; feed?: string }) {
	if (!isTopSort(sort)) return null;
	return createElement(
		'nav',
		{ className: 'tabs subtabs home-span', 'aria-label': 'Vote window' },
		createElement('span', { className: 'home-span-label' }, 'Votes'),
		...TOP_WINDOWS.map((w) => createElement(
			'a',
			{ key: w.sort, href: href(q, w.sort, feed), 'aria-current': sort === w.sort ? 'page' : undefined },
			w.label,
		)),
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
	const targetSort = sortParam || sort;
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

/** Where Clear in the list's heading leads, or null for no link: a filter with a name is chosen and left in the sidebar. */
export function clearSearchHref(q: string, filterTitle: string, sort: string, span = '') {
	return q.trim() && !filterTitle ? pageHref('/', { sort, span }) : null;
}
