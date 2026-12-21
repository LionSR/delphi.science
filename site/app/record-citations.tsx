// Incoming/outgoing citations, OpenAlex scholarly counts, pending proposals, and proposal form on a record page.
import { submitCitationProposal } from '#app/actions.ts';
import {
	externalCitingLabel,
	externalCitingUrl,
	isAiResearchSource,
	shortAuthors,
	visibleCitationContext,
	type CitationSort,
	type OutgoingCitation,
	type RecordCitationHistory,
} from '#lib/records/citations.ts';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { date, recordPath, source, tex } from '#lib/view.ts';
import { CitationDays } from './activity/citation-days.tsx';

export { RecordMissionSection, RecordReproductionsSection } from './record-mission.tsx';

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

function CitationRow({
	sourceKey,
	href,
	external,
	title,
	authors,
	citations = 0,
	extCitations = 0,
	stars = 0,
	relation,
	sameGroup,
	eligible = true,
	evidenceUrl,
	when,
	context,
}: {
	sourceKey: string;
	href: string;
	external: boolean;
	title: string;
	authors: string;
	citations?: number;
	extCitations?: number;
	stars?: number;
	relation: string;
	sameGroup: boolean;
	eligible?: boolean;
	evidenceUrl?: string;
	when?: string | null;
	context?: string;
}) {
	const tag = source(sourceKey);
	const by = shortAuthors(authors);
	const note = context ? visibleCitationContext(context) : '';
	const provenance = !note && context ? context : undefined;
	return (
		<li>
			<span className="meta">
				<a className="tag" href={tag.href} title={tag.title}>{tag.name}</a>
				<a href={href} rel={external ? 'external' : undefined} title={relation === 'cites' ? provenance : undefined}>{tex(title)}</a>
				{by ? <span>{by}</span> : null}
				{citations > 0 ? <span className="cite-inline">{citations.toLocaleString('en')} {citations === 1 ? 'citation' : 'citations'}</span>
					: extCitations > 0 ? <span className="cite-inline">{extCitations.toLocaleString('en')} OpenAlex cites</span> : null}
				{stars > 0 ? <span className="star-inline">★ {stars.toLocaleString('en')}</span> : null}
				{relation !== 'cites' ? <span className="pill muted" title={provenance}>{relation}</span> : null}
				{sameGroup ? <span className="pill muted">same group</span> : null}
				{!eligible ? <span className="pill muted">uncounted fork</span> : null}
				{evidenceUrl ? <a className="external" href={evidenceUrl} rel="external" title={provenance}>evidence</a> : null}
				{when ? <span>{date(when)}</span> : null}
			</span>
			{note ? <p>{note}</p> : null}
		</li>
	);
}

export function RecordCitationsSection({
	id,
	back,
	citData,
	sort = 'important',
}: {
	id: string;
	back: string;
	citData: RecordCitationHistory;
	sort?: CitationSort;
}) {
	const {
		citedBy, cites, totalCitedBy, independentCitedBy, arxivCitedBy, scholarlyCitedBy, softwareCitedBy,
		reproductionCitedBy, totalCites, totalExtractedRefs, externalCitations, proposals,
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
					<CitationDays days={citData.independentByDay} total={independentCitedBy} />
					{(totalCitedBy > citedBy.length || citedBy.length > 1) && (
						<div className="results-heading cite-bar">
							<p className="count">
								{totalCitedBy > citedBy.length ? (
									<>Showing {citedBy.length} of {totalCitedBy.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cites:${id}`)}&sort=${sort === 'newest' ? 'newest' : 'cited'}`}>View all in search</a></>
								) : (
									<>{citedBy.length} citing {citedBy.length === 1 ? 'work' : 'works'}</>
								)}
							</p>
							{citedBy.length > 1 && (
								<nav className="tabs home-order" aria-label="Order citing works">
									<a href={`${back}#citations`} aria-current={sort === 'important' ? 'page' : undefined}>Most cited</a>
									<a href={`${back}?csort=newest#citations`} aria-current={sort === 'newest' ? 'page' : undefined}>Newest</a>
								</nav>
							)}
						</div>
					)}
					<ul className="voters">
						{citedBy.map((c) => (
							<CitationRow
								key={`${c.citing_key}:${c.relation}`}
								sourceKey={c.citing_source || c.citing_key.split('/')[0]}
								href={c.citing_id ? recordPath(c.citing_id) : (c.citing_url || externalCitingUrl(c.citing_key))}
								external={!c.citing_id}
								title={c.title || externalCitingLabel(c.citing_key)}
								authors={c.authors}
								citations={c.citing_citations}
								extCitations={c.citing_ext_citations}
								stars={c.citing_stars}
								relation={c.relation}
								sameGroup={c.same_group}
								eligible={c.eligible}
								evidenceUrl={c.evidence_url}
								when={c.cited_at}
								context={c.context}
							/>
						))}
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
					<summary>
						References in index ({totalCites.toLocaleString('en')}{totalExtractedRefs > totalCites ? ` of ${totalExtractedRefs.toLocaleString('en')} extracted` : ''})
					</summary>
					{totalCites > cites.length && (
						<p className="count">Showing {cites.length} of {totalCites.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cited_by:${id}`)}&sort=cited`}>View all in search</a></p>
					)}
					<ul className="voters">
						{cites.map((c) => (
							<CitationRow
								key={`${c.cited_id}:${c.relation}`}
								sourceKey={c.source}
								href={recordPath(c.cited_id)}
								external={false}
								title={c.title}
								authors={c.authors}
								citations={c.citations}
								stars={c.stars}
								relation={c.relation}
								sameGroup={c.same_group}
								evidenceUrl={c.evidence_url}
								when={c.published}
							/>
						))}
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
						<label>Citing paper or repo ID <input name="citing_id" required placeholder="e.g. github/owner__repo or app/APP-..." /></label>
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
						<label className="full">Discrepancy or errata <input name="discrepancy" placeholder="Optional: typos, factor mismatches, convergence differences" /></label>
					</div>
					<button className="btn-primary">Submit for verification</button>
				</form>
			</details>
		</section>
	);
}
