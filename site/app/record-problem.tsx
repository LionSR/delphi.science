// Problem metadata, cross-listings, and Lean formalization links on a record page.
import type { Item } from '#lib/api/schema.ts';
import { externalCitingUrl } from '#lib/records/citations.ts';
import { formatFormalizationLink } from '#lib/records/missions.ts';
import { date, identifierUrl, recordPath, tex } from '#lib/view.ts';

export function RecordProblem({
	recordSource,
	problem,
	sameAs,
	formalizes,
	formalizedBy,
	formalizations,
	reproductionUrls = [],
}: {
	recordSource?: string;
	problem?: Item['problem'];
	sameAs: string[];
	formalizes: NonNullable<Item['formalizes']>;
	formalizedBy: NonNullable<Item['formalized_by']>;
	formalizations: NonNullable<Item['formalizations']>;
	reproductionUrls?: string[];
}) {
	const reproUrlSet = new Set(reproductionUrls.map((u) => u.trim().replace(/\/+$/, '')));
	const visibleFormalizations = formalizations.filter((u) => !reproUrlSet.has(u.trim().replace(/\/+$/, '')));
	return (
		<>
			{problem?.posed_by?.length || problem?.source ? (
				<p className="meta">
					{problem.posed_by?.length ? <span>Posed by {problem.posed_by.join(', ')}{problem.posed ? `, ${problem.posed}` : ''}</span> : null}
					{problem.source ? <a href={problem.source} rel="external">{problem.collection === 'iqoqi-oqp' ? 'Original statement (IQOQI Vienna)' : 'Original statement'}</a> : null}
				</p>
			) : null}
			{problem && (problem.checked || problem.evidence || problem.verification || problem.benchmark) ? (
				<p className="meta">
					{problem.checked ? <span>Status checked {date(problem.checked)}</span> : null}
					{problem.evidence ? <span>Source evidence: {problem.evidence}</span> : null}
					{problem.verification ? <span>Answer review: {problem.verification}</span> : null}
					{problem.benchmark ? <span>{problem.benchmark} task; scores do not settle the problem</span> : null}
				</p>
			) : null}
			{problem?.target ? <p className="count"><strong>Verification target or checker scope:</strong> {tex(problem.target)}</p> : null}
			{problem?.variants?.length ? (
				<section className="record-section" aria-label="Remaining questions and variants">
					<h2>Remaining questions &amp; variants</h2>
					{problem.variants.map((v) => <p key={`${v.source}:${v.statement}`}>{tex(v.statement)}{v.source ? <> <a className="external" href={v.source}>Source</a></> : null}</p>)}
				</section>
			) : null}
			{problem?.references?.length ? (
				<details className="panel">
					<summary>Problem references &amp; evidence ({problem.references.length})</summary>
					<ul className="plain">
						{problem.references.map((ref) => <li key={`${ref.url}:${ref.role}:${ref.title}`}>
							{ref.url ? <a className="external" href={ref.url}>{tex(ref.title)}</a> : tex(ref.title)}
							{[ref.role, ref.year].filter(Boolean).length ? <span className="meta-inline"> ({[ref.role, ref.year].filter(Boolean).join(', ')})</span> : null}
						</li>)}
					</ul>
				</details>
			) : null}
			{problem?.related?.length ? <p className="meta"><span>Related problems</span>{problem.related.map((rid) => <a key={rid} href={recordPath(rid)}><code>{rid}</code></a>)}</p> : null}
			{problem?.same_as?.length ? <p className="meta"><span>Also listed as</span>{problem.same_as.map((rid) => <code key={rid}>{rid}</code>)}</p> : null}
			{sameAs.length > 0 && (
				<p className="meta">
					<span>Also indexed as</span>
					{sameAs.map((sid) => {
						const label = sid.startsWith('arxiv/') ? `arXiv:${sid.slice(6)}`
							: sid.startsWith('hexagon/') ? `Hexagon ${sid.slice(8)}`
							: sid.startsWith('aixiv-online/') ? `aiXiv.online ${sid.slice(13)}`
							: sid.startsWith('palomar/') ? `${sid.slice(8)} (Palomar)`
							: sid.startsWith('zenodo/') ? `Zenodo ${sid.slice(7)}`
							: sid.startsWith('app/') ? `${sid.slice(4)} (APP)`
							: sid;
						const href = externalCitingUrl(sid);
						return href
							? <a key={sid} className="external" href={href} rel="external">{label}</a>
							: <code key={sid}>{sid}</code>;
					})}
				</p>
			)}
			{formalizes.length > 0 && (
				<p className="meta">
					<span>{problem ? 'Posed in' : recordSource === 'github' ? 'Companion paper / formalizes' : 'Formalizes'}</span>
					{formalizes.map((f) => <a key={f.identifier} href={f.record ? recordPath(f.record) : identifierUrl(f.identifier)}>{tex(f.title || f.identifier)}</a>)}
				</p>
			)}
			{formalizedBy.length > 0 && (() => {
				const hasRepos = formalizedBy.some((b) => String(b.id ?? '').startsWith('github/'));
				const label = recordSource === 'github'
					? 'Palomar entries in this repository'
					: hasRepos ? 'Code & formalizations' : 'Stated in Lean';
				return formalizedBy.length > 8 ? (
					<details className="panel">
						<summary>{label} ({formalizedBy.length})</summary>
						<ul className="plain">
							{formalizedBy.map((b) => <li key={b.id}><a href={recordPath(b.id ?? '')}>{tex(b.title ?? '')}</a></li>)}
						</ul>
					</details>
				) : (
					<p className="meta">
						<span>{label}</span>
						{formalizedBy.map((b) => <a key={b.id} href={recordPath(b.id ?? '')}>{tex(b.title ?? '')}</a>)}
					</p>
				);
			})()}
			{visibleFormalizations.length > 0 && (
				<p className="meta">
					<span>{problem ? 'Formal proofs of its statements' : 'Lean formalizations'}</span>
					{visibleFormalizations.map((u) => {
						const { label } = formatFormalizationLink(u);
						return <a key={u} className="external" href={u} rel="external" title={u}>{label}</a>;
					})}
				</p>
			)}
		</>
	);
}
