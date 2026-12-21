import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { FORUM, PRIVATE, RECORDS } from './api/cache.ts';

// ImageResponse replaces the default font when passed a fallback. Keep its
// normal Geist face first so only unsupported symbols come from DejaVu.
async function mathFonts() {
	const [geist, fallback] = await Promise.all([
		readFile(join(process.cwd(), 'node_modules/next/dist/compiled/@vercel/og/Geist-Regular.ttf')),
		readFile(join(process.cwd(), 'node_modules/@fontsource/dejavu-sans/files/dejavu-sans-latin-400-normal.woff')),
	]);
	return [
		{ name: 'geist', data: geist, weight: 400 as const, style: 'normal' as const },
		{ name: 'DejaVu Sans', data: fallback, weight: 400 as const, style: 'normal' as const },
	];
}

let fonts: ReturnType<typeof mathFonts> | undefined;
// Extended Latin, Greek, mathematical symbols, superscripts and ligatures.
const additionalGlyphs = /[\u0100-\u02ff\u0370-\u03ff\u1d00-\u1d7f\u2070-\u27ff\u2900-\u2aff\ufb00-\ufb06\u{1d400}-\u{1d7ff}]/u;

/** Reuse public images at the CDN. Never store a fallback from a missing record or failed lookup. */
export async function ogOptions(source: 'records' | 'forum' | null, ...text: string[]) {
	return {
		headers: source === 'forum' ? FORUM : source === 'records' ? RECORDS : PRIVATE,
		fonts: text.some((part) => additionalGlyphs.test(part)) ? await (fonts ??= mathFonts()) : undefined,
	};
}
