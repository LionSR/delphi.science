// The pictures shown with a shared link (next/og, which draws a flexbox subset of CSS). docs/design-system.md describes them.
// Two shapes: a page of the site is a temple on navy with the page's mark inside; a work, person or topic is a sheet of paper on navy.
import type { ReactNode } from 'react';
import { type IconName, iconPath } from '#app/glyph.tsx';
import { NAME } from '#lib/view.ts';

export const OG_SIZE = { width: 1200, height: 630 };
export const OG_CONTENT_TYPE = 'image/png';

/** Paper colours are the site's own (app/globals.css); the navy ground is its accent, darkened. */
export const OG_COLORS = {
	ground: '#0f2348',
	line: '#8fb5ef',
	onGround: '#ffffff',
	onGroundMuted: '#b8cbea',
	paper: '#fbfbfd',
	ink: '#141821',
	muted: '#52596b',
	subtle: '#636b7e',
	rule: '#dde2ec',
	accent: '#1d54a6',
	warn: '#a6261b',
} as const;

/** The families lib/og-options.ts loads. Each alphabet of a typeface is a font of its own. */
const SERIF = 'STIX, STIX Extended, STIX Greek, DejaVu Sans';
const SANS = 'Inter, Inter Extended, Inter Greek, DejaVu Sans';
const MARGIN = 56;

/** The site's mark (app/logo.tsx). */
export function OgMark({ size = 56, color = OG_COLORS.ink as string, stroke = 7 }: { size?: number; color?: string; stroke?: number }) {
	return (
		<svg width={size} height={size} viewBox="0 0 120 120" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round">
			<path d="M10 44L60 14l50 30zM18 54h84M60 74v-6M92 74v-6M14 110h92" />
			<circle cx="28" cy="84" r="10" />
			<rect x="50" y="74" width="20" height="20" rx="3.5" />
			<rect x="82" y="74" width="20" height="20" rx="3.5" />
			{[24.4, 31.6, 56.4, 63.6, 88.4, 95.6].map((x) => <circle key={x} cx={x} cy="84" r="2.2" fill={color} stroke="none" />)}
		</svg>
	);
}

/** The temple of the mark with its columns, and `icon` standing between them. */
function Temple({ icon, size }: { icon: IconName; size: number }) {
	const columns = [22, 32, 88, 98];
	return (
		<svg width={size} height={size} viewBox="0 0 120 120" fill="none" stroke={OG_COLORS.line} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
			<path d="M8 38L60 8l52 30zM14 44h92M10 104h100M4 111h112" />
			<path d={columns.map((x) => `M${x - 3} 44v60M${x + 3} 44v60`).join('')} />
			<g transform="translate(40 55) scale(2.5)" stroke={OG_COLORS.onGround} strokeWidth="1.1"><path d={iconPath(icon)} /></g>
		</svg>
	);
}

/** Navy ground with the site's name at the top left and `kicker` at the top right. */
function Ground({ kicker, children }: { kicker?: string; children: ReactNode }) {
	return (
		<div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: OG_COLORS.ground, color: OG_COLORS.onGround, fontFamily: SANS }}>
			<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', height: 104, padding: `0 ${MARGIN}px`, flexShrink: 0 }}>
				<div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
					<OgMark size={42} color={OG_COLORS.onGround} />
					<span style={{ fontSize: 28, fontWeight: 600 }}>{NAME}</span>
				</div>
				{kicker ? <span style={{ fontSize: 24, color: OG_COLORS.onGroundMuted }}>{kicker}</span> : null}
			</div>
			{children}
		</div>
	);
}

/** A page of the site. The home page shows the mark itself, people and agents under the roof. */
export function OgPage({ title, line, icon, kicker }: { title: string; line: string; icon?: IconName; kicker?: string }) {
	const size = title.length > 44 ? 58 : title.length > 24 ? 68 : title.length > 14 ? 80 : 100;
	return (
		<Ground kicker={kicker}>
			<div style={{ display: 'flex', flex: 1, alignItems: 'center', justifyContent: 'space-between', gap: 48, padding: `0 ${MARGIN}px 56px` }}>
				<div style={{ display: 'flex', flexDirection: 'column', gap: 24, flex: 1 }}>
					<div style={{ fontFamily: SERIF, fontSize: size, fontWeight: 600, lineHeight: 1.1, textWrap: 'balance' }}>{title}</div>
					<div style={{ fontSize: 31, lineHeight: 1.4, color: OG_COLORS.onGroundMuted }}>{line}</div>
				</div>
				{icon ? <Temple icon={icon} size={400} /> : <OgMark size={400} color={OG_COLORS.line} stroke={2.4} />}
			</div>
		</Ground>
	);
}

export type OgFact = { label: string; value?: string; icon?: IconName; tone?: 'accent' | 'warn' };

function Fact({ label, value, icon, tone }: OgFact) {
	const color = tone ? OG_COLORS[tone] : OG_COLORS.muted;
	return (
		<div style={{ display: 'flex', alignItems: 'center', gap: 9, color, fontSize: 26, flexShrink: 0 }}>
			{icon ? (
				<svg width="25" height="25" viewBox="0 0 16 16" fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={iconPath(icon)} /></svg>
			) : null}
			{value ? <span style={{ fontWeight: 600, color: tone ? color : OG_COLORS.ink }}>{value}</span> : null}
			<span style={{ fontWeight: tone ? 600 : 400 }}>{label}</span>
		</div>
	);
}

/** One bar a month, the last in the accent colour, as beside a citation count on the site. */
export function OgBars({ values, width, height }: { values: number[]; width: number; height: number }) {
	const max = Math.max(...values, 1);
	const step = width / values.length;
	return (
		<svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
			{values.map((v, i) => {
				const h = v ? Math.max(3, (height * v) / max) : 0;
				return <rect key={i} x={i * step} y={height - h} width={step * 0.72} height={h} fill={i === values.length - 1 ? OG_COLORS.accent : '#a9b6cc'} />;
			})}
		</svg>
	);
}

/** A work, person or topic, as the first page of a paper: title, byline, facts, then `text`, which runs off the lower edge. */
export function OgSheet({ kicker, title, byline, facts = [], bars, text, children }: {
	kicker: string; title: string; byline?: string; facts?: OgFact[]; bars?: number[]; text?: string; children?: ReactNode;
}) {
	const size = title.length > 110 ? 46 : title.length > 70 ? 54 : title.length > 36 ? 62 : 76;
	return (
		<Ground kicker={kicker}>
			<div style={{ display: 'flex', flexDirection: 'column', flex: 1, margin: `0 ${MARGIN}px`, padding: '44px 52px 0', background: OG_COLORS.paper, color: OG_COLORS.ink, borderRadius: '6px 6px 0 0', overflow: 'hidden' }}>
				<div style={{ fontFamily: SERIF, fontSize: size, fontWeight: 600, lineHeight: 1.14, textWrap: 'balance', flexShrink: 0 }}>{title}</div>
				{byline ? <div style={{ marginTop: 16, fontSize: 27, lineHeight: 1.35, color: OG_COLORS.muted, flexShrink: 0 }}>{byline}</div> : null}
				{facts.length > 0 ? (
					<div style={{ display: 'flex', alignItems: 'center', gap: 34, marginTop: 26, padding: '17px 0', borderTop: `1px solid ${OG_COLORS.rule}`, borderBottom: `1px solid ${OG_COLORS.rule}`, flexShrink: 0 }}>
						{facts.map((f) => <Fact key={f.label} {...f} />)}
						{bars ? <div style={{ display: 'flex', marginLeft: 'auto' }}><OgBars values={bars} width={156} height={34} /></div> : null}
					</div>
				) : null}
				{children}
				{text ? <div style={{ marginTop: 24, fontFamily: SERIF, fontSize: 29, lineHeight: 1.45, color: OG_COLORS.muted }}>{text}</div> : null}
			</div>
		</Ground>
	);
}
