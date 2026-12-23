// Shared view of /models, /models/<section> and /stats/models: AI provider, model version, and harness usage across indexed sources.
import type { Metadata } from 'next';
import { ProviderLogoDefinitions } from '#app/provider-logos.tsx';
import { Define } from '#app/define.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { StatsSide } from '#app/stats-side.tsx';
import { publicModelAnalytics } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS, subjectName } from '#lib/records/taxonomy.ts';
import { NAME, source } from '#lib/view.ts';
import { n as fmt } from '../activity/format.ts';
import { AcknowledgementFeed } from './ack-feed.tsx';
import { AiUsesSection } from './ai-uses-section.tsx';
import { UsesByField } from './uses-by-field.tsx';
import { CodeLanguagesSection } from './code-languages-section.tsx';
import { DisclosureSummary } from './disclosure-summary.tsx';
import { Harnesses } from './harnesses.tsx';
import { ImpactTable } from './impact.tsx';
import { AdoptionChart } from './model-charts.tsx';
import { ModelQuickSearch } from './model-search.tsx';
import { CoUsageMatrix, ProviderBars, ProviderBreakdown } from './provider-charts.tsx';
import { MODEL_SECTIONS, type ModelSection, modelSectionLinks, modelSectionPath } from './sections.ts';
import { VersionTable } from './version-table.tsx';

export type ModelsSearchParams = Promise<{ source?: string; division?: string; trend?: string; by?: string }>;

const DIVISION_NAMES = new Map<string, string>(DIVISIONS.map((d) => [d.key, d.name]));

export async function modelsMetadata(searchParams: ModelsSearchParams, section: ModelSection = 'versions'): Promise<Metadata> {
	const { source: src, division: div, trend, by } = await searchParams;
	const filtered = Boolean(trend || by || (src && src !== 'all') || (div && div !== 'all'));
	const { title, description } = MODEL_SECTIONS.find((s) => s.id === section)!;
	return pageMetadata({
		title,
		description: `${description.slice(0, -1)}, on ${NAME}.`,
		path: modelSectionPath(section),
		noIndex: filtered,
	});
}

export async function ModelsView({ searchParams, section = 'versions', basePath = modelSectionPath(section) }: { searchParams: ModelsSearchParams; section?: ModelSection; basePath?: string }) {
	const params = await searchParams;
	const activeSource = params.source && params.source !== 'all' ? params.source : 'all';
	const activeDivision = params.division && params.division !== 'all' ? params.division : 'all';

	const trendParams = new URLSearchParams();
	if (activeSource !== 'all') trendParams.set('source', activeSource);
	if (activeDivision !== 'all') trendParams.set('division', activeDivision);
	const filters = `${trendParams}`;
	trendParams.set('trend', '');
	const trendBase = `${modelSectionPath('versions')}?${trendParams}`;

	const data = await publicModelAnalytics({ source: activeSource, division: activeDivision });
	const {
		totals,
		disclosure,
		providers,
		monthly,
		coUsage,
		subjects,
		registries,
		topModels,
		topHarnesses,
		usePeriods,
		uses,
		useMonthly,
		useFields,
		codeStats,
		codeLanguages,
		codeTools,
		availableSources,
		availableDivisions,
		recentAcknowledgements,
	} = data;

	const stackedLabs = providers
		.filter((p) => p.id !== 'other')
		.slice(0, 5)
		.map((p) => p.id);

	const filterQueryPrefix = [activeSource !== 'all' ? `source:${activeSource}` : '', activeDivision !== 'all' ? `cat:${activeDivision}` : '']
		.filter(Boolean)
		.join(' ');

	const searchHref = (extra: string) => {
		const full = [filterQueryPrefix, extra].filter(Boolean).join(' ');
		return `/?q=${encodeURIComponent(full)}&sort=newest`;
	};

	const { title } = MODEL_SECTIONS.find((s) => s.id === section)!;
	const empty = section === 'declarations' ? disclosure.checked === 0 : totals.papers === 0 || (section === 'uses' && usePeriods.withQuote === 0 && codeLanguages.length === 0 && codeTools.length === 0) || (section === 'harnesses' && topHarnesses.length === 0);

	return (
		<article className="page-grid models-page">
			<ProviderLogoDefinitions />
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'Stats', path: '/activity' },
					{ name: 'Models', path: modelSectionPath('versions') },
					...(section === 'versions' ? [] : [{ name: title, path: basePath }]),
				])}
			/>
			<header className="page-head">
				<h1>AI models</h1>
			</header>
			<StatsSide current="models" sections={{ title: 'AI models', links: modelSectionLinks(section, filters) }} />
			<div className="page-main">
				<nav className="tabs models-sections" aria-label="AI model pages">
					{modelSectionLinks(section, filters).map((l) => <a key={l.href} href={l.href} aria-current={l.current ? 'page' : undefined}>{l.label}</a>)}
				</nav>
				<div className="models-controls">
					<form className="models-filters" action={basePath} aria-label="Filter AI model statistics">
						<select name="source" defaultValue={activeSource} aria-label="Source">
							<option value="all">All sources</option>
							{availableSources.map((s) => (
								<option key={s.source} value={s.source}>
									{source(s.source).name} ({fmt(s.n)})
								</option>
							))}
						</select>
						<select name="division" defaultValue={activeDivision} aria-label="Field">
							<option value="all">All fields</option>
							{availableDivisions.map((d) => (
								<option key={d.division} value={d.division}>
									{DIVISION_NAMES.get(d.division) ?? d.division} ({fmt(d.n)})
								</option>
							))}
						</select>
						<button type="submit">Apply</button>
						{filterQueryPrefix && <a href={basePath}>Clear</a>}
					</form>
					<ModelQuickSearch prefix={filterQueryPrefix} />
				</div>

				{section === 'versions' && (
					<dl className="author-metrics citation-metrics" aria-label="AI model summary">
						<div>
							<dt>Works that declare AI use</dt>
							<dd>
								<a href={searchHref('is:ai-declared')}>{fmt(disclosure.declared)}</a>
							</dd>
						</div>
						<div>
							<dt>Works naming a model version</dt>
							<dd>{totals.papers ? <a href="#versions">{fmt(totals.versionedRecords)}</a> : 0}</dd>
						</div>
						<div>
							<dt>Works naming two or more providers</dt>
							<dd>
								<a href={searchHref('is:multi-model')}>{fmt(totals.multiLabPapers)}</a>
							</dd>
						</div>
					</dl>
				)}

				{(section === 'versions' || section === 'declarations') && <DisclosureSummary disclosure={disclosure} searchHref={searchHref} />}

				{empty && (
					<div className="author-empty">
						<h2>No matching works</h2>
						<p>Try another source or field, or <a href={basePath}>clear filters</a>.</p>
					</div>
				)}

				{!empty && section === 'versions' && (
					<>
						<section className="record-section" id="versions" aria-labelledby="specific-models-heading">
							<h2 id="specific-models-heading">Model versions <Define term="share" /></h2>
							{totals.versionedRecords !== 1 && (
								<p className="count">
									{totals.versionedRecords === 0
										? 'No work in this selection names a model version.'
										: `Shares are of the ${fmt(totals.versionedRecords)} works that name a model version.`}
								</p>
							)}
							<VersionTable
								unit="works"
								covered={totals.versionedRecords}
								versions={topModels}
								prefix={filterQueryPrefix}
								trendBase={trendBase}
							/>
						</section>

						<AdoptionChart
							key={[activeSource, activeDivision, params.trend].join('/')}
							initialTrend={params.trend}
							monthly={monthly}
							versions={topModels}
							versionMonths={data.versionMonths}
							tools={topHarnesses}
							current={new Date().toISOString().slice(0, 7)}
						/>
					</>
				)}

				{!empty && section === 'uses' && (
					<>
						<AiUsesSection uses={uses} usePeriods={usePeriods} useMonthly={useMonthly} labs={stackedLabs} searchHref={searchHref} />
						{useFields.length > 1 && <UsesByField fields={useFields.map((f) => ({ ...f, name: subjectName(f.field) }))} />}
						<CodeLanguagesSection codeLanguages={codeLanguages} codeTools={codeTools} codeStats={codeStats} labs={stackedLabs} searchHref={searchHref} />
					</>
				)}

				{!empty && section === 'providers' && (
					<>
						<ProviderBars providers={providers} totalPapers={totals.papers} activeSource={activeSource} searchHref={searchHref} />

						<CoUsageMatrix coUsage={coUsage} providers={providers} searchHref={searchHref} />

						{activeSource === 'all' && registries.length > 1 && (
							<section className="record-section" aria-labelledby="registries-heading">
								<h2 id="registries-heading">Providers by source</h2>
								<ProviderBreakdown
									labs={stackedLabs}
									rows={registries.map((reg) => ({
										...reg,
										key: reg.source,
										name: source(reg.source).name,
										href: searchHref(`source:${reg.source} is:ai-declared`),
									}))}
								/>
							</section>
						)}

						{subjects.length > 0 && (
							<section className="record-section" aria-labelledby="subjects-heading">
								<h2 id="subjects-heading">Providers by research field</h2>
								<ProviderBreakdown
									labs={stackedLabs}
									rows={subjects.map((sub) => ({
										...sub,
										name: sub.key,
										href: searchHref(`cat:${sub.key} is:ai-declared`),
									}))}
								/>
							</section>
						)}
					</>
				)}

				{!empty && section === 'h-index' && (
					<section className="record-section" id="h-index" aria-labelledby="h-heading">
						<h2 id="h-heading">AI h-index <Define term="h-index" /></h2>
						<ImpactTable impact={data.impact} initial={params.by} />
					</section>
				)}

				{!empty && section === 'harnesses' && <Harnesses tools={topHarnesses} impact={data.impact.tools} prefix={filterQueryPrefix} trendBase={trendBase} />}

				{section === 'declarations' && (
					<>
						<AcknowledgementFeed
							headingId="recent-acks-heading"
							title="Recent AI declarations"
							items={recentAcknowledgements.map((item) => ({
								id: item.id,
								title: item.title,
								source: item.source,
								published: item.published,
								subject: item.subject,
								authors: item.authors,
								ack: item.ack,
								badgeRecord: {
									ai_providers: item.providers,
									ai_model_ids: item.modelIds,
									ai_models: item.models,
									ai_acknowledgement: item.ack,
								},
								showNames: true,
							}))}
						/>

						<AcknowledgementFeed
							headingId="recent-no-ai-heading"
							title="Recent works that state no AI use"
							moreHref={searchHref('is:no-ai-declared')}
							moreLabel={`All ${fmt(disclosure.explicitNone)} works`}
							items={disclosure.recentExplicitNone.map((item) => ({
								id: item.id,
								title: item.title,
								source: item.source,
								published: item.published,
								subject: item.subject,
								authors: item.authors,
								ack: item.ack,
								badgeRecord: { ai_disclosure: 'explicit_none', ai_acknowledgement: item.ack },
							}))}
						/>
					</>
				)}
			</div>
		</article>
	);
}
