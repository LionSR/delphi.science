// Shared star, Delphi citation, and OpenAlex metric badges for record cards and record pages.
import type { ReactNode } from 'react';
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
					aria-label={`${stars.toLocaleString('en')} GitHub ${stars === 1 ? 'star' : 'stars'}`}
					title={`${stars.toLocaleString('en')} GitHub ${stars === 1 ? 'star' : 'stars'}`}
				>
					★ <strong>{stars.toLocaleString('en')}</strong>
					{showStarUnit ? ` ${stars === 1 ? 'star' : 'stars'}` : null}
				</a>
			)}
			{trend}
			{(citations > 0 || showZeroCitations) && (
				<a
					className="cite-metric"
					href={citationsHref}
					aria-label={`Cited by ${citations} independent ${citations === 1 ? 'work' : 'works'}`}
					title={`Cited by ${citations} independent ${citations === 1 ? 'work' : 'works'}`}
				>
					Cited by <strong>{citations.toLocaleString('en')}</strong>
				</a>
			)}
			{externalCitations && externalCitations.count > 0 && (
				<a
					className="cite-metric"
					href={externalCitations.url}
					rel="external"
					title={`Scholarly citations via ${externalCitations.source}`}
				>
					OpenAlex <strong>{externalCitations.count.toLocaleString('en')}</strong>
				</a>
			)}
		</>
	);
}
