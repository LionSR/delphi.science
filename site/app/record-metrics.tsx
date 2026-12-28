// Shared star, Delphi citation, and OpenAlex metric badges for record cards and record pages.
import type { ReactNode } from 'react';
import { count, n } from './activity/format.ts';
import type { ExternalCitations } from '#lib/records/citations.ts';

export function RecordMetrics({
	stars = 0,
	starsHref,
	starsExternal = false,
	showStarUnit = false,
	citations = 0,
	citationsHref,
	showZeroCitations = false,
	externalCitations = null,
	trend,
}: {
	stars?: number;
	starsHref: string;
	starsExternal?: boolean;
	showStarUnit?: boolean;
	citations?: number;
	citationsHref: string;
	showZeroCitations?: boolean;
	externalCitations?: ExternalCitations | null;
	/** Drawn just before the citation count it belongs to. */
	trend?: ReactNode;
}) {
	return (
		<>
			{stars > 0 && (
				<a
					className="star-metric"
					href={starsHref}
					rel={starsExternal ? 'external' : undefined}
					aria-label={count(stars, 'GitHub star')}
					title={count(stars, 'GitHub star')}
				>
					★ <strong>{n(stars)}</strong>
					{showStarUnit ? ` ${stars === 1 ? 'star' : 'stars'}` : null}
				</a>
			)}
			{trend}
			{(citations > 0 || showZeroCitations) && (
				<a
					className="cite-metric"
					href={citationsHref}
					aria-label={`Cited by ${count(citations, 'independent work')}`}
					title={`Cited by ${count(citations, 'independent work')}`}
				>
					Cited by <strong>{n(citations)}</strong>
				</a>
			)}
			{externalCitations && externalCitations.count > 0 && (
				<a
					className="cite-metric"
					href={externalCitations.url}
					rel="external"
					title={`Scholarly citations via ${externalCitations.source}`}
				>
					OpenAlex <strong>{n(externalCitations.count)}</strong>
				</a>
			)}
		</>
	);
}
