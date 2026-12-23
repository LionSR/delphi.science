// The marks of AI labs and tools beside a model's name, 12 to 24 px.
import { PROVIDER_MARKS, TOOL_MARKS } from '#lib/provider-marks.ts';

export function NoAiMark({ size = 12 }: { size?: number }) {
	return (
		<svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="ai-logo">
			<circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2" />
			<line x1="6.3" y1="6.3" x2="17.7" y2="17.7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
		</svg>
	);
}

const known = (provider: string) => (Object.hasOwn(PROVIDER_MARKS, provider) ? provider : 'other');
const paths = (mark: (typeof PROVIDER_MARKS)[string]) => mark.map(([d, opacity]) => <path key={d} d={d} fillOpacity={opacity} />);

/**
 * The marks that `ProviderLogo shared` refers to, once for the page. A list repeats a mark on many lines, and one is up to 2 kB.
 * Pass every provider that the page shows as `shared`, or nothing for all of them.
 */
export function ProviderLogoDefinitions({ providers = Object.keys(PROVIDER_MARKS) }: { providers?: string[] }) {
	return (
		<svg aria-hidden="true" width="0" height="0" style={{ position: 'absolute' }}>
			<defs>
				{[...new Set(providers.map(known))].map((provider) => (
					<g key={provider} id={'provider-' + provider}>
						{paths(PROVIDER_MARKS[provider])}
					</g>
				))}
			</defs>
		</svg>
	);
}

export const hasRepeatedLogos = (providers: string[]) => new Set(providers.map(known)).size < providers.length;

/** The mark of a lab in the colour of the text, or of a tool that has its own. */
export function ProviderLogo({ provider, tool, size = 14, shared = false }: { provider: string; tool?: string; size?: number; shared?: boolean }) {
	const own = tool !== undefined && Object.hasOwn(TOOL_MARKS, tool) ? TOOL_MARKS[tool] : undefined;
	return (
		<svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" fillRule="evenodd" aria-hidden="true" className="ai-logo">
			{own ? paths(own) : shared ? <use href={'#provider-' + known(provider)} /> : paths(PROVIDER_MARKS[known(provider)])}
		</svg>
	);
}
