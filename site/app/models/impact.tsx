'use client';

import { Fragment, useState } from 'react';
import { recordPath } from '#lib/view.ts';
import type { ImpactCounts, ImpactLevel, ModelImpact } from '#lib/records/model-impact.ts';
import { count, n } from '../activity/format.ts';
import { impactName, rowProvider } from './model-labels.ts';
import { ProviderLogo } from '#app/provider-logos.tsx';
import styles from './impact.module.css';

const levels = { families: 'Models', versions: 'Versions', providers: 'Providers', tools: 'Harnesses' };
const labels = { families: 'Model or family', versions: 'Model version', providers: 'Provider', tools: 'Harness' };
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
					{name}: <i>h</i> = {n(h)}, counting {scopes[scope].toLowerCase()} AI citations
				</strong>
			</p>
			<p>
				{last ? (
					<>
						The work ranked {n(h)} has {count(last.n, 'citation')}.{' '}
						{next ? (
							<>
								The next has {count(next.n, 'citation')}. An h-index of {n(h + 1)} needs {count(h + 1, 'work')}{' '}
								with at least {n(h + 1)} citations each.
							</>
						) : (
							'All works that name it have at least that many.'
						)}
					</>
				) : (
					'No work that names it has such a citation.'
				)}
			</p>
			<ol aria-label="Ranked works and their AI citations">
				{works.map(({ id, n: citations }, i) => (
					<li key={id}>
						<a href={recordPath(id) + (citations ? '#citations' : '')} data-next={i === h || undefined} title={id}>
							<span className="sr-only">Rank </span>
							<span>{i + 1}</span>
							<strong>{n(citations)}</strong>
							<span className="sr-only">
								{citations === 1 ? 'AI citation' : 'AI citations'}, {id}
							</span>
						</a>
					</li>
				))}
			</ol>
		</div>
	);
}

/** Citations of a group's works from most to least cited. The shaded square, h works by h citations, is the h-index.
 * Rows share one scale, and a bar that would leave the chart is cut near its top. */
function Curve({ score: { h, top }, max }: { score: ImpactCounts; max: number }) {
	const cap = Math.ceil(max * 1.4) + 1, unit = 24 / cap;
	const bars = top.slice(0, Math.floor(120 / unit));
	return (
		<svg className={styles.curve} viewBox="0 0 120 24" aria-hidden="true">
			<rect y={24 - h * unit} width={h * unit} height={h * unit} />
			{bars.map((n, i) => (
				<path
					key={i}
					data-in={i < h || undefined}
					strokeWidth={unit * 0.7}
					strokeDasharray={n > cap ? `${22 - unit * 0.6} 1.4 100` : undefined}
					d={`M${(i + 0.5) * unit} 24v${-Math.min(n, cap) * unit}`}
				/>
			))}
		</svg>
	);
}

export function ImpactTable({ impact, initial = '' }: { impact: ModelImpact; initial?: string }) {
	const available = (Object.keys(levels) as ImpactLevel[]).filter((level) => impact[level].length > 0);
	const [level, setLevel] = useState<ImpactLevel>(available.find((level) => level === initial) ?? available[0]);
	const [scope, setScope] = useState<Scope>('all');
	const [expanded, setExpanded] = useState('');
	const [more, setMore] = useState(false);
	if (!available.length) return <p className="count">No work in this selection names a model, provider or harness.</p>;
	const rows = [...impact[level]].sort(
		(a, b) => b[scope].h - a[scope].h || b[scope].citations - a[scope].citations || b.works - a.works || a.id.localeCompare(b.id),
	);
	const max = Math.max(1, ...rows.map((row) => row.all.h));
	const label = labels[level];
	const shown = more ? rows : rows.slice(0, limit);
	return (
		<div className={styles.board}>
			<div className={styles.controls}>
				<div role="group" aria-label="Group works by">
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
			</div>
			<table>
				<caption className="sr-only">
					AI h-index by {label.toLowerCase()}, from all or only independent AI citations. Expand a row to see its most cited works.
				</caption>
				<thead>
					<tr>
						<th scope="col">{label}</th>
						<th scope="col">Works</th>
						<th scope="col" className={styles.extra}>
							Cited works
						</th>
						<th scope="col" className={styles.extra}>
							AI citations
						</th>
						<th scope="col" className={styles.plot}>
							Citations per work
						</th>
						{(Object.keys(scopes) as Scope[]).map((key) => (
							<th key={key} scope="col" aria-sort={scope === key ? 'descending' : undefined}>
								<button type="button" onClick={() => setScope(key)} aria-label={`${scopes[key]} AI h-index`}>
									<i>h</i> ({scopes[key].toLowerCase()})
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
											<span className={`ai-color-${rowProvider(row.id, level)}`}>
												<ProviderLogo provider={rowProvider(row.id, level)} />
											</span>
											{name}
										</button>
									</th>
									<td>{n(row.works)}</td>
									<td className={styles.extra}>{n(row[scope].cited)}</td>
									<td className={styles.extra}>{n(row[scope].citations)}</td>
									<td className={styles.plot}>
										<Curve score={row[scope]} max={max} />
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
		</div>
	);
}
