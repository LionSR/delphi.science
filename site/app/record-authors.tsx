import { Fragment } from 'react';
import { authorPath, type RecordAuthorLink } from '#lib/records/authors.ts';

export function RecordAuthors({ authors, limit, links }: {
	authors: unknown[];
	limit?: number;
	links?: RecordAuthorLink[];
}) {
	const fallback = authors.map((value, index) => ({ key: '', name: String(value), kind: 'person' as const, record_id: '', position: index + 1, has_profile: false }));
	const byline = (links?.length ? links : fallback).slice(0, limit);
	return (
		<p className="authors">
			{byline.map((author, index) => (
				<Fragment key={`${author.key || author.name}:${index}`}>
					{index > 0 && ', '}
					{(author.has_profile ?? (author.kind === 'organization' || author.kind === 'software-agent')) && author.key ? (
						<a href={authorPath(author.key)} title={`${author.name} research profile`}>{author.name}</a>
					) : author.name}
				</Fragment>
			))}
		</p>
	);
}
