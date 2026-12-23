import { RIEMANN } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Citations, EmptyStamp, Fan, Stamps, TwoProofs, Zeta } from '../pictures.tsx';

export const metadata = issueMetadata(RIEMANN);

export default function Page() {
	return (
		<Issue
			post={RIEMANN}
			pictures={{ question: ['green', <Zeta />], checked: ['peach', <Stamps names={['Lean kernel', 'nanoda', 'lean4lean', 'con-leche', 'con-ron']} />], readable: ['orange', <Fan pages={39} />], openai: ['sky', <TwoProofs />], cited: ['navy', <Citations />], next: ['yellow', <EmptyStamp name="a mathematician" />] }}
		/>
	);
}
