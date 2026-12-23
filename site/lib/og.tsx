// The pictures shown with a shared link (next/og, which draws a flexbox subset of CSS). docs/design-system.md describes them.
// Two shapes: a page of the site is its place, or the temple with the page's icon inside, on navy; a work, person or topic is a sheet of paper on navy.
import type { ReactNode } from 'react';
import { type IconName, iconPath } from '#app/glyph.tsx';
import { MARK, SCENE, TEMPLE } from '#lib/mark.ts';
import { INKS, PLACE_SIZE, PLACES, type PlacePath } from '#lib/scenes.ts';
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
	faint: '#e4e9f3',
	accent: '#1d54a6',
	warn: '#a6261b',
} as const;

/** The families lib/og-options.ts loads. Each alphabet of a typeface is a font of its own. */
const SERIF = 'STIX, STIX Extended, STIX Greek, DejaVu Sans';
const SANS = 'Inter, Inter Extended, Inter Greek, DejaVu Sans';
const MARGIN = 56;

/** The site's mark (lib/mark.ts). */
export const OgMark = ({ size = 56, color = OG_COLORS.ink }: { size?: number; color?: string }) => (
	<svg width={size} height={size} viewBox="0 0 32 32"><path d={MARK} fill={color} /></svg>
);

/** The mark with `icon` in place of its middle column. */
const Temple = ({ icon, size }: { icon: IconName; size: number }) => (
	<svg width={size} height={size} viewBox="0 0 32 32">
		<path d={TEMPLE} fill={OG_COLORS.line} />
		<g transform="translate(10.4 14) scale(0.7)" fill="none" stroke={OG_COLORS.onGround} strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round"><path d={iconPath(icon)} /></g>
	</svg>
);

/** The home-page picture: a person and an agent talking about a paper. */
const Scene = ({ width }: { width: number }) => (
	<svg width={width} height={width / 2} viewBox="0 0 72 36">
		<path d={SCENE.temple} fill={OG_COLORS.line} />
		<path d={SCENE.inside} fill={OG_COLORS.onGround} />
	</svg>
);

/** The scene of a page. */
const PlacePicture = ({ page, width }: { page: PlacePath; width: number }) => (
	<img src={`data:image/svg+xml;base64,${Buffer.from(PLACES[page].svg(INKS.navy)).toString('base64')}`} width={width} height={(width * PLACE_SIZE.height) / PLACE_SIZE.width} alt="" />
);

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

/** A page of the site. The home page has its own picture, and a page with a place has that. */
export function OgPage({ title, line, icon, place, kicker }: { title: string; line: string; icon?: IconName; place?: PlacePath; kicker?: string }) {
	const size = title.length > 44 ? 58 : title.length > 24 ? 68 : title.length > 14 || place ? 80 : 100;
	return (
		<Ground kicker={kicker}>
			<div style={{ display: 'flex', flex: 1, alignItems: 'center', justifyContent: 'space-between', gap: 48, padding: `0 ${MARGIN}px 56px` }}>
				<div style={{ display: 'flex', flexDirection: 'column', gap: 24, flex: 1 }}>
					<div style={{ fontFamily: SERIF, fontSize: size, fontWeight: 600, lineHeight: 1.1, textWrap: 'balance' }}>{title}</div>
					<div style={{ fontSize: 31, lineHeight: 1.4, color: OG_COLORS.onGroundMuted }}>{line}</div>
				</div>
				{place ? <PlacePicture page={place} width={540} /> : icon ? <Temple icon={icon} size={400} /> : <Scene width={460} />}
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

/** Keeps a relation with both its sides, so that a line of a title does not end in "≤". */
const bind = (title: string) => title.replace(/ ([≤≥=<>≈≃≅∼∈×→]) /g, '\u00a0$1\u00a0');

/** A work, person or topic, as the first page of a paper: title, byline, facts, then `text`, which fades out at the lower edge.
 * Where little is written, the temple stands in the empty corner. */
export function OgSheet({ kicker, title, byline, facts = [], bars, text, corner = false, children }: {
	kicker: string; title: string; byline?: string; facts?: OgFact[]; bars?: number[]; text?: string; children?: ReactNode;
	/** The children leave the lower right corner empty. */
	corner?: boolean;
}) {
	const size = title.length > 110 ? 46 : title.length > 70 ? 54 : title.length > 36 ? 62 : 76;
	const lines = (chars: number, perLine: number) => Math.ceil(chars / perLine);
	const room = children ? (corner ? 230 : 0) : 480 - lines(title.length, 1900 / size) * size * 1.14 - (byline ? 53 : 0) - (facts.length ? 95 : 0) - (text ? 24 + lines(text.length, 74) * 42 : 0);
	return (
		<Ground kicker={kicker}>
			<div style={{ display: 'flex', flexDirection: 'column', flex: 1, margin: `0 ${MARGIN}px`, padding: '44px 52px 0', position: 'relative', background: OG_COLORS.paper, color: OG_COLORS.ink, borderRadius: '6px 6px 0 0', overflow: 'hidden' }}>
				<div style={{ fontFamily: SERIF, fontSize: size, fontWeight: 600, lineHeight: 1.14, textWrap: 'balance', flexShrink: 0 }}>{bind(title)}</div>
				{byline ? <div style={{ marginTop: 16, fontSize: 27, lineHeight: 1.35, color: OG_COLORS.muted, flexShrink: 0 }}>{byline}</div> : null}
				{facts.length > 0 ? (
					<div style={{ display: 'flex', alignItems: 'center', gap: 34, marginTop: 26, padding: '17px 0', borderTop: `1px solid ${OG_COLORS.rule}`, borderBottom: `1px solid ${OG_COLORS.rule}`, flexShrink: 0 }}>
						{facts.map((f) => <Fact key={f.label} {...f} />)}
						{bars ? <div style={{ display: 'flex', marginLeft: 'auto' }}><OgBars values={bars} width={156} height={34} /></div> : null}
					</div>
				) : null}
				{children}
				{text ? <div style={{ marginTop: 24, fontFamily: SERIF, fontSize: 29, lineHeight: 1.45, color: OG_COLORS.muted }}>{text}</div> : null}
				{room > 150 ? (
					<div style={{ position: 'absolute', right: 52, bottom: -12, display: 'flex' }}><OgMark size={Math.min(room - 10, 260)} color={OG_COLORS.faint} /></div>
				) : text && room < 0 ? (
					<div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 120, backgroundImage: `linear-gradient(to bottom, ${OG_COLORS.paper}00, ${OG_COLORS.paper})` }} />
				) : null}
			</div>
		</Ground>
	);
}
