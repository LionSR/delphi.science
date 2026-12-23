// /definitions: the one place that says what the site's measures and status words mean.
import { JsonLd } from '#app/json-ld.tsx';
import { DECLARATIONS, MEASURES, RESPONSES, STATUSES } from '#lib/definitions.ts';
import { breadcrumbJsonLd, pageMetadata } from '#lib/records/seo.ts';

export const metadata = pageMetadata({
	title: 'Definitions',
	description: 'What the citation counts, AI declarations, status words and response labels on Delphi mean.',
	path: '/definitions',
});

const SECTIONS = [['Citations and counts', MEASURES], ['AI use', DECLARATIONS], ['Status', STATUSES], ['Responses', RESPONSES]] as const;

export default function Definitions() {
	return (
		<article>
			<JsonLd data={breadcrumbJsonLd([{ name: 'Home', path: '/' }, { name: 'Definitions', path: '/definitions' }])} />
			<h1>Definitions</h1>
			{SECTIONS.map(([title, terms]) => (
				<section key={title}>
					<h2>{title}</h2>
					<dl className="definitions">
						{Object.entries(terms).map(([id, { term, text }]) => <div key={id} id={id}><dt>{term}</dt><dd>{text}</dd></div>)}
					</dl>
				</section>
			))}
		</article>
	);
}
