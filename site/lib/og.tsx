// Shared visual primitives for next/og OpenGraph image routes (Satori flexbox subset).
import type { ReactNode } from 'react';
import { NAME } from '#lib/view.ts';

export const OG_SIZE = { width: 1200, height: 630 };
export const OG_CONTENT_TYPE = 'image/png';

export const OG_COLORS = {
	bg: '#fbfbfd',
	ink: '#141821',
	muted: '#52596b',
	subtle: '#70788b',
	rule: '#dde2ec',
	surface: '#f2f4f8',
	accent: '#1d54a6',
	accentBg: '#edf3fc',
	accentBorder: '#c7d6ef',
	warn: '#a6261b',
	warnBg: '#fdf0ef',
	warnBorder: '#f0c2be',
} as const;

const OG_FONT = 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

export type PillTone = 'accent' | 'warn' | 'muted';

export function OgTempleIcon({ size = 56, detailed = true }: { size?: number; detailed?: boolean }) {
	return (
		<svg width={size} height={size} viewBox="0 0 120 120" fill="none" stroke={OG_COLORS.ink} strokeWidth="7" strokeLinecap="round" strokeLinejoin="round">
			<path d="M10 44L60 14l50 30z" />
			<path d="M18 54h84" />
			<circle cx="28" cy="84" r="10" />
			<rect x="50" y="74" width="20" height="20" rx="3.5" />
			<rect x="82" y="74" width="20" height="20" rx="3.5" />
			{detailed ? (
				<>
					<path d="M60 74v-6" />
					<path d="M92 74v-6" />
					<circle cx="24.4" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
					<circle cx="31.6" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
					<circle cx="56.4" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
					<circle cx="63.6" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
					<circle cx="88.4" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
					<circle cx="95.6" cy="84" r="2.2" fill={OG_COLORS.ink} stroke="none" />
				</>
			) : null}
			<path d="M14 110h92" />
		</svg>
	);
}

/** The site's mark and name, at the top right of a page's card. */
export function OgBrand() {
	return (
		<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
			<OgTempleIcon size={36} detailed={false} />
			<span style={{ fontSize: 24, fontWeight: 700, color: OG_COLORS.ink }}>{NAME}</span>
		</div>
	);
}

export function OgPill({ label, tone = 'muted', fontSize = 19 }: { label: string; tone?: PillTone; fontSize?: number }) {
	const background = tone === 'warn' ? OG_COLORS.warnBg : tone === 'accent' ? OG_COLORS.accentBg : OG_COLORS.surface;
	const borderColor = tone === 'warn' ? OG_COLORS.warnBorder : tone === 'accent' ? OG_COLORS.accentBorder : OG_COLORS.rule;
	const color = tone === 'warn' ? OG_COLORS.warn : tone === 'accent' ? OG_COLORS.accent : OG_COLORS.muted;
	return (
		<span
			style={{
				padding: '6px 15px',
				borderRadius: 999,
				fontSize,
				fontWeight: 600,
				background,
				border: `1px solid ${borderColor}`,
				color,
			}}
		>
			{label}
		</span>
	);
}

export function OgCard({ children, padding = '52px 62px' }: { children: ReactNode; padding?: string }) {
	return (
		<div
			style={{
				width: '100%',
				height: '100%',
				display: 'flex',
				flexDirection: 'column',
				justifyContent: 'space-between',
				padding,
				background: OG_COLORS.bg,
				color: OG_COLORS.ink,
				fontFamily: OG_FONT,
				borderTop: `10px solid ${OG_COLORS.accent}`,
			}}
		>
			{children}
		</div>
	);
}
