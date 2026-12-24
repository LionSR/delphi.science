import { CONJECTURES } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { FieldShares, Hatched, Questions, Tally } from '../notebook.tsx';
import { Found } from '../pictures.tsx';

export const metadata = issueMetadata(CONJECTURES);

export default function Page() {
	return (
		<Issue
			post={CONJECTURES}
			pictures={{
				names: ['peach', <Tally rows={[['Hodge', 22], ['Jacobian', 19], ['Littlewood', 15], ['Mordell–Lang', 13], ['Tate', 12], ['Erdős matching', 12], ['Auslander–Reiten', 12]]} />],
				fields: [
					'sky',
					<FieldShares
						before="January to June"
						now="October to December"
						fields={[['Combinatorics', 17, 28], ['Number theory', 19, 20], ['Algebraic geometry', 12, 18], ['Differential geometry', 7, 11], ['Probability', 3, 6], ['Partial differential equations', 2, 4]]}
					/>,
				],
				writers: ['peach', <Hatched rows={[['OpenAI’s AI', 46, true], ['AI papers on Hexagon', 20, true], ['arXiv, says it used AI', 22], ['arXiv, does not say so', 10]]} />],
				disproofs: ['sky', <Questions crossed={14} />],
				lean: ['peach', <Found papers={828} found={129} wide={32} />],
			}}
		/>
	);
}
