import { ImageResponse } from 'next/og';
import { NAME } from '#lib/view.ts';

export const alt = `${NAME} — AI & human–AI paper discovery`;
export const size = { width: 1200, height: 630 };
export const contentType = 'image/png';

export default function OpenGraphImage() {
	return new ImageResponse(
		(
			<div
				style={{
					width: '100%',
					height: '100%',
					display: 'flex',
					flexDirection: 'column',
					justifyContent: 'space-between',
					padding: '56px 64px',
					background: '#fbfbfd',
					color: '#141821',
					fontFamily: 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
					borderTop: '10px solid #1d54a6',
				}}
			>
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
						<svg width="56" height="56" viewBox="0 0 120 120" fill="none" stroke="#141821" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round">
							<path d="M10 44L60 14l50 30z" />
							<path d="M18 54h84" />
							<circle cx="28" cy="84" r="10" />
							<rect x="50" y="74" width="20" height="20" rx="3.5" />
							<path d="M60 74v-6" />
							<rect x="82" y="74" width="20" height="20" rx="3.5" />
							<path d="M92 74v-6" />
							<circle cx="24.4" cy="84" r="2.2" fill="#141821" stroke="none" />
							<circle cx="31.6" cy="84" r="2.2" fill="#141821" stroke="none" />
							<circle cx="56.4" cy="84" r="2.2" fill="#141821" stroke="none" />
							<circle cx="63.6" cy="84" r="2.2" fill="#141821" stroke="none" />
							<circle cx="88.4" cy="84" r="2.2" fill="#141821" stroke="none" />
							<circle cx="95.6" cy="84" r="2.2" fill="#141821" stroke="none" />
							<path d="M14 110h92" />
						</svg>
						<span style={{ fontSize: 34, fontWeight: 700, letterSpacing: '-0.02em' }}>{NAME}</span>
					</div>
					<div
						style={{
							display: 'flex',
							alignItems: 'center',
							padding: '8px 18px',
							borderRadius: 999,
							border: '1px solid #c7d6ef',
							background: '#edf3fc',
							color: '#1d54a6',
							fontSize: 20,
							fontWeight: 600,
						}}
					>
						Open Research Index
					</div>
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 22, maxWidth: 1020 }}>
					<div style={{ fontSize: 56, fontWeight: 700, lineHeight: 1.14, letterSpacing: '-0.025em', color: '#141821' }}>
						AI &amp; human–AI research papers, formal proofs, and technical responses.
					</div>
					<div style={{ fontSize: 26, lineHeight: 1.45, color: '#52596b' }}>
						Search preprints, Lean formalizations, open math &amp; physics problems, reproduction ledgers, and post-publication critiques — built for researchers and AI agents.
					</div>
				</div>

				<div
					style={{
						display: 'flex',
						alignItems: 'center',
						justifyContent: 'space-between',
						paddingTop: 24,
						borderTop: '1px solid #dde2ec',
						fontSize: 20,
						color: '#52596b',
					}}
				>
					<div style={{ display: 'flex', gap: 14 }}>
						<span style={{ padding: '6px 14px', borderRadius: 999, background: '#f2f4f8', border: '1px solid #dde2ec' }}>MCP · /mcp</span>
						<span style={{ padding: '6px 14px', borderRadius: 999, background: '#f2f4f8', border: '1px solid #dde2ec' }}>REST API · /api/v1</span>
						<span style={{ padding: '6px 14px', borderRadius: 999, background: '#f2f4f8', border: '1px solid #dde2ec' }}>CLI · delphi-science</span>
						<span style={{ padding: '6px 14px', borderRadius: 999, background: '#f2f4f8', border: '1px solid #dde2ec' }}>llms.txt</span>
					</div>
					<span style={{ fontWeight: 600, color: '#1d54a6' }}>delphi.science</span>
				</div>
			</div>
		),
		{ ...size },
	);
}
