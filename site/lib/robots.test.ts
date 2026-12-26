import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import robots from '../app/robots.ts';

const list = (value?: string | string[]) => [value ?? []].flat();
/** Whether the longest rule that matches the address allows it, as RFC 9309 says. `*` and `$` are the only wildcards. */
function allowed(rule: { allow?: string | string[]; disallow?: string | string[] }, address: string) {
	const longest = (rules: string[]) => Math.max(-1, ...rules
		.filter((r) => new RegExp('^' + r.replace(/[.+?^{}()|[\]\\]/g, '\\$&').replaceAll('*', '.*')).test(address)).map((r) => r.length));
	return longest(list(rule.allow)) >= longest(list(rule.disallow));
}

test('no crawler is sent through the filters of the responses, and the pages themselves stay open', () => {
	for (const rule of [robots().rules].flat()) {
		const who = String(rule.userAgent);
		for (const address of ['/responses?type=blog', '/responses?cat=math.NT&stance=confirms&page=2', '/me/keys', '/stats']) assert.equal(allowed(rule, address), false, `${who} ${address}`);
		for (const address of ['/', '/responses', '/responses/priority', '/r/arxiv/2610.20058', '/authors']) assert.equal(allowed(rule, address), true, `${who} ${address}`);
	}
});
