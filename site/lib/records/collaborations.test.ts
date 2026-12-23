import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { migratedDb } from '#lib/testing.ts';
import { aiCollaboratorsOf, type AiCollaboration } from './collaborations.ts';

const exactEvent: AiCollaboration = {
	evidenceKey: 'evidence-1',
	repository: 'lionsr/certifiedgaps',
	modelId: 'claude-opus-5.5',
	toolIds: ['claude-code'],
	agentLabel: 'Claude Opus 5.5',
	role: 'reviewed',
	contributor: 'lm1909',
	evidenceUrl: 'https://github.com/LionSR/CertifiedGaps/pull/136',
	evidenceKind: 'pr_body',
	evidenceLevel: 'exact_model',
	disclosedAt: '2026-12-17T01:34:21.000Z',
	rawEvidence: 'Re-checked by a Claude Code agent (Claude Opus 5.5).',
};

test('loads record evidence from Postgres in timeline order', async () => {
	const db = await migratedDb();
	try {
		const id = 'app/APP-261217-0000';
		await db.query(
			`INSERT INTO open_index.records (id, source, url, title, record, content_hash)
			 VALUES ($1, 'app', $2, 'Certified gaps', $3::jsonb, $1)`,
			[id, 'https://github.com/LionSR/CertifiedGaps', JSON.stringify({ id, source: 'app', title: 'Certified gaps' })],
		);
		await db.query(
			`INSERT INTO open_index.record_ai_collaborators
			   (record_id, evidence_key, repository, model_id, tool_ids, agent_label, role, contributor,
			    evidence_url, evidence_kind, evidence_level, source_ref, disclosed_at, raw_evidence, extractor)
			 VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, '136:2', $12, $13, 'test')`,
			[id, exactEvent.evidenceKey, exactEvent.repository, exactEvent.modelId, exactEvent.toolIds,
				exactEvent.agentLabel, exactEvent.role, exactEvent.contributor, exactEvent.evidenceUrl,
				exactEvent.evidenceKind, exactEvent.evidenceLevel, exactEvent.disclosedAt, exactEvent.rawEvidence],
		);
		const events = await aiCollaboratorsOf(db, id);
		assert.equal(events.length, 1);
		assert.deepEqual(events[0], exactEvent);
		assert.deepEqual(await aiCollaboratorsOf(db, 'app/missing'), []);
	} finally {
		await db.close();
	}
});

test('returns no timeline when the enrichment table is not installed', async () => {
	const events = await aiCollaboratorsOf({
		query: async () => { throw new Error('relation record_ai_collaborators does not exist'); },
	}, 'app/APP-261217-0000');
	assert.deepEqual(events, []);
});
