import { GPT_AND_CLAUDE } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Columns, Compare, Trends } from '../pictures.tsx';

export const metadata = issueMetadata(GPT_AND_CLAUDE);

// Percent of papers that say they used AI and name both OpenAI and Anthropic, by month.
const BOTH: [string, number][] = [['Jan', 7], ['Feb', 10], ['Mar', 12], ['Apr', 16], ['May', 14], ['Jun', 17], ['Jul', 22], ['Aug', 18], ['Sep', 24], ['Oct', 29], ['Nov', 30], ['Dec', 33]];

export default function Page() {
	return (
		<Issue
			post={GPT_AND_CLAUDE}
			pictures={{
				year: [
					'sky',
					<Trends
						periods={['Jan–Jun', 'Jul–Sep', 'Oct–Dec']}
						proofs={[[[42, 50, 57], [67, 71, 75], [70, 74, 77]], [[17, 25, 36], [42, 50, 59], [37, 42, 47]]]}
						code={[[[23, 29, 37], [30, 34, 38], [37, 41, 45]], [[40, 51, 61], [54, 63, 71], [71, 75, 80]]]}
					/>,
				],
				field: ['yellow', <Compare proofs={[[56, 61, 66], [52, 59, 66]]} code={[[33, 37, 42], [51, 58, 65]]} />],
				both: ['navy', <Columns rows={BOTH} />],
			}}
		/>
	);
}
