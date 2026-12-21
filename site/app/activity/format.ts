export const n = (value: number) => value.toLocaleString('en');
export const count = (value: number, word: string) => `${n(value)} ${word}${value === 1 ? '' : 's'}`;
export const percent = (fraction: number) => fraction.toLocaleString('en', { style: 'percent', maximumFractionDigits: 1 });

export function publishedHref(source: string, period: string) {
	const query = (source ? `source:${source} ` : '') + `published:${period}`;
	return `/?q=${encodeURIComponent(query)}&sort=newest`;
}
