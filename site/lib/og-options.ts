import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { FORUM, PREVIEW, PRIVATE } from './api/cache.ts';

// Every path is written out, so that the build finds the file and deploys it with the function.
const files = () => [
	['STIX', 600, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-latin-600-normal.woff'))],
	['STIX', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-latin-400-normal.woff'))],
	['STIX Extended', 600, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-latin-ext-600-normal.woff'))],
	['STIX Extended', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-latin-ext-400-normal.woff'))],
	['STIX Greek', 600, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-greek-600-normal.woff'))],
	['STIX Greek', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/stix-two-text/files/stix-two-text-greek-400-normal.woff'))],
	['Inter', 600, readFile(join(process.cwd(), 'node_modules/@fontsource/inter/files/inter-latin-600-normal.woff'))],
	['Inter', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/inter/files/inter-latin-400-normal.woff'))],
	['Inter Extended', 600, readFile(join(process.cwd(), 'node_modules/@fontsource/inter/files/inter-latin-ext-600-normal.woff'))],
	['Inter Extended', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/inter/files/inter-latin-ext-400-normal.woff'))],
	['Inter Greek', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/inter/files/inter-greek-400-normal.woff'))],
	// Mathematical symbols, superscripts and ligatures that neither typeface has.
	['DejaVu Sans', 400, readFile(join(process.cwd(), 'node_modules/@fontsource/dejavu-sans/files/dejavu-sans-latin-400-normal.woff'))],
] as const;

const load = () => Promise.all(files().map(async ([name, weight, data]) => ({ name, weight, style: 'normal' as const, data: await data })));
let fonts: ReturnType<typeof load> | undefined;
export const ogFonts = () => (fonts ??= load());
/** The families as CSS names them. Each alphabet of a typeface is a font of its own. */
export const SERIF = 'STIX, STIX Extended, STIX Greek, DejaVu Sans';
export const SANS = 'Inter, Inter Extended, Inter Greek, DejaVu Sans';

/** Reuse public images at the CDN. Never store a fallback from a missing record or failed lookup. */
export async function ogOptions(source: 'records' | 'forum' | null) {
	return { headers: source === 'forum' ? FORUM : source === 'records' ? PREVIEW : PRIVATE, fonts: await ogFonts() };
}
