'use client';

import type { ChangeEvent } from 'react';
import type { AuthorDirectoryKind, AuthorWorkScope } from '#lib/records/authors.ts';
import { aiWorksLabel } from './scope-labels.ts';

type SourceOption = { value: string; label: string };

export function AuthorControls({
	action = '/authors',
	q,
	activeSource,
	sources,
	kind,
	works,
	sort,
}: {
	action?: string;
	q: string;
	activeSource: string;
	sources: SourceOption[];
	kind: AuthorDirectoryKind;
	works: AuthorWorkScope;
	sort: string;
}) {
	const submitForm = (event: ChangeEvent<HTMLSelectElement | HTMLInputElement>) => {
		event.currentTarget.form?.requestSubmit();
	};
	const worksSortLabel = aiWorksLabel(works);
	return (
		<form
			key={`${q}\0${activeSource}\0${kind}\0${works}\0${sort}`}
			action={action}
			className="author-controls"
			method="get"
		>
			<div className="author-controls-search">
				<div className="author-search-field">
					<label htmlFor="author-query">Search</label>
					<input id="author-query" name="q" type="search" defaultValue={q} placeholder="Person or organization" autoComplete="off" />
				</div>
				<button>Search</button>
			</div>
			<div className="author-controls-filters">
				<div>
					<label htmlFor="author-works">Cited works</label>
					<select id="author-works" name="works" defaultValue={works} onChange={submitForm}>
						<option value="">All works</option>
						<option value="non-arxiv">AI and formal sources</option>
						<option value="ai-generated">AI-generated works</option>
					</select>
				</div>
				<div>
					<label htmlFor="author-source">Citing source</label>
					<select id="author-source" name="source" defaultValue={activeSource} onChange={submitForm}>
						<option value="">All sources</option>
						{sources.map((src) => <option key={src.value} value={src.value}>{src.label}</option>)}
					</select>
				</div>
				<div>
					<label htmlFor="author-kind">Type</label>
					<select id="author-kind" name="kind" defaultValue={kind} onChange={submitForm}>
						<option value="">All</option>
						<option value="ai">AI authors</option>
						<option value="person">People</option>
						<option value="organization">Organizations</option>
					</select>
				</div>
				<div>
					<label htmlFor="author-sort">Sort</label>
					<select id="author-sort" name="sort" defaultValue={sort} onChange={submitForm}>
						<option value="citations">AI citations</option>
						<option value="hindex">AI h-index</option>
						<option value="works">{worksSortLabel}</option>
						<option value="cited-works">Cited works</option>
						<option value="name">Name</option>
					</select>
				</div>
			</div>
		</form>
	);
}
