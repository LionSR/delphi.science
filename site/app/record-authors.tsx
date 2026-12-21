import { Fragment } from 'react';
import { hasAuthorRowAiBadge } from '#lib/records/ai-models-catalog.ts';
import { authorPath, type RecordAuthorLink } from '#lib/records/authors.ts';
import { ModelLogoBadges } from './ai-model-logos.tsx';

export function RecordAuthors({ authors, limit, links, record, showModelNames }: {
	authors?: unknown[];
	limit?: number;
	links?: RecordAuthorLink[];
	record?: Record<string, unknown>;
	showModelNames?: boolean;
}) {
	const raw = Array.isArray(authors) ? authors : [];
	const fallback = raw.map((value, index) => ({ key: '', name: String(value), kind: 'person' as const, record_id: '', position: index + 1, has_profile: false }));
	const byline = (links?.length ? links : fallback).slice(0, limit);
	const showAi = Boolean(record && hasAuthorRowAiBadge(record));
	if (!byline.length && !showAi) return null;
	return (
		<p className="authors">
			{byline.length > 0 && (
				<span className="authors-names">
					{byline.map((author, index) => (
						<Fragment key={`${author.key || author.name}:${index}`}>
							{index > 0 && ', '}
							{(author.has_profile ?? (author.kind === 'organization' || author.kind === 'software-agent')) && author.key ? (
								<a href={authorPath(author.key)} title={`${author.name} research profile`}>{author.name}</a>
							) : author.name}
						</Fragment>
					))}
				</span>
			)}
			{showAi && record && <ModelLogoBadges record={record} showNames={showModelNames} />}
		</p>
	);
}
