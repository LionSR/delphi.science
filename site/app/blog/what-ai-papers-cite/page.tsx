import { CITED } from '#lib/blog.ts';
import { Borrowed, Cards, Loans, Years } from '../library.tsx';
import { Issue, issueMetadata } from '../issue.tsx';

export const metadata = issueMetadata(CITED);

export default function Page() {
	return (
		<Issue
			post={CITED}
			pictures={{
				arb: ['sky', <Loans teams={58} />],
				shelf: ['green', <Borrowed papers={[['Computing with error bounds', 2016, 58], ['Grothendieck’s geometry course', 2002, 20], ['The mathematical library of Lean', 2019, 19], ['Sizes of product sets', 2011, 17], ['Gaps between primes', 2014, 16], ['Sudden change in random networks', 2015, 13]]} />],
				quantum: ['sky', <Cards papers={[['8 April 1996', 'Entanglement test, Peres', 9], ['28 May 1996', 'Entanglement test, Horodecki', 12], ['29 May 1996', 'Quantum search, Grover', 9]]} />],
				years: ['green', <Years first={1991} counts={[9, 10, 16, 22, 27, 96, 92, 123, 116, 107, 159, 272, 170, 180, 212, 258, 193, 201, 330, 274, 279, 241, 328, 420, 431, 474, 368, 407, 420, 335, 385, 418, 506, 572, 760]} />],
			}}
		/>
	);
}
