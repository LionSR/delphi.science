import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { modelInfo, providerInfo } from '#lib/records/ai-models-catalog.ts';
import { yearEnding } from '../activity/months.ts';

export type AdoptionData = Pick<ModelAnalytics, 'monthly' | 'versionMonths'> & {
	versions: Pick<ModelAnalytics['topModels'][number], 'id' | 'months'>[];
	tools: Pick<ModelAnalytics['topHarnesses'][number], 'id' | 'months'>[];
};
export type Layer = 'versions' | 'providers' | 'tools';
type Series = { id: string; name: string; months: Record<string, number> };
export const familyOf = (id: string) => modelInfo(id)?.family || id;

/** A record may name several releases, so never sum the curves to compute a share. */
export function adoptionSeries({ monthly, versionMonths, versions, tools }: AdoptionData, layer: Layer, family: string) {
	const totals: Record<string, number> =
		layer === 'versions' ? (versionMonths[family] ?? {}) : Object.fromEntries(monthly.map((m) => [m.ym, m.total]));
	let lines: Series[];
	if (layer === 'providers') {
		const ids = new Set(monthly.flatMap((m) => Object.keys(m.byProvider)));
		ids.delete('other');
		lines = [...ids].map((id) => ({
			id,
			name: providerInfo(id).name,
			months: Object.fromEntries(monthly.map((m) => [m.ym, m.byProvider[id] ?? 0])),
		}));
	} else {
		const rows = layer === 'tools' ? tools : versions.filter((v) => !family || familyOf(v.id) === family);
		lines = rows
			.filter((v) => Object.keys(v.months).length)
			.map((v) => ({ id: v.id, name: modelInfo(v.id)?.label ?? v.id, months: v.months }));
	}
	return { totals, lines };
}

export function adoptionWindow({ totals, lines }: ReturnType<typeof adoptionSeries>, end: string, include: string, compare: boolean) {
	const dates = Object.keys(totals).sort();
	const last = dates.includes(end) ? end : dates.at(-1);
	const months = last ? yearEnding(last).filter((m) => m >= dates[0]) : [];
	const ranked = lines
		.map((line) => ({ ...line, volume: months.reduce((s, m) => s + (line.months[m] ?? 0), 0) }))
		.filter((line) => line.volume > 0)
		.sort((a, b) => b.volume - a.volume || a.id.localeCompare(b.id));
	const selected = ranked.find((line) => line.id === include);
	const series = selected && !compare ? [selected] : ranked.slice(0, 5);
	if (selected && !series.includes(selected)) series[4] = selected;
	return { dates, last, months, ranked, series };
}

/** When the requested release is older, start on the last year in which it was named. */
export function trendEnd(data: AdoptionData, id: string) {
	const recent = data.monthly.at(-1)?.ym;
	const line = data.versions.find((s) => s.id === id) ?? data.tools.find((s) => s.id === id);
	const last = line && Object.keys(line.months).sort().at(-1);
	return recent && last && last < yearEnding(recent)[0] ? last : '';
}
