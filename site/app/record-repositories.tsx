import type { Item } from '#lib/api/schema.ts';
import { recordPath, tex } from '#lib/view.ts';
import { CodeLanguageBadges } from './code-language-badges.tsx';

type RepositoryLink = NonNullable<Item['repositories']>[number];

const PLATFORM_NAMES: Record<string, string> = {
	zenodo: 'Zenodo',
	github: 'GitHub',
	gitlab: 'GitLab',
	codeberg: 'Codeberg',
	huggingface: 'Hugging Face',
	figshare: 'Figshare',
	edmond: 'Edmond',
	osf: 'OSF',
	dataverse: 'Dataverse',
	dryad: 'Dryad',
};

function kindLabel(repository: RepositoryLink): string {
	if (repository.kind === 'code') return 'Code';
	if (repository.kind === 'data-and-code') return 'Data + code';
	return repository.category === 'library' ? 'Software' : 'Dataset';
}

export function RecordRepositories({ repositories }: { repositories: RepositoryLink[] }) {
	if (!repositories.length) return null;
	return (
		<section className="linked-repositories" aria-labelledby="linked-repositories-heading">
			<h2 id="linked-repositories-heading">Linked data and code</h2>
			<ul className="linked-repository-list">
				{repositories.map((repository) => {
					const platform = PLATFORM_NAMES[repository.platform] ?? repository.platform;
					const kind = kindLabel(repository);
					const title = repository.title || `${platform} ${kind.toLowerCase()}`;
					return (
						<li key={repository.url} className="linked-repository">
							<div className="linked-repository-heading">
								<span className="pill muted">{kind}</span>
								{repository.record_id ? (
									<a href={recordPath(repository.record_id)}>{tex(title)}</a>
								) : (
									<a className="external" href={repository.url} rel="external">{tex(title)}</a>
								)}
							</div>
							<p className="meta">
								<span>{platform}</span>
								{repository.languages?.length ? <CodeLanguageBadges languages={repository.languages} maxLanguages={3} /> : null}
								{repository.subject ? <code>{repository.subject}</code> : null}
								{repository.record_id ? <a className="external" href={repository.url} rel="external">View on {platform}</a> : null}
							</p>
							{repository.evidence ? (
								<details className="repository-evidence">
									<summary>Availability statement</summary>
									<p>{tex(repository.evidence)}</p>
								</details>
							) : null}
						</li>
					);
				})}
			</ul>
		</section>
	);
}
