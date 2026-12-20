// Citation graph, reproduction audits, agent runner prompt, and community proposal sections for a record page.
import type { ReactNode } from 'react';
import { submitCitationProposal } from '#app/actions.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import {
	externalCitingLabel, externalCitingUrl, isAiResearchSource, shortAuthors,
	type OutgoingCitation, type RecordCitations, type ReproductionReport,
} from '#lib/records/citations.ts';
import { claimTaskHref, type ForumClaim, type MissionData } from '#lib/records/missions.ts';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { date, identifierUrl, recordPath, SITE, source, tex } from '#lib/view.ts';

/** Compact inline bar listing AI / formal / research-software works cited by a non-AI paper. */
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

function outcomePillClass(rep: ReproductionReport): string {
	if (rep.outcome === 'discrepancy' || rep.outcome === 'failed') return 'pill warn';
	return rep.verified ? 'pill accent' : 'pill muted';
}

function ReproductionTable({
	rows,
	firstColumn,
	outcomeColumn,
	artifactLabel,
	renderFirst,
}: {
	rows: ReproductionReport[];
	firstColumn: string;
	outcomeColumn: string;
	artifactLabel: string;
	renderFirst: (rep: ReproductionReport) => ReactNode;
}) {
	return (
		<table className="repro-table">
			<thead>
				<tr><th>{firstColumn}</th><th>Coverage</th><th>{outcomeColumn}</th><th>Compute</th><th>Artifact</th></tr>
			</thead>
			<tbody>
				{rows.map((rep) => (
					<tr key={rep.id}>
						<td>{renderFirst(rep)}</td>
						<td>{rep.coverage || '—'}</td>
						<td>
							<span className={outcomePillClass(rep)}>
								{rep.verified ? `${rep.outcome} (verified)` : rep.outcome}
							</span>
							{rep.discrepancy ? ` ${rep.discrepancy}` : ''}
						</td>
						<td>{[rep.compute, rep.runtime].filter(Boolean).join(' · ') || '—'}</td>
						<td>{rep.artifact_url ? <a className="external" href={rep.artifact_url} rel="external">{artifactLabel}</a> : '—'}</td>
					</tr>
				))}
			</tbody>
		</table>
	);
}

/** Library/repository runner prompt, open target paper queue, and papers reproduced using this codebase. */
export function RecordMissionSection({
	id,
	record,
	libRepros,
	forumTopics = [],
	taskClaims = new Map(),
}: {
	id: string;
	record: Record<string, unknown>;
	libRepros: ReproductionReport[];
	forumTopics?: { id: number; title: string; open: boolean }[];
	taskClaims?: Map<string, ForumClaim[]>;
}) {
	const mission = record.mission as MissionData | undefined;
	const showRunner = Boolean(
		mission || (record.agent_ready && record.repo && (record.source === 'github' || record.source === 'app')),
	);
	if (!showRunner && libRepros.length === 0) return null;
	const tasks = mission?.tasks ?? [];
	const openCount = mission?.stats?.open_tasks ?? tasks.length ?? mission?.queue?.length ?? 0;
	const defaultPrompt = mission?.prompt || [
		`Use ${String(record.repo || record.url)} (${id}) to reproduce or optimize a paper on my machine.`,
		mission?.skill ? `Read the repository skill at ${mission.skill} first.` : 'Read AGENTS.md / README.md in the repository first.',
		mission?.queue?.length ? `Open target queue: ${mission.queue.slice(0, 8).join(', ')}.` : 'Pick a target paper (or one of my own prior papers).',
		`Before running, check ${SITE}/missions (or Delphi CLI / MCP) for existing partial reproductions, forum claims, and known errata on the target paper.`,
		'Run the computation, open a PR (or APP release), and submit the structured coverage, discrepancy, and compute report back to Delphi.',
	].join('\n');

	return (
		<section id="mission" className="record-section" aria-label="Reproduction workflow">
			<h2>
				{mission?.title ? tex(mission.title) : 'Run with your agent'}
				{libRepros.length > 0 ? ` (${libRepros.length} papers reproduced)` : ''}
			</h2>
			{mission?.summary ? <p>{tex(mission.summary)}</p> : null}
			{(mission?.kind || openCount > 0 || mission?.queue_url || mission?.protocol_url || mission?.contribute_url || mission?.forum_topic) && (
				<p className="meta">
					{mission?.kind ? <span className="pill accent">{mission.kind}</span> : null}
					{openCount > 0 ? <span><strong>{openCount}</strong> open {openCount === 1 ? 'task' : 'tasks'}</span> : null}
					{mission?.stats?.completed ? <span><strong>{mission.stats.completed}</strong> completed</span> : null}
					{mission?.stats?.families ? <span><strong>{mission.stats.families}</strong> families</span> : null}
					{mission?.stats?.discrepancies ? <span className="pill warn">{mission.stats.discrepancies} discrepancies</span> : null}
					{mission?.queue_url ? <a className="external" href={mission.queue_url} rel="external">Upstream queue</a> : null}
					{mission?.protocol_url ? <a className="external" href={mission.protocol_url} rel="external">Protocol</a> : null}
					{mission?.contribute_url ? <a className="external" href={mission.contribute_url} rel="external">Contribute guide</a> : null}
					{mission?.forum_topic ? <a href={`/forum/${mission.forum_topic}`}>Mission forum thread</a> : null}
					<a href="/missions">All missions</a>
				</p>
			)}
			{tasks.length === 0 && mission?.queue && mission.queue.length > 0 && (
				<p className="meta">
					<span>Open queue</span>
					{mission.queue.slice(0, 15).map((q) => (
						<a key={q} href={q.includes('/') ? recordPath(q) : identifierUrl(q)}><code>{q}</code></a>
					))}
				</p>
			)}
			{showRunner && (
				<details className="panel" open={Boolean(mission && tasks.length === 0)}>
					<summary>Copy agent prompt{mission?.skill ? ` (skill: ${mission.skill})` : ''}</summary>
					<CopyBlock text={defaultPrompt} label="Copy prompt" />
				</details>
			)}
			{tasks.length > 0 && (
				<details className="panel" open={tasks.length <= 10}>
					<summary>Open tasks ({tasks.length}{openCount > tasks.length ? ` of ${openCount}` : ''})</summary>
					<table className="repro-table">
						<thead>
							<tr><th>Task</th><th>Type &amp; group</th><th>Target &amp; scope</th><th>Coordination</th></tr>
						</thead>
						<tbody>
							{tasks.slice(0, 30).map((t) => {
								const matched: { id: number; title: string; open: boolean }[] = [];
								if (t.paper && taskClaims.has(t.paper)) matched.push(...(taskClaims.get(t.paper) ?? []));
								const idLow = t.id.toLowerCase();
								for (const ft of forumTopics) {
									if (ft.title.toLowerCase().includes(idLow) && !matched.some((x) => x.id === ft.id)) matched.push(ft);
								}
								return (
									<tr key={t.id}>
										<td>
											{t.url ? <a className="external" href={t.url} rel="external"><code>{t.id}</code></a> : <code>{t.id}</code>}
											{t.title && t.title.toLowerCase() !== t.id.replaceAll('-', ' ').toLowerCase() ? <div>{tex(t.title)}</div> : null}
										</td>
										<td>
											{t.kind ? <span className="pill muted">{t.kind}</span> : null}
											{t.group ? <div>{tex(t.group)}</div> : null}
										</td>
										<td>
											{t.paper ? <div><a href={t.paper.includes('/') ? recordPath(t.paper) : identifierUrl(t.paper)}><code>{t.paper}</code></a></div> : null}
											{t.summary ? <span>{tex(t.summary)}</span> : '—'}
										</td>
										<td>
											{matched.map((c) => (
												<div key={c.id}>
													<span className="pill accent">{c.open ? 'in progress' : 'discussed'}</span>{' '}
													<a href={`/forum/${c.id}`}>{tex(c.title)}</a>
												</div>
											))}
											<a href={claimTaskHref(id, t)}>Claim / discuss</a>
										</td>
									</tr>
								);
							})}
						</tbody>
					</table>
				</details>
			)}
			{libRepros.length > 0 && (
				<ReproductionTable
					rows={libRepros}
					firstColumn="Target paper"
					outcomeColumn="Outcome & notes"
					artifactLabel="link"
					renderFirst={(rep) => <a href={recordPath(rep.target_id)}>{tex(rep.target_title || rep.target_id)}</a>}
				/>
			)}
		</section>
	);
}

/** Structured reproduction and numerical audit comparison table on a target paper page. */
export function RecordReproductionsSection({ reproductions }: { reproductions: ReproductionReport[] }) {
	if (!reproductions.length) return null;
	const full = reproductions.filter((r) => r.outcome === 'reproduced').length;
	const partial = reproductions.filter((r) => r.outcome === 'partial').length;
	const discrepancies = reproductions.filter((r) => r.outcome === 'discrepancy').length;
	const verified = reproductions.filter((r) => r.verified).length;
	return (
		<section id="reproductions" className="record-section" aria-label="Reproductions and numerical audits">
			<h2>Reproductions &amp; numerical audits ({reproductions.length})</h2>
			<p className="meta">
				{full > 0 ? <span className="pill accent">{full} full {full === 1 ? 'match' : 'matches'}</span> : null}
				{partial > 0 ? <span className="pill muted">{partial} partial</span> : null}
				{discrepancies > 0 ? <span className="pill warn">{discrepancies} {discrepancies === 1 ? 'discrepancy' : 'discrepancies'}</span> : null}
				{verified > 0 ? <span>{verified} verified</span> : null}
				<a href="/missions?outcome=discrepancy#ledger">All literature discrepancies</a>
			</p>
			<ReproductionTable
				rows={reproductions}
				firstColumn="Implementation / library"
				outcomeColumn="Outcome & discrepancy"
				artifactLabel="artifact"
				renderFirst={(rep) => (
					rep.library_id ? <a href={recordPath(rep.library_id)}>{tex(rep.library_title || rep.library_id)}</a>
						: rep.source_record_id ? <a href={recordPath(rep.source_record_id)}>{tex(rep.source_title || rep.source_record_id)}</a>
							: rep.submitted_by ? `@${rep.submitted_by}` : '—'
				)}
			/>
		</section>
	);
}

/** Incoming citations, bucket totals, OpenAlex counts, outgoing references, pending proposals, and proposal form. */
export function RecordCitationsSection({
	id,
	back,
	citData,
}: {
	id: string;
	back: string;
	citData: RecordCitations;
}) {
	const {
		citedBy, cites, totalCitedBy, independentCitedBy, arxivCitedBy,
		scholarlyCitedBy, softwareCitedBy, reproductionCitedBy,
		totalCites, externalCitations, proposals,
	} = citData;

	return (
		<section id="citations" className="record-section" aria-label="Citations">
			{citedBy.length > 0 && (
				<>
					<h2>
						Cited by {independentCitedBy.toLocaleString('en')}
						{(arxivCitedBy > 0 || totalCitedBy > independentCitedBy) ? (
							<span className="meta-inline">
								{' '}({[
									arxivCitedBy > 0 ? `${arxivCitedBy.toLocaleString('en')} from arXiv/journals` : '',
									totalCitedBy > independentCitedBy ? `${totalCitedBy.toLocaleString('en')} total incl. same-group` : '',
								].filter(Boolean).join('; ')})
							</span>
						) : null}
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
