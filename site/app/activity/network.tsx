'use client';

import { useState } from 'react';
import type { CitationNetwork, CitationPair } from '#lib/records/activity.ts';
import { source } from '#lib/view.ts';
import { flowDiagram, type Band, type Node, type Side } from './flow.ts';
import { n, count, percent } from './format.ts';
import styles from './activity.module.css';

const label = (key: string) => (key ? source(key).name : 'Unknown source');
const shortNames: Record<string, string> = {
	palomar: 'Palomar',
	'formal-conjectures': 'Formal Conj.',
	app: 'APP',
	'anthropic-science': 'Anthropic',
	'iqoqi-oqp': 'IQOQI',
	'open-problem-garden': 'Problem Garden',
	'yang-mills-group': 'Yang–Mills',
};
const nodeName = (node: Node) => (node.sources.length > 1 ? `${node.sources.length} others` : label(node.sources[0]));

/** This search returns distinct cited records, even for an external citing work. */
function targets(pair: CitationPair) {
	return `/?q=${encodeURIComponent(`source:${pair.cited} cited_by:${pair.citing}`)}&sort=cited`;
}

function Connections({ pairs }: { pairs: CitationPair[] }) {
	return (
		<details className={styles.pairs}>
			<summary>Explore {count(pairs.length, 'source pair')}</summary>
			<p>Links show matching works from each source. A single paper can appear in several sources.</p>
			<table>
				<thead>
					<tr>
						<th scope="col">Citing</th>
						<th scope="col">Cited</th>
						<th scope="col">Citations</th>
						<th scope="col">Cited works</th>
					</tr>
				</thead>
				<tbody>
					{pairs.map((p) => (
						<tr key={p.citing + '/' + p.cited}>
							<td>{label(p.citing)}</td>
							<td>{label(p.cited)}</td>
							<td>{n(p.citations)}</td>
							<td>
								{p.citing ? (
									<a
										href={targets(p)}
										aria-label={`View ${count(p.records, 'work')} from ${label(p.cited)} cited by ${label(p.citing)}`}
									>
										{n(p.records)}
									</a>
								) : (
									n(p.records)
								)}
							</td>
						</tr>
					))}
				</tbody>
			</table>
		</details>
	);
}

export function Network({ network }: { network: CitationNetwork }) {
	const [selection, setSelection] = useState<{ side: Side; key: string } | null>(null);
	if (!network.pairs.length) return <p className="lead">No citations have been indexed yet.</p>;
	const graph = flowDiagram(network.pairs);
	const selected = selection && graph[selection.side].find((node) => node.sources.includes(selection.key));
	const pairs = selected && selection ? network.pairs.filter((p) => selected.sources.includes(p[selection.side])) : network.pairs;
	const first = pairs[0];
	const traced = (band: Band) =>
		selection
			? band[selection.side] === selected
			: band.citing.sources.includes(first.citing) && band.cited.sources.includes(first.cited);
	const bands = graph.bands.sort((a, b) => Number(traced(a)) - Number(traced(b)));
	const top = bands.find((b) => b.citing === graph.citing[0] && b.cited === graph.cited[0]);
	const across = network.pairs.reduce((sum, p) => sum + (p.citing !== p.cited ? p.citations : 0), 0);

	function margin(side: Side) {
		const opposite = selected && selection?.side !== side;
		return (
			<div className={styles.margin} role="group" aria-label={side === 'citing' ? 'Citing sources' : 'Cited sources'}>
				{graph[side].map((node) => {
					const key = node.sources[0],
						active = selected === node;
					const value = opposite
						? pairs.reduce((sum, p) => sum + (node.sources.includes(p[side]) ? p.citations : 0), 0)
						: node.total;
					const name = nodeName(node);
					const displayName = node.sources.length === 1 ? (shortNames[key] ?? name) : name;
					return (
						<button
							key={key}
							type="button"
							aria-pressed={active}
							title={node.sources.map(label).join(', ')}
							style={{ top: `${((node.top + node.height / 2) / graph.height) * 100}%` }}
							data-empty={!value || undefined}
							onClick={() => setSelection(active ? null : { side, key })}
						>
							<span>{displayName}</span>
							<strong>{n(value)}</strong>
							<span className="sr-only">
								{value === 1 ? 'citation' : 'citations'}
								{displayName !== name && ` (${name})`}
							</span>
						</button>
					);
				})}
			</div>
		);
	}

	return (
		<>
			<p className={styles.lead}>
				<strong>{count(network.citations, 'citation')}</strong> {network.citations === 1 ? 'connects' : 'connect'}{' '}
				{count(network.citingWorks, 'work')} to {count(network.citedWorks, 'cited work')}.{' '}
				{network.citations > 1 && `${percent(across / network.citations)} link different sources.`}
			</p>
			<figure className={styles.network}>
				<div className={styles.axis}>
					<span>Citing source</span>
					<span aria-hidden="true">→</span>
					<span>Cited source</span>
				</div>
				<div className={styles.flow} style={{ height: `${graph.height / 16}rem` }}>
					{margin('citing')}
					<div className={styles.ribbons} aria-hidden="true">
						<svg viewBox={`0 0 400 ${graph.height}`} preserveAspectRatio="none">
							{bands.map((band, i) => (
								<path
									key={i}
									d={band.path}
									data-fine={band.height < 1.5 || undefined}
									className={traced(band) ? styles.traced : selected ? styles.faint : styles.band}
								/>
							))}
							{[...graph.citing, ...graph.cited].map((node, i) => (
								<rect
									key={i}
									x={i < graph.citing.length ? 0 : 397}
									y={node.top}
									width={3}
									height={node.height}
									fill={node === selected ? 'var(--accent)' : 'var(--ink)'}
								/>
							))}
						</svg>
						{top && traced(top) && top.height >= 31 && (
							<strong style={{ top: `${((top.top + top.height / 2) / graph.height) * 100}%` }}>{n(top.count)}</strong>
						)}
					</div>
					{margin('cited')}
				</div>
				<figcaption>
					<div className={styles.finding} aria-live="polite">
						{selected && selection ? (
							<>
								<span>
									{count(selected.total, 'citation')} {selection.side === 'citing' ? 'from' : 'to'}{' '}
									<strong>{nodeName(selected)}</strong> · {percent(selected.total / network.citations)} of all
									citations
								</span>
								<button type="button" onClick={() => setSelection(null)}>
									Show all
								</button>
							</>
						) : (
							<>
								<span>
									<strong>
										{label(first.citing)} → {label(first.cited)}
									</strong>{' '}
									· {count(first.citations, 'citation')} ({percent(first.citations / network.citations)})
								</span>
								{first.citing && <a href={targets(first)}>View {count(first.records, 'cited work')}</a>}
							</>
						)}
					</div>
					<p>Wider bands show more citations. Select a source on either side to see the breakdown.</p>
				</figcaption>
			</figure>
			<Connections pairs={pairs} />
			<p className={styles.note}>
				Each pair of works counts once per direction. Counts include software dependencies, reproductions,{' '}
				{count(network.sameGroup, 'same-group citation')}, and {count(network.external, 'citation')} from outside Delphi.
				OpenAlex totals are separate.
			</p>
		</>
	);
}
