import { ImageResponse } from 'next/og';
import { ogOptions } from '#lib/og-options.ts';
import { OG_COLORS, OG_CONTENT_TYPE, OG_SIZE, OgCard, OgPill, OgTempleIcon } from '#lib/og.tsx';
import { authorKey } from '#lib/records/authors.ts';
import { publicAuthorProfile } from '#lib/records/public.ts';
import { decodeSegment, NAME, source, truncate } from '#lib/view.ts';
import { aiWorksLabel } from '../scope-labels.ts';

export const dynamic = 'force-dynamic';
export const alt = `AI citation profile on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

const fmt = (n: number) => n.toLocaleString('en');

function MetricBox({ label, value }: { label: string; value: string }) {
	return (
		<div
			style={{
				display: 'flex',
				flexDirection: 'column',
				flex: 1,
				padding: '18px 22px',
				borderRadius: 12,
				background: OG_COLORS.surface,
				border: `1px solid ${OG_COLORS.rule}`,
				gap: 4,
			}}
		>
			<span style={{ fontSize: 18, color: OG_COLORS.muted, fontWeight: 500 }}>{label}</span>
			<span style={{ fontSize: 40, color: OG_COLORS.ink, fontWeight: 700, letterSpacing: '-0.02em' }}>{value}</span>
		</div>
	);
}

export default async function AuthorOpenGraphImage({ params }: { params: Promise<{ name: string }> }) {
	const key = authorKey(decodeSegment((await params).name));
	const profile = await publicAuthorProfile(key).catch(() => null);

	const name = profile?.name ?? key;
	const kicker = !profile || profile.kind === 'person'
		? 'AI citation profile'
		: (profile.aiAuthor ? 'AI author' : 'Organization');

	const metrics = !profile
		? []
		: profile.citations > 0 || profile.kind === 'person'
			? [
				{ label: 'AI citations', value: fmt(profile.citations) },
				{ label: 'AI h-index', value: fmt(profile.hIndex) },
				{ label: 'AI i10-index', value: fmt(profile.i10Index) },
				{ label: 'Cited works', value: fmt(profile.workCount) },
			]
			: [
				{ label: aiWorksLabel(), value: fmt(profile.aiWorks) },
				{ label: 'AI citations', value: fmt(profile.citations) },
				{ label: 'References', value: fmt(profile.references) },
				{ label: 'Cited authors', value: fmt(profile.citedAuthorCount) },
			];

	const citingChips = profile
		? Object.entries(profile.citingSources)
			.sort((a, b) => b[1] - a[1])
			.slice(0, 4)
			.map(([s, count]) => `${source(s).name} · ${fmt(count)}`)
		: [];
	const chips = citingChips.length > 0
		? citingChips
		: (profile?.sources.slice(0, 4).map((s) => source(s).name) ?? []);

	return new ImageResponse(
		(
			<OgCard padding="52px 60px">
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<OgPill label={kicker} tone="accent" fontSize={20} />
					<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
						<OgTempleIcon size={36} detailed={false} />
						<span style={{ fontSize: 24, fontWeight: 700, color: OG_COLORS.ink }}>{NAME}</span>
					</div>
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 26 }}>
					<div style={{ fontSize: name.length > 34 ? 46 : 58, fontWeight: 700, lineHeight: 1.12, letterSpacing: '-0.025em', color: OG_COLORS.ink }}>
						{truncate(name, 72)}
					</div>
					{metrics.length > 0 ? (
						<div style={{ display: 'flex', gap: 16, width: '100%' }}>
							{metrics.map((m) => <MetricBox key={m.label} label={m.label} value={m.value} />)}
						</div>
					) : null}
				</div>

				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: 22, borderTop: `1px solid ${OG_COLORS.rule}`, gap: 16 }}>
					<div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
						{chips.map((label) => <OgPill key={label} label={label} fontSize={18} />)}
					</div>
					<span style={{ fontSize: 20, fontWeight: 600, color: OG_COLORS.accent, flexShrink: 0 }}>delphi.science/authors</span>
				</div>
			</OgCard>
		),
		{ ...size, ...(await ogOptions(profile ? 'records' : null, name, ...chips)) },
	);
}
