import { RIEMANN } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Chain, Checked, Primes, Stacks, Tensor, Zeta } from '../pictures.tsx';

export const metadata = issueMetadata(RIEMANN);

export default function Page() {
	return (
		<Issue
			post={RIEMANN}
			pictures={{
				question: ['green', <Zeta />],
				idea: ['peach', <Primes />],
				claude: ['sky', <Chain steps={1000} />],
				shorter: ['peach', <Stacks />],
				openai: ['sky', <Tensor />],
				checked: ['peach', <Checked proofs={['Claude', 'OpenAI']} people={[['Sutherland', 'MIT'], ['Rubinstein', 'Waterloo']]} />],
			}}
		/>
	);
}
