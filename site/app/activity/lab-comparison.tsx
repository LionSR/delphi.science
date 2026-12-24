// The labs side by side: on the left how many researchers name the lab's AI, on the right how many teams cite what its AI wrote.
import { ProviderLogo } from '#app/provider-logos.tsx';
import { providerInfo } from '#lib/records/ai-models-catalog.ts';
import { boardKey, MIN_PAPERS, type CitedLab, type Ranking } from '#lib/records/lab-ranking.ts';
import { n } from './format.ts';
import styles from './activity.module.css';

export function LabComparison({ ranking, cited }: { ranking: Ranking; cited: CitedLab[] }) {
	const { total, rows } = ranking.labs[boardKey('all', 'all')];
	// Too few papers give shares that say more about chance than about the labs.
	const used = new Map(total < MIN_PAPERS ? [] : rows.map((row) => [row.id, row.n / total]));
	const teams = new Map(cited.map((lab) => [lab.id, lab.teams]));
	// The leaderboard has every lab; here are those with at least 1% of the papers or 10 citing teams.
	const labs = [...new Set([...used.keys(), ...teams.keys()])].filter((lab) => (used.get(lab) ?? 0) >= 0.01 || (teams.get(lab) ?? 0) >= 10).sort((a, b) => (used.get(b) ?? 0) - (used.get(a) ?? 0) || (teams.get(b) ?? 0) - (teams.get(a) ?? 0));
	if (!labs.length) return <p className={styles.note}>Too few papers to compare yet.</p>;
	const most = { used: Math.max(...used.values(), 0), teams: Math.max(...teams.values(), 0) };
	const share = (value: number) => (value < 0.01 ? '<1%' : `${Math.round(100 * value)}%`);
	const bar = (lab: string, value: number, max: number) => <span><i className={`ai-bg-${lab}`} style={{ width: `${max ? (100 * value) / max : 0}%` }} /></span>;
	return (
		<>
			<table className={styles.labs}>
				<thead>
					<tr>
						<th scope="col">Researchers use it<small>Of arXiv papers that name an AI, last 30 days</small></th>
						<th scope="col">Lab</th>
						<th scope="col">Its AI’s papers are cited<small>Teams that cite them, all time</small></th>
					</tr>
				</thead>
				<tbody>
					{labs.map((lab) => (
						<tr key={lab}>
							<td><div>{used.has(lab) ? <><b>{share(used.get(lab)!)}</b>{bar(lab, used.get(lab)!, most.used)}</> : <b>–</b>}</div></td>
							<th scope="row">
								<span className={`ai-color-${lab}`}><ProviderLogo provider={lab} size={24} /></span>
								{providerInfo(lab).name}
							</th>
							<td><div>{teams.has(lab) ? <><b>{n(teams.get(lab)!)}</b>{bar(lab, teams.get(lab)!, most.teams)}</> : <b>–</b>}</div></td>
						</tr>
					))}
				</tbody>
			</table>
			<p className={styles.note}>Labs with under 1% of the papers and under 10 citing teams are left out. This counts use and citations, not how good a model is. <a href="/stats/leaderboard">By task, field and model</a></p>
		</>
	);
}
