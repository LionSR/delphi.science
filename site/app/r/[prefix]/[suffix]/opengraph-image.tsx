import { ImageResponse } from 'next/og';
import { db } from '#lib/db.ts';
import { recordPreview } from '#lib/og-data.ts';
import { ogOptions } from '#lib/og-options.ts';
import { OG_COLORS, OG_CONTENT_TYPE, OG_SIZE, OgCard, OgPill, OgTempleIcon, type PillTone } from '#lib/og.tsx';
import { date, joinId, NAME, source, truncate } from '#lib/view.ts';

export const dynamic = 'force-dynamic';
export const alt = `Research work on ${NAME}`;
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;

export default async function RecordOpenGraphImage({
	params,
}: {
	params: Promise<{ prefix: string; suffix: string }>;
}) {
	const id = joinId(await params);
	const record = await recordPreview(await db(), id).catch(() => null);

	const title = record ? truncate(String(record.title ?? id), 145) : id;
	const srcName = record ? source(record.source).name : NAME;
	const authors = record?.authors ? truncate(record.authors.join(', ') + (record.remaining ? ` +${record.remaining} more` : ''), 110) : '';
	const published = record?.published ? date(record.published) : '';
	const subject = record?.subject ? String(record.subject) : '';

	const badges: { label: string; tone: PillTone }[] = [];
	if (record?.origin === 'ai-generated') badges.push({ label: 'AI-generated', tone: 'muted' });
	const formalUrls = Array.isArray(record?.formalizations) ? record.formalizations.filter((u): u is string => typeof u === 'string') : [];
	const hasProve2Me = formalUrls.some((u) => /prove2\.me\//i.test(u));
	const hasPalomar = formalUrls.some((u) => /palomar-registry\.org\//i.test(u));
	if (record?.verified) {
		badges.push({
			label: hasProve2Me ? 'Verified on Prove2Me' : hasPalomar ? 'Verified on Palomar' : 'Machine-checked',
			tone: 'accent',
		});
	} else if (record?.formalized) {
		badges.push({ label: 'Lean-formalized', tone: 'accent' });
	}
	if (record?.withdrawn) badges.push({ label: 'Withdrawn', tone: 'warn' });
	if (record?.disputed) badges.push({ label: 'Debated', tone: 'warn' });
	const citations = Number(record?.citations ?? 0);
	if (citations > 0) badges.push({ label: `${citations.toLocaleString('en')} ${citations === 1 ? 'citation' : 'citations'}`, tone: 'accent' });
	const discussed = Number(record?.discussed ?? 0);
	if (discussed > 0) badges.push({ label: `${discussed} ${discussed === 1 ? 'response' : 'responses'}`, tone: 'muted' });

	const titleSize = title.length > 105 ? 38 : title.length > 68 ? 44 : 52;

	return new ImageResponse(
		(
			<OgCard padding="50px 60px">
				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
					<div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
						<OgPill label={srcName} tone="accent" fontSize={20} />
						{subject ? (
							<span style={{ padding: '7px 14px', borderRadius: 8, background: OG_COLORS.surface, border: `1px solid ${OG_COLORS.rule}`, color: OG_COLORS.muted, fontSize: 19, fontWeight: 500 }}>
								{subject}
							</span>
						) : null}
					</div>
					<div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
						<OgTempleIcon size={36} detailed={false} />
						<span style={{ fontSize: 24, fontWeight: 700, color: OG_COLORS.ink }}>{NAME}</span>
					</div>
				</div>

				<div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
					<div style={{ fontSize: titleSize, fontWeight: 700, lineHeight: 1.18, letterSpacing: '-0.02em', color: OG_COLORS.ink }}>
						{title}
					</div>
					{authors ? (
						<div style={{ fontSize: 24, lineHeight: 1.35, color: OG_COLORS.muted }}>{authors}</div>
					) : null}
				</div>

				<div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', paddingTop: 22, borderTop: `1px solid ${OG_COLORS.rule}`, gap: 16 }}>
					<div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
						{badges.slice(0, 5).map((b) => <OgPill key={b.label} label={b.label} tone={b.tone} fontSize={18} />)}
					</div>
					<div style={{ display: 'flex', alignItems: 'center', gap: 14, fontSize: 19, color: OG_COLORS.subtle, flexShrink: 0 }}>
						{published ? <span>{published}</span> : null}
						<span style={{ color: OG_COLORS.muted, fontWeight: 500 }}>{truncate(id, 38)}</span>
					</div>
				</div>
			</OgCard>
		),
		{ ...size, ...(await ogOptions(record ? 'records' : null, title, authors, subject, id)) },
	);
}
