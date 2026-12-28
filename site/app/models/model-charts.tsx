'use client';

import { Define } from '#app/define.tsx';
import { useState } from 'react';
import { count } from '../activity/format.ts';
import { monthLabel } from '../activity/months.ts';
import { adoptionSeries, adoptionWindow, trendEnd, type AdoptionData, type Layer } from './adoption.ts';
import { LineChart } from './line-chart.tsx';
import { familyName } from './model-labels.ts';
import styles from './adoption.module.css';

const layers = { versions: 'Versions', providers: 'Providers', tools: 'Harnesses' };
const palette = ['google', 'anthropic', 'openai', 'harmonic', 'minimax'];

export function AdoptionChart({ current, initialTrend = '', ...data }: AdoptionData & { current: string; initialTrend?: string }) {
	const families = Object.keys(data.versionMonths)
		.filter(Boolean)
		.sort((a, b) => familyName(a).localeCompare(familyName(b), 'en'));
	const available = (Object.keys(layers) as Layer[]).filter((layer) => adoptionSeries(data, layer, '').lines.length > 0);
	const [selection, setSelection] = useState<Layer>(data.tools.some((t) => t.id === initialTrend) ? 'tools' : available[0]);
	const layer = available.includes(selection) ? selection : available[0];
	const [group, setGroup] = useState('');
	const family = layer === 'versions' && families.includes(group) ? group : '';
	const [include, setInclude] = useState(initialTrend);
	const [compare, setCompare] = useState(false);
	const [end, setEnd] = useState(() => trendEnd(data, initialTrend));
	const [share, setShare] = useState(false);
	if (!layer)
		return (
			<section className="record-section" id="adoption">
				<h2>Model use over time</h2>
				<p>No work in this selection has a publication date.</p>
			</section>
		);
	const dataSet = adoptionSeries(data, layer, family);
	const plot = adoptionWindow(dataSet, end, include, compare);
	const { series, dates, last, ranked } = plot;
	const lookUp = layer === 'versions' ? 'version' : layer === 'providers' ? 'provider' : 'harness';
	const chosen = series.some((line) => line.id === include) ? include : '';
	const denominator =
		layer === 'versions' ? (family ? 'name a ' + familyName(family) + ' version' : 'name a model version') : 'declare AI use';
	function reset() {
		setInclude('');
		setCompare(false);
		setEnd('');
	}

	return (
		<section className="record-section" id="adoption" aria-labelledby="timeline-heading">
			<h2 id="timeline-heading">Model use over time <Define term="month" /></h2>
			<div className={styles.controls}>
				<div role="group" aria-label="Compare works by">
					{available.map((key) => (
						<button
							type="button"
							key={key}
							aria-pressed={key === layer}
							onClick={() => {
								setSelection(key);
								reset();
							}}
						>
							{layers[key]}
						</button>
					))}
				</div>
				{layer === 'versions' && families.length > 1 && (
					<select
						value={family}
						aria-label="Model family"
						onChange={(e) => {
							setGroup(e.target.value);
							reset();
						}}
					>
						<option value="">All families</option>
						{families.map((f) => (
							<option key={f} value={f}>
								{familyName(f)}
							</option>
						))}
					</select>
				)}
				{ranked.length > 1 && (
					<select
						aria-label={'Choose a ' + lookUp}
						value={chosen}
						onChange={(e) => {
							setInclude(e.target.value);
							setCompare(false);
						}}
					>
						<option value="">{ranked.length > 5 ? 'Top five' : 'All ' + layers[layer].toLowerCase()}</option>
						{ranked.map((line) => (
							<option key={line.id} value={line.id}>
								{line.name}
							</option>
						))}
					</select>
				)}
				{chosen && ranked.length > 1 && (
					<button type="button" aria-pressed={compare} onClick={() => setCompare(!compare)}>
						{compare ? 'Show alone' : 'Compare with others'}
					</button>
				)}
				{dates.length > 1 && (
					<label>
						To{' '}
						<select
							aria-label="Last month"
							value={last}
							onChange={(e) => {
								setEnd(e.target.value);
								setInclude('');
							}}
						>
							{[...dates].reverse().map((ym) => (
								<option key={ym} value={ym}>
									{monthLabel(ym, true)}
								</option>
							))}
						</select>
					</label>
				)}
				<div role="group" aria-label="Chart y-axis scale">
					<button type="button" aria-pressed={!share} onClick={() => setShare(false)}>
						Works
					</button>
					<button type="button" aria-pressed={share} onClick={() => setShare(true)}>
						Share
					</button>
				</div>
			</div>
			{series.length > 0 ? (
				<LineChart
					key={[layer, family, last, chosen].join('/')}
					lines={series.map((line, i) => ({ ...line, color: layer === 'providers' ? line.id : palette[i] }))}
					months={plot.months}
					totals={dataSet.totals}
					share={share}
					by={layers[layer].toLowerCase()}
					totalLabel={(total) => `${count(total, 'work')} ${layer === 'versions' ? 'naming a version' : 'declaring AI use'}`}
					highlight="Highlight a series"
					initialFocus={chosen}
				/>
			) : (
				<p className="count">No work published in this period names a {lookUp}.</p>
			)}
			{share && <p className={styles.note}>Share of the works each month that {denominator}.</p>}
		</section>
	);
}
