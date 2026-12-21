// Inline SVG brand marks, versioned card chips, and record acknowledgement panels for AI labs & models.
import {
	cleanAiModels,
	providerInfo,
	recordAiDisclosure,
	recordStructuredModels,
	type AiAcknowledgement,
	type AiModelInfo,
} from '#lib/records/ai-models.ts';

function NoAiMark({ size = 12 }: { size?: number }) {
	return (
		<svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="ai-logo">
			<circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2" />
			<line x1="6.3" y1="6.3" x2="17.7" y2="17.7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
		</svg>
	);
}

/** Crisp geometric inline SVG logo mark per canonical AI provider (sized optically for 13–24px). */
export function ProviderLogo({ provider, size = 14 }: { provider: string; size?: number }) {
	const common = {
		width: size,
		height: size,
		viewBox: '0 0 24 24',
		fill: 'none',
		'aria-hidden': true as const,
		className: `ai-logo ai-logo-${provider}`,
	};

	switch (provider) {
		case 'openai':
			// 6-petal OpenAI geometric knot
			return (
				<svg {...common}>
					<path
						d="M21.4 10.1a5.4 5.4 0 0 0-.46-4.46 5.5 5.5 0 0 0-5.93-2.63A5.4 5.4 0 0 0 10.9 1.2a5.5 5.5 0 0 0-5.24 3.8 5.4 5.4 0 0 0-3.63 2.63 5.5 5.5 0 0 0 .68 6.45 5.4 5.4 0 0 0 .46 4.46 5.5 5.5 0 0 0 5.93 2.63 5.4 5.4 0 0 0 4.1 1.81 5.5 5.5 0 0 0 5.25-3.8 5.4 5.4 0 0 0 3.63-2.63 5.5 5.5 0 0 0-.68-6.45Zm-8.2 11.45a4.1 4.1 0 0 1-2.63-.95l.13-.07 4.37-2.52a.72.72 0 0 0 .36-.62v-6.16l1.85 1.07a.07.07 0 0 1 .04.05v5.1a4.12 4.12 0 0 1-4.12 4.1Zm-8.84-3.78a4.1 4.1 0 0 1-.49-2.75l.13.08 4.37 2.52a.72.72 0 0 0 .72 0l5.33-3.08v2.13a.07.07 0 0 1-.03.06l-4.41 2.55a4.12 4.12 0 0 1-5.62-1.51Zm-1.15-9.55a4.1 4.1 0 0 1 2.14-1.8v5.2a.72.72 0 0 0 .36.62l5.33 3.08-1.85 1.07a.07.07 0 0 1-.06 0L4.72 13.84a4.12 4.12 0 0 1-1.51-5.62Zm15.16 3.53-5.33-3.08 1.85-1.07a.07.07 0 0 1 .06 0l4.41 2.55a4.12 4.12 0 0 1-.64 7.42v-5.2a.72.72 0 0 0-.35-.62Zm1.84-2.77-.13-.08-4.37-2.52a.72.72 0 0 0-.72 0L9.66 9.46V7.33a.07.07 0 0 1 .03-.06l4.41-2.55a4.12 4.12 0 0 1 6.11 4.26ZM8.65 12.82 6.8 11.75a.07.07 0 0 1-.04-.05V6.6a4.12 4.12 0 0 1 6.75-3.16l-.13.07L9.01 6.03a.72.72 0 0 0-.36.62v6.17Zm1-2.16 2.38-1.37 2.38 1.37v2.74l-2.38 1.37-2.38-1.37v-2.74Z"
						fill="currentColor"
					/>
				</svg>
			);

		case 'anthropic':
			// Claude starburst mark
			return (
				<svg {...common}>
					<g stroke="currentColor" strokeWidth="2.15" strokeLinecap="round">
						<line x1="12" y1="2.4" x2="12" y2="21.6" />
						<line x1="2.6" y1="12" x2="21.4" y2="12" />
						<line x1="5.1" y1="5.1" x2="18.9" y2="18.9" />
						<line x1="18.9" y1="5.1" x2="5.1" y2="18.9" />
						<line x1="8.3" y1="3.1" x2="15.7" y2="20.9" strokeWidth="1.5" />
						<line x1="20.9" y1="8.3" x2="3.1" y2="15.7" strokeWidth="1.5" />
					</g>
					<circle cx="12" cy="12" r="2.2" fill="currentColor" />
				</svg>
			);

		case 'google':
			// Iconic 4-point Gemini star
			return (
				<svg {...common}>
					<path
						d="M12 1.8C12.7 7.6 16.4 11.3 22.2 12C16.4 12.7 12.7 16.4 12 22.2C11.3 16.4 7.6 12.7 1.8 12C7.6 11.3 11.3 7.6 12 1.8Z"
						fill="currentColor"
					/>
				</svg>
			);

		case 'deepseek':
			// DeepSeek geometric whale mark
			return (
				<svg {...common}>
					<path
						d="M3.2 13.8c1.4-4.5 5.4-7.4 10.1-7.4 2.4 0 4.4.8 5.9 2.2-.8.3-1.4.8-1.7 1.5 1.4.2 2.6.9 3.4 2-.9 3.6-4.2 6.3-8.6 6.3-4.3 0-7.7-2-9.1-4.6Zm11.7-3.4a1.15 1.15 0 1 0 0 2.3 1.15 1.15 0 0 0 0-2.3Z"
						fill="currentColor"
					/>
					<path
						d="M2.2 10.8c1.5-.3 2.8.2 3.7 1.2-1.4.3-2.6 1.1-3.3 2.3-.7-1.1-.9-2.3-.4-3.5Z"
						fill="currentColor"
					/>
				</svg>
			);

		case 'xai':
			// xAI / Grok diagonal slash & orbit mark
			return (
				<svg {...common}>
					<path d="M4.2 4.2h3.5l12.1 15.6h-3.5L4.2 4.2Z" fill="currentColor" />
					<path d="M16.4 4.2h3.4l-6.1 7.6-1.8-2.2 4.5-5.4ZM4.2 19.8l5.8-7.2 1.8 2.2-4.2 5H4.2Z" fill="currentColor" />
				</svg>
			);

		case 'harmonic':
			// Harmonic / Aristotle classical column / H mark
			return (
				<svg {...common}>
					<path
						d="M4.5 4h15v2.4h-1.8v11.2h1.8V20h-15v-2.4h1.8V6.4H4.5V4Zm4.6 2.4v4.5h5.8V6.4H9.1Zm0 6.9v4.3h5.8v-4.3H9.1Z"
						fill="currentColor"
					/>
				</svg>
			);

		case 'moonshot':
			// Moonshot / Kimi crescent mark
			return (
				<svg {...common}>
					<path
						d="M15.4 3.4a8.8 8.8 0 1 0 5.2 15.4 7.2 7.2 0 0 1-5.2-15.4Z"
						fill="currentColor"
					/>
					<circle cx="17.8" cy="7.2" r="1.9" fill="currentColor" />
				</svg>
			);

		case 'alibaba':
			// Qwen geometric hex-star Q mark
			return (
				<svg {...common}>
					<path
						d="M12 2.5 20 7.1v9.8L12 21.5 4 16.9V7.1L12 2.5Zm0 3.2L7 8.6v6.8l5 2.9 5-2.9V8.6l-5-2.9Z"
						fill="currentColor"
					/>
					<path d="M13.5 13.4 19 18.8l-1.9 1.9-5.5-5.4 1.9-1.9Z" fill="currentColor" />
				</svg>
			);

		case 'glm':
			// Zhipu GLM geometric Z-prism mark
			return (
				<svg {...common}>
					<path
						d="M4.2 4.5h15.6v3.1L9.6 16.4h10.2v3.1H4.2v-3.1L14.4 7.6H4.2V4.5Z"
						fill="currentColor"
					/>
					<circle cx="18.2" cy="11.8" r="1.7" fill="currentColor" />
				</svg>
			);

		case 'minimax':
			// MiniMax geometric acoustic wave / M-bars mark
			return (
				<svg {...common}>
					<rect x="2.6" y="8.2" width="2.8" height="7.6" rx="1.4" fill="currentColor" />
					<rect x="6.9" y="4.2" width="2.8" height="15.6" rx="1.4" fill="currentColor" />
					<rect x="11.2" y="7.4" width="2.8" height="9.2" rx="1.4" fill="currentColor" />
					<rect x="15.5" y="4.2" width="2.8" height="15.6" rx="1.4" fill="currentColor" />
					<rect x="19.8" y="8.2" width="2.8" height="7.6" rx="1.4" fill="currentColor" />
				</svg>
			);

		case 'meta':
			// Meta / Llama infinity loop
			return (
				<svg {...common}>
					<path
						d="M7.4 7.5c-2.6 0-4.6 2.1-4.6 4.7 0 2.6 2 4.7 4.5 4.7 2.1 0 3.5-1.5 4.7-3.4 1.2 1.9 2.6 3.4 4.7 3.4 2.5 0 4.5-2.1 4.5-4.7 0-2.6-2-4.7-4.6-4.7-2 0-3.5 1.4-4.6 3.1-1.1-1.7-2.6-3.1-4.6-3.1Zm0 2.4c1.1 0 2.1.9 3.1 2.3-1 1.4-2 2.3-3.1 2.3-1.2 0-2.2-1-2.2-2.3s1-2.3 2.2-2.3Zm9.2 0c1.2 0 2.2 1 2.2 2.3s-1 2.3-2.2 2.3c-1.1 0-2.1-.9-3.1-2.3 1-1.4 2-2.3 3.1-2.3Z"
						fill="currentColor"
					/>
				</svg>
			);

		case 'mistral':
			// Mistral stepped pixel-M blocks
			return (
				<svg {...common}>
					<rect x="3" y="4" width="3.8" height="3.2" fill="currentColor" />
					<rect x="17.2" y="4" width="3.8" height="3.2" fill="currentColor" />
					<rect x="3" y="8" width="7.4" height="3.2" fill="currentColor" />
					<rect x="13.6" y="8" width="7.4" height="3.2" fill="currentColor" />
					<rect x="3" y="12" width="18" height="3.2" fill="currentColor" />
					<rect x="3" y="16" width="3.8" height="3.4" fill="currentColor" />
					<rect x="10.1" y="16" width="3.8" height="3.4" fill="currentColor" />
					<rect x="17.2" y="16" width="3.8" height="3.4" fill="currentColor" />
				</svg>
			);

		case 'axiom':
			// Axiom geometric triangle-A mark
			return (
				<svg {...common}>
					<path
						d="M12 3 21 20h-3.4l-2-4H8.4l-2 4H3L12 3Zm0 5.6L9.7 13.3h4.6L12 8.6Z"
						fill="currentColor"
					/>
				</svg>
			);

		default:
			// Neutral spark for other declared AI harnesses/tools
			return (
				<svg {...common}>
					<path
						d="M12 3l2.2 6.2L20.4 11.4l-6.2 2.2L12 19.8l-2.2-6.2-6.2-2.2 6.2-2.2L12 3Z"
						stroke="currentColor"
						strokeWidth="1.9"
						strokeLinejoin="round"
					/>
				</svg>
			);
	}
}

const ACK_SOURCE_LABELS: Record<string, string> = {
	arxiv_html: 'arXiv HTML',
	arxiv_tex: 'arXiv LaTeX source',
	hexagon_provenance: 'Hexagon metadata',
	hexagon_tools: 'Hexagon tool list',
	palomar: 'Palomar',
	readme: 'Repository README',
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

/** Compact lab logo + model version chips (or "No AI declared" chip) shown beside paper author rows. */
export function ModelLogoBadges({
	record,
	showNames = false,
	showVersions = true,
	max = 4,
}: {
	record: Record<string, unknown>;
	showNames?: boolean;
	showVersions?: boolean;
	max?: number;
}) {
	const disclosure = recordAiDisclosure(record);
	const { providers, models, harnesses, bestVersionByProvider } = recordStructuredModels(record);
	const ack = record.ai_acknowledgement as AiAcknowledgement | undefined;

	if (disclosure === 'explicit_none' && !providers.length) {
		const quotePreview = ack?.quote ? ` — “${ack.quote.slice(0, 180)}${ack.quote.length > 180 ? '…' : ''}”` : '';
		return (
			<span className="model-logos" aria-label="AI disclosure: explicitly no AI used">
				<a
					href="/?q=is%3Ano-ai-declared"
					className="model-chip model-chip-no-ai has-version"
					title={`Author explicitly declared no AI was used${quotePreview}`}
				>
					<NoAiMark size={12} />
					<span className="model-chip-label">No AI declared</span>
				</a>
			</span>
		);
	}

	if (!providers.length) {
		if (disclosure !== 'declared') return null;
		return (
			<span className="model-logos" aria-label="AI disclosure: AI assistance declared">
				<a
					href="/?q=is%3Aai-declared"
					className="model-chip model-chip-other has-version"
					title="Author disclosed AI assistance"
				>
					<ProviderLogo provider="other" size={12} />
					<span className="model-chip-label">AI disclosed</span>
				</a>
			</span>
		);
	}

	const allNames = [...models.map((m) => m.label), ...harnesses.map((h) => h.label)];
	const shown = providers.slice(0, max);
	const extra = providers.length - shown.length;

	return (
		<span className="model-logos" aria-label={`AI models: ${providers.map((p) => bestVersionByProvider.get(p)?.label ?? (p === 'other' ? 'AI disclosed' : providerInfo(p).short)).join(', ')}`}>
			{shown.map((prov) => {
				const info = providerInfo(prov);
				const best = showVersions ? bestVersionByProvider.get(prov) : undefined;
				const labelText = best ? cardVersionText(best) : (prov === 'other' ? 'AI disclosed' : (showNames ? info.short : ''));
				const name = best?.label ?? (prov === 'other' ? 'AI disclosed' : info.name);
				const accessibleName = labelText && !name.includes(labelText) ? `${labelText} (${name})` : name;
				const queryToken = best ? `model:${best.id}` : (prov === 'other' ? 'is:ai-declared' : `model:${prov}`);
				const detail = allNames.length ? ` · ${allNames.slice(0, 5).join(', ')}` : '';
				const hint = ack?.section ? ` (${ack.section})` : '';
				const title = best
					? `${best.label} (${info.name})${detail}${hint}`
					: prov === 'other'
						? `AI assistance disclosed${hint}`
						: `${info.name}${detail}${hint}`;
				return (
					<a
						key={prov}
						href={`/?q=${encodeURIComponent(queryToken)}`}
						className={`model-chip model-chip-${prov}${labelText ? (showNames ? ' with-name' : ' has-version') : ''}`}
						title={title}
						aria-label={`${accessibleName} papers`}
					>
						<ProviderLogo provider={prov} size={13} />
						{labelText && <span className="model-chip-label">{labelText}</span>}
					</a>
				);
			})}
			{extra > 0 && (
				<span className="model-chip-more" title={`${extra} more AI ${extra === 1 ? 'lab' : 'labs'}`}>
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
				<span>AI disclosure</span>
				<span>None found in checked full text</span>
				<a href="/?q=is%3Ano-ai-disclosure">Browse checked papers</a>
			</p>
		);
	}

	if (disclosure === 'explicit_none' && !providers.length) {
		const srcLabel = ack?.source ? (ACK_SOURCE_LABELS[ack.source] ?? ack.source) : '';
		const showSection = Boolean(ack?.section && ack.section.trim().toLowerCase() !== srcLabel.trim().toLowerCase());
		return (
			<section id="ai-disclosure" className="ai-ack-box ai-ack-none" aria-label="AI disclosure: no AI declared">
				<div className="ai-ack-head">
					<span className="ai-ack-kicker">AI disclosure</span>
					<span className="ai-ack-links">
						<a href="/?q=is%3Ano-ai-declared">All no-AI declarations</a> · <a href="/models">AI models</a>
					</span>
				</div>
				<div className="ai-ack-providers">
					<a href="/?q=is%3Ano-ai-declared" className="model-chip model-chip-no-ai with-name">
						<NoAiMark size={13} />
						<span>Author declared: no AI used</span>
					</a>
				</div>
				{ack?.quote && (
					<blockquote className="ai-ack-quote">
						<p>“{ack.quote}”</p>
					</blockquote>
				)}
				{(showSection || srcLabel) && (
					<p className="meta ai-ack-meta">
						{showSection && <span>Section: {ack?.section}</span>}
						{srcLabel && (
							ack?.url ? (
								<a className="external" href={ack.url} rel="external">Source: {srcLabel}</a>
							) : (
								<span>Source: {srcLabel}</span>
							)
						)}
					</p>
				)}
			</section>
		);
	}

	if (!providers.length && !ack?.quote && disclosure !== 'declared') return null;

	// Versioned or named base models; for any provider that has no specific model entry, show a lab-level chip.
	const providersWithModel = new Set(models.map((m) => m.provider));
	const fallbackProviders = providers.filter((p) => !providersWithModel.has(p));
	const fallbackClean = !models.length && !harnesses.length
		? cleanAiModels(Array.isArray(record.ai_models) ? record.ai_models.map(String) : [])
		: [];

	const srcLabel = ack?.source ? (ACK_SOURCE_LABELS[ack.source] ?? ack.source) : '';
	const showSection = Boolean(ack?.section && ack.section.trim().toLowerCase() !== srcLabel.trim().toLowerCase());

	return (
		<section id="ai-disclosure" className="ai-ack-box" aria-label="AI models and acknowledgement">
			<div className="ai-ack-head">
				<span className="ai-ack-kicker">AI models &amp; acknowledgement</span>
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
					<a className="ai-ack-group-label" href="/models#tools">
						Tools &amp; agents
					</a>
					{harnesses.map((h) => (
						<a key={h.id} href={`/?q=${encodeURIComponent(`model:${h.id}`)}&sort=newest`} className="pill muted ai-harness-pill" title={h.label}>
							<span className={`ai-color-${h.provider}`}>
								<ProviderLogo provider={h.provider} size={12} />
							</span>
							<span>{h.label}</span>
						</a>
					))}
				</div>
			)}

			{ack?.quote && (
				<blockquote className="ai-ack-quote">
					<p>“{ack.quote}”</p>
				</blockquote>
			)}
			{(showSection || srcLabel) && (
				<p className="meta ai-ack-meta">
					{showSection && <span>Section: {ack?.section}</span>}
					{srcLabel && (
						ack?.url ? (
							<a className="external" href={ack.url} rel="external">Source: {srcLabel}</a>
						) : (
							<span>Source: {srcLabel}</span>
						)
					)}
				</p>
			)}
		</section>
	);
}
