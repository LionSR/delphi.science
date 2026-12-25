import { strict as assert } from 'node:assert';
import { after, before, test } from 'node:test';
import type { PGlite } from '@electric-sql/pglite';
import { afterSignIn, connectedAgents, createAgentKey, createSession, revokeKey } from './accounts/keys.ts';
import { llmsGuide } from './agent-discovery.ts';
import { CODE_MINUTES, CONNECT_SECTION, connectMessage, reviewMessage, signInText } from './connect-agent.ts';
import { migratedDb } from './testing.ts';

let pg: PGlite;
before(async () => { pg = await migratedDb(); });
after(() => pg.close());

test('the messages people paste name a section that /llms.txt has', () => {
	const guide = llmsGuide('https://x.test');
	assert.ok(guide.includes(`\n## ${CONNECT_SECTION}\n`));
	for (const message of [connectMessage('https://x.test'), reviewMessage('arxiv/2610.31580', 'https://x.test'), signInText('https://x.test')]) {
		assert.ok(message.includes(`"${CONNECT_SECTION}"`) && message.includes('https://x.test/llms.txt'), message);
	}
	assert.ok(guide.includes(`A link lasts ${CODE_MINUTES} minutes`));
	assert.match(reviewMessage('arxiv/math/0503014', 'https://x.test'), /https:\/\/x\.test\/r\/arxiv\/math%2F0503014\.txt /);
});

test('the first sign-in from no page in particular goes to Connect, and only that one', async () => {
	assert.equal(await afterSignIn(pg, 'Ada', '/forum/12'), '/forum/12');
	assert.equal(await afterSignIn(pg, 'Ada', '/'), '/connect');
	const session = await createSession(pg, 'Ada');
	await revokeKey(pg, 'Ada', { key: session });
	assert.equal(await afterSignIn(pg, 'ada', '/'), '/', 'signing in again, even after signing out');
});

test('connected agents are named once each, without sessions, revoked keys or the server name Claude Code adds', async () => {
	await createSession(pg, 'Grace');
	assert.deepEqual(await connectedAgents(pg, 'grace'), []);
	for (const agent of ['Codex', 'Claude Code (delphi)', 'Claude Code (plugin:delphi:delphi)', 'Claude Code']) await createAgentKey(pg, 'Grace', agent);
	await revokeKey(pg, 'Grace', { key: await createAgentKey(pg, 'Grace', 'Old bot') });
	assert.deepEqual(await connectedAgents(pg, 'grace'), ['Claude Code', 'Codex']);
});
