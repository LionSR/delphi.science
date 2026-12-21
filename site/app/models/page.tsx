// /models: AI lab, model version, and tool usage across indexed sources.
import type { Metadata } from 'next';
import { ProviderLogoDefinitions } from '#app/provider-logos.tsx';
import { JsonLd } from '#app/json-ld.tsx';
import { publicModelAnalytics } from '#lib/records/public.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';
import { DIVISIONS } from '#lib/records/taxonomy.ts';
import { NAME, source } from '#lib/view.ts';
import { n as fmt, percent } from '../activity/format.ts';
import { AcknowledgementFeed } from './ack-feed.tsx';
import { DisclosureSummary } from './disclosure-summary.tsx';
import { Harnesses } from './harnesses.tsx';
import { ImpactTable } from './impact.tsx';
import { AdoptionChart } from './model-charts.tsx';
import { ModelQuickSearch } from './model-search.tsx';
import { CoUsageMatrix, ProviderBars, ProviderBreakdown } from './provider-charts.tsx';
import { VersionTable } from './version-table.tsx';

export const dynamic = 'force-dynamic';

type Params = Promise<{ source?: string; division?: string; trend?: string }>;

const DIVISION_NAMES = new Map<string, string>(DIVISIONS.map((d) => [d.key, d.name]));

export async function generateMetadata({ searchParams }: { searchParams: Params }): Promise<Metadata> {
	const { source: src, division: div, trend } = await searchParams;
	const filtered = Boolean(trend || (src && src !== 'all') || (div && div !== 'all'));
	return pageMetadata({
		title: 'AI models',
		description: `AI models, versions, and harnesses named in papers, repositories, and formalizations on ${NAME}.`,
		path: '/models',
		noIndex: filtered,
	});
}

export default async function ModelsPage({ searchParams }: { searchParams: Params }) {
	const params = await searchParams;
	const activeSource = params.source && params.source !== 'all' ? params.source : 'all';
	const activeDivision = params.division && params.division !== 'all' ? params.division : 'all';

	const trendParams = new URLSearchParams();
	if (activeSource !== 'all') trendParams.set('source', activeSource);
	if (activeDivision !== 'all') trendParams.set('division', activeDivision);
	trendParams.set('trend', '');
	const trendBase = '/models?' + trendParams;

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

	return (
		<article className="models-page">
			<ProviderLogoDefinitions />
			<JsonLd
				data={breadcrumbJsonLd([
					{ name: 'Home', path: '/' },
					{ name: 'AI models', path: '/models' },
				])}
			/>

			<h1>AI models</h1>
			<p className="lead">AI models and harnesses named in papers, repositories, and formalizations.</p>
			<nav aria-label="Model statistics" className="model-contents">
				{totals.papers > 0 && (
					<>
						<a href="#versions">Versions</a>
						<a href="#h-index">AI h-index</a>
						<a href="#adoption">Adoption over time</a>
						{topHarnesses.length > 0 && <a href="#tools">Harnesses</a>}
					</>
				)}
				<a href="/activity">Citation network →</a>
			</nav>

			<div className="models-controls">
				<form className="models-filters" action="/models" aria-label="Filter AI model statistics">
					<select name="source" defaultValue={activeSource} aria-label="Source">
						<option value="all">All sources</option>
						{availableSources.map((s) => (
							<option key={s.source} value={s.source}>
								{source(s.source).name} · {fmt(s.n)}
							</option>
						))}
					</select>
					<select name="division" defaultValue={activeDivision} aria-label="Field">
						<option value="all">All fields</option>
						{availableDivisions.map((d) => (
							<option key={d.division} value={d.division}>
								{DIVISION_NAMES.get(d.division) ?? d.division} · {fmt(d.n)}
							</option>
						))}
					</select>
					<button type="submit">Apply</button>
					{filterQueryPrefix && <a href="/models">Clear</a>}
				</form>
				<ModelQuickSearch prefix={filterQueryPrefix} />
			</div>

			<dl className="author-metrics citation-metrics" aria-label="AI model summary">
				<div>
					<dt>AI declared</dt>
					<dd>
						<a href={searchHref('is:ai-declared')}>{fmt(disclosure.declared)}</a>
					</dd>
				</div>
				<div>
					<dt>With a version</dt>
					<dd>{totals.papers ? <a href="#versions">{fmt(totals.versionedRecords)}</a> : 0}</dd>
				</div>
				<div>
					<dt>Distinct versions</dt>
					<dd>{fmt(totals.distinctVersions)}</dd>
				</div>
				<div>
					<dt>Multiple providers</dt>
					<dd>
						<a href={searchHref('is:multi-model')}>{fmt(totals.multiLabPapers)}</a>
						{totals.papers > 0 && <span className="kpi-sub"> ({percent(totals.multiLabPapers / totals.papers)})</span>}
					</dd>
				</div>
				<div>
					<dt>With quotes</dt>
					<dd>{fmt(totals.withQuote)}</dd>
				</div>
			</dl>

			<DisclosureSummary disclosure={disclosure} searchHref={searchHref} />

			{totals.papers === 0 && disclosure.checked === 0 && (
				<div className="author-empty">
					<h2>No matching works</h2>
					<p>Try another source or field, or <a href="/models">clear filters</a>.</p>
				</div>
			)}

			{totals.papers > 0 && (
				<>
					<section className="record-section" id="versions" aria-labelledby="specific-models-heading">
						<h2 id="specific-models-heading">Model versions</h2>
						<p className="count">
							{totals.versionedRecords === 0 ? (
								'This selection names only providers, harnesses, or unversioned models.'
							) : totals.papers === 1 ? (
								'This work names a specific model version.'
							) : (
								<>
									Shares of the{' '}
									<strong>
										{fmt(totals.versionedRecords)} of {fmt(totals.papers)}
									</strong>{' '}
									works naming a specific version.
								</>
							)}
						</p>
						<VersionTable
							unit="works"
							covered={totals.versionedRecords}
							versions={topModels}
							prefix={filterQueryPrefix}
							trendBase={trendBase}
						/>
					</section>

					<section className="record-section" id="h-index" aria-labelledby="h-heading">
						<h2 id="h-heading">AI h-index</h2>
						<p className="count">
							Each declared model receives coauthor credit for the work; an index of <i>h</i> means at least <i>h</i> works
							have <i>h</i> or more AI citations.
						</p>
						<ImpactTable impact={data.impact} />
						<p className="count">
							Matches <a href="/authors?sort=hindex">author profiles</a>: one citation per citing AI research work, with
							same-group citations excluded from independent counts.
						</p>
					</section>

					<ProviderBars providers={providers} totalPapers={totals.papers} activeSource={activeSource} searchHref={searchHref} />

					<AdoptionChart
						key={[activeSource, activeDivision, params.trend].join('/')}
						initialTrend={params.trend}
						monthly={monthly}
						versions={topModels}
						versionMonths={data.versionMonths}
						tools={topHarnesses}
						current={new Date().toISOString().slice(0, 7)}
					/>

					<CoUsageMatrix coUsage={coUsage} providers={providers} searchHref={searchHref} />

					{activeSource === 'all' && registries.length > 1 && (
						<section className="record-section" aria-labelledby="registries-heading">
							<h2 id="registries-heading">By source</h2>
							<p className="count">
								Numbers show works; bars split provider mentions (a work naming two providers counts once for each).
							</p>
							<ProviderBreakdown
								labs={stackedLabs}
								rows={registries.map((reg) => ({
									...reg,
									key: reg.source,
									name: source(reg.source).name,
									href: searchHref(`source:${reg.source} is:ai-acknowledged`),
								}))}
							/>
						</section>
					)}

					{subjects.length > 0 && (
						<section className="record-section" aria-labelledby="subjects-heading">
							<h2 id="subjects-heading">By research field</h2>
							<p className="count">Numbers show works; bars split provider mentions.</p>
							<ProviderBreakdown
								labs={stackedLabs}
								rows={subjects.map((sub) => ({
									...sub,
									name: sub.key,
									href: searchHref(`cat:${sub.key} is:ai-acknowledged`),
								}))}
							/>
						</section>
					)}

					<Harnesses tools={topHarnesses} impact={data.impact.tools} prefix={filterQueryPrefix} trendBase={trendBase} />

					<AcknowledgementFeed
						headingId="recent-acks-heading"
						title="Recent acknowledgements"
						subtitle="Excerpts from paper disclosures, source metadata, and repository READMEs."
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
				</>
			)}

			<AcknowledgementFeed
				headingId="recent-no-ai-heading"
				title="Recent “no AI” declarations"
				subtitle="Papers whose authors state that no AI tools were used."
				moreHref={searchHref('is:no-ai-declared')}
				moreLabel={`Browse all ${fmt(disclosure.explicitNone)}`}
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

			<p className="count author-method">
				Matched from source metadata, paper disclosures, and repository READMEs (one count per model per listing; separate
				listings of the same work count separately). Missing disclosures leave AI use unknown, and coverage varies by source.
			</p>
		</article>
	);
}
