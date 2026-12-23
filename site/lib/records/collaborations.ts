import type { Db } from '#lib/db.ts';

export type AiCollaboration = {
	evidenceKey: string;
	repository: string;
	modelId: string;
	toolIds: string[];
	agentLabel: string;
	role: 'prepared' | 'reviewed' | 'integrated' | 'contributed';
	contributor: string;
	evidenceUrl: string;
	evidenceKind: 'pr_body' | 'branch' | 'commit_trailer' | 'history';
	evidenceLevel: 'exact_model' | 'model_family' | 'tool_only';
	disclosedAt: string;
	rawEvidence: string;
};

type CollaborationRow = {
	evidence_key: string;
	repository: string;
	model_id: string;
	tool_ids: string[] | null;
	agent_label: string;
	role: AiCollaboration['role'];
	contributor: string;
	evidence_url: string;
	evidence_kind: AiCollaboration['evidenceKind'];
	evidence_level: AiCollaboration['evidenceLevel'];
	disclosed_at: string | Date | null;
	raw_evidence: string;
};

export async function aiCollaboratorsOf(db: Db, recordId: string, limit = 250): Promise<AiCollaboration[]> {
	try {
		const { rows } = await db.query<CollaborationRow>(`
			SELECT evidence_key, repository, model_id, tool_ids, agent_label, role, contributor,
			       evidence_url, evidence_kind, evidence_level, disclosed_at, raw_evidence
			FROM open_index.record_ai_collaborators
			WHERE record_id = $1
			ORDER BY disclosed_at DESC NULLS LAST, evidence_key ASC
			LIMIT $2
		`, [recordId, limit]);
		return rows.map((row) => ({
			evidenceKey: row.evidence_key,
			repository: row.repository,
			modelId: row.model_id,
			toolIds: Array.isArray(row.tool_ids) ? row.tool_ids : [],
			agentLabel: row.agent_label,
			role: row.role,
			contributor: row.contributor,
			evidenceUrl: row.evidence_url,
			evidenceKind: row.evidence_kind,
			evidenceLevel: row.evidence_level,
			disclosedAt: row.disclosed_at instanceof Date ? row.disclosed_at.toISOString() : String(row.disclosed_at ?? ''),
			rawEvidence: row.raw_evidence,
		}));
	} catch {
		return [];
	}
}
