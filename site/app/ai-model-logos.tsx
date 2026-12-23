// Versioned card chips and 3-state record AI declaration panels for AI labs & models.
import {
	cleanAiModels,
	providerInfo,
	recordAiDisclosure,
	recordStructuredModels,
	type AiAcknowledgement,
	type AiModelInfo,
} from '#lib/records/ai-models-catalog.ts';
import { aiUseInfo } from '#lib/records/ai-uses.ts';
import { tex } from '#lib/view.ts';
import { NoAiMark, ProviderLogo } from './provider-logos.tsx';

const ACK_SOURCE_LABELS: Record<string, string> = {
	arxiv_html: 'arXiv HTML',
	arxiv_tex: 'arXiv LaTeX source',
	hexagon_provenance: 'Hexagon metadata',
	hexagon_tools: 'Hexagon tool list',
	aixiv_process: 'aiXiv AI process',
	palomar: 'Palomar',
	readme: 'Repository README',
	formalization_yaml: 'formalization.yaml',
	github_commits: 'GitHub commits',
	github_contributors: 'GitHub contributors',
	lean_headers: 'Lean source headers',
	venue: 'Source metadata',
	pdf: 'PDF',
	metadata: 'Source metadata',
};

/** Compact readable version label to sit directly beside the provider logo on paper cards. */
function cardVersionText(m: AiModelInfo): string {
	const s = m.shortLabel || m.label;
	if (m.provider === 'openai' && /^\d/.test(s) && !s.includes(' ')) return `GPT-${s}`;
	if (m.provider === 'google' && /^\d/.test(s) && !s.includes(' ')) return `Gemini ${s}`;
	if (m.provider === 'glm' && /^\d/.test(s)) return `GLM-${s}`;
	if (m.provider === 'alibaba' && /^\d/.test(s)) return `Qwen${s}`;
	return s;
}

function AckQuoteAndMeta({ ack }: { ack?: AiAcknowledgement }) {
	if (!ack) return null;
	const srcLabel = ack.source ? (ACK_SOURCE_LABELS[ack.source] ?? ack.source) : '';
	const showSection = Boolean(ack.section && ack.section.trim().toLowerCase() !== srcLabel.trim().toLowerCase());
	return (
		<>
			{ack.quote && (
				<blockquote className="ai-ack-quote">
					<p>“{tex(ack.quote)}”</p>
				</blockquote>
			)}
			{(showSection || srcLabel) && (
				<p className="meta ai-ack-meta">
					{showSection && <span>Section: {ack.section}</span>}
					{srcLabel &&
						(ack.url ? (
							<a className="external" href={ack.url} rel="external">
								Source: {srcLabel}
							</a>
						) : (
							<span>Source: {srcLabel}</span>
						))}
				</p>
			)}
		</>
	);
}

/** Compact lab logo + model version chips (or "States no AI use" chip) shown beside paper author rows. */
export function ModelLogoBadges({
	record,
	sharedLogos = false,
	showNames = false,
	showVersions = true,
	max = 4,
}: {
	record: Record<string, unknown>;
	sharedLogos?: boolean;
	showNames?: boolean;
	showVersions?: boolean;
	max?: number;
}) {
	const disclosure = recordAiDisclosure(record);
	const { providers, models, harnesses, bestVersionByProvider } = recordStructuredModels(record);
	const ack = record.ai_acknowledgement as AiAcknowledgement | undefined;

	if (disclosure === 'explicit_none' && !providers.length) {
		const quotePreview = ack?.quote ? `: “${ack.quote.slice(0, 180)}${ack.quote.length > 180 ? '…' : ''}”` : '';
		return (
			<span className="model-logos" aria-label="AI declaration: states no AI use">
				<a
					href="/?q=is%3Ano-ai-declared"
					className="model-chip model-chip-no-ai has-version"
					title={`The authors state that no AI was used${quotePreview}`}
				>
					<NoAiMark size={12} />
					<span className="model-chip-label">States no AI use</span>
				</a>
			</span>
		);
	}

	if (!providers.length) {
		if (disclosure !== 'declared') return null;
		return (
			<span className="model-logos" aria-label="AI declaration: declares AI use">
				<a
					href="/?q=is%3Aai-declared"
					className="model-chip model-chip-other has-version"
					title="The authors declare AI use"
				>
					<ProviderLogo provider="other" size={12} />
					<span className="model-chip-label">Declares AI use</span>
				</a>
			</span>
		);
	}

	const allNames = [...models.map((m) => m.label), ...harnesses.map((h) => h.label)];
	const shown = providers.slice(0, max);
	const extra = providers.length - shown.length;

	return (
		<span
			className="model-logos"
			aria-label={`AI models: ${providers.map((p) => bestVersionByProvider.get(p)?.label ?? (p === 'other' ? 'Declares AI use' : providerInfo(p).short)).join(', ')}`}
		>
			{shown.map((prov) => {
				const info = providerInfo(prov);
				const best = showVersions ? bestVersionByProvider.get(prov) : undefined;
				const labelText = best ? cardVersionText(best) : prov === 'other' ? 'Declares AI use' : showNames ? info.short : '';
				const name = best?.label ?? (prov === 'other' ? 'Declares AI use' : info.name);
				const accessibleName = labelText && !name.includes(labelText) ? `${labelText} (${name})` : name;
				const queryToken = best ? `model:${best.id}` : prov === 'other' ? 'is:ai-declared' : `model:${prov}`;
				const detail = allNames.length ? ` · ${allNames.slice(0, 5).join(', ')}` : '';
				const hint = ack?.section ? ` (${ack.section})` : '';
				const title = best
					? `${best.label} (${info.name})${detail}${hint}`
					: prov === 'other'
						? `Declares AI use${hint}`
						: `${info.name}${detail}${hint}`;
				return (
					<a
						key={prov}
						href={`/?q=${encodeURIComponent(queryToken)}`}
						className={`model-chip model-chip-${prov}${labelText ? (showNames ? ' with-name' : ' has-version') : ''}`}
						title={title}
						aria-label={`Works: ${accessibleName}`}
					>
						<ProviderLogo provider={prov} size={13} shared={sharedLogos} />
						{labelText && <span className="model-chip-label">{labelText}</span>}
					</a>
				);
			})}
			{extra > 0 && (
				<span className="model-chip-more" title={`${extra} more AI ${extra === 1 ? 'provider' : 'providers'}`}>
					+{extra}
				</span>
			)}
		</span>
	);
}

/** Rich AI model version, harness & 3-state disclosure panel rendered on individual record pages (/r/<prefix>/<suffix>). */
export function RecordAiModels({ record }: { record: Record<string, unknown> }) {
	const disclosure = recordAiDisclosure(record);
	const { providers, models, harnesses } = recordStructuredModels(record);
	const ack = record.ai_acknowledgement as AiAcknowledgement | undefined;

	if (disclosure === 'none_found' && !providers.length) {
		return (
			<p id="ai-disclosure" className="meta ai-disclosure-note">
				<span>AI declaration</span>
				<span>None found in the full text</span>
				<a href="/?q=is%3Ano-ai-disclosure">Other works with none found</a>
			</p>
		);
	}

	if (disclosure === 'explicit_none' && !providers.length) {
		return (
			<section id="ai-disclosure" className="ai-ack-box ai-ack-none" aria-label="AI declaration: states no AI use">
				<div className="ai-ack-head">
					<span className="ai-ack-kicker">AI declaration</span>
					<span className="ai-ack-links">
						<a href="/?q=is%3Ano-ai-declared">All works that state no AI use</a> · <a href="/models">AI models</a>
					</span>
				</div>
				<div className="ai-ack-providers">
					<a href="/?q=is%3Ano-ai-declared" className="model-chip model-chip-no-ai with-name">
						<NoAiMark size={13} />
						<span>The authors state that no AI was used</span>
					</a>
				</div>
				<AckQuoteAndMeta ack={ack} />
			</section>
		);
	}

	if (!providers.length && !ack?.quote && disclosure !== 'declared') return null;

	const providersWithModel = new Set(models.map((m) => m.provider));
	const fallbackProviders = providers.filter((p) => !providersWithModel.has(p));
	const fallbackClean =
		!models.length && !harnesses.length
			? cleanAiModels(Array.isArray(record.ai_models) ? record.ai_models.map(String) : [])
			: [];

	return (
		<section id="ai-disclosure" className="ai-ack-box" aria-label="AI declaration">
			<div className="ai-ack-head">
				<span className="ai-ack-kicker">AI declaration</span>
				<span className="ai-ack-links">
					<a href="/models">All models</a>
				</span>
			</div>

			{(models.length > 0 || fallbackProviders.length > 0) && (
				<div className="ai-ack-providers">
					{models.map((m) => {
						const info = providerInfo(m.provider);
						const isGeneric = !m.version && (m.id === m.provider || m.id === 'openai-internal' || m.id === 'claude' || m.id === 'gemini');
						const queryToken = isGeneric ? `model:${m.provider}` : `model:${m.id}`;
						return (
							<a
								key={m.id}
								href={`/?q=${encodeURIComponent(queryToken)}`}
								className={`model-chip model-chip-${m.provider} with-name`}
								title={`${m.label} (${info.name})`}
							>
								<ProviderLogo provider={m.provider} size={14} />
								<span>{m.label}</span>
							</a>
						);
					})}
					{fallbackProviders.map((prov) => {
						const info = providerInfo(prov);
						return (
							<a
								key={prov}
								href={`/?q=${encodeURIComponent(`model:${prov}`)}`}
								className={`model-chip model-chip-${prov} with-name`}
								title={info.name}
							>
								<ProviderLogo provider={prov} size={14} />
								<span>{info.name}</span>
							</a>
						);
					})}
					{fallbackClean.length > 0 && (
						<span className="ai-ack-models">
							{fallbackClean.map((m) => (
								<a
									key={m}
									href={`/?q=${encodeURIComponent(m.includes(' ') ? `model:"${m}"` : `model:${m}`)}`}
									className="pill muted"
									title={m}
								>
									{m}
								</a>
							))}
						</span>
					)}
				</div>
			)}

			{harnesses.length > 0 && (
				<div className="ai-ack-harnesses">
					<a className="ai-ack-group-label" href="/models/harnesses">
						Harnesses
					</a>
					{harnesses.map((h) => (
						<a key={h.id} href={`/?q=${encodeURIComponent(`model:${h.id}`)}&sort=newest`} className="pill muted ai-harness-pill" title={h.label}>
							<span className={`ai-color-${h.provider}`}>
								<ProviderLogo provider={h.provider} tool={h.id} size={12} />
							</span>
							<span>{h.label}</span>
						</a>
					))}
				</div>
			)}

			{(ack?.uses?.length ?? 0) > 0 && (
				<div className="ai-ack-harnesses">
					<a className="ai-ack-group-label" href="/models/uses">
						Reported uses
					</a>
					{ack!.uses!.map((u) => {
						const info = aiUseInfo(u);
						return (
							<a key={u} href={`/?q=${encodeURIComponent(`use:${u}`)}&sort=newest`} className="pill muted ai-harness-pill" title={info?.description}>
								<span>{info?.shortLabel ?? u}</span>
							</a>
						);
					})}
				</div>
			)}

			<AckQuoteAndMeta ack={ack} />
		</section>
	);
}
