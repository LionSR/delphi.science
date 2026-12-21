'use client';

import { Fragment, useState } from 'react';
import { recordPath } from '#lib/view.ts';
import type { ImpactCounts, ImpactLevel, ModelImpact } from '#lib/records/model-impact.ts';
import { count, n } from '../activity/format.ts';
import { impactName } from './model-labels.ts';
import styles from './impact.module.css';

const levels = { families: 'Models', versions: 'Versions', providers: 'Providers', tools: 'Tools' };
const labels = { families: 'Model or family', versions: 'Model version', providers: 'Provider', tools: 'Coding agent or tool' };
const scopes = { all: 'All', independent: 'Independent' };
type Scope = keyof typeof scopes;
const limit = 8;

function Threshold({ score, scope, name }: { score: ImpactCounts; scope: Scope; name: string }) {
	const { h, boundary: works } = score;
	const last = works[h - 1],
		next = works[h];
	return (
		<div className={styles.evidence}>
			<p>
				<strong>
					{name} · {scopes[scope]} AI citations · <i>h</i> = {n(h)}
				</strong>
			</p>
			<p>
				{last ? (
					<>
						Rank {n(h)} has {count(last.n, 'citation')}.{' '}
						{next ? (
							<>
								Rank {n(h + 1)} has {count(next.n, 'citation')}. A score of {n(h + 1)} requires {count(h + 1, 'work')}{' '}
								with at least {n(h + 1)} citations each.
							</>
						) : (
							'Every credited work meets the threshold.'
						)}
					</>
				) : (
					'No credited work has a qualifying citation.'
				)}
			</p>
			{h > 0 && <p>Rank above, citations below. Select a count to open the work.</p>}
			<ol aria-label="Ranked works and their AI citations">
				{works.map(({ id, n: citations }, i) => (
					<li key={id}>
						<a href={recordPath(id) + (citations ? '#citations' : '')} data-next={i === h || undefined} title={id}>
							<span className="sr-only">Rank </span>
							<span>{i + 1}</span>
							<strong>{n(citations)}</strong>
							<span className="sr-only">
								{citations === 1 ? 'AI citation' : 'AI citations'} · {id}
							</span>
						</a>
					</li>
				))}
			</ol>
		</div>
	);
}

function Range({ all, independent, max }: { all: number; independent: number; max: number }) {
	// The two dots share a zero and a common maximum for every row of this ranking.
	const x = (h: number) => 4 + (112 * h) / max;
	return (
		<svg className={styles.range} viewBox="0 0 120 12" aria-hidden="true">
			<path d="M4 6H116" stroke="var(--rule)" />
			<path d={`M${x(independent)} 6H${x(all)}`} stroke="currentColor" strokeWidth="1.5" />
			<circle cx={x(all)} cy="6" r="3.3" fill="currentColor" />
			{all !== independent && (
				<circle cx={x(independent)} cy="6" r="2.8" fill="var(--bg)" stroke="currentColor" strokeWidth="1.4" />
			)}
		</svg>
	);
}

export function ImpactTable({ impact }: { impact: ModelImpact }) {
	const available = (Object.keys(levels) as ImpactLevel[]).filter((level) => impact[level].length > 0);
	const [level, setLevel] = useState<ImpactLevel>(available[0]);
	const [scope, setScope] = useState<Scope>('all');
	const [expanded, setExpanded] = useState('');
	const [more, setMore] = useState(false);
	if (!available.length) return <p className="count">No specific model or provider was identified in this selection.</p>;
	const rows = [...impact[level]].sort(
		(a, b) => b[scope].h - a[scope].h || b[scope].citations - a[scope].citations || b.works - a.works || a.id.localeCompare(b.id),
	);
	const max = Math.max(1, ...rows.map((row) => row.all.h));
	const label = labels[level];
	const shown = more ? rows : rows.slice(0, limit);
	return (
		<div className={styles.board}>
			<div className={styles.controls}>
				<div role="group" aria-label="Credit declarations to">
					{available.map((key) => (
						<button
							type="button"
							key={key}
							aria-pressed={key === level}
							onClick={() => {
								setLevel(key);
								setMore(false);
								setExpanded('');
							}}
						>
							{levels[key]}
						</button>
					))}
				</div>
				<span>
					<b aria-hidden="true">●</b> All AI citations <b aria-hidden="true">○</b> Independent only
				</span>
			</div>
			<table>
				<caption className="sr-only">
					AI h-index by {label}. Sort by either h-index. Expand a row to inspect the ranked works.
				</caption>
				<thead>
					<tr>
						<th scope="col">{label}</th>
						<th scope="col">Works</th>
						<th scope="col" className={styles.extra}>
							Cited
						</th>
						<th scope="col" className={styles.extra}>
							AI citations
						</th>
						<th scope="col" className={styles.plot}>
							AI h-index
						</th>
						{(Object.keys(scopes) as Scope[]).map((key) => (
							<th key={key} scope="col" aria-sort={scope === key ? 'descending' : undefined}>
								<button type="button" onClick={() => setScope(key)} aria-label={`${scopes[key]} AI h-index`}>
									{scopes[key]}
									{scope === key && <span aria-hidden="true"> ↓</span>}
								</button>
							</th>
						))}
					</tr>
				</thead>
				<tbody>
					{shown.map((row) => {
						const active = expanded === row.id;
						const name = impactName(row.id, level);
						return (
							<Fragment key={row.id}>
								<tr>
									<th scope="row">
										<button type="button" aria-expanded={active} onClick={() => setExpanded(active ? '' : row.id)}>
											<span aria-hidden="true">{active ? '−' : '+'}</span>
											{name}
										</button>
									</th>
									<td>{n(row.works)}</td>
									<td className={styles.extra}>{n(row[scope].cited)}</td>
									<td className={styles.extra}>{n(row[scope].citations)}</td>
									<td className={styles.plot}>
										<Range all={row.all.h} independent={row.independent.h} max={max} />
									</td>
									<td data-active={scope === 'all' || undefined}>{n(row.all.h)}</td>
									<td data-active={scope === 'independent' || undefined}>{n(row.independent.h)}</td>
								</tr>
								{active && (
									<tr>
										<td colSpan={7}>
											<Threshold score={row[scope]} scope={scope} name={name} />
										</td>
									</tr>
								)}
							</Fragment>
						);
					})}
				</tbody>
			</table>
			{rows.length > limit && (
				<button type="button" className={styles.more} aria-expanded={more} onClick={() => setMore(!more)}>
					{more ? 'Show fewer' : `Show ${n(rows.length - limit)} more`}
				</button>
			)}
			<p className="count" aria-live="polite">
				{level === 'providers'
					? 'Providers receive credit for declarations naming the lab or one of its tools or models.'
					: level === 'tools'
						? 'A declared coding agent or tool receives credit even when the underlying model is unknown.'
						: level === 'families'
							? 'A family receives one credit per work, even if several releases are named. Broad declarations stay under their original label.'
							: 'Only explicitly named versions receive credit. Tool and provider names cannot identify a release.'}{' '}
				Select a row to inspect the works behind the {scope === 'all' ? 'all-citation' : 'independent'} score.
			</p>
		</div>
	);
}
