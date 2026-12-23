// "How AI is used" section on /models: H1 2026 vs Oct 2026 onward comparison bars + provider breakdown by task.
import { Define } from '#app/define.tsx';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { n as fmt, percent } from '../activity/format.ts';
import { AiUsesTrendChart } from './ai-uses-trend.tsx';
import { ProviderBreakdown } from './provider-charts.tsx';
import styles from './ai-uses.module.css';

const pctNum = (num: number, den: number) => (den > 0 ? Math.round((100 * num) / den) : 0);

export function AiUsesSection({
	uses,
	usePeriods,
	useMonthly,
	labs,
	searchHref,
}: {
	uses: ModelAnalytics['uses'];
	usePeriods: ModelAnalytics['usePeriods'];
	useMonthly: ModelAnalytics['useMonthly'];
	labs: string[];
	searchHref: (query: string) => string;
}) {
	if (!uses.length || usePeriods.withQuote === 0) return null;

	const comparePeriods = usePeriods.h1Total >= 15 && usePeriods.q4Total >= 15;
	const reasoning = uses.find((u) => u.id === 'reasoning');
	const writing = uses.find((u) => u.id === 'writing');
	const rH1 = reasoning ? pctNum(reasoning.h1, usePeriods.h1Total) : 0;
	const rQ4 = reasoning ? pctNum(reasoning.q4, usePeriods.q4Total) : 0;
	const wH1 = writing ? pctNum(writing.h1, usePeriods.h1Total) : 0;
	const wQ4 = writing ? pctNum(writing.q4, usePeriods.q4Total) : 0;

	return (
		<section className="record-section" id="uses" aria-labelledby="ai-uses-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="ai-uses-heading">How AI is used <Define term="ai-uses" /></h2>
					<p className="count">
						{comparePeriods && reasoning && writing ? (
							<>
								Declarations citing calculation, derivation, or proof moved from <strong>{rH1}%</strong> ({usePeriods.h1Label}) to <strong>{rQ4}%</strong> ({usePeriods.q4Label}); writing and editing moved from {wH1}% to {wQ4}%.
							</>
						) : (
							<>
								Share of {fmt(usePeriods.withQuote)} AI declarations with text mentioning each task.
							</>
						)}
					</p>
				</div>
			</div>

			<ol className={styles.list}>
				{uses.map((row) => {
					const h1Share = usePeriods.h1Total > 0 ? (100 * row.h1) / usePeriods.h1Total : 0;
					const q4Share = usePeriods.q4Total > 0 ? (100 * row.q4) / usePeriods.q4Total : 0;
					const overallShare = (100 * row.total) / usePeriods.withQuote;
					const delta = Math.round(q4Share) - Math.round(h1Share);
					return (
						<li key={row.id} className={styles.row}>
							<div className={styles.head}>
								<a className={styles.name} href={searchHref(`use:${row.id}`)} title={row.description}>
									{row.label}
								</a>
								<span className={styles.meta}>
									<a href={searchHref(`use:${row.id}`)}>{fmt(row.total)} works</a>
									<span>({percent(row.total / usePeriods.withQuote)})</span>
									{comparePeriods && delta !== 0 && (
										<span className={`${styles.delta} ${delta > 0 ? styles.deltaUp : styles.deltaFlat}`}>
											{delta > 0 ? `+${delta} pp` : `${delta} pp`}
										</span>
									)}
								</span>
							</div>
							{comparePeriods ? (
								<div className={styles.bars} aria-label={`${row.label}: ${usePeriods.h1Label} ${Math.round(h1Share)}%, ${usePeriods.q4Label} ${Math.round(q4Share)}%`}>
									<div className={styles.barRow}>
										<span className={styles.period}>{usePeriods.h1Label}</span>
										<div className={styles.track} aria-hidden="true">
											<div className={styles.fillH1} style={{ width: `${Math.min(100, h1Share)}%` }} />
										</div>
										<span className={styles.pctH1}>{Math.round(h1Share)}%</span>
									</div>
									<div className={styles.barRow}>
										<span className={styles.period}>{usePeriods.q4Label}</span>
										<div className={styles.track} aria-hidden="true">
											<div className={styles.fillQ4} style={{ width: `${Math.min(100, q4Share)}%` }} />
										</div>
										<span className={styles.pct}>{Math.round(q4Share)}%</span>
									</div>
								</div>
							) : (
								<div className={styles.bars}>
									<div className={styles.barRow}>
										<span className={styles.period}>All declarations</span>
										<div className={styles.track} aria-hidden="true">
											<div className={styles.fillQ4} style={{ width: `${Math.min(100, overallShare)}%` }} />
										</div>
										<span className={styles.pct}>{Math.round(overallShare)}%</span>
									</div>
								</div>
							)}
						</li>
					);
				})}
			</ol>

			<p className={styles.note}>
				{comparePeriods
					? `Based on ${fmt(usePeriods.h1Total)} declarations in ${usePeriods.h1Label} and ${fmt(usePeriods.q4Total)} from ${usePeriods.q4Label} (${fmt(usePeriods.withQuote)} total with quote text). A single declaration can name several uses.`
					: `Based on ${fmt(usePeriods.withQuote)} declarations with quote text. A single declaration can name several uses.`}
			</p>

			{useMonthly.length >= 2 && (
				<>
					<h3 className={styles.subhead}>Monthly share over time</h3>
					<AiUsesTrendChart uses={uses} useMonthly={useMonthly} />
				</>
			)}

			{labs.length > 0 && (
				<>
					<h3 className={styles.subhead}>Providers by reported use</h3>
					<ProviderBreakdown
						labs={labs}
						rows={uses.map((u) => ({
							key: u.id,
							name: u.shortLabel,
							href: searchHref(`use:${u.id}`),
							total: u.total,
							byProvider: u.byProvider,
						}))}
					/>
				</>
			)}
		</section>
	);
}
