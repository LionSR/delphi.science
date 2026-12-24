import { CONJECTURES } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { FieldShares, Hatched, Questions } from '../notebook.tsx';
import { Columns, Found } from '../pictures.tsx';

export const metadata = issueMetadata(CONJECTURES);

export default function Page() {
	return (
		<Issue
			post={CONJECTURES}
			pictures={{
				journals: ['peach', <Columns rows={[['1950s', 0.8], ['1960s', 1], ['1970s', 2.6], ['1980s', 4.3], ['1990s', 4.1], ['2000s', 6.8], ['2010s', 8.3], ['2020s', 11.8]]} />],
				fields: [
					'sky',
					<FieldShares
						before="January to June"
						now="October to December"
						fields={[['Combinatorics', 17, 28], ['Number theory', 19, 20], ['Algebraic geometry', 12, 18], ['Differential geometry', 7, 14], ['Probability', 3, 6], ['Partial differential equations', 2, 4]]}
					/>,
				],
				writers: ['peach', <Hatched rows={[['OpenAI’s AI', 46, true], ['AI papers on Hexagon', 20, true], ['arXiv, says it used AI', 22], ['arXiv, does not say so', 10]]} />],
				disproofs: ['sky', <Questions crossed={14} />],
				lean: ['peach', <Found papers={828} found={123} wide={32} />],
			}}
		/>
	);
}
