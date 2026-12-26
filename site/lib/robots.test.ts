import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import robots from '../app/robots.ts';
import { PAGES } from './records/sitemap.ts';

const list = (value?: string | string[]) => [value ?? []].flat();
/** Whether the longest rule that matches the address allows it, as RFC 9309 says. `*` and `$` are the only wildcards. */
function allowed(rule: { allow?: string | string[]; disallow?: string | string[] }, address: string) {
	const longest = (rules: string[]) => Math.max(-1, ...rules
		.filter((r) => new RegExp('^' + r.replace(/[.+?^{}()|[\]\\]/g, '\\$&').replaceAll('*', '.*')).test(address)).map((r) => r.length));
	return longest(list(rule.allow)) >= longest(list(rule.disallow));
}

const rules = [robots().rules].flat();
const PERSON = 'Claude-User';

test('crawlers open the pages and a single filter, and not the combinations of filters', () => {
	for (const rule of rules) {
		const who = [rule.userAgent ?? []].flat();
		const forPerson = who.includes(PERSON);
		for (const address of ['/me/keys', '/stats', '/stats?days=7', '/stats/authors', '/stats/leaderboard?by=team', '/auth/callback']) assert.equal(allowed(rule, address), false, `${who} ${address}`);
		for (const address of ['/', '/?q=is%3Apaper', '/responses', '/responses?cat=math.NT', '/responses?page=2', '/responses/priority', '/stats/leaderboard', '/r/arxiv/2610.20058', '/authors']) {
			assert.equal(allowed(rule, address), true, `${who} ${address}`);
		}
		for (const address of ['/responses?cat=math.NT&stance=confirms', '/responses?cat=math.NT&page=2', '/?sort=newest', '/?q=lean&page=3']) {
			assert.equal(allowed(rule, address), forPerson, `${who} ${address}`);
		}
	}
	assert.ok(rules.some((rule) => [rule.userAgent ?? []].flat().includes(PERSON)));
});

test('no rule keeps crawlers from a page that the sitemap lists', () => {
	for (const rule of rules) for (const page of PAGES) assert.equal(allowed(rule, page || '/'), true, `${rule.userAgent} ${page}`);
});
