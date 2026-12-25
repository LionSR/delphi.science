import { strict as assert } from 'node:assert';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { test } from 'node:test';
import { clearSearchHref, HomeOrder, HomeTimeSpan, HomeTopWindow } from '#app/home-order.ts';
import { DEFAULT_HOME_QUERY, DEFAULT_HOME_SORT, DEFAULT_HOME_SPAN, homePagerParams, isFrontView, resolveHomeParams } from '#lib/records/home-sort.ts';
import { pageHref } from '#lib/pager.ts';

test('default homepage resolves bare / to papers sorted by citations over the last 30 days', () => {
	assert.deepEqual(resolveHomeParams({}), {
		isDefault: true,
		q: DEFAULT_HOME_QUERY,
		sort: DEFAULT_HOME_SORT,
		sortParam: DEFAULT_HOME_SORT,
		span: DEFAULT_HOME_SPAN,
	});
	// Explicit empty or sort-only URLs leave the default homepage view (e.g. clicking "All works" or "All time").
	assert.deepEqual(resolveHomeParams({ sort: 'cited' }), {
		isDefault: false,
		q: '',
		sort: 'cited',
		sortParam: 'cited',
		span: '',
	});
	assert.deepEqual(resolveHomeParams({ q: 'is:paper', sort: 'cited' }), {
		isDefault: false,
		q: 'is:paper',
		sort: 'cited',
		sortParam: 'cited',
		span: '',
	});
	assert.deepEqual(resolveHomeParams({ q: 'spin glass' }), {
		isDefault: false,
		q: 'spin glass',
		sort: 'relevance',
		sortParam: '',
		span: '',
	});
	assert.deepEqual(resolveHomeParams({ q: '' }), {
		isDefault: false,
		q: '',
		sort: 'cited',
		sortParam: '',
		span: '',
	});
	// Pagination on an explicit empty search (`/?q=`) keeps sort=cited so page 2 does not bounce into bare /.
	assert.equal(pageHref('/', homePagerParams(resolveHomeParams({})), 2), '/?page=2');
	assert.equal(pageHref('/', homePagerParams(resolveHomeParams({ q: '' })), 2), '/?sort=cited&page=2');
	assert.equal(pageHref('/', homePagerParams(resolveHomeParams({ q: 'cat:math' })), 2), '/?q=cat%3Amath&page=2');
});

test('homepage order exposes ranking and chronological choices and marks the active one', () => {
	const top = renderToStaticMarkup(createElement(HomeOrder, { q: '', sort: 'week' }));
	assert.match(top, /href="\/\?sort=week" aria-current="page">Top</);
	assert.match(top, /href="\/\?sort=cited">Most cited/);
	assert.match(top, /href="\/\?sort=stars">Most starred/);
	assert.match(top, /href="\/\?sort=newest">Newest/);

	const newest = renderToStaticMarkup(createElement(HomeOrder, { q: 'cat:math.NT', sort: 'newest' }));
	assert.match(newest, /href="\/\?q=cat%3Amath.NT&amp;sort=week">Top</);
	assert.match(newest, /href="\/\?q=cat%3Amath.NT&amp;sort=cited">Most cited/);
	assert.match(newest, /href="\/\?q=cat%3Amath.NT&amp;sort=stars">Most starred/);
	assert.match(newest, /href="\/\?q=cat%3Amath.NT&amp;sort=newest" aria-current="page">Newest/);
	assert.doesNotMatch(newest, /cursor=/, 'changing order starts at the first page');

	const rel = renderToStaticMarkup(createElement(HomeOrder, { q: 'spin glass', sort: 'relevance' }));
	assert.match(rel, /href="\/\?q=spin\+glass&amp;sort=relevance" aria-current="page">Relevance/);
	assert.match(rel, /href="\/\?q=spin\+glass&amp;sort=responded">Recently discussed/);

	// Switching between ranking tabs preserves span; switching to week or newest clears it.
	const starred7d = renderToStaticMarkup(createElement(HomeOrder, { q: '', sort: 'stars', span: '7d' }));
	assert.match(starred7d, /href="\/\?sort=cited&amp;span=7d">Most cited/);
	assert.match(starred7d, /href="\/\?sort=stars&amp;span=7d" aria-current="page">Most starred/);
	assert.match(starred7d, /href="\/\?sort=week">Top</);
	assert.match(starred7d, /href="\/\?sort=newest">Newest/);

	// The Top tab stays active across vote windows and keeps the current window.
	const month = renderToStaticMarkup(createElement(HomeOrder, { q: '', sort: 'month' }));
	assert.match(month, /href="\/\?sort=month" aria-current="page">Top</);
});

test('Top tab offers a vote-window picker', () => {
	const win = renderToStaticMarkup(createElement(HomeTopWindow, { q: 'cat:math', sort: 'week' }));
	assert.match(win, /aria-label="Vote window"/);
	assert.match(win, /href="\/\?q=cat%3Amath&amp;sort=day">Today/);
	assert.match(win, /href="\/\?q=cat%3Amath&amp;sort=week" aria-current="page">This week/);
	assert.match(win, /href="\/\?q=cat%3Amath&amp;sort=month">This month/);
	assert.match(win, /href="\/\?q=cat%3Amath&amp;sort=score">All time/);
	assert.equal(renderToStaticMarkup(createElement(HomeTopWindow, { q: '', sort: 'cited' })), '');
});

test('homepage time span picker renders for stars and cited views and omits redundant default span', () => {
	const starsAll = renderToStaticMarkup(createElement(HomeTimeSpan, { q: '', sort: 'stars', sortParam: 'stars', span: '' }));
	assert.match(starsAll, /aria-label="Publication time span"/);
	assert.match(starsAll, /href="\/\?sort=stars" aria-current="page">All time/);
	assert.match(starsAll, /href="\/\?sort=stars&amp;span=1d">24h/);
	assert.match(starsAll, /href="\/\?sort=stars&amp;span=7d">7 days/);
	assert.match(starsAll, /href="\/\?sort=stars&amp;span=30d">30 days/);
	assert.match(starsAll, /href="\/\?sort=stars&amp;span=90d">90 days/);
	assert.match(starsAll, /href="\/\?sort=stars&amp;span=1y">1 year/);

	const stars30d = renderToStaticMarkup(createElement(HomeTimeSpan, { q: 'cat:quant-ph', sort: 'stars', sortParam: 'stars', span: '30d' }));
	assert.match(stars30d, /href="\/\?q=cat%3Aquant-ph&amp;sort=stars">All time/);
	assert.match(stars30d, /href="\/\?q=cat%3Aquant-ph&amp;sort=stars&amp;span=30d" aria-current="page">30 days/);

	// Hidden on week / newest unless a span is explicitly active.
	assert.equal(renderToStaticMarkup(createElement(HomeTimeSpan, { q: '', sort: 'week', span: '' })), '');
	assert.equal(renderToStaticMarkup(createElement(HomeTimeSpan, { q: '', sort: 'newest', span: '' })), '');
	assert.match(renderToStaticMarkup(createElement(HomeTimeSpan, { q: '', sort: 'newest', sortParam: 'newest', span: '7d' })), /aria-current="page">7 days/);

	// Empty sortParam still preserves effective sort so "All time" does not bounce back to bare /.
	const spanOnly = renderToStaticMarkup(createElement(HomeTimeSpan, { q: '', sort: 'cited', sortParam: '', span: '30d' }));
	assert.match(spanOnly, /href="\/\?sort=cited">All time/);
});

test('only the first page of the landing view and of the unfiltered list is a front view', () => {
	for (const q of ['', ' ', DEFAULT_HOME_QUERY]) assert.equal(isFrontView(q), true, q);
	assert.equal(isFrontView('', 2), false);
	for (const q of ['cat:math.CO', 'is:paper is:lean', 'hodge']) assert.equal(isFrontView(q), false, q);
});

test('Clear follows a text search, and not a filter chosen in the sidebar', () => {
	assert.equal(clearSearchHref('riemann', '', 'cited', '30d'), pageHref('/', { sort: 'cited', span: '30d' }));
	assert.equal(clearSearchHref('is:paper', 'Papers', 'cited', '30d'), null);
	assert.equal(clearSearchHref('  ', '', 'cited'), null);
});
