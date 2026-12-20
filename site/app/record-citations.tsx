// Record-page citation graph, OpenAlex link, structured reproductions table, mission prompt, and dependency proposal form.
import {
	externalCitingLabel,
	externalCitingUrl,
	isAiResearchSource,
	shortAuthors,
	type OutgoingCitation,
	type RecordCitations,
	type ReproductionReport,
} from '#lib/records/citations.ts';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { submitCitationProposal } from '#app/actions.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { date, identifierUrl, recordPath, SITE, source, tex } from '#lib/view.ts';

type MissionInfo = { prompt?: string; skill?: string; queue?: string[] };

/** Inline link list on normal papers (e.g. arXiv) showing any indexed AI/formal works they cite. */
export function CitesAiInline({ recordSource, cites }: { recordSource: string; cites: OutgoingCitation[] }) {
	if (isAiResearchSource(recordSource)) return null;
	const citesAi = cites.filter((c) => isAiResearchSource(c.source));
	if (!citesAi.length) return null;
	return (
		<p className="meta">
			<span>Cites AI / formal works</span>
			{citesAi.slice(0, 12).map((c) => (
				<a key={`${c.cited_id}:${c.relation}`} href={recordPath(c.cited_id)}>
					{tex(c.title)}
				</a>
			))}
		</p>
	);
}

/** Shared comparison table for reproductions (used on both target paper pages and library pages). */
function ReproductionTable({ rows, mode }: { rows: ReproductionReport[]; mode: 'target' | 'library' }) {
	return (
		<table className="repro-table">
			<thead>
				<tr>
					<th>{mode === 'library' ? 'Target paper' : 'Implementation / library'}</th>
					<th>Coverage</th>
					<th>{mode === 'library' ? 'Outcome & notes' : 'Outcome & discrepancy'}</th>
					<th>Compute</th>
					<th>Artifact</th>
				</tr>
			</thead>
			<tbody>
				{rows.map((rep) => {
					const pillClass = rep.outcome === 'discrepancy' || rep.outcome === 'failed'
						? 'pill warn'
						: rep.verified ? 'pill accent' : 'pill muted';
					const label = mode === 'target' && rep.verified ? `${rep.outcome} (verified)` : rep.outcome;
					return (
						<tr key={rep.id}>
							<td>
								{mode === 'library' ? (
									<a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>
								) : rep.library_id ? (
									<a href={recordPath(rep.library_id)}>{tex(rep.library_title || rep.library_id)}</a>
								) : rep.source_record_id ? (
									<a href={recordPath(rep.source_record_id)}>{tex(rep.source_title || rep.source_record_id)}</a>
								) : rep.submitted_by ? `@${rep.submitted_by}` : '—'}
							</td>
							<td>{rep.coverage || '—'}</td>
							<td>
								<span className={pillClass}>{label}</span>
								{rep.discrepancy ? ` ${rep.discrepancy}` : ''}
							</td>
							<td>{[rep.compute, rep.runtime].filter(Boolean).join(' · ') || '—'}</td>
							<td>
								{rep.artifact_url ? <a className="external" href={rep.artifact_url} rel="external">{mode === 'library' ? 'link' : 'artifact'}</a> : '—'}
							</td>
						</tr>
					);
				})}
			</tbody>
		</table>
	);
}

/** Agent-ready library / mission queue section with 1-click copyable prompt and reproduced papers table. */
export function RecordMissionSection({
	id,
	record,
	libRepros,
}: {
	id: string;
	record: Record<string, unknown>;
	libRepros: ReproductionReport[];
}) {
	const mission = record.mission as MissionInfo | undefined;
	const showRunner = Boolean(mission || (record.agent_ready && record.repo && (record.source === 'github' || record.source === 'app')));
	if (!showRunner && libRepros.length === 0) return null;
	const prompt = mission?.prompt || [
		`Use ${record.repo || record.url} (${id}) to reproduce or optimize a paper on my machine.`,
		mission?.skill ? `Read the repository skill at ${mission.skill} first.` : 'Read AGENTS.md / README.md in the repository first.',
		mission?.queue?.length ? `Open target queue: ${mission.queue.slice(0, 8).join(', ')}.` : 'Pick a target paper (or one of my own prior papers).',
		`Before running, check ${SITE} (via Delphi CLI or MCP) for existing partial reproductions and known errata on the target paper.`,
		'Run the computation, open a PR (or APP release), and submit the structured coverage, discrepancy, and compute report back to Delphi.',
	].join('\n');
	return (
		<section id="mission" className="record-section" aria-label="Reproduction workflow">
			<h2>Run with your agent{libRepros.length > 0 ? ` (${libRepros.length} papers reproduced)` : ''}</h2>
			{mission?.queue && mission.queue.length > 0 && (
				<p className="meta">
					<span>Open queue</span>
					{mission.queue.slice(0, 15).map((q) => (
						<a key={q} href={q.includes('/') ? recordPath(q) : identifierUrl(q)}><code>{q}</code></a>
					))}
				</p>
			)}
			{showRunner && (
				<details className="panel" open={Boolean(mission)}>
					<summary>Copy agent prompt{mission?.skill ? ` (skill: ${mission.skill})` : ''}</summary>
					<CopyBlock text={prompt} label="Copy prompt" />
				</details>
			)}
			{libRepros.length > 0 && <ReproductionTable rows={libRepros} mode="library" />}
		</section>
	);
}

/** Side-by-side comparison of partial/full reproductions and numerical audits on a target paper. */
export function RecordReproductionsSection({ reproductions }: { reproductions: ReproductionReport[] }) {
	if (!reproductions.length) return null;
	return (
		<section id="reproductions" className="record-section" aria-label="Reproductions and numerical audits">
			<h2>Reproductions &amp; numerical audits ({reproductions.length})</h2>
			<ReproductionTable rows={reproductions} mode="target" />
		</section>
	);
}

/** Citations section: bucket breakdown, incoming/outgoing edges, OpenAlex link, pending proposals, and submission form. */
export function RecordCitationsSection({ id, back, data }: { id: string; back: string; data: RecordCitations }) {
	const {
		citedBy, cites, totalCitedBy, independentCitedBy,
		scholarlyCitedBy, softwareCitedBy, reproductionCitedBy,
		totalCites, externalCitations, proposals,
	} = data;
	return (
		<section id="citations" className="record-section" aria-label="Citations">
			{citedBy.length > 0 && (
				<>
					<h2>
						Cited by {independentCitedBy.toLocaleString('en')}
						{totalCitedBy > independentCitedBy ? <span className="meta-inline"> ({totalCitedBy.toLocaleString('en')} total incl. same-group)</span> : null}
					</h2>
					{(scholarlyCitedBy > 0 || softwareCitedBy > 0 || reproductionCitedBy > 0) && (
						<p className="meta">
							{scholarlyCitedBy > 0 ? <span>{scholarlyCitedBy} scholarly</span> : null}
							{softwareCitedBy > 0 ? <span>{softwareCitedBy} software / Lean</span> : null}
							{reproductionCitedBy > 0 ? <span>{reproductionCitedBy} {reproductionCitedBy === 1 ? 'reproduction' : 'reproductions'}</span> : null}
							{externalCitations && externalCitations.count > 0 ? (
								<a className="external" href={externalCitations.url} rel="external">OpenAlex: {externalCitations.count.toLocaleString('en')} scholarly citations</a>
							) : null}
						</p>
					)}
					{totalCitedBy > citedBy.length && (
						<p className="count">Showing {citedBy.length} of {totalCitedBy.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cites:${id}`)}`}>View all in search</a></p>
					)}
					<ul className="voters">
						{citedBy.map((c) => {
							const tag = source(c.citing_source || c.citing_key.split('/')[0]);
							const href = c.citing_id ? recordPath(c.citing_id) : (c.citing_url || externalCitingUrl(c.citing_key));
							const by = shortAuthors(c.authors);
							return (
								<li key={`${c.citing_key}:${c.relation}`}>
									<span className="meta">
										<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
										<a href={href} rel={c.citing_id ? undefined : 'external'}>{tex(c.title || externalCitingLabel(c.citing_key))}</a>
										{by ? <span>{by}</span> : null}
										{c.relation !== 'cites' ? <span className="pill muted">{c.relation}</span> : null}
										{c.same_group ? <span className="pill muted">same group</span> : null}
										{!c.eligible ? <span className="pill muted">uncounted fork</span> : null}
										{c.evidence_url ? <a className="external" href={c.evidence_url} rel="external">evidence</a> : null}
										{c.cited_at ? <span>{date(c.cited_at)}</span> : null}
									</span>
									{c.context ? <p>{c.context}</p> : null}
								</li>
							);
						})}
					</ul>
				</>
			)}
			{citedBy.length === 0 && externalCitations && externalCitations.count > 0 && (
				<p className="count">
					External scholarly citations: <a className="external" href={externalCitations.url} rel="external">OpenAlex ({externalCitations.count.toLocaleString('en')})</a>.
				</p>
			)}
			{cites.length > 0 && (
				<details className="panel" open={citedBy.length === 0 && cites.length <= 12}>
					<summary>References in index ({totalCites.toLocaleString('en')})</summary>
					{totalCites > cites.length && (
						<p className="count">Showing {cites.length} of {totalCites.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cited_by:${id}`)}`}>View all in search</a></p>
					)}
					<ul className="voters">
						{cites.map((c) => {
							const tag = source(c.source);
							const by = shortAuthors(c.authors);
							return (
								<li key={`${c.cited_id}:${c.relation}`}>
									<span className="meta">
										<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
										<a href={recordPath(c.cited_id)}>{tex(c.title)}</a>
										{by ? <span>{by}</span> : null}
										{c.relation !== 'cites' ? <span className="pill muted">{c.relation}</span> : null}
										{c.same_group ? <span className="pill muted">same group</span> : null}
										{c.evidence_url ? <a className="external" href={c.evidence_url} rel="external">evidence</a> : null}
										{c.published ? <span>{date(c.published)}</span> : null}
									</span>
								</li>
							);
						})}
					</ul>
				</details>
			)}
			{proposals.length > 0 && (
				<details className="panel">
					<summary>Pending dependency / citation proposals ({proposals.length})</summary>
					<ul className="voters">
						{proposals.map((p) => (
							<li key={p.id}>
								<span className="meta">
									<a href={recordPath(p.citing_id)}>{tex(p.citing_title || p.citing_id)}</a>
									<span className="pill muted">{p.relation}</span>
									<span>proposed by @{p.proposed_by}</span>
									{p.evidence_url ? <a className="external" href={p.evidence_url} rel="external">evidence</a> : null}
								</span>
								{p.note ? <p>{p.note}</p> : null}
							</li>
						))}
					</ul>
				</details>
			)}
			<details className="panel">
				<summary>Propose a citation, software/Lean dependency, or reproduction</summary>
				<form action={submitCitationProposal} className="proposal-form">
					<input type="hidden" name="cited_id" value={id} />
					<input type="hidden" name="back" value={back} />
					<div className="profile-edit-grid">
						<label>Citing record ID <input name="citing_id" required placeholder="e.g. github/owner__repo or app/APP-..." /></label>
						<label>Relation
							<select name="relation" defaultValue="uses">
								{CITATION_RELATIONS.map((rel) => <option key={rel} value={rel}>{rel}</option>)}
							</select>
						</label>
						<label className="full">Evidence URL <input name="evidence_url" type="url" placeholder="https://github.com/owner/repo/blob/main/lakefile.toml or PR/paper URL" /></label>
						<label className="full">Supporting note <textarea name="note" rows={2} placeholder="Quote the dependency, benchmark, or citation context." /></label>
						<label>Reproduction coverage <input name="coverage" placeholder="Optional: e.g. Figs. 2-4 of 5" /></label>
						<label>Reproduction outcome
							<select name="outcome" defaultValue="">
								<option value="">(not a reproduction)</option>
								{REPRODUCTION_OUTCOMES.map((o) => <option key={o} value={o}>{o}</option>)}
							</select>
						</label>
						<label>Compute <input name="compute" placeholder="Optional: e.g. 1x A100" /></label>
						<label>Runtime <input name="runtime" placeholder="Optional: e.g. 12m" /></label>
						<label className="full">Discrepancy / errata <input name="discrepancy" placeholder="Optional: typos, factor mismatches, convergence differences" /></label>
					</div>
					<button className="btn-primary">Submit for verification</button>
				</form>
			</details>
		</section>
	);
}
