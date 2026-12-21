'use client';

import { useState } from 'react';
import type { SourceHistory } from '#lib/records/activity.ts';
import { source } from '#lib/view.ts';
import { count, n, publishedHref } from './format.ts';
import { monthLabel, monthlyValues, yearEnding } from './months.ts';
import styles from './activity.module.css';

export function Monthly({ sources, current }: { sources: SourceHistory[]; current: string }) {
	const [end, setEnd] = useState(current);
	const [cumulative, setCumulative] = useState(false);
	const dated = sources.filter((row) => row.n > row.undated);
	if (!dated.length) return <p className={styles.note}>No publication dates are available yet.</p>;
	const ends = [...new Set([current, ...dated.flatMap((row) => Object.keys(row.months))])].sort();
	const position = ends.indexOf(end);
	const months = yearEnding(end);
	const period = cumulative ? `[* TO ${end}]` : end;
	const description = `${cumulative ? 'through' : 'in'} ${monthLabel(end, true)}`;
	const rows = dated.map((row) => ({
		key: row.source,
		total: row.n - row.undated,
		values: monthlyValues(row, months, cumulative),
	}));
	const total = {
		key: '',
		total: rows.reduce((sum, row) => sum + row.total, 0),
		values: months.map((_, i) => rows.reduce((sum, row) => sum + row.values[i], 0)),
	};
	const undated = sources.reduce((sum, row) => sum + row.undated, 0);

	return (
		<>
			<div className={styles.monthControls}>
				<div className={styles.toggle} role="group" aria-label="Monthly totals">
					<button type="button" aria-pressed={!cumulative} onClick={() => setCumulative(false)}>
						Per month
					</button>
					<button type="button" aria-pressed={cumulative} onClick={() => setCumulative(true)}>
						Cumulative
					</button>
				</div>
				<div className={styles.period}>
					<button type="button" aria-label="Earlier month" disabled={!position} onClick={() => setEnd(ends[position - 1])}>
						←
					</button>
					<select value={end} aria-label="Last month shown" onChange={(e) => setEnd(e.target.value)}>
						{ends
							.slice()
							.reverse()
							.map((key) => (
								<option key={key} value={key}>
									{monthLabel(key, true)}
								</option>
							))}
					</select>
					<button
						type="button"
						aria-label="Later month"
						disabled={position === ends.length - 1}
						onClick={() => setEnd(ends[position + 1])}
					>
						→
					</button>
				</div>
			</div>
			<p className={styles.lead} aria-live="polite">
				<strong>{count(total.values.at(-1)!, 'record')}</strong> published {description}
				{end === current ? ' so far' : ''}.
			</p>
			<table className={styles.months}>
				<caption className="sr-only">
					{cumulative ? 'Cumulative records through each month' : 'Records in each month'} by publication date
				</caption>
				<thead>
					<tr>
						<th scope="col">
							Source <small>Dated total</small>
						</th>
						{months.map((key) => (
							<th key={key} scope="col" aria-current={key === current ? 'date' : undefined}>
								<time dateTime={key} aria-label={monthLabel(key, true)}>
									{monthLabel(key)}
									{key.endsWith('-01') && <small>{key.slice(0, 4)}</small>}
								</time>
							</th>
						))}
					</tr>
				</thead>
				<tbody>
					{[total, ...rows].map((row) => {
						const max = Math.max(...row.values, 1);
						const tag = source(row.key);
						return (
							<tr key={row.key} className={row.key ? undefined : styles.overall}>
								<th scope="row">
									{row.key ? <a href={tag.href}>{tag.name}</a> : 'All sources'}
									<small>{n(row.total)}</small>
								</th>
								{row.values.map((value, i) => (
									<td key={months[i]}>
										<div aria-hidden="true">
											<i style={{ height: `${(100 * value) / max}%` }} />
										</div>
										{value && months[i] === end ? (
											<a
												href={publishedHref(row.key, period)}
												aria-label={`${count(value, 'record')} from ${row.key ? tag.name : 'all sources'} dated ${description}`}
											>
												{n(value)}
											</a>
										) : value ? (
											n(value)
										) : (
											<>
												<span aria-hidden="true" className={styles.zero}>
													·
												</span>
												<span className="sr-only">0</span>
											</>
										)}
									</td>
								))}
							</tr>
						);
					})}
				</tbody>
			</table>
			<p className={styles.note}>
				Each row scales from zero to its own peak. Dots mark empty months. Select a count in the last column to see the
				records. Dates come from the original publication, registration or repository creation.
				{undated > 0 && ` The chart excludes ${count(undated, 'record')} without a date.`}
			</p>
		</>
	);
}
