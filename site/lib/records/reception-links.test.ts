import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import {
	buildReceptionMentionMap,
	discussionAuthorNames,
	linkReceptionPeople,
	type ReceptionDiscussionItem,
	type ReceptionProfile,
} from './reception-links.ts';

test('links profiled authors to /authors/<key> and non-profiled communities/authors to response anchors', () => {
	const leanLink: ReceptionDiscussionItem = {
		url: 'https://leanprover-community.github.io/blog/posts/riemann-hypothesis/',
		author: 'Lean and Mathlib communities',
	};
	const twinLink: ReceptionDiscussionItem = {
		url: 'https://hexagonmath.org/abs/2611.00828v1',
		author: 'twinheterodox',
	};
	const florisLink: ReceptionDiscussionItem = {
		url: 'https://hexagonmath.org/abs/2611.00789v1',
		author: 'Floris Alderliefste',
	};
	const links = [leanLink, twinLink, florisLink];
	const anchors = new Map<ReceptionDiscussionItem, string>([
		[leanLink, 'r-1'],
		[twinLink, 'r-2'],
		[florisLink, 'r-3'],
	]);
	const profiles = new Map<string, ReceptionProfile>([
		['twinheterodox', { key: 'twinheterodox', name: 'twinheterodox', kind: 'organization' }],
		['floris-alderliefste', { key: 'floris-alderliefste', name: 'Floris Alderliefste', kind: 'person' }],
	]);

	const text = "The Lean and Mathlib communities set up Comparator checks and issued a verification statement on 20–21 November. On 21 November, twinheterodox simplified three steps linking theta lifts to L-function zeros, and Alderliefste gave a short proof of Deligne's bound.";
	const mentions = buildReceptionMentionMap(links, links.map((l) => l.url), profiles, anchors);
	const segs = linkReceptionPeople(text, mentions);
	const linked = segs.filter((s) => s.kind === 'link');

	assert.deepEqual(
		linked.map((s) => ({ text: s.text, href: s.href, isProfile: s.isProfile })),
		[
			{ text: 'Lean and Mathlib communities', href: '#r-1', isProfile: false },
			{ text: 'twinheterodox', href: '/authors/twinheterodox', isProfile: true },
			{ text: 'Alderliefste', href: '/authors/floris-alderliefste', isProfile: true },
		],
	);
	assert.equal(segs.map((s) => s.text).join(''), text);
});

test('handles accents, possessives, multi-word surnames, math spans, and drops ambiguous surnames', () => {
	const l1: ReceptionDiscussionItem = { url: 'https://e.org/1', author: 'Maddalena Ferragatta, Francesco Russo, Balt C. van Rees' };
	const l2: ReceptionDiscussionItem = { url: 'https://e.org/2', author: 'Álvaro Lozano-Robledo' };
	const l3: ReceptionDiscussionItem = { url: 'https://e.org/3', author: 'Baiying Liu' };
	const l4: ReceptionDiscussionItem = { url: 'https://e.org/4', author: 'Yinchen Liu' };
	const links = [l1, l2, l3, l4];
	const anchors = new Map(links.map((l, i) => [l, `r-${i + 1}`]));
	const profiles = new Map<string, ReceptionProfile>([
		['balt-c-van-rees', { key: 'balt-c-van-rees', name: 'Balt C. van Rees', kind: 'person' }],
		['alvaro-lozano-robledo', { key: 'alvaro-lozano-robledo', name: 'Álvaro Lozano-Robledo', kind: 'person' }],
		['baiying-liu', { key: 'baiying-liu', name: 'Baiying Liu', kind: 'person' }],
		['yinchen-liu', { key: 'yinchen-liu', name: 'Yinchen Liu', kind: 'person' }],
	]);

	assert.ok(discussionAuthorNames(links).includes('Balt C. van Rees'));
	const mentions = buildReceptionMentionMap(links, links.map((l) => l.url), profiles, anchors);

	// Bare "Liu" is ambiguous across Baiying Liu and Yinchen Liu, so it must NOT link; full name still links.
	const text = "Ferragatta, Russo, and van Rees studied $L_\\infty$ bounds; Lozano-Robledo's note followed. Liu posted a note, and Baiying Liu extended it.";
	const segs = linkReceptionPeople(text, mentions);
	const linked = segs.filter((s) => s.kind === 'link');

	assert.deepEqual(
		linked.map((s) => ({ text: s.text, href: s.href })),
		[
			{ text: 'Ferragatta', href: '#r-1' },
			{ text: 'Russo', href: '#r-1' },
			{ text: 'van Rees', href: '/authors/balt-c-van-rees' },
			{ text: 'Lozano-Robledo', href: '/authors/alvaro-lozano-robledo' },
			{ text: 'Baiying Liu', href: '/authors/baiying-liu' },
		],
	);
	assert.equal(segs.map((s) => s.text).join(''), text);
});
