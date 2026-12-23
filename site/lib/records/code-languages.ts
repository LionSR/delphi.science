// Canonical programming languages, proof assistants, and scientific frameworks/tools
// (shared across search query parsing, sidebar, record badges, and /models analytics).
// Safe to import in 'use client' components: zero database or server-only dependencies.
import catalog from './code-languages.json' with { type: 'json' };

export type CodeLanguageKind = 'language' | 'proof-assistant';

export type CodeLanguageMeta = {
	readonly id: string;
	readonly label: string;
	readonly shortLabel?: string;
	readonly kind: CodeLanguageKind;
	readonly color: string;
	readonly linguist: readonly string[];
	readonly aliases: readonly string[];
};

export type CodeToolMeta = {
	readonly id: string;
	readonly label: string;
	readonly shortLabel?: string;
	readonly category: string;
	readonly color: string;
	readonly aliases: readonly string[];
};

export const CODE_LANGUAGES: readonly CodeLanguageMeta[] = catalog.languages as readonly CodeLanguageMeta[];
export const CODE_TOOLS: readonly CodeToolMeta[] = catalog.tools as readonly CodeToolMeta[];

export const CODE_LANGUAGE_IDS: readonly string[] = CODE_LANGUAGES.map((l) => l.id);
export const CODE_TOOL_IDS: readonly string[] = CODE_TOOLS.map((t) => t.id);

const LANG_BY_ID = new Map<string, CodeLanguageMeta>(CODE_LANGUAGES.map((l) => [l.id, l]));
const TOOL_BY_ID = new Map<string, CodeToolMeta>(CODE_TOOLS.map((t) => [t.id, t]));

const normKey = (raw: string) => raw.trim().toLowerCase().replace(/\s+/g, ' ');

const LANG_BY_ALIAS = new Map<string, CodeLanguageMeta>();
for (const lang of CODE_LANGUAGES) {
	for (const k of [lang.id, lang.label, ...(lang.shortLabel ? [lang.shortLabel] : []), ...lang.linguist, ...lang.aliases]) {
		LANG_BY_ALIAS.set(normKey(k), lang);
	}
}

const TOOL_BY_ALIAS = new Map<string, CodeToolMeta>();
for (const tool of CODE_TOOLS) {
	for (const k of [tool.id, tool.label, ...(tool.shortLabel ? [tool.shortLabel] : []), ...tool.aliases]) {
		TOOL_BY_ALIAS.set(normKey(k), tool);
	}
}

export function codeLanguageInfo(id: string): CodeLanguageMeta | undefined {
	return LANG_BY_ID.get(id.trim().toLowerCase());
}

export function codeToolInfo(id: string): CodeToolMeta | undefined {
	return TOOL_BY_ID.get(id.trim().toLowerCase());
}

export function resolveCodeLanguageQuery(
	raw: string,
): { kind: 'language'; meta: CodeLanguageMeta } | { kind: 'tool'; meta: CodeToolMeta } | null {
	const key = normKey(raw);
	const lang = LANG_BY_ALIAS.get(key);
	if (lang) return { kind: 'language', meta: lang };
	const tool = TOOL_BY_ALIAS.get(key);
	if (tool) return { kind: 'tool', meta: tool };
	return null;
}

export function resolveCodeToolQuery(raw: string): CodeToolMeta | null {
	return TOOL_BY_ALIAS.get(normKey(raw)) ?? null;
}
