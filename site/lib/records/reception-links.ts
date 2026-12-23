// Inline person/organization linking for Reception summaries using the record's linked responses
// and verified live Delphi.science author profiles (zero 404s, math-safe, ambiguity-guarded).
import { authorKey, authorPath, parseAuthorNames, type AuthorKind } from './authors.ts';

export type ReceptionProfile = { key: string; name: string; kind: AuthorKind };

export type ReceptionDiscussionItem = {
	url: string;
	author?: string;
	site?: string;
	record?: string;
};

export type ReceptionSegment =
	| { kind: 'text'; text: string }
	| { kind: 'link'; text: string; href: string; title: string; isProfile: boolean };

const SURNAME_PARTICLES = new Set([
	'al', 'ben', 'bin', 'da', 'de', 'del', 'della', 'den', 'der', 'di', 'dos', 'du',
	'el', 'la', 'le', 'mac', 'mc', 'san', 'st', 'st.', 'ter', 'van', 'von',
]);

// Generic organizational words that should never be linked on their own as bare surnames.
const GENERIC_GROUP_WORDS = new Set([
	'ai', 'blog', 'center', 'centre', 'collaboration', 'collective', 'communities', 'community',
	'department', 'fro', 'group', 'initiative', 'institute', 'lab', 'labs', 'magazine', 'math',
	'mathlib', 'news', 'project', 'research', 'science', 'team', 'university',
]);

function fold(s: string): string {
	return s.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
}

/** Splits a response author byline (comma-, semicolon-, or "and"-separated) into individual people/entities while preserving collective phrases. */
export function extractResponseAuthorNames(raw: string | undefined): string[] {
	const cleaned = (raw ?? '').trim();
	if (!cleaned) return [];
	const out: string[] = [];
	const push = (v: string) => {
		const s = v.replace(/\s+et\s+al\.?$/i, '').trim();
		if (s && !out.includes(s)) out.push(s);
	};
	const isCollective = /\b(?:communities|community|team|group|initiative|collaboration|collective|lab|labs)\b/i.test(cleaned);
	if (isCollective) {
		push(cleaned);
		return out;
	}
	for (const part of cleaned.split(/\s*[;,]\s*/)) {
		const trimmed = part.trim();
		if (!trimmed) continue;
		for (const sub of trimmed.split(/\s+(?:and|&)\s+/i)) {
			for (const name of parseAuthorNames(sub)) push(name);
		}
	}
	return out;
}

/** Collects all unique author names referenced across a record's discussion links. */
export function discussionAuthorNames(links: readonly ReceptionDiscussionItem[]): string[] {
	const seen = new Set<string>();
	for (const l of links) {
		for (const name of extractResponseAuthorNames(l.author)) seen.add(name);
	}
	return [...seen];
}

/** Extracts unambiguous full-name and surname aliases for matching inside Reception prose. */
function aliasesForName(name: string): string[] {
	const cleaned = name.trim();
	if (!cleaned || cleaned.length < 2) return [];
	const aliases = new Set<string>([cleaned]);
	const words = cleaned.split(/\s+/).filter(Boolean);
	if (words.length >= 2) {
		// Include surname with any leading nobiliary/compound particles (e.g. "van Rees", "van den Berg", "de Reyna").
		let start = words.length - 1;
		while (start > 1 && SURNAME_PARTICLES.has(fold(words[start - 1]))) {
			start--;
		}
		const surname = words.slice(start).join(' ');
		const surnameFold = fold(surname);
		const isCollective = /\b(?:communities|community|team|group|initiative|collaboration|collective|lab|labs)\b/i.test(cleaned);
		if (!isCollective && surname.length >= 2 && !GENERIC_GROUP_WORDS.has(surnameFold)) {
			aliases.add(surname);
			// Also include particle-stripped tail only if multi-word particle surname (e.g. "Arias de Reyna" -> "de Reyna" already covered).
			if (start >= 2 && words.length >= 3 && SURNAME_PARTICLES.has(fold(words[start]))) {
				const withPrev = words.slice(start - 1).join(' ');
				if (withPrev !== cleaned) aliases.add(withPrev);
			}
		}
	}
	return [...aliases];
}

type MentionTarget = { href: string; title: string; isProfile: boolean; canonicalId: string };

/** Builds an ambiguity-safe map from folded alias -> link target for a record's Reception prose. */
export function buildReceptionMentionMap(
	links: readonly ReceptionDiscussionItem[],
	receptionUrls: readonly string[],
	profiles: ReadonlyMap<string, ReceptionProfile>,
	anchors: ReadonlyMap<ReceptionDiscussionItem, string>,
): Map<string, MentionTarget> {
	const citedSet = new Set(receptionUrls);
	// Process cited reception links first so their targets win if a person has multiple responses without a profile.
	const ordered = [
		...links.filter((l) => citedSet.has(l.url)),
		...links.filter((l) => !citedSet.has(l.url)),
	];

	// Track all distinct canonical targets claiming each folded alias; ambiguous aliases are dropped.
	const aliasTargets = new Map<string, Map<string, MentionTarget>>();
	for (const link of ordered) {
		const anchor = anchors.get(link);
		const fallbackHref = anchor ? `#${anchor}` : link.url;
		if (!fallbackHref) continue;

		for (const name of extractResponseAuthorNames(link.author)) {
			const key = authorKey(name);
			const profile = key ? profiles.get(key) : undefined;
			const target: MentionTarget = profile
				? {
					href: authorPath(profile.key),
					title: `${profile.name} · Author profile on Delphi.science`,
					isProfile: true,
					canonicalId: `profile:${profile.key}`,
				}
				: {
					href: fallbackHref,
					title: `${name} · View linked response`,
					isProfile: false,
					canonicalId: `person:${key || fold(name)}`,
				};

			for (const alias of aliasesForName(name)) {
				const f = fold(alias);
				if (f.length < 2) continue;
				let bucket = aliasTargets.get(f);
				if (!bucket) {
					bucket = new Map();
					aliasTargets.set(f, bucket);
				}
				if (!bucket.has(target.canonicalId)) {
					bucket.set(target.canonicalId, target);
				}
			}
		}
	}

	const resolved = new Map<string, MentionTarget>();
	for (const [alias, bucket] of aliasTargets) {
		if (bucket.size === 1) {
			resolved.set(alias, [...bucket.values()][0]);
		}
	}
	return resolved;
}

// Split plain prose from inline/display TeX math ($...$, $$...$$) so we never link inside math.
const MATH_SPAN = /(\$\$[\s\S]+?\$\$|\$(?:\\.|[^$\\])+\$)/g;

function isWordChar(ch: string | undefined): boolean {
	return Boolean(ch && /[\p{L}\p{N}_]/u.test(ch));
}

function linkPlainSegment(
	text: string,
	entries: readonly [foldedAlias: string, target: MentionTarget][],
): ReceptionSegment[] {
	if (!text || !entries.length) return text ? [{ kind: 'text', text }] : [];
	// Build folded string with exact 1-to-1 character index mapping back to `text` (handles combining marks).
	const foldedChars: string[] = [];
	const origStart: number[] = [];
	const origEnd: number[] = [];
	let i = 0;
	while (i < text.length) {
		const cp = text.codePointAt(i)!;
		const len = cp > 0xffff ? 2 : 1;
		const ch = text.slice(i, i + len);
		const f = fold(ch);
		for (const fc of f) {
			foldedChars.push(fc);
			origStart.push(i);
			origEnd.push(i + len);
		}
		i += len;
	}
	const foldedText = foldedChars.join('');
	if (!foldedText) return [{ kind: 'text', text }];

	const out: ReceptionSegment[] = [];
	let cursorOrig = 0;
	let pos = 0;
	while (pos < foldedText.length) {
		let matched: { endFold: number; target: MentionTarget } | null = null;
		// Only begin a match at a word boundary.
		if (pos === 0 || !isWordChar(foldedChars[pos - 1])) {
			for (const [alias, target] of entries) {
				if (!foldedText.startsWith(alias, pos)) continue;
				const endFold = pos + alias.length;
				const nextChar = foldedChars[endFold];
				// Require right word boundary (apostrophe in "Alderliefste's" is not a word char, so it matches cleanly).
				if (!isWordChar(nextChar)) {
					matched = { endFold, target };
					break;
				}
			}
		}
		if (matched) {
			const startOrig = origStart[pos];
			const endOrig = origEnd[matched.endFold - 1];
			if (startOrig > cursorOrig) out.push({ kind: 'text', text: text.slice(cursorOrig, startOrig) });
			out.push({
				kind: 'link',
				text: text.slice(startOrig, endOrig),
				href: matched.target.href,
				title: matched.target.title,
				isProfile: matched.target.isProfile,
			});
			cursorOrig = endOrig;
			pos = matched.endFold;
		} else {
			pos++;
		}
	}
	if (cursorOrig < text.length) out.push({ kind: 'text', text: text.slice(cursorOrig) });
	return out;
}

/** Splits Reception text into plain/math text segments and verified inline person/community links. */
export function linkReceptionPeople(
	text: string,
	mentions: ReadonlyMap<string, MentionTarget>,
): ReceptionSegment[] {
	if (!text || !mentions.size) return text ? [{ kind: 'text', text }] : [];
	// Longest alias first so "Lean and Mathlib communities" beats any sub-phrase, and full names beat surnames.
	const entries = [...mentions.entries()].sort((a, b) => b[0].length - a[0].length);
	const segments: ReceptionSegment[] = [];
	let last = 0;
	for (const m of text.matchAll(MATH_SPAN)) {
		const idx = m.index ?? 0;
		if (idx > last) segments.push(...linkPlainSegment(text.slice(last, idx), entries));
		segments.push({ kind: 'text', text: m[0] });
		last = idx + m[0].length;
	}
	if (last < text.length) segments.push(...linkPlainSegment(text.slice(last), entries));
	return segments;
}
