// Citing works, references, pending proposals and the proposal form on a record page.
import { Define } from '#app/define.tsx';
import { CitationProposalForm } from '#app/citation-proposal-form.tsx';
import {
	externalCitingLabel,
	externalCitingUrl,
	shortAuthors,
	visibleCitationContext,
	type CitationSort,
	type IncomingCitation,
	type OutgoingCitation,
	type RecordCitationHistory,
} from '#lib/records/citations.ts';
import { Icon } from '#app/glyph.tsx';
import { date, excerpt, recordPath, source, tex } from '#lib/view.ts';
import { FoldList } from './fold-list.tsx';

type Citing = IncomingCitation | OutgoingCitation;

/** Repositories are listed apart from papers: a reader looking for literature should not have to sort through them. */
export const isRepository = (sourceKey: string) => sourceKey === 'github' || sourceKey === 'lean';

/** One work as a bibliography entry: title, then authors, source, date and what it does with the cited work. */
function CitationRow({ c, quoted }: { c: Citing; quoted?: Set<string> }) {
	const incoming = 'citing_key' in c;
	const id = incoming ? c.citing_id : c.cited_id;
	const sourceKey = incoming ? sourceOf(c) : c.source;
	const href = id ? recordPath(id) : incoming ? c.citing_url || externalCitingUrl(c.citing_key) : '';
	const title = c.title || (incoming ? externalCitingLabel(c.citing_key) : c.cited_id);
	const by = shortAuthors(c.authors);
	const context = incoming ? c.context : '';
	const note = visibleCitationContext(context);
	const provenance = !note && context ? context : undefined;
	const citations = incoming ? c.citing_citations : c.citations;
	const openAlex = incoming ? c.citing_ext_citations : 0;
	const stars = incoming ? c.citing_stars : c.stars;
	const when = incoming ? c.cited_at : c.published;
	return (
		<li id={incoming ? citingAnchor(c) : undefined} className="work-row">
			<div>
			<a className="work-title" href={href} rel={id ? undefined : 'external'} title={provenance}>{tex(title)}</a>
			<p className="meta">
				{by ? <span>{by}</span> : null}
				{c.relation !== 'cites' && c.relation !== 'background' ? <span>{incoming ? RELATION_TEXT[c.relation] ?? c.relation : c.relation === 'uses' ? 'used here' : c.relation}</span> : null}
				{c.same_group ? <span>same group</span> : null}
				{incoming && !c.eligible ? <span>fork, not counted</span> : null}
				{c.evidence_url ? <a href={c.evidence_url} rel="external" title={provenance}>evidence</a> : null}
			</p>
			{note && !(id && quoted?.has(id)) ? <p className="excerpt">{tex(excerpt(note))}</p> : null}
			</div>
			<p className="work-facts">
				<span>{source(sourceKey).name}</span>
				{when ? <time dateTime={String(when)}>{date(when)}</time> : null}
				{citations > 0 ? <span title={`Cited by ${citations.toLocaleString('en')}`}><Icon name="cite" /><span className="sr-only">Cited by </span>{citations.toLocaleString('en')}</span>
					: openAlex > 0 ? <span title={`${openAlex.toLocaleString('en')} citations on OpenAlex`}><Icon name="cite" /><span className="sr-only">Citations on OpenAlex: </span>{openAlex.toLocaleString('en')}</span> : null}
				{stars > 0 ? <span title="GitHub stars"><Icon name="star" /><span className="sr-only">GitHub stars: </span>{stars.toLocaleString('en')}</span> : null}
			</p>
		</li>
	);
}

export const sourceOf = (c: IncomingCitation) => c.citing_source || c.citing_key.split('/')[0];

/** The page anchor of a citing work. */
export const citingAnchor = (c: IncomingCitation) => `cite-${encodeURIComponent(c.citing_key).replaceAll('%', '_')}`;

/** What a citing work does with this one, where it does more than cite it. */
const RELATION_TEXT: Record<string, string> = {
	uses: 'uses this work',
	adapts: 'adapts this work',
	extends: 'extends this work',
	formalizes: 'formalizes this work',
	implements: 'implements this work',
	reproduces: 'reproduces this work',
};

export function RecordCitationsSection({
	id,
	back,
	citData,
	sort = 'important',
	quoted,
}: {
	id: string;
	back: string;
	citData: RecordCitationHistory;
	sort?: CitationSort;
	/** Records already quoted among the responses; their excerpt is not repeated here. */
	quoted?: Set<string>;
}) {
	const { citedBy, cites, totalCitedBy, independentCitedBy, totalCites, totalExtractedRefs, externalCitations } = citData;
	const papers = citedBy.filter((c) => !isRepository(sourceOf(c)));
	const repositories = citedBy.filter((c) => isRepository(sourceOf(c)));
	const openAlex = externalCitations && externalCitations.count > 0 ? externalCitations : null;
	const row = (c: Citing) => <CitationRow key={`${'citing_key' in c ? c.citing_key : c.cited_id}:${c.relation}`} c={c} quoted={quoted} />;
	return (
		<>
			{(citedBy.length > 0 || openAlex) && (
				<section id="citations" className="record-section" aria-label="Citing works">
					<div className="section-heading">
						<h2><Icon name="cite" />Cited by{citedBy.length > 0 && ` ${independentCitedBy.toLocaleString('en')}`}</h2>
						{citedBy.length > 1 && (
							<nav className="tabs home-order" aria-label="Order citing works">
								<a href={`${back}#citations`} aria-current={sort === 'important' ? 'page' : undefined}>Most cited</a>
								<a href={`${back}?csort=newest#citations`} aria-current={sort === 'newest' ? 'page' : undefined}>Newest</a>
							</nav>
						)}
					</div>
					{totalCitedBy > independentCitedBy && (
						<p className="count"><Define term="independent-citation">Independent works</Define> only. Counting works by the same group, {totalCitedBy.toLocaleString('en')}.</p>
					)}
					{totalCitedBy > citedBy.length && (
						<p className="count">Showing {citedBy.length} of {totalCitedBy.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cites:${id}`)}&sort=${sort === 'newest' ? 'newest' : 'cited'}`}>View all in search</a></p>
					)}
					{openAlex && (
						<p className="count"><a href={openAlex.url} rel="external">OpenAlex</a> counts {openAlex.count.toLocaleString('en')} scholarly {openAlex.count === 1 ? 'citation' : 'citations'}.</p>
					)}
					{papers.length > 0 && (
						<>
							{repositories.length > 0 && <h3><Icon name="paper" />Papers <span className="n">{papers.length}</span></h3>}
							<FoldList className="works" items={papers.map(row)} first={8} more={(n) => `Show ${n} more papers`} />
						</>
					)}
					{repositories.length > 0 && (
						<>
							{papers.length > 0 && <h3><Icon name="code" />Software and Lean <span className="n">{repositories.length}</span></h3>}
							<FoldList className="works" items={repositories.map(row)} first={papers.length > 0 ? 4 : 8} more={(n) => `Show ${n} more repositories`} />
						</>
					)}
				</section>
			)}
			{(cites.length > 0 || totalExtractedRefs > 0) && (
				<section id="references" className="record-section" aria-label="References">
					<h2><Icon name="list" />References</h2>
					{totalExtractedRefs > 0 && (
						<p className="count">
							{totalCites > 0 ? `${totalCites.toLocaleString('en')} of ${Math.max(totalExtractedRefs, totalCites).toLocaleString('en')} references are in this index. ` : 'None of the references are in this index yet. '}
							<a href={`${back}/references`}>View the full bibliography</a>
						</p>
					)}
					{totalCites > cites.length && (
						<p className="count">Showing {cites.length} of {totalCites.toLocaleString('en')}. <a href={`/?q=${encodeURIComponent(`cited_by:${id}`)}&sort=cited`}>View all in search</a></p>
					)}
					<FoldList className="works" items={cites.map(row)} first={8} more={(n) => `Show ${n} more references`} />
				</section>
			)}
		</>
	);
}

/** Pending proposals and the form to add one. */
export function RecordProposals({ id, back, proposals }: { id: string; back: string; proposals: RecordCitationHistory['proposals'] }) {
	return (
		<>
			{proposals.length > 0 && (
				<details className="panel">
					<summary>Proposed links awaiting verification ({proposals.length})</summary>
					<ul className="works">
						{proposals.map((p) => (
							<li key={p.id}>
								<a className="work-title" href={recordPath(p.citing_id)}>{tex(p.citing_title || p.citing_id)}</a>
								<p className="meta">
									<span>{p.relation}</span>
									<span>proposed by @{p.proposed_by}</span>
									{p.evidence_url ? <a href={p.evidence_url} rel="external">evidence</a> : null}
								</p>
								{p.note ? <p className="excerpt">{p.note}</p> : null}
							</li>
						))}
					</ul>
				</details>
			)}
			<details className="panel">
				<summary>Propose a citation, software dependency or reproduction</summary>
				<CitationProposalForm fixedTargetId={id} back={back} />
			</details>
		</>
	);
}
