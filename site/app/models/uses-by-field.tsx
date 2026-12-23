'use client';

// What each research field uses AI for. Sorting by a use shows the fields that report it most and least.
import { useState } from 'react';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { AI_USES, type AiUseId } from '#lib/records/ai-uses.ts';
import { n } from '../activity/format.ts';
import styles from './uses-by-field.module.css';

const HEADS: Record<AiUseId, string> = { reasoning: 'Proof', code: 'Code', writing: 'Writing', formalization: 'Formal proof', literature: 'Literature' };

export function UsesByField({ fields }: { fields: (ModelAnalytics['useFields'][number] & { name: string })[] }) {
	const [sort, setSort] = useState<AiUseId | 'total'>('reasoning');
	const share = (f: (typeof fields)[number], use: AiUseId) => (f.byUse[use] ?? 0) / f.total;
	const rows = [...fields].sort((a, b) => (sort === 'total' ? b.total - a.total : share(b, sort) - share(a, sort)));
	const head = (id: AiUseId | 'total', label: string, title?: string) => (
		<th key={id} scope="col" aria-sort={sort === id ? 'descending' : undefined}>
			<button type="button" title={title} onClick={() => setSort(id)}>{label}{sort === id && ' ↓'}</button>
		</th>
	);
	return (
		<section className="record-section" id="uses-by-field" aria-labelledby="uses-by-field-heading">
			<h2 id="uses-by-field-heading">What each field uses AI for</h2>
			<p className="count">Share of the AI declarations in arXiv papers since October 2026 that mention each use. Select a use to sort by it.</p>
			<div className={styles.scroll}>
				<table className={styles.table}>
					<thead>
						<tr>
							<th scope="col">Field</th>
							{AI_USES.map((use) => head(use.id, HEADS[use.id], use.description))}
							{head('total', 'Declarations')}
						</tr>
					</thead>
					<tbody>
						{rows.map((f) => (
							<tr key={f.field}>
								<th scope="row">{f.name}</th>
								{AI_USES.map((use) => {
									const percent = Math.round(100 * share(f, use.id));
									return <td key={use.id} style={{ background: `color-mix(in srgb, var(--accent) ${Math.round(percent * 0.45)}%, transparent)` }}><a href={`/?q=${encodeURIComponent(`source:arxiv cat:${f.field} use:${use.id} published:[2026-10 TO *]`)}&sort=newest`}>{percent}%</a></td>;
								})}
								<td>{n(f.total)}</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
			<p className={styles.note}>Fields with at least 30 declarations. A low share means that few authors report the use. It does not show that AI is bad at it.</p>
		</section>
	);
}
