import { WANTED } from '#lib/blog.ts';
import { Glow, LongTimes, Magnets, Piles, Status, Thermometer } from '../wanted.tsx';
import { Issue, issueMetadata } from '../issue.tsx';

export const metadata = issueMetadata(WANTED);

export default function Page() {
	return (
		<Issue
			post={WANTED}
			pictures={{
				monopole: ['peach', <Magnets />],
				superconductor: ['sky', <Thermometer marks={[[20, 'a warm room', '#c8241b'], [-122, 'reported in 2026', '#1f4fa3'], [-140, 'record of 1993', '#1d1d1b']]} />],
				proton: ['peach', <LongTimes times={[['Age of the universe, in years', '13800000000'], ['A proton lasts on average longer than this, in years', '24' + '0'.repeat(33)]]} />],
				glow: ['sky', <Glow />],
				dates: ['peach', <Piles periods={[['–1969', 50], ['1970s', 45], ['1980s', 88], ['1990s', 104], ['2000s', 229], ['2010s', 666], ['2020s', 1421]]} />],
				solved: ['sky', <Status partly={42} solved={1} />],
			}}
		/>
	);
}
