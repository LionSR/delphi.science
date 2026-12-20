import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { AI_DISCOVERY, apiSearchPath, DISCOVERY_QUERIES, feedPath, jsonLdText, searchPath, websiteJsonLd } from './agent-discovery.ts';
import { SITE } from './view.ts';

test('discovery surfaces share valid web, API, and feed query URLs', () => {
	for (const definition of Object.values(DISCOVERY_QUERIES)) {
		for (const path of [searchPath(definition), apiSearchPath(definition), feedPath(definition)]) {
			const url = new URL(path, SITE);
			assert.equal(url.searchParams.get('q'), definition.query);
			assert.equal(url.searchParams.get('sort'), definition.sort);
		}
	}
	assert.equal(AI_DISCOVERY.example, `${SITE}${apiSearchPath(DISCOVERY_QUERIES.aiGenerated)}`);
});

test('website structured data exposes the collection positioning and search action', () => {
	const data = websiteJsonLd();
	assert.equal(data['@type'], 'WebSite');
	assert.equal(data.url, SITE);
	assert.match(String(data.description), /AI-generated, AI-assisted, and human–AI collaborative/);
	assert.match(JSON.stringify(data.potentialAction), /search_term_string/);
	assert.equal(jsonLdText({ value: '</script><script>alert(1)</script>' }), '{"value":"\\u003c/script>\\u003cscript>alert(1)\\u003c/script>"}');
});
