import { ImageResponse } from 'next/og';
import { db } from '#lib/db.ts';
import { get } from '#lib/records/query.ts';
import { date, joinId, NAME, source, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research record on ${NAME}`;
export const size = { width: 1200, height: 630 };
export const contentType = 'image/png';

export default async function RecordOpenGraphImage({
	params,
}: {
	params: Promise<{ prefix: string; suffix: string }>;
}) {
	const id = joinId(await params);
	const record = await get(await db(), id).catch(() => null);

	const title = record ? truncate(String(record.title ?? id), 145) : id;
	const srcName = record ? source(record.source).name : NAME;
	const authors = record && Array.isArray(record.authors)
		? truncate(record.authors.slice(0, 6).map(String).join(', ') + (record.authors.length > 6 ? ` +${record.authors.length - 6} more` : ''), 110)
		: '';
	const published = record?.published ? date(record.published) : '';
	const subject = record?.subject ? String(record.subject) : '';

	const badges: { label: string; tone: 'accent' | 'warn' | 'muted' }[] = [];
	if (record?.origin === 'ai-generated') badges.push({ label: 'AI-generated', tone: 'muted' });
	if (record?.verified) badges.push({ label: 'Machine-checked', tone: 'accent' });
	else if (record?.formalized) badges.push({ label: 'Lean formalized', tone: 'accent' });
	if (record?.withdrawn) badges.push({ label: 'Withdrawn', tone: 'warn' });
	if (record?.disputed) badges.push({ label: 'Disputed', tone: 'warn' });
	const citations = Number(record?.citations ?? 0);
	if (citations > 0) badges.push({ label: `${citations.toLocaleString('en')} ${citations === 1 ? 'citation' : 'citations'}`, tone: 'accent' });
	const discussed = Number(record?.discussed ?? 0);
	if (discussed > 0) badges.push({ label: `${discussed} ${discussed === 1 ? 'response' : 'responses'}`, tone: 'muted' });

	const titleSize = title.length > 105 ? 38 : title.length > 68 ? 44 : 52;

	return new ImageResponse(
		(
			<div
				style={{
					width: '100%',
					height: '100%',
					display: 'flex',
					flexDirection: 'column',
					justifyContent: 'space-between',
					padding: '50px 60px',
					background: '#fbfbfd',
					color: '#141821',
					fontFamily: 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
					borderTop: '10px solid #1d54a6',
				}}
			>
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
						<div
							style={{
								display: 'flex',
								padding: '7px 16px',
								borderRadius: 999,
								background: '#edf3fc',
								border: '1px solid #c7d6ef',
								color: '#1d54a6',
								fontSize: 20,
								fontWeight: 600,
							}}
						>
							{srcName}
						</div>
						{subject ? (
							<div
								style={{
									display: 'flex',
									padding: '7px 14px',
									borderRadius: 8,
									background: '#f2f4f8',
									border: '1px solid #dde2ec',
									color: '#52596b',
									fontSize: 19,
									fontWeight: 500,
								}}
							>
								{subject}
							</div>
						) : null}
					</div>
					<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
						<svg width="36" height="36" viewBox="0 0 120 120" fill="none" stroke="#141821" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round">
							<path d="M10 44L60 14l50 30z" />
							<path d="M18 54h84" />
							<circle cx="28" cy="84" r="10" />
							<rect x="50" y="74" width="20" height="20" rx="3.5" />
							<rect x="82" y="74" width="20" height="20" rx="3.5" />
							<path d="M14 110h92" />
						</svg>
						<span style={{ fontSize: 24, fontWeight: 700, color: '#141821' }}>{NAME}</span>
					</div>
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
					<div style={{ fontSize: titleSize, fontWeight: 700, lineHeight: 1.18, letterSpacing: '-0.02em', color: '#141821' }}>
						{title}
					</div>
					{authors ? (
						<div style={{ fontSize: 24, lineHeight: 1.35, color: '#52596b' }}>
							{authors}
						</div>
					) : null}
				</div>

				<div
					style={{
						display: 'flex',
						alignItems: 'center',
						justifyContent: 'space-between',
						paddingTop: 22,
						borderTop: '1px solid #dde2ec',
						gap: 16,
					}}
				>
					<div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
						{badges.slice(0, 5).map((b) => (
							<span
								key={b.label}
								style={{
									padding: '6px 14px',
									borderRadius: 999,
									fontSize: 18,
									fontWeight: 600,
									background: b.tone === 'warn' ? '#fdf0ef' : b.tone === 'accent' ? '#edf3fc' : '#f2f4f8',
									border: `1px solid ${b.tone === 'warn' ? '#f0c2be' : b.tone === 'accent' ? '#c7d6ef' : '#dde2ec'}`,
									color: b.tone === 'warn' ? '#a6261b' : b.tone === 'accent' ? '#1d54a6' : '#52596b',
								}}
							>
								{b.label}
							</span>
						))}
					</div>
					<div style={{ display: 'flex', alignItems: 'center', gap: 14, fontSize: 19, color: '#70788b', flexShrink: 0 }}>
						{published ? <span>{published}</span> : null}
						<span style={{ color: '#52596b', fontWeight: 500 }}>{truncate(id, 38)}</span>
					</div>
				</div>
			</div>
		),
		{ ...size },
	);
}
