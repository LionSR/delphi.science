'use client';

// AI labs and models by the share of papers that name them, for the use and field that the reader picks.
import { useState } from 'react';
import { ProviderLogo } from '#app/provider-logos.tsx';
import { AI_USES } from '#lib/records/ai-uses.ts';
import { boardKey, MIN_PAPERS, RANKING_FIELDS, type Ranking, type RankingField, type RankingLevel, type RankingUse, shareRange } from '#lib/records/lab-ranking.ts';
import { n } from '../../activity/format.ts';
import styles from './leaderboard.module.css';

const LEVELS: { id: RankingLevel; label: string }[] = [{ id: 'labs', label: 'Labs' }, { id: 'models', label: 'Models' }];
const USE_LABELS: Record<RankingUse, string> = { all: 'All uses', reasoning: 'Calculation and proof', code: 'Code', writing: 'Writing', formalization: 'Formal proof', literature: 'Literature' };
const USES: { id: RankingUse; label: string }[] = [{ id: 'all', label: USE_LABELS.all }, ...AI_USES.map(({ id }) => ({ id, label: USE_LABELS[id] }))];

function Choice<T extends string>({ label, options, value, onChange }: { label: string; options: readonly { id: T; label: string }[]; value: T; onChange: (id: T) => void }) {
	return (
		<div role="group" aria-label={label} className={styles.choice}>
			{options.map((o) => <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}>{o.label}</button>)}
		</div>
	);
}

/** The change of a share in percentage points. */
function Change({ now, before }: { now: number; before: number | null }) {
	if (before === null) return <>–</>;
	const points = Math.round(100 * (now - before));
	return points ? <span data-up={points > 0 || undefined}>{points > 0 ? '+' : '−'}{Math.abs(points)}</span> : <>0</>;
}

export function RankingTable({ ranking, since }: { ranking: Ranking; since: string }) {
	const [level, setLevel] = useState<RankingLevel>('labs');
	const [use, setUse] = useState<RankingUse>('all');
	const [field, setField] = useState<RankingField>('all');
	const { total, before, rows } = ranking[level][boardKey(use, field)];
	const terms = ['source:arxiv', use !== 'all' && `use:${use}`, `published:[${since} TO *]`, RANKING_FIELDS.find((f) => f.id === field)!.query].filter(Boolean).join(' ');
	return (
		<>
			<Choice label="Rank" options={LEVELS} value={level} onChange={setLevel} />
			<Choice label="Use" options={USES} value={use} onChange={setUse} />
			<Choice label="Research field" options={RANKING_FIELDS} value={field} onChange={setField} />
			{total < MIN_PAPERS ? (
				<p className={styles.few}>Only {n(total)} papers here in the last 30 days, too few to rank.</p>
			) : (
				<table className={styles.ranking}>
					<caption className="sr-only">Share of {n(total)} arXiv papers of the last 30 days that name each {level === 'labs' ? 'lab' : 'model'}</caption>
					<thead>
						<tr>
							<th scope="col"><span className="sr-only">Rank</span></th>
							<th scope="col">{level === 'labs' ? 'Lab' : 'Model'}</th>
							<th scope="col" className={styles.plot}><span className="sr-only">Chart</span></th>
							<th scope="col">Share</th>
							<th scope="col">Change</th>
							<th scope="col">Papers</th>
						</tr>
					</thead>
					<tbody>
						{rows.map((row, i) => {
							const share = row.n / total;
							const [low, high] = shareRange(row.n, total);
							return (
								<tr key={row.id}>
									<td>{i + 1}</td>
									<th scope="row">
										<a href={`/?q=${encodeURIComponent(`model:${row.id} ${terms}`)}&sort=newest`}>
											<span className={`ai-color-${row.lab}`}><ProviderLogo shared provider={row.lab} size={20} /></span>
											{row.name}
										</a>
									</th>
									<td className={styles.plot} aria-hidden="true">
										<div>
											<i className={`ai-bg-${row.lab}`} style={{ width: `${100 * share}%` }} />
											<b style={{ left: `${100 * low}%`, width: `${100 * (high - low)}%` }} />
										</div>
									</td>
									<td><strong>{share < 0.01 ? '<1' : Math.round(100 * share)}%</strong></td>
									<td><Change now={share} before={before < MIN_PAPERS ? null : row.before / before} /></td>
									<td>{n(row.n)}</td>
								</tr>
							);
						})}
					</tbody>
				</table>
			)}
			<p className={styles.note}>
				Share of the {n(total)} arXiv papers here from the last 30 days that {level === 'labs' ? 'say they used AI' : 'name an exact model version'}. A paper can name several, so the shares add up to more than 100%. <span className={styles.wide}>The thin line is the 95% range. </span>Change is in percentage points against the 30 days before. This ranks what researchers use, not how good a model is.
			</p>
		</>
	);
}
