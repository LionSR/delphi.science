import { submitCitationProposal } from '#app/actions.ts';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';

type Props = {
	back: string;
	/** Fixed target record ID (record page). Omit to render an editable target input (/submit?tab=report). */
	fixedTargetId?: string;
	defaultTarget?: string;
	defaultCiting?: string;
	defaultRelation?: string;
	defaultOutcome?: string;
	defaultEvidence?: string;
	defaultCoverage?: string;
	defaultCompute?: string;
	defaultRuntime?: string;
	defaultDiscrepancy?: string;
	defaultNote?: string;
	className?: string;
};

/** Shared form for proposing a citation, dependency, reproduction, or discrepancy. */
export function CitationProposalForm({
	back,
	fixedTargetId,
	defaultTarget = '',
	defaultCiting = '',
	defaultRelation = 'uses',
	defaultOutcome = '',
	defaultEvidence = '',
	defaultCoverage = '',
	defaultCompute = '',
	defaultRuntime = '',
	defaultDiscrepancy = '',
	defaultNote = '',
	className = 'proposal-form',
}: Props) {
	return (
		<form action={submitCitationProposal} className={className}>
			{fixedTargetId ? <input type="hidden" name="cited_id" value={fixedTargetId} /> : null}
			<input type="hidden" name="back" value={back} />
			<div className="profile-edit-grid">
				{!fixedTargetId && (
					<label>
						ID of the cited or reproduced work
						<input name="cited_id" required defaultValue={defaultTarget} placeholder="e.g. arxiv/1707.05902" />
					</label>
				)}
				<label>
					ID of the work that cites or reproduces it
					<input name="citing_id" required defaultValue={defaultCiting} placeholder="e.g. github/owner__repo or app/APP-..." />
				</label>
				<label>
					Relation
					<select name="relation" defaultValue={defaultRelation}>
						{CITATION_RELATIONS.map((rel) => <option key={rel} value={rel}>{rel}</option>)}
					</select>
				</label>
				<label>
					Reproduction outcome
					<select name="outcome" defaultValue={defaultOutcome}>
						<option value="">(not a reproduction)</option>
						{REPRODUCTION_OUTCOMES.map((o) => <option key={o} value={o}>{o}</option>)}
					</select>
				</label>
				<label className="full">
					Evidence: link to a merged pull request, committed file or report in the citing repository
					<input name="evidence_url" type="url" defaultValue={defaultEvidence} placeholder="https://github.com/owner/repo/blob/main/lakefile.toml or /pull/123" />
				</label>
				<label>
					Parts reproduced
					<input name="coverage" defaultValue={defaultCoverage} placeholder="Optional: e.g. Figs. 1–4, Table I" />
				</label>
				<label>
					Hardware
					<input name="compute" defaultValue={defaultCompute} placeholder="Optional: e.g. 1x A100, float64" />
				</label>
				<label>
					Run time
					<input name="runtime" defaultValue={defaultRuntime} placeholder="Optional: e.g. 12m" />
				</label>
				<label className={fixedTargetId ? 'full' : undefined}>
					Discrepancy or error found
					<input name="discrepancy" defaultValue={defaultDiscrepancy} placeholder="Optional: sign error, missing factor, numerical mismatch" />
				</label>
				<label className="full">
					Note
					<textarea name="note" rows={2} defaultValue={defaultNote} placeholder="What was cited, used or reproduced." />
				</label>
			</div>
			<button className="btn-primary">Submit for verification</button>
		</form>
	);
}
