import { ImageResponse } from 'next/og';
import { OG_COLORS, OG_CONTENT_TYPE, OG_SIZE, OgCard, OgPill, OgTempleIcon } from '#lib/og.tsx';
import { NAME } from '#lib/view.ts';

export const alt = `${NAME} — AI & human–AI paper discovery`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default function OpenGraphImage() {
	return new ImageResponse(
		(
			<OgCard padding="56px 64px">
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
						<OgTempleIcon size={56} detailed />
						<span style={{ fontSize: 34, fontWeight: 700, letterSpacing: '-0.02em' }}>{NAME}</span>
					</div>
					<OgPill label="Open Research Index" tone="accent" fontSize={20} />
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 22, maxWidth: 1020 }}>
					<div style={{ fontSize: 56, fontWeight: 700, lineHeight: 1.14, letterSpacing: '-0.025em', color: OG_COLORS.ink }}>
						AI &amp; human–AI research papers, formal proofs, and technical responses.
					</div>
					<div style={{ fontSize: 26, lineHeight: 1.45, color: OG_COLORS.muted }}>
						Search preprints, Lean formalizations, open math &amp; physics problems, reproduction reports, and post-publication critiques — built for researchers and AI agents.
					</div>
				</div>

				<div
					style={{
						display: 'flex',
						alignItems: 'center',
						justifyContent: 'space-between',
						paddingTop: 24,
						borderTop: `1px solid ${OG_COLORS.rule}`,
						fontSize: 20,
						color: OG_COLORS.muted,
					}}
				>
					<div style={{ display: 'flex', gap: 14 }}>
						<OgPill label="MCP · /mcp" fontSize={19} />
						<OgPill label="REST API · /api/v1" fontSize={19} />
						<OgPill label="CLI · delphi-science" fontSize={19} />
						<OgPill label="llms.txt" fontSize={19} />
					</div>
					<span style={{ fontWeight: 600, color: OG_COLORS.accent }}>delphi.science</span>
				</div>
			</OgCard>
		),
		{ ...size },
	);
}
