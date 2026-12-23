// "Programming languages & tools" section on /models: GitHub Linguist + Helium breakdown for AI works.
import { Define } from '#app/define.tsx';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { n as fmt, percent } from '../activity/format.ts';
import { ProviderBreakdown } from './provider-charts.tsx';
import styles from './code-languages.module.css';

export function CodeLanguagesSection({
	codeLanguages,
	codeTools,
	codeStats,
	labs,
	searchHref,
}: {
	codeLanguages: ModelAnalytics['codeLanguages'];
	codeTools: ModelAnalytics['codeTools'];
	codeStats: ModelAnalytics['codeStats'];
	labs: string[];
	searchHref: (query: string) => string;
}) {
	if (!codeLanguages.length && !codeTools.length) return null;

	const denom = Math.max(codeStats.withLanguage, 1);
	const maxLang = codeLanguages[0]?.total ?? 1;

	return (
		<section className="record-section" id="languages" aria-labelledby="code-languages-heading">
			<div className="author-section-heading">
				<div>
					<h2 id="code-languages-heading">Programming languages &amp; tools <Define term="code-languages" /></h2>
					<p className="count">
						{codeStats.withLanguage > 0
							? `Detected across ${fmt(codeStats.withLanguage)} AI-declared works with linked repositories or explicit language mentions.`
							: `Scientific frameworks and solvers named in AI-declared works.`}
					</p>
				</div>
			</div>

			{codeLanguages.length > 0 && (
				<ol className={styles.list}>
					{codeLanguages.slice(0, 12).map((row) => {
						const width = Math.max(2, (100 * row.total) / maxLang);
						return (
							<li key={row.id} className={styles.row}>
								<a className={styles.label} href={searchHref(`lang:${row.id}`)}>
									<span className="lang-dot" style={{ backgroundColor: row.color }} aria-hidden="true" />
									<span>{row.label}</span>
								</a>
								<div className={styles.track} aria-hidden="true">
									<div className={styles.fill} style={{ width: `${Math.min(100, width)}%`, backgroundColor: row.color }} />
								</div>
								<span className={styles.meta}>
									<a href={searchHref(`lang:${row.id}`)}>{fmt(row.total)}</a>
									<span>({percent(row.total / denom)})</span>
								</span>
							</li>
						);
					})}
				</ol>
			)}

			{codeTools.length > 0 && (
				<>
					<h3 className={styles.subhead}>Frameworks, libraries &amp; solvers</h3>
					<ul className={styles.tools}>
						{codeTools.slice(0, 16).map((tool) => (
							<li key={tool.id}>
								<a className={styles.toolPill} href={searchHref(`tool:${tool.id}`)}>
									<span className="lang-dot lang-dot-tool" style={{ backgroundColor: tool.color }} aria-hidden="true" />
									<span>{tool.label}</span>
									<span className={styles.toolCount}>{fmt(tool.total)}</span>
								</a>
							</li>
						))}
					</ul>
				</>
			)}

			{labs.length > 0 && codeLanguages.length > 0 && (
				<>
					<h3 className={styles.subhead}>Providers by language</h3>
					<ProviderBreakdown
						labs={labs}
						rows={codeLanguages.slice(0, 8).map((l) => ({
							key: l.id,
							name: l.label,
							href: searchHref(`lang:${l.id}`),
							total: l.total,
							byProvider: l.byProvider,
						}))}
					/>
				</>
			)}
		</section>
	);
}
