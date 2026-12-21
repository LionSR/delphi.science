'use client';

import { useState } from 'react';
import type { ActivitySeries, Submissions } from '#lib/records/activity.ts';
import { source } from '#lib/view.ts';
import { count, n, percent, publishedHref } from './format.ts';
import { Sparkline } from './sparkline.tsx';
import { Slopegraph } from './slopegraph.tsx';
import styles from './activity.module.css';

function daysBefore(until: string, days: number) {
	const d = new Date(until);
	d.setUTCDate(d.getUTCDate() - days);
	return d;
}

function range(until: string, end: number, year = false) {
	const a = daysBefore(until, end + 6),
		b = daysBefore(until, end);
	const month = (d: Date) => d.toLocaleDateString('en', { month: 'short', timeZone: 'UTC' });
	const startYear = year && a.getUTCFullYear() !== b.getUTCFullYear() ? ', ' + a.getUTCFullYear() : '';
	const endMonth = a.getUTCMonth() === b.getUTCMonth() ? '' : month(b) + ' ';
	return `${month(a)} ${a.getUTCDate()}${startYear}–${endMonth}${b.getUTCDate()}${year ? ', ' + b.getUTCFullYear() : ''}`;
}

function Daily({ row, until, published }: { row: ActivitySeries; until: string; published: boolean }) {
	const max = Math.max(1, ...row.days);
	const week = row.days.slice(7);
	const start = daysBefore(until, 7).toISOString().slice(0, 10),
		end = daysBefore(until, 1).toISOString().slice(0, 10);
	return (
		<div
			className={styles.daily}
			role="group"
			aria-label={`Daily counts for ${row.source ? source(row.source).name : 'all sources'}`}
		>
			<div className={styles.dailyLabels}>
				<span>Day</span>
				<strong>Latest</strong>
				<span>Prior</span>
			</div>
			{week.map((value, i) => {
				const day = daysBefore(until, 7 - i);
				return (
					<div key={i}>
						<span>{day.toLocaleDateString('en', { weekday: 'short', timeZone: 'UTC' })}</span>
						<div className={styles.sticks} aria-hidden="true">
							<i style={{ blockSize: `${(value / max) * 100}%` }} />
							<i style={{ blockSize: `${(row.days[i] / max) * 100}%` }} />
						</div>
						<strong>
							<span className="sr-only">Latest week </span>
							{n(value)}
						</strong>
						<span>
							<span className="sr-only">Prior week </span>
							{n(row.days[i])}
						</span>
					</div>
				);
			})}
			{published && week.some(Boolean) && (
				<a href={publishedHref(row.source, `[${start} TO ${end}]`)}>View records for {range(until, 1)}</a>
			)}
		</div>
	);
}

function SourceRow({
	row,
	until,
	published,
	expanded,
}: {
	row: ActivitySeries;
	until: string;
	published: boolean;
	expanded: boolean;
}) {
	const [open, setOpen] = useState(expanded);
	const previous = row.weeks.at(-2)!,
		latest = row.weeks.at(-1)!;
	const change = latest - previous;
	const sign = change > 0 ? '+' : change < 0 ? '−' : '';
	return (
		<>
			<tr className={row.source ? undefined : styles.overall}>
				<th scope="row">
					<button className={styles.source} type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
						<span>{row.source ? source(row.source).name : 'All sources'}</span>
						<Sparkline className={styles.spark} weeks={row.weeks} />
					</button>
				</th>
				<td>{n(previous)}</td>
				<td>{n(latest)}</td>
				<td>
					{sign}
					{n(Math.abs(change))} <span>{previous ? `${sign}${percent(Math.abs(change) / previous)}` : '—'}</span>
				</td>
			</tr>
			{open && (
				<tr>
					<td colSpan={4}>
						<Daily row={row} until={until} published={published} />
					</td>
				</tr>
			)}
		</>
	);
}

const views = {
	published: {
		label: 'Publication date',
		verb: 'published',
		note: 'Older imports count in the week the source published the work or created the repository.',
	},
	direct: {
		label: 'Direct submissions',
		verb: 'submitted directly to Delphi',
		note: 'Counts include links accepted through Delphi’s form or API and exclude bulk imports.',
	},
};
type View = keyof typeof views;

export function Weekly({ data, initial = 'published', focus }: { data: Submissions; initial?: View; focus?: string }) {
	const [view, setView] = useState(initial);
	const { until } = data;
	const rows = data[view];
	const total = rows[0].weeks.at(-1)!;
	const focused = focus && rows.find((row) => row.source === focus);
	// A link from a filtered feed opens that source directly below the overall total.
	const shown = focused ? [rows[0], focused, ...rows.slice(1).filter((row) => row !== focused)] : rows;
	return (
		<>
			<div className={styles.toggle} role="group" aria-label="Count records by">
				{(Object.keys(views) as View[]).map((key) => (
					<button key={key} type="button" aria-pressed={key === view} onClick={() => setView(key)}>
						{views[key].label}
					</button>
				))}
			</div>
			<p className={styles.lead} aria-live="polite">
				{rows.length > 1 ? (
					<>
						<strong>{count(total, 'record')}</strong> {views[view].verb} {range(until, 1, true)}, compared with{' '}
						{n(rows[0].weeks.at(-2)!)} the week before.
					</>
				) : (
					'No records with these dates are available.'
				)}
			</p>
			{rows.length > 1 && (
				<>
					<p className={styles.note}>{views[view].note} Each week covers seven full UTC days.</p>
					{!focused && <Slopegraph rows={rows} prior={range(until, 8)} latest={range(until, 1)} />}
					<table className={styles.weeks}>
						<caption className="sr-only">Weekly records by source. Expand a source for the daily counts.</caption>
						<thead>
							<tr>
								<th scope="col">
									<div className={styles.source}>
										Source <span>8 weeks</span>
									</div>
								</th>
								<th scope="col">
									<span>Prior</span>
									<small>{range(until, 8)}</small>
								</th>
								<th scope="col">
									<span>Latest</span>
									<small>{range(until, 1)}</small>
								</th>
								<th scope="col">Change</th>
							</tr>
						</thead>
						<tbody key={view}>
							{shown.map((row) => (
								<SourceRow
									key={row.source}
									row={row}
									until={until}
									published={view === 'published'}
									expanded={focused ? row === focused : !row.source}
								/>
							))}
						</tbody>
					</table>
					<p className={styles.note}>
						Each line shows eight weekly totals on its own scale, starting at zero. Select a source to compare daily
						counts. A dash means the prior week had no records.
					</p>
				</>
			)}
			{view === 'published' && data.undated > 0 && (
				<details>
					<summary>{count(data.undated, 'record')} without a publication date</summary>
					{data.missingDates.length > 0 && (
						<p>Sources with no dated records include {data.missingDates.map((key) => source(key).name).join(', ')}.</p>
					)}
					<p>These records count toward source totals but have no place on the publication timeline.</p>
				</details>
			)}
		</>
	);
}
